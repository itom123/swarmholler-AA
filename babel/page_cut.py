from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path
from typing import Iterator, NamedTuple

EDGE = 800
CHECK_EDGE = 240
BANDS = 8
WIDE = (1.15, 2.3)
SAMPLE = 12
LEAST_WIDE = 0.6
LEAST_TWO = 0.6
EMPTY_INK = 0.03
SHADOW = 0.7
LEAST_GAP = 0.012
MIDDLE = (0.41, 0.59)
SEARCH = (0.36, 0.64)
BLANK_INK = 0.012
HALF_INK = 0.008
EVEN = 0.7
TEXT_INK = (0.045, 0.25)
STEADY = 0.055
DIGITAL_STEADY = 0.025
DIGITAL_GAP = 0.055
SCANNED = 0.5
OVERLAP = 0.004
WHOLE_CROSSING = 0.06
EMPTY_SIDE = 0.004
BAR_EDGES = 4
KEPT_INK = 0.96
ROOM = 0.002
KEPT_TEXT = 0.97
DARK_PAPER = 90
EXPORT_MARK = re.compile(r"^[ \t]*page(?: break)? (?:\d{1,4}|[ivxlc]{1,7})[ \t]*$", re.IGNORECASE | re.MULTILINE)
LEAST_MARKS = 3
MARKED_SAMPLE = 8


class Unsure(Exception):
    pass


class Look(NamedTuple):
    verdict: str
    fold: float
    gap: float
    left: float
    right: float
    scanned: bool
    clear: tuple[float, float] = (0.0, 0.0)


class Picture(NamedTuple):
    width: int
    height: int
    paper: int
    bits: bytes


def is_wide(size: tuple[float, float]) -> bool:
    return WIDE[0] < size[0] / size[1] < WIDE[1]


def picture(page, edge: int = EDGE) -> Picture:
    bitmap = page.render(scale=edge / max(page.get_size()), grayscale=True)
    raw, width, height = bytes(bitmap.buffer), bitmap.width, bitmap.height
    pixels = raw if bitmap.stride == width else b"".join(raw[start:start + width] for start in range(0, bitmap.stride * height, bitmap.stride))
    some = sorted(pixels[::7])
    paper = some[len(some) * 7 // 10]
    limit = max(40, paper - 60)
    return Picture(width, height, paper, pixels.translate(bytes(value < limit for value in range(256))))


def columns(shown: Picture, top: int, bottom: int) -> list[float]:
    part = shown.bits[top * shown.width:bottom * shown.width]
    return [sum(part[x::shown.width]) / (bottom - top) for x in range(shown.width)]


def _is_open(ink: float) -> bool:
    return ink <= EMPTY_INK or ink >= SHADOW


def gap_in(ink: list[float]) -> tuple[int, int]:
    width = len(ink)
    first, last, best = int(SEARCH[0] * width), int(SEARCH[1] * width), (0, 0)
    x = first
    while x < last:
        end = x
        while end < width and _is_open(ink[end]):
            end += 1
        if end - x > best[1] - best[0]:
            best = (x, end)
        x = end + 1
    return best


def scanned_share(page) -> float:
    whole = page.get_width() * page.get_height()
    boxes = [thing.get_bounds() for thing in page.get_objects(filter=[3], max_depth=3)]
    return max(((right - left) * (top - bottom) / whole for left, bottom, right, top in boxes), default=0.0)


def look(page) -> Look:
    shown = picture(page)
    width, step = shown.width, shown.height // (BANDS + 2)
    bands = []
    for band in range(1, BANDS + 1):
        ink = columns(shown, band * step, (band + 1) * step)
        start, end = gap_in(ink)
        middle = int(SEARCH[0] * width)
        left = sum(ink[int(0.06 * width):max(start, middle)]) / width
        right = sum(ink[max(end, middle):int(0.94 * width)]) / width
        bands.append((start / width, end / width, left, right))
    scanned = scanned_share(page) >= SCANNED
    written = [band for band in bands if band[2] + band[3] > BLANK_INK]
    if len(written) < 3:
        return Look("blank", 0.5, 0, 0, 0, scanned)
    left, right = (statistics.mean(band[side] for band in written) for side in (2, 3))
    open_bands = [band for band in written if band[1] - band[0] >= LEAST_GAP]
    if len(open_bands) < 0.8 * len(written):
        return Look("joined", 0.5, 0, left, right, scanned)
    full = [band for band in open_bands if min(band[2], band[3]) >= HALF_INK] or open_bands
    fold = statistics.median((band[0] + band[1]) / 2 for band in full)
    clear = max(band[0] for band in open_bands), min(band[1] for band in open_bands)
    gap = statistics.median(band[1] - band[0] for band in open_bands)
    if min(left, right) < HALF_INK:
        return Look("half", fold, gap, left, right, scanned, clear)
    return Look("two" if MIDDLE[0] < fold < MIDDLE[1] else "joined", fold, gap, left, right, scanned, clear)


def fold_of_book(sizes: list[tuple[float, float]], looks: list[Look]) -> float:
    wide = sum(map(is_wide, sizes))
    if not wide or wide < LEAST_WIDE * len(sizes):
        raise Unsure("single pages")
    two = [seen for seen in looks if seen.verdict == "two"]
    judged = len(two) + sum(seen.verdict == "joined" for seen in looks)
    if len(two) < 2 or len(two) < LEAST_TWO * judged or len(two) <= len(looks) / 2:
        raise Unsure("no fold on most sheets")
    even = statistics.median(min(seen.left, seen.right) / max(seen.left, seen.right) for seen in two)
    ink = statistics.median(seen.left + seen.right for seen in two)
    if even < EVEN or not TEXT_INK[0] < ink < TEXT_INK[1]:
        raise Unsure("a picture book")
    is_scan = statistics.median(seen.scanned for seen in two) >= 0.5
    if statistics.pstdev([seen.fold for seen in two]) > (STEADY if is_scan else DIGITAL_STEADY):
        raise Unsure("the fold moves")
    if not is_scan and statistics.median(seen.gap for seen in two) < DIGITAL_GAP:
        raise Unsure("columns on a wide page")
    return statistics.median(seen.fold for seen in two)


def _beside_an_empty_page(shown: Picture, ink: list[float], usual: float) -> float | None:
    def side(start: float, end: float) -> float:
        part = ink[int(start * shown.width):int(end * shown.width)]
        return sum(part) / len(part)

    if min(side(0.06, usual - 0.1), side(usual + 0.1, 0.94)) > EMPTY_SIDE:
        return None

    def edges(x: int) -> int:
        line = shown.bits[x::shown.width]
        return line.count(b"\x00\x01") + line.count(b"\x01\x00")

    near = range(int((usual - 0.04) * shown.width), int((usual + 0.04) * shown.width))
    best = min(near, key=lambda x: (edges(x), abs(x - usual * shown.width)))
    return best / shown.width if edges(best) <= BAR_EDGES else None


def place_to_cut(page, seen: Look, usual: float) -> float | None:
    low, high = seen.clear[0] + OVERLAP, seen.clear[1] - OVERLAP
    if seen.verdict == "two" or seen.verdict == "half" and low <= usual <= high:
        return min(max(usual, low), high) if low <= high else seen.fold
    if seen.verdict == "blank":
        return usual
    shown = picture(page)
    if shown.paper < DARK_PAPER:
        return None
    ink = columns(shown, shown.height // 20, shown.height - shown.height // 20)
    near = range(int((usual - 0.04) * shown.width), int((usual + 0.04) * shown.width))
    best = min(near, key=lambda x: (max(ink[x - 1:x + 2]), abs(x - usual * shown.width)))
    if max(ink[best - 1:best + 2]) <= WHOLE_CROSSING:
        return best / shown.width
    return _beside_an_empty_page(shown, ink, usual)


def halves(box: tuple[float, float, float, float], rotation: int, fold: float) -> tuple[tuple, tuple]:
    left, bottom, right, top = box
    turned = rotation % 360
    side = right - left if turned in (0, 180) else top - bottom
    before, after = (fold + OVERLAP) * side, (fold - OVERLAP) * side
    if turned == 0:
        return (left, bottom, left + before, top), (left + after, bottom, right, top)
    if turned == 180:
        return (right - before, bottom, right, top), (left, bottom, right - after, top)
    if turned == 90:
        return (left, bottom, right, bottom + before), (left, bottom + after, right, top)
    return (left, top - before, right, top), (left, bottom, right, top - after)


def _times(one: tuple, two: tuple) -> tuple:
    a, b, c, d, e, f = one
    g, h, i, j, k, m = two
    return a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m


def operations_for(operations: list, keeps) -> Iterator[tuple]:
    whole = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    space, line, spaces, leading = whole, whole, [], 0.0
    for operands, operator in operations:
        if operator == b"q":
            spaces.append((space, leading))
        elif operator == b"Q" and spaces:
            space, leading = spaces.pop()
        elif operator == b"cm":
            space = _times(tuple(map(float, operands)), space)
        elif operator == b"BT":
            line = whole
        elif operator == b"Tm":
            line = tuple(map(float, operands))
        elif operator == b"TL":
            leading = float(operands[0])
        elif operator in (b"Td", b"TD"):
            across, up = map(float, operands)
            leading = -up if operator == b"TD" else leading
            line = _times((1, 0, 0, 1, across, up), line)
        elif operator in (b"T*", b"'", b'"'):
            line = _times((1, 0, 0, 1, 0, -leading), line)
        if operator in (b"Tj", b"TJ", b"'", b'"') and not keeps(*_times(line, space)[4:]):
            if operator == b'"':
                yield [operands[0]], b"Tw"
                yield [operands[1]], b"Tc"
            if operator in (b"'", b'"'):
                yield [], b"T*"
            continue
        yield operands, operator


def _letters(text: str) -> int:
    return sum(mark.isalnum() for mark in text)


def share_text(writer, page, pages: tuple, boxes: tuple, rotation: int) -> None:
    from pypdf.generic import ContentStream, NameObject, StreamObject

    before = _letters(page.extract_text() or "")
    if not before:
        return
    stream = page.get_contents()
    axis = 0 if rotation % 360 in (0, 180) else 1
    middle = (max(boxes[0][axis], boxes[1][axis]) + min(boxes[0][axis + 2], boxes[1][axis + 2])) / 2
    first_is_low = boxes[0][axis] <= boxes[1][axis]
    made = []
    for is_first in (True, False):
        fresh = ContentStream(None, writer)
        fresh.operations = list(operations_for(stream.operations, lambda x, y: ((x, y)[axis] < middle) == (is_first == first_is_low)))
        plain = StreamObject()
        plain.set_data(fresh.get_data())
        made.append(plain)
    whole = page.raw_get("/Contents")
    for one, fresh in zip(pages, made):
        one[NameObject("/Contents")] = writer._add_object(fresh.flate_encode())
    after = sum(_letters(one.extract_text() or "") for one in pages)
    if not KEPT_TEXT * before <= after <= before / KEPT_TEXT:
        for one in pages:
            one[NameObject("/Contents")] = whole


def _annotations(page, box: tuple):
    from pypdf.generic import ArrayObject

    kept = ArrayObject()
    for one in page.get("/Annots", []):
        rect = [float(value) for value in one.get_object().get("/Rect", [0, 0, 0, 0])]
        across, up = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        if box[0] <= across <= box[2] and box[1] <= up <= box[3]:
            kept.append(one)
    return kept


def write(source: Path, target: Path, folds: dict[int, float]) -> int:
    from pypdf import PageObject, PdfWriter
    from pypdf.generic import ArrayObject, NameObject, NumberObject, RectangleObject

    writer = PdfWriter(clone_from=str(source))
    root = writer._root_object["/Pages"]
    root_name = root.indirect_reference
    order = []
    for number, page in enumerate(list(writer.pages)):
        box, rotation = tuple(map(float, page.cropbox)), page.rotation
        for name in ("/Resources", "/MediaBox", "/CropBox", "/Rotate"):
            value = _inherited(page, name)
            if value is not None:
                page[NameObject(name)] = value
        page[NameObject("/Parent")] = root_name
        order.append(page.indirect_reference)
        if number not in folds:
            continue
        for name in ("/TrimBox", "/BleedBox", "/ArtBox", "/Thumb", "/B"):
            page.pop(name, None)
        twin = PageObject(writer)
        twin.update(page)
        twin.pop("/StructParents", None)
        twin.indirect_reference = writer._add_object(twin)
        pair, boxes = (page, twin), halves(box, rotation, folds[number])
        notes = [_annotations(page, one) for one in boxes]
        share_text(writer, page, pair, boxes, rotation)
        for one, side, kept in zip(pair, boxes, notes):
            for name in ("/MediaBox", "/CropBox"):
                one[NameObject(name)] = RectangleObject(side)
            one.pop("/Annots", None)
            if kept:
                one[NameObject("/Annots")] = kept
        order.append(twin.indirect_reference)
    root[NameObject("/Kids")] = ArrayObject(order)
    root[NameObject("/Count")] = NumberObject(len(order))
    for name in ("/PageLabels", "/StructTreeRoot", "/MarkInfo"):
        writer._root_object.pop(name, None)
    writer.write(str(target))
    return len(order)


def _inherited(page, name: str):
    at = page
    while at is not None:
        if name in at:
            return at.raw_get(name)
        at = at["/Parent"].get_object() if "/Parent" in at else None
    return None


def _darkness(page, scale: float) -> float:
    bitmap = page.render(scale=scale, grayscale=True)
    raw, width = bytes(bitmap.buffer), bitmap.width
    return sum(255 * width - sum(raw[start:start + width]) for start in range(0, bitmap.stride * bitmap.height, bitmap.stride)) / scale ** 2


def check(before, after, folds: dict[int, float]) -> None:
    at = 0
    for number in range(len(before)):
        if number not in folds:
            at += 1
            continue
        whole = before[number]
        scale = CHECK_EDGE / max(whole.get_size())
        made = _darkness(after[at], scale) + _darkness(after[at + 1], scale)
        known = _darkness(whole, scale)
        room = ROOM * 255 * whole.get_width() * whole.get_height()
        if made < KEPT_INK * known - room:
            raise ValueError(f"sheet {number + 1} lost ink")
        at += 2
    if at != len(after):
        raise ValueError("the pages do not add up")


def is_full_of_marks(texts: list[str]) -> bool:
    counts = [len(EXPORT_MARK.findall(text.replace("\r", "\n"))) for text in texts]
    return bool(counts) and sum(counts) >= LEAST_MARKS * len(counts) and sum(1 for count in counts if count) > len(counts) / 2


def words_of_some_pages(book) -> list[str]:
    numbers = sorted({int((step + 0.5) * len(book) / MARKED_SAMPLE) for step in range(MARKED_SAMPLE)})
    texts = []
    for number in numbers:
        words = book[number].get_textpage()
        texts.append(words.get_text_range())
        words.close()
    return texts


def cut(library: str, source: Path, target: Path | None = None) -> dict:
    if library:
        sys.path.append(library)
    import pypdfium2

    before = pypdfium2.PdfDocument(source)
    sizes = [before.get_page_size(number) for number in range(len(before))]
    wide = [number for number, size in enumerate(sizes) if is_wide(size)]
    chosen = wide if len(wide) <= SAMPLE else [wide[int((step + 0.5) * len(wide) / SAMPLE)] for step in range(SAMPLE)]
    try:
        if len(wide) < LEAST_WIDE * len(sizes):
            raise Unsure("single pages")
        usual = fold_of_book(sizes, [look(before[number]) for number in chosen])
    except Unsure as reason:
        return {"whole": str(reason), "marks": is_full_of_marks(words_of_some_pages(before))}
    if target is None:
        return {"can_be_cut": len(wide)}
    folds = {}
    for number in wide:
        page = before[number]
        place = place_to_cut(page, look(page), usual)
        if place is not None:
            folds[number] = place
    pages = write(source, target, folds)
    after = pypdfium2.PdfDocument(target)
    check(before, after, folds)
    after.close()
    before.close()
    return {"pages": pages, "cut": len(folds), "whole_sheets": [number + 1 for number in wide if number not in folds]}


if __name__ == "__main__":
    print(json.dumps(cut(sys.argv[1], *map(Path, sys.argv[2:]))), flush=True)
