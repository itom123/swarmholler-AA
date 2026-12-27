from __future__ import annotations

import base64
import json
import struct
import sys
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from lxml import etree

import closed_browser
import epub_source
import ocr_render
from closed_browser import Answer, Browser

SCRIPT = Path(__file__).resolve().parent / "press/cover.js"
DESK = "https://cover.invalid/"
RULES = "default-src 'none'; img-src 'self'"
LOAD_SECONDS = 20

LONG_EDGE = 960
LEAST_EDGE = 300
SHAPES = (0.45, 1.3)

GLANCE_EDGE = 240
FEWEST_PAGES = 8
MOST_LETTERS = 800
MOST_PAPER = 0.5
LEAST_DETAIL = 0.01
SAME_COLOUR = 48
SHEET_SHARE = 1.5

MOBI_HAS_EXTH = 0x40
MOBI_COVER = 201
MOBI_NOTHING = 0xFFFFFFFF


class NoCover(Exception):
    pass


class Glance(NamedTuple):
    colour: tuple[int, int, int]
    paper: float
    detail: float


def kind_of(picture: bytes) -> str | None:
    if picture.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if picture.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if picture.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return "image/webp" if picture[:4] == b"RIFF" and picture[8:12] == b"WEBP" else None


def has_cover_shape(width: float, height: float) -> bool:
    return SHAPES[0] <= width / height <= SHAPES[1]


def is_paper(red: int, green: int, blue: int) -> bool:
    light, tint = (3 * red + 6 * green + blue) / 10, max(red, green, blue) - min(red, green, blue)
    return light >= 110 and tint <= 30 or light >= 150 and tint <= 80 and red >= green >= blue


def is_near(one: tuple[int, int, int], two: tuple[int, int, int]) -> bool:
    return all(abs(a - b) <= SAME_COLOUR for a, b in zip(one, two))


def glance(width: int, height: int, rows: list[bytes]) -> Glance:
    top, side = height // 10, width // 10
    pixels = Counter(tuple(row[at:at + 3]) for row in rows[top:height - top] for at in range(side * 3, (width - side) * 3, 3))
    tones: Counter = Counter()
    for pixel, count in pixels.items():
        tones[tuple(value // 32 for value in pixel)] += count
    colour = tuple(value * 32 + 16 for value in tones.most_common(1)[0][0])
    whole = pixels.total()
    paper = sum(count for pixel, count in pixels.items() if is_paper(*pixel)) / whole
    detail = sum(count for pixel, count in pixels.items() if not is_near(pixel, colour)) / whole
    return Glance(colour, paper, detail)


def look_at(page, form: int, edge: int) -> tuple[int, int, list[bytes]]:
    return ocr_render.picture(page, edge, force_bitmap_format=form, rev_byteorder=True)


def is_part_of_a_sheet(page) -> bool:
    left, bottom, right, top = page.get_cropbox()
    boxes = [thing.get_bounds() for thing in page.get_objects(filter=[3], max_depth=3)]
    return any(box[2] - box[0] > SHEET_SHARE * (right - left) or box[3] - box[1] > SHEET_SHARE * (top - bottom) for box in boxes)


def cover_page(document, form: int) -> bytes:
    count = len(document)
    if count < FEWEST_PAGES:
        raise NoCover("too few pages")
    page = document[0]
    if not has_cover_shape(*page.get_size()):
        raise NoCover("the first page has not the shape of a cover")
    if is_part_of_a_sheet(page):
        raise NoCover("the first page is a part of a sheet")
    if page.get_textpage().count_chars() > MOST_LETTERS:
        raise NoCover("the first page is a page of text")
    front = glance(*look_at(page, form, GLANCE_EDGE))
    if front.paper > MOST_PAPER:
        raise NoCover("the first page is plain paper")
    if front.detail < LEAST_DETAIL:
        raise NoCover("the first page is empty")
    inside = [glance(*look_at(document[count * part // 4], form, GLANCE_EDGE)) for part in (1, 2, 3)]
    if sum(is_near(front.colour, other.colour) for other in inside) >= 2:
        raise NoCover("the first page looks like the pages inside")
    return ocr_render.png(*look_at(page, form, LONG_EDGE))


def of_pdf(path: Path, library: str) -> bytes:
    if library:
        sys.path.append(library)
    import pypdfium2
    import pypdfium2.raw as raw

    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as problem:
        raise NoCover("the file cannot be opened") from problem
    return cover_page(document, raw.FPDFBitmap_BGR)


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
    raise NoCover("this type of file has no cover")


def as_jpeg(picture: bytes) -> tuple[bytes, int, int]:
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
        said = tab.run(SCRIPT.read_text(encoding="utf-8"), f"{DESK}picture", LONG_EDGE)
    if not said:
        raise NoCover("the cover cannot be drawn")
    if max(said["natural"]) < LEAST_EDGE:
        raise NoCover("the cover is too small")
    if not has_cover_shape(*said["natural"]):
        raise NoCover("the picture has not the shape of a cover")
    return base64.b64decode(said["data"]), *said["made"]


def main(source: str, extension: str, target: str, library: str = "") -> int:
    try:
        data, width, height = as_jpeg(picture_in(Path(source), extension, library))
        Path(target).write_bytes(data)
        said = {"done": {"width": width, "height": height}}
    except NoCover as reason:
        said = {"none": str(reason)}
    except closed_browser.NoBrowser as problem:
        said = {"later": str(problem)}
    print(json.dumps(said), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:5]))
