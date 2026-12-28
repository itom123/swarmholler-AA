from __future__ import annotations

import base64
import json
import struct
import sys
from pathlib import Path
from statistics import median

from lxml import etree

import closed_browser
import cover_choice
import cover_sense
import covers
import epub_source
import ocr_render
from closed_browser import Answer, Browser

SCRIPT = Path(__file__).resolve().parent / "press/cover.js"
LIKENESS = Path(__file__).resolve().parent / "press/likeness.js"
DESK = "https://cover.invalid/"
RULES = "default-src 'none'; img-src 'self'"
LOAD_SECONDS = 20
PICTURE, PICTURES = "picture", "pictures"

LONG_EDGE = 1600
LEAST_EDGE = 300
QUALITY = 0.84
QUARTERS = (1, 2, 3)
LETTERS_READ = 3000
FEW_PAGES = 8
ENOUGH_PAGES = 20
PALE = 0.5
LEAST_STRENGTH = 0.1

MOBI_HAS_EXTH = 0x40
MOBI_COVER = 201
MOBI_NOTHING = 0xFFFFFFFF


class NoCover(Exception):
    pass


def kind_of(picture: bytes) -> str | None:
    if picture.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if picture.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if picture.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return "image/webp" if picture[:4] == b"RIFF" and picture[8:12] == b"WEBP" else None


def drawn(page, form: int, edge: int) -> tuple[int, int, list[bytes]]:
    return ocr_render.picture(page, edge, force_bitmap_format=form, rev_byteorder=True)


def words_on(page) -> tuple[int, str]:
    text = page.get_textpage()
    return text.count_chars(), text.get_text_range()[:LETTERS_READ]


def pictures_on(page) -> list:
    return list(page.get_objects(filter=[3], max_depth=3))


def read_page(page, form: int) -> dict[str, float]:
    return {
        **cover_sense.seen(*drawn(page, form, cover_sense.GLANCE)), **cover_sense.said(*words_on(page)),
        **cover_sense.pictured(*page.get_size(), [thing.get_bounds() for thing in pictures_on(page)]),
    }


def cover_page(document, form: int) -> int:
    count = len(document)
    inside = [cover_sense.seen(*drawn(document[count * part // 4], form, cover_sense.GLANCE)) for part in QUARTERS] if count > FEW_PAGES else []

    def chance(page: dict[str, float]) -> float:
        return cover_sense.chance(cover_sense.signals(page, inside, count))

    if chance(read_page(document[0], form)) >= cover_sense.SURE:
        return 0
    if count >= ENOUGH_PAGES:
        second = read_page(document[1], form)
        if second["white"] < PALE and second["strength"] >= LEAST_STRENGTH and chance(second) >= cover_sense.VERY_SURE:
            return 1
    raise NoCover("the first pages have no cover")


def shape_inside(document) -> float | None:
    count = len(document)
    shapes = [width / height for width, height in (document[count * part // 4].get_size() for part in QUARTERS)] if count > FEW_PAGES else []
    return median(shapes) if shapes else None


def finest(page, width: float, height: float) -> float:
    scales = []
    for thing in pictures_on(page):
        left, bottom, right, top = thing.get_bounds()
        if (right - left) * (top - bottom) >= width * height / 2:
            across, down = thing.get_px_size()
            scales.append(max(across / (right - left), down / (top - bottom)))
    return max(scales, default=float("inf"))


def cover_of(document, form: int) -> bytes:
    page = document[cover_page(document, form)]
    wide, high = page.get_size()
    box = cover_sense.frame(*drawn(page, form, cover_sense.STUDY), shape_inside(document))
    if box is None:
        raise NoCover("the front cannot be told from the back")
    width, height = (box.right - box.left) * wide, (box.bottom - box.top) * high
    if not cover_sense.has_cover_shape(width, height):
        raise NoCover("the first page has not the shape of a cover")
    scale = min(LONG_EDGE / max(width, height), finest(page, width, height))
    bitmap = page.render(scale=scale, crop=(box.left * wide, (1 - box.bottom) * high, (1 - box.right) * wide, box.top * high), force_bitmap_format=form, rev_byteorder=True)
    data, line = bytes(bitmap.buffer), bitmap.width * 3
    return ocr_render.png(bitmap.width, bitmap.height, [data[start:start + line] for start in range(0, bitmap.stride * bitmap.height, bitmap.stride)])


def of_pdf(path: Path, library: str) -> bytes:
    if library:
        sys.path.append(library)
    import pypdfium2
    import pypdfium2.raw as raw

    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as problem:
        raise NoCover("the file cannot be opened") from problem
    return cover_of(document, raw.FPDFBitmap_BGR)


def of_epub(path: Path) -> bytes:
    with epub_source.Epub(path) as epub:
        name = epub.cover_picture
        if not name:
            raise NoCover("the file names no cover")
        return epub.read(name)


def of_fb2(path: Path) -> bytes:
    if path.stat().st_size > epub_source.MOST_FILE:
        raise NoCover("the file is too large")
    root = epub_source.parsed(path.read_bytes())
    if root is None:
        raise NoCover("the file cannot be opened")
    name = root.xpath("string((//*[local-name()='coverpage']//*[local-name()='image'])[1]/@*[local-name()='href'])")
    found = root.xpath("//*[local-name()='binary'][@id=$name]", name=name.removeprefix("#")) if name else []
    if not found:
        raise NoCover("the file names no cover")
    return base64.b64decode(found[0].text or "")


def of_mobi(path: Path) -> bytes:
    size = path.stat().st_size
    with path.open("rb") as book:
        def read(start: int, length: int) -> bytes:
            book.seek(start)
            return book.read(length)

        head = read(0, 78)
        if head[60:68] != b"BOOKMOBI":
            raise NoCover("the file cannot be opened")
        count, = struct.unpack_from(">H", head, 76)
        listed = read(78, count * 8)
        starts = [struct.unpack_from(">I", listed, number * 8)[0] for number in range(count)] + [size]

        def record(number: int) -> bytes:
            if not 0 <= number < count or not 0 < starts[number + 1] - starts[number] <= epub_source.MOST_FILE:
                raise NoCover("the file is damaged")
            return read(starts[number], starts[number + 1] - starts[number])

        first = record(0)
        length, = struct.unpack_from(">I", first, 20)
        pictures, = struct.unpack_from(">I", first, 108)
        flags, = struct.unpack_from(">I", first, 128)
        at = 16 + length
        if first[16:20] == b"MOBI" and flags & MOBI_HAS_EXTH and first[at:at + 4] == b"EXTH":
            entries, = struct.unpack_from(">I", first, at + 8)
            at += 12
            for _ in range(entries):
                kind, taken = struct.unpack_from(">II", first, at)
                if taken < 8:
                    break
                if kind == MOBI_COVER and taken == 12:
                    place, = struct.unpack_from(">I", first, at + 8)
                    if place != MOBI_NOTHING:
                        return record(pictures + place)
                at += taken
    raise NoCover("the file names no cover")


def picture_in(path: Path, extension: str, library: str = "") -> bytes:
    try:
        if extension == "pdf":
            return of_pdf(path, library)
        if extension == "epub":
            return of_epub(path)
        if extension == "fb2":
            return of_fb2(path)
        if extension in ("mobi", "azw3"):
            return of_mobi(path)
    except (epub_source.Unreadable, etree.XMLSyntaxError, struct.error, ValueError) as problem:
        raise NoCover(f"the file cannot be read: {type(problem).__name__}") from problem
    if extension == PICTURE:
        return path.read_bytes()
    raise NoCover("this type of file has no cover")


def seen_together(pictures: list[bytes]) -> list[dict | None]:
    kinds = [kind_of(picture) for picture in pictures]

    def answer(address: str) -> Answer | None:
        if address == DESK:
            return Answer("text/html", b"<!doctype html><meta charset=utf-8>", RULES)
        number = int(address.removeprefix(DESK)) if address.removeprefix(DESK).isdigit() else len(pictures)
        return Answer(kinds[number], pictures[number], RULES) if number < len(pictures) and kinds[number] else None

    with Browser(closed_browser.program() or "") as browser:
        tab = browser.tab(answer, scripts=True)
        if not tab.visit(DESK, LOAD_SECONDS):
            raise closed_browser.Trouble("the page did not open")
        return tab.run(LIKENESS.read_text(encoding="utf-8"), [f"{DESK}{number}" for number in range(len(pictures))], *cover_choice.SMALL)


def as_pictures(picture: bytes) -> dict:
    kind = kind_of(picture)
    if not kind:
        raise NoCover("the cover is not a picture that is known")

    def answer(address: str) -> Answer | None:
        if address == DESK:
            return Answer("text/html", b"<!doctype html><meta charset=utf-8>", RULES)
        return Answer(kind, picture, RULES) if address == f"{DESK}picture" else None

    with Browser(closed_browser.program() or "") as browser:
        tab = browser.tab(answer, scripts=True)
        if not tab.visit(DESK, LOAD_SECONDS):
            raise closed_browser.Trouble("the page did not open")
        said = tab.run(SCRIPT.read_text(encoding="utf-8"), f"{DESK}picture", list(covers.WIDTHS), LONG_EDGE, QUALITY)
    if not said:
        raise NoCover("the cover cannot be drawn")
    if max(said["width"], said["height"]) < LEAST_EDGE:
        raise NoCover("the cover is too small")
    if not cover_sense.has_cover_shape(said["width"], said["height"]):
        raise NoCover("the picture has not the shape of a cover")
    return said


def compare(folder: Path) -> dict:
    listed = json.loads((folder / "list.json").read_text(encoding="utf-8"))
    looks = seen_together([(folder / one["name"]).read_bytes() for one in listed])
    return cover_choice.choose([{**one, **look} for one, look in zip(listed, looks) if look])


def main(source: str, extension: str, target: str, library: str = "") -> int:
    if extension == PICTURES:
        print(json.dumps(compare(Path(source))), flush=True)
        return 0
    try:
        said = as_pictures(picture_in(Path(source), extension, library))
        for width, data in said.pop("pictures"):
            covers.part_of(Path(target), width).write_bytes(base64.b64decode(data))
        answer = {"done": said}
    except NoCover as reason:
        answer = {"none": str(reason)}
    except closed_browser.NoBrowser as problem:
        answer = {"later": str(problem)}
    print(json.dumps(answer), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:5]))
