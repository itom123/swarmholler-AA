from __future__ import annotations

import base64
import io
import json
import re
import struct
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from pathlib import Path
from typing import BinaryIO, Callable, NamedTuple
from urllib.parse import quote, unquote

import closed_browser
import epub_source
from closed_browser import Answer, Browser, Tab
from epub_source import Epub, split

ROOT = Path(__file__).resolve().parent
STORY = ROOT / "press/story.js"
PAGE = ROOT / "press/page.js"

BOOK = "https://book.invalid/"
ENGINE = "https://engine.invalid/"
BOOK_RULES = "default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline' data:; font-src 'self' data:; sandbox allow-same-origin"
ENGINE_RULES = "default-src 'none'; script-src 'self'; connect-src 'self'; img-src blob:; sandbox allow-scripts allow-same-origin"
STORY_PAGE = b"<!doctype html><meta charset=utf-8><script type=module src=/story.js></script>"
STORY_PIECE = 32 * 1024 ** 2
STORY_SECONDS = 240
KNOWN_SECONDS = 30
KNOWN_WORDS = "Every engine that can set a book sets these plain words and the plates beside them."
KNOWN_PLATES = {f"plate{n}.png": (800, 600) for n in range(epub_source.MANY_PICTURE_FORMULAS)}

INCH = 96
POINTS = 72
PAPER = (6.0, 9.0)
MARGINS = (0.72, 0.64)
COLUMN = int((PAPER[0] - 2 * MARGINS[1]) * INCH)
COVER = "cover"
TABS = 3
LOAD_SECONDS = 20
REST_SECONDS = 5
PRINT_SECONDS = 120
STREAM_BYTES = 4 * 1024 ** 2
LOOK_AGAIN = 0.03
SHAPES = (0.4, 2.5)
SAME_SHAPE = 0.03
MOSTLY = 0.5
MOST_SHEETS = 20_000
PRINT_SHARE = 0.9
LEAST_ROOM = 100 * 1024 ** 2
ROOM_FOR_EACH_BYTE = 4
KINDS = {
    ".xhtml": "application/xhtml+xml", ".html": "application/xhtml+xml", ".htm": "application/xhtml+xml", ".xml": "application/xhtml+xml",
    ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".bmp": "image/bmp", ".otf": "font/otf", ".ttf": "font/ttf", ".woff": "font/woff",
    ".woff2": "font/woff2", ".js": "text/javascript", ".txt": "text/plain",
}
DRAWN = re.compile(rb"(?<!\S)(?:T[jJ]|sh|[bBf]\*?|[sSF])(?!\S)")


class Link(NamedTuple):
    box: tuple[float, ...]
    address: str


class Part(NamedTuple):
    path: Path
    name: str
    picture: str


class Picture(NamedTuple):
    name: str
    shape: float
    fills: bool


class Place(NamedTuple):
    page: int
    left: float
    top: float


def kind_of(name: str) -> str:
    return KINDS.get(Path(name).suffix.lower(), "application/octet-stream")


def address_of(name: str, mark: str = "") -> str:
    return BOOK + quote(name) + (f"#{quote(mark)}" if mark else "")


def answers(epub: Epub) -> Callable[[str], Answer | None]:
    documents = {name for name, _ in epub.spine}
    images = {name.lower() for name in epub.names}

    def answer(address: str) -> Answer | None:
        if not address.startswith(BOOK):
            return None
        wanted = unquote(split(address).path.lstrip("/"))
        if wanted == COVER and COVER not in images:
            return Answer("application/xhtml+xml", cover_page(epub.cover or ""), BOOK_RULES)
        name = epub.real_name(wanted)
        if name is None:
            return None
        data = epub.read(name)
        if name not in documents:
            return Answer(kind_of(name), data, BOOK_RULES)
        page = epub_source.well_formed(data)
        return Answer("image/svg+xml" if b"<svg" in page[:400] and b"<html" not in page[:4000] else "application/xhtml+xml", page, BOOK_RULES)

    return answer


def paper_of(shape: float) -> tuple[float, float]:
    return PAPER[0], PAPER[0] / min(max(shape, SHAPES[0]), SHAPES[1])


def cover_page(name: str) -> bytes:
    return f'<html xmlns="{epub_source.XHTML}"><head><title/></head><body><img src="/{quote(name)}" alt=""/></body></html>'.encode()


class Printer:
    def __init__(self, epub: Epub, browser: Browser, folder: Path, room: int, tell: Callable[[float], None]):
        self.epub = epub
        self.browser = browser
        self.folder = folder
        self.room = room
        self.tell = tell
        self.answer = answers(epub)
        self.source = PAGE.read_text(encoding="utf-8")
        self.sheets = self.order()
        self.marks = self.wanted_marks()
        self.left = list(enumerate(self.sheets))[::-1]
        self.done: dict[int, Part] = {}
        self.guard = threading.Lock()
        self.trouble: Exception | None = None
        self.paper = PAPER

    def order(self) -> list[str]:
        epub = self.epub
        first = epub.chapters
        opening = epub.spine[0][0] if epub.spine else ""
        if opening and opening not in first and epub.cover and epub.shows(opening, epub.cover):
            first = [opening, *first]
        asked = {entry.name for entry in epub.contents} | {name for page in first for name, _ in self.links_of(page)}
        sheets = first + [name for name, _ in epub.spine if name in asked and name not in first]
        if not sheets or len(sheets) > MOST_SHEETS:
            raise epub_source.Unreadable("the book has no pages" if not sheets else "the book has too many files")
        return sheets

    def links_of(self, name: str) -> list[tuple[str, str]]:
        epub = self.epub
        page = epub.page(name)
        found = []
        for element in page.iter() if page is not None else []:
            address = element.get("href") if epub_source.local(element) == "a" else None
            there = split(address or "")
            if address and not there.scheme:
                target = epub.real_name(epub.beside(name, address)) if there.path else name
                if target:
                    found.append((target, unquote(there.fragment)))
        return found

    def wanted_marks(self) -> dict[str, list[str]]:
        wanted: dict[str, dict[str, None]] = {name: {} for name in self.sheets}
        for entry in self.epub.contents:
            wanted.get(entry.name, {}).setdefault(entry.mark)
        for name in self.sheets:
            for target, mark in self.links_of(name):
                wanted.get(target, {}).setdefault(mark)
        return {name: [mark for mark in marks if mark] for name, marks in wanted.items()}

    def on_page(self, tab: Tab, task: str, *values):
        return tab.run(self.source, task, *values)

    def open(self, tab: Tab, name: str) -> None:
        tab.ask("Emulation.setEmulatedMedia", media="print")
        tab.ask("Emulation.setDeviceMetricsOverride", width=COLUMN, height=int(PAPER[1] * INCH), deviceScaleFactor=1, mobile=False)
        tab.visit(address_of(name), LOAD_SECONDS)
        self.wait(tab)

    def wait(self, tab: Tab) -> None:
        until = time.monotonic() + REST_SECONDS
        while (tab.asked or not self.on_page(tab, "rests")) and time.monotonic() < until:
            time.sleep(LOOK_AGAIN)

    def picture_on(self, tab: Tab, name: str) -> Picture | None:
        self.open(tab, name)
        found = self.on_page(tab, "picture")
        return Picture(**found) if found else None

    def lacks_cover(self, tab: Tab) -> bool:
        cover = self.epub.cover
        if not cover or self.epub.fixed:
            return False
        first = self.picture_on(tab, self.sheets[0])
        if first and first.name == cover:
            return False
        shown = self.picture_on(tab, COVER)
        return bool(shown) and not (first and first.fills and abs(first.shape / shown.shape - 1) < SAME_SHAPE)

    def begin(self, tab: Tab) -> None:
        if self.lacks_cover(tab):
            self.sheets = [COVER, *self.sheets]
            self.left = list(enumerate(self.sheets))[::-1]
        if self.epub.fixed:
            return
        step = max(1, len(self.sheets) // 12)
        shown = [self.picture_on(tab, name) for name in self.sheets[1::step]]
        shapes = sorted(picture.shape for picture in shown if picture and picture.fills)
        if len(shapes) > MOSTLY * len(shown):
            self.paper = paper_of(shapes[len(shapes) // 2])

    def print(self, tab: Tab, number: int, name: str) -> None:
        picture = self.picture_on(tab, name)
        if self.on_page(tab, "isBroken"):
            raise closed_browser.Trouble(f"a page is broken: {number}")
        full = name == COVER or not self.epub.fixed and picture is not None and picture.fills
        if full:
            paper = paper_of(picture.shape) if picture and number == 0 else self.paper
            how = {"paperWidth": paper[0], "paperHeight": paper[1], "pageRanges": "1"}
            kind, margins = "full", (0, 0)
        elif self.epub.fixed:
            width, height = self.on_page(tab, "sheet", self.epub.stated_size)
            how = {"paperWidth": width / INCH, "paperHeight": height / INCH, "pageRanges": "1"}
            kind, margins = "fixed", (0, 0)
        else:
            how = {"paperWidth": self.paper[0], "paperHeight": self.paper[1]}
            kind, margins = "flowing", MARGINS
        shown_before = self.epub.cover if number == 1 and self.sheets[0] == COVER else None
        self.on_page(tab, "dress", kind, self.epub.language, self.marks.get(name, []), shown_before)
        self.wait(tab)
        if kind == "flowing":
            self.on_page(tab, "fit")
        tab.ask("Emulation.clearDeviceMetricsOverride")
        self.save(tab, self.folder / f"{number:05d}.pdf", **how, marginTop=margins[0], marginBottom=margins[0], marginLeft=margins[1], marginRight=margins[1])
        with self.guard:
            self.done[number] = Part(self.folder / f"{number:05d}.pdf", name, picture.name if full and picture else "")
            self.tell(PRINT_SHARE * len(self.done) / len(self.sheets))

    def save(self, tab: Tab, path: Path, **how) -> None:
        said = tab.ask("Page.printToPDF", PRINT_SECONDS, printBackground=True, preferCSSPageSize=False, generateTaggedPDF=False, transferMode="ReturnAsStream", **how)
        with path.open("wb") as out:
            while True:
                piece = tab.ask("IO.read", handle=said["stream"], size=STREAM_BYTES)
                data = base64.b64decode(piece["data"]) if piece.get("base64Encoded") else piece["data"].encode("latin-1")
                with self.guard:
                    self.room -= len(data)
                if self.room < 0:
                    raise epub_source.Unreadable("the pages need too much space")
                out.write(data)
                if piece.get("eof"):
                    break
        tab.ask("IO.close", handle=said["stream"])

    def work(self, tab: Tab | None = None) -> None:
        try:
            tab = tab or self.browser.tab(self.answer)
            while not self.trouble:
                with self.guard:
                    if not self.left:
                        return
                    number, name = self.left.pop()
                self.print(tab, number, name)
        except Exception as problem:
            self.trouble = self.trouble or problem

    def run(self) -> list[Part]:
        first = self.browser.tab(self.answer)
        self.begin(first)
        hands = [threading.Thread(target=self.work, args=(first if k == 0 else None,), daemon=True) for k in range(min(TABS, len(self.left)))]
        for hand in hands:
            hand.start()
        for hand in hands:
            hand.join()
        if self.trouble:
            raise self.trouble
        return [self.done[number] for number in sorted(self.done)]


def is_empty(page) -> bool:
    drawn = page.get_contents()
    return not page["/Resources"].get("/XObject") and (drawn is None or not DRAWN.search(drawn.get_data()))


def links_on(page, name: str) -> list[Link]:
    found = []
    for entry in page.get("/Annots") or []:
        entry = entry.get_object()
        if entry.get("/Subtype") != "/Link":
            continue
        inside, action = entry.get("/Dest"), (entry.get("/A") or {})
        address = address_of(name, str(inside).lstrip("/")) if isinstance(inside, str) else str(action.get("/URI") or "")
        if address:
            found.append(Link(tuple(float(edge) for edge in entry["/Rect"]), address))
    return found


def lay_together(whole) -> None:
    kids = whole.root_object["/Pages"]["/Kids"]
    for number, page in enumerate(whole.pages):
        whole._objects[page.indirect_reference.idnum - 1] = None
        page.indirect_reference = None
        kids[number] = whole._add_object(page)


def join(epub: Epub, parts: list[Part], target: Path) -> int:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, Fit, FloatObject, NameObject, NumberObject, TextStringObject

    whole = PdfWriter()
    first: dict[str, int] = {}
    marks: dict[tuple[str, str], Place] = {}
    links: list[list[Link]] = []
    before = None
    for part in parts:
        if before and part.picture and part.picture == before.picture:
            first[part.name] = first[before.name]
            continue
        before = part
        reader = PdfReader(part.path)
        begins = len(whole.pages)
        first[part.name] = begins
        numbers = {}
        for number, page in enumerate(reader.pages):
            if not epub.fixed and is_empty(page):
                continue
            numbers[number] = len(whole.pages)
            links.append(links_on(page, part.name))
            page.pop("/Annots", None)
            page.pop("/StructParents", None)
            whole.add_page(page)
        for mark, place in reader.named_destinations.items():
            number = reader.get_destination_page_number(place)
            nearest = next((numbers[k] for k in range(number, len(reader.pages)) if k in numbers), len(whole.pages) - 1) if number is not None and number >= 0 else begins
            marks[part.name, unquote(str(mark).lstrip("/"))] = Place(nearest, float(place.left or 0), float(place.top or 0))
    count = len(whole.pages)
    if not count:
        raise epub_source.Unreadable("nothing was printed")
    lay_together(whole)

    def place_of(name: str, mark: str) -> Place | None:
        if (name, mark) in marks:
            return marks[name, mark]
        return Place(min(first[name], count - 1), 0, float(whole.pages[min(first[name], count - 1)].mediabox.top)) if name in first else None

    for page, found in zip(whole.pages, links):
        made = ArrayObject()
        for box, address in found:
            entry = DictionaryObject({
                NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
                NameObject("/Rect"): ArrayObject(FloatObject(edge) for edge in box), NameObject("/Border"): ArrayObject(NumberObject(0) for _ in range(3)),
            })
            there = split(address)
            if address.startswith(BOOK):
                place = place_of(epub.real_name(unquote(there.path.lstrip("/"))) or "", unquote(there.fragment))
                if not place:
                    continue
                entry[NameObject("/Dest")] = ArrayObject([whole.pages[place.page].indirect_reference, NameObject("/XYZ"), FloatObject(place.left), FloatObject(place.top), NumberObject(0)])
            elif there.scheme in ("http", "https", "mailto"):
                entry[NameObject("/A")] = DictionaryObject({NameObject("/S"): NameObject("/URI"), NameObject("/URI"): TextStringObject(address)})
            else:
                continue
            made.append(whole._add_object(entry))
        if made:
            page[NameObject("/Annots")] = made
    above: list = []
    for entry in epub.contents:
        place = place_of(entry.name, entry.mark)
        if not place:
            continue
        del above[entry.depth:]
        above.append(whole.add_outline_item(title=entry.title, page_number=place.page, parent=above[-1] if above else None, fit=Fit.xyz(place.left, place.top, 0)))
    if epub.right_to_left:
        whole.root_object[NameObject("/ViewerPreferences")] = DictionaryObject({NameObject("/Direction"): NameObject("/R2L")})
    whole.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    whole.write(target)
    return count


def plate(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(bytes((width + 1) * height))) + chunk(b"IEND", b"")


def known_book() -> BinaryIO:
    figures = "".join(f'<figure><img src="{name}" alt=""/><figcaption>{KNOWN_WORDS}</figcaption></figure>' for name in KNOWN_PLATES)
    items = "".join(f'<item id="{name}" href="{name}" media-type="image/png"/>' for name in KNOWN_PLATES)
    files = {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": (
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
            '<rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'),
        "OPS/book.opf": (
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:identifier id="id">known</dc:identifier><dc:title>Known</dc:title><dc:language>en</dc:language></metadata>'
            f'<manifest><item id="page" href="page.xhtml" media-type="application/xhtml+xml"/>{items}</manifest><spine><itemref idref="page"/></spine></package>'),
        "OPS/page.xhtml": f'<html xmlns="{epub_source.XHTML}"><head><title>Known</title></head><body><h1>Known</h1><p>{KNOWN_WORDS}</p>{figures}</body></html>',
        **{f"OPS/{name}": plate(*size) for name, size in KNOWN_PLATES.items()},
    }
    book = io.BytesIO()
    with zipfile.ZipFile(book, "w") as out:
        for name, data in files.items():
            out.writestr(name, data)
    return book


def look(path: Path, engine: Path | None) -> dict:
    with Epub(path) as epub:
        reason = epub_source.shown_by_the_file(epub)
        if not reason and engine:
            with path.open("rb") as book:
                reason = told_by_the_engine(epub, book, engine)
        return {"needed": bool(reason), "reason": reason}


def engine_answers(engine: Path, books: dict[str, BinaryIO]) -> Callable[[str], Answer | None]:
    reading = threading.Lock()

    def answer(address: str) -> Answer | None:
        if not address.startswith(ENGINE):
            return None
        name = unquote(split(address).path.lstrip("/"))
        if name == "":
            return Answer("text/html", STORY_PAGE, ENGINE_RULES)
        if name == "story.js":
            return Answer("text/javascript", STORY.read_bytes(), ENGINE_RULES)
        if found := re.fullmatch(r"(known|book)/(\d{1,4})", name):
            book = books[found[1]]
            with reading:
                book.seek(int(found[2]) * STORY_PIECE)
                return Answer("application/octet-stream", book.read(STORY_PIECE), ENGINE_RULES)
        file = (engine / name).resolve()
        if not file.is_relative_to(engine.resolve()) or not file.is_file():
            return None
        return Answer(kind_of(name), file.read_bytes(), ENGINE_RULES)

    return answer


def told_by_the_engine(epub: Epub, book: BinaryIO, engine: Path) -> str | None:
    with Browser(closed_browser.program() or "") as browser:
        tab = browser.tab(engine_answers(engine, {"known": known_book(), "book": book}), scripts=True)
        tab.visit(ENGINE, LOAD_SECONDS)

        def judged(name: str, source: Epub, seconds: float) -> str | None:
            said = tab.run("(name) => window.readStory(name)", name, seconds=seconds)
            if said.get("trouble") or not said["blocks"]:
                return "the engine cannot set it"
            return epub_source.shown_by_the_story(source, said["text"], said["pictures"])

        try:
            missed = judged("known", Epub(known_book()), KNOWN_SECONDS)
        except Exception as problem:
            missed = f"{type(problem).__name__}: {problem}"
        if missed:
            raise closed_browser.NoBrowser(f"the engine does not read a known book: {missed}")
        return judged("book", epub, STORY_SECONDS)


def make(path: Path, target: Path, tell: Callable[[float], None]) -> dict:
    with Epub(path) as epub, tempfile.TemporaryDirectory(prefix="original-pages-", ignore_cleanup_errors=True) as folder:
        room = LEAST_ROOM + ROOM_FOR_EACH_BYTE * path.stat().st_size
        with Browser(closed_browser.program() or "") as browser:
            parts = Printer(epub, browser, Path(folder), room, tell).run()
        count = join(epub, parts, target)
        return {"pages": count, "size": target.stat().st_size, "right_to_left": epub.right_to_left}


def main(task: str, source: str, other: str) -> int:
    def say(**said) -> None:
        sys.stdout.write(json.dumps(said) + "\n")
        sys.stdout.flush()

    try:
        if task == "look":
            say(done=look(Path(source), Path(other) if other else None))
        else:
            say(done=make(Path(source), Path(other), lambda share: say(share=round(share, 3))))
    except epub_source.Unreadable as problem:
        say(unreadable=str(problem))
    except closed_browser.NoBrowser as problem:
        say(later=str(problem))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:4]))
