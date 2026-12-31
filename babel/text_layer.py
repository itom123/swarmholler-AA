from __future__ import annotations

import contextlib
import json
import re
import struct
import sys
from pathlib import Path
from typing import NamedTuple

_PART = re.compile(r"<\|det\|>\s*(\w+)?[^\[<\n]*\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]\s*<\|/det\|>")
_TOKEN = re.compile(r"<[|｜][^<>]*[|｜]>")
_MARKUP = re.compile(r"</?(?:table|tr|td|th|thead|tbody|br|b|i|u|sup|sub|center)\b[^>]*>", re.I)
_UNREADABLE = re.compile(r"\[(?:unreadable|no text[^\]]*)\]", re.I)
_INVENTED = re.compile(r"[^\n<]*关于使用部分(?:闲置|置闲)募集资金进行现金管理[^\n<]*")
_RAISED = re.compile(r"\s*\\\(\s*(?:\{\})?\s*[\^_]\s*\{?([^{}\\]*)\}?\s*\\\)")
_FORMULA = re.compile(r"\\[()\[\]]")
_WIDE = "\u1100-\u11ff\u2e80-\u9fff\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6"
_WORD = re.compile(rf"[{_WIDE}]|[^\s{_WIDE}]+")
STRIPS = 8
SPACE = 0.27
DROP = 0.2
TALL = 1.2
LOOK_PAGES = 24
FEW_LETTERS = 60
SCAN_SHARE = 0.4
EDGE = 1600
CHECK_EDGE = 240
KEPT_WORDS = 0.9
MOST_LEFT = 0.25
MOST_LETTERS = 3.0
LINE_PITCH = 1.5
LEAST_PITCH = 12
DARK_PAPER = 140
LIGHT_LETTERS = 45
FONT = "/ReadText"
LOW, HIGH = -220, 780
MOST_SKEW = 0.03
SKEW_STEPS = 24
NARROW, BROAD = set("ijltfrI.,:;'!|()[]’‘-"), set("mwMW—@%")


class Line(NamedTuple):
    left: float
    right: float
    top: float
    bottom: float
    slope: float


class Placed(NamedTuple):
    text: str
    left: float
    right: float
    line: Line


def parts(answer: str) -> list[tuple[str, tuple[int, int, int, int], str]]:
    heads = list(_PART.finditer(answer))
    found, seen = [], set()
    for number, head in enumerate(heads):
        end = heads[number + 1].start() if number + 1 < len(heads) else len(answer)
        text = _RAISED.sub(r"\1", answer[head.end():end])
        text = _MARKUP.sub(" ", _TOKEN.sub(" ", _UNREADABLE.sub(" ", _INVENTED.sub(" ", _FORMULA.sub(" ", text)))))
        box = tuple(int(value) for value in head.groups()[1:])
        if text.strip() and box[2] > box[0] and box[3] > box[1] and (box, text) not in seen:
            seen.add((box, text))
            found.append((head.group(1) or "text", box, text))
    return found


def ink_of(rows: list[bytes]) -> list[bytes]:
    counts = [0] * 256
    for row in rows[::7]:
        for value in row[::7]:
            counts[value] += 1
    half, paper, seen = sum(counts) / 2, 255, 0
    for value, count in enumerate(counts):
        seen += count
        if seen >= half:
            paper = value
            break
    limit = max(1, int(paper * 0.62))
    table = bytes(value > paper + LIGHT_LETTERS if paper < DARK_PAPER else value < limit for value in range(256))
    return [row.translate(table) for row in rows]


def lines_in(ink: list[bytes], box: tuple[float, float, float, float]) -> list[Line]:
    left, top, right, bottom = max(0, int(box[0])), max(0, int(box[1])), min(len(ink[0]), int(box[2]) + 1), min(len(ink), int(box[3]) + 1)
    width, height = right - left, bottom - top
    if width < 4 or height < 4:
        return []
    count = STRIPS if width > 200 else 1
    edges = [left + width * step // count for step in range(count + 1)]
    strips = [[row.count(1, one, two) for row in ink[top:bottom]] for one, two in zip(edges, edges[1:])]
    middles = [(one + two) / 2 - left for one, two in zip(edges, edges[1:])]

    def profile(slope: float) -> list[int]:
        total = [0] * height
        for strip, middle in zip(strips, middles):
            shift = round(slope * (middle - width / 2))
            for at in range(max(0, -shift), min(height, height - shift)):
                total[at] += strip[at + shift]
        return total

    slope = 0.0
    if count > 1:
        slopes = sorted((step * MOST_SKEW / SKEW_STEPS * 2 - MOST_SKEW for step in range(SKEW_STEPS + 1)), key=abs)
        slope = max(slopes, key=lambda one: sum(value * value for value in profile(one)))
    total = profile(slope)
    strong = sorted(total)[int(height * 0.8)] or max(total)
    if not strong:
        return []
    shade = sorted(total)[height // 10]
    limit = max(1, shade + (strong - shade) * 0.12)
    bands, start = [], None
    for at, value in enumerate([*total, 0]):
        if value > limit and start is None:
            start = at
        elif value <= limit and start is not None:
            bands.append([start, at])
            start = None
    usual = sorted(two - one for one, two in bands)[int(len(bands) * 0.6)] if bands else 0
    joined: list[list[int]] = []
    for band in bands:
        if joined and (band[1] - band[0] < usual * 0.45 or joined[-1][1] - joined[-1][0] < usual * 0.45) and band[0] - joined[-1][1] < usual * 0.35 and band[1] - joined[-1][0] < usual * 1.6:
            joined[-1][1] = band[1]
        else:
            joined.append(band)
    found = []
    for one, two in joined:
        if two - one < usual * 0.5:
            continue
        firsts, lasts = [], []
        for strip, (a, b) in enumerate(zip(edges, edges[1:])):
            shift = round(slope * (middles[strip] - width / 2))
            for at in range(max(0, one + shift), min(height, two + shift)):
                first = ink[top + at].find(1, a, b)
                if first >= 0:
                    firsts.append(first)
                    lasts.append(ink[top + at].rfind(1, a, b))
        if len(firsts) > 1:
            found.append(Line(sorted(firsts)[1], sorted(lasts)[-2] + 1, top + one, top + two, slope))
    return found


def even_lines(area: tuple[float, float, float, float], wide: float) -> list[Line]:
    left, top, right, bottom = area
    count = max(1, round((wide * LINE_PITCH * (bottom - top) / (right - left)) ** 0.5 / LINE_PITCH))
    pitch = (bottom - top) / count
    if pitch < LEAST_PITCH or wide * pitch / LINE_PITCH > 1.6 * count * (right - left):
        return []
    return [Line(left, right, top + number * pitch, top + (number + 1 / LINE_PITCH) * pitch, 0.0) for number in range(count)]


def width_of(text: str) -> float:
    return sum(1.0 if re.match(f"[{_WIDE}]", mark) else 0.28 if mark in NARROW else 0.8 if mark in BROAD else 0.62 if mark.isupper() else 0.48 for mark in text)


def words_of(text: str) -> list[tuple[str, bool]]:
    return [(found.group(), found.start() > 0 and text[found.start() - 1].isspace()) for found in _WORD.finditer(text)]


def share_out(words: list[tuple[str, bool]], lines: list[Line]) -> list[tuple[int, int]]:
    ends = [0.0]
    for word, spaced in words:
        ends.append(ends[-1] + width_of(word) + (SPACE if spaced else 0))
    lengths = [line.right - line.left for line in lines]
    if len(lines) == 1 or len(words) <= 1:
        return [(0, len(words))] + [(len(words), len(words))] * (len(lines) - 1)
    scale = sum(lengths) / (ends[-1] or 1)
    best = {0: (0.0, ())}
    done = 0.0
    for number, length in enumerate(lengths):
        done += length
        is_last = number == len(lengths) - 1
        room = max(length, max(lengths) * 0.4)
        near = [at for at in range(len(words) + 1) if abs(ends[at] * scale - done) <= room] if not is_last else [len(words)]
        near = near or [min(range(len(words) + 1), key=lambda at: abs(ends[at] * scale - done))]
        fresh = {}
        for end in near:
            options = [(cost + ((ends[end] - ends[start]) * scale - length) ** 2 + 0.05 * (ends[end] * scale - done) ** 2, (*cuts, end)) for start, (cost, cuts) in best.items() if start <= end]
            if options:
                fresh[end] = min(options)
        best = fresh or best
    cuts = best.get(len(words), min(best.values()))[1]
    cuts = (*cuts, *[len(words)] * (len(lines) - len(cuts)))
    return list(zip((0, *cuts), cuts))


def place(text: str, lines: list[Line]) -> list[Placed]:
    words = words_of(text)
    if not words or not lines:
        return []
    placed = []
    for line, (start, end) in zip(lines, share_out(words, lines)):
        here = words[start:end]
        if not here:
            continue
        wide = sum(width_of(word) + (SPACE if spaced and number else 0) for number, (word, spaced) in enumerate(here))
        scale, at = (line.right - line.left) / wide, line.left
        for number, (word, spaced) in enumerate(here):
            at += SPACE * scale if spaced and number else 0
            follows = number + 1 == len(here) or here[number + 1][1]
            placed.append(Placed(word + (" " if follows else ""), at, at + width_of(word) * scale, line))
            at += width_of(word) * scale
    return placed


def page_words(answer: str, ink: list[bytes]) -> list[Placed]:
    height, width = len(ink), len(ink[0])
    found = []
    for _, box, text in parts(answer):
        area = (box[0] * width / 1000 - 3, box[1] * height / 1000 - 3, box[2] * width / 1000 + 3, box[3] * height / 1000 + 3)
        wide, lines = sum(width_of(word) + SPACE * spaced for word, spaced in words_of(text)), lines_in(ink, area)
        if wide > MOST_LETTERS * sum((line.right - line.left) / (line.bottom - line.top) for line in lines):
            lines = even_lines(area, wide)
        found += place(text, lines)
    return found


def picture(page, edge: int) -> list[bytes]:
    bitmap = page.render(scale=edge / max(page.get_size()), grayscale=True)
    raw = bytes(bitmap.buffer)
    return [raw[start:start + bitmap.width] for start in range(0, bitmap.stride * bitmap.height, bitmap.stride)]


def ways(box: tuple[float, float, float, float], rotation: int):
    left, bottom, right, top = box
    wide, high = right - left, top - bottom
    return {
        0: (lambda u, v: (left + u * wide, top - v * high)),
        90: (lambda u, v: (left + v * wide, bottom + u * high)),
        180: (lambda u, v: (right - u * wide, bottom + v * high)),
        270: (lambda u, v: (right - v * wide, top - u * high)),
    }[rotation % 360]


def hexed(text: str) -> str:
    return "".join(f"{ord(mark):04X}" for mark in text if ord(mark) < 0x10000)


def drawing(words: list[Placed], width: int, height: int, box: tuple[float, float, float, float], rotation: int) -> bytes:
    to_page = ways(box, rotation)
    said = ["q BT 3 Tr"]
    for number, word in enumerate(words):
        line, middle = word.line, (word.line.left + word.line.right) / 2
        base = line.bottom - DROP * (line.bottom - line.top)
        ends = [to_page(at / width, (base + line.slope * (at - middle)) / height) for at in (word.left, word.right)]
        above = to_page(word.left / width, (base - (line.bottom - line.top) + line.slope * (word.left - middle)) / height)
        size = TALL * ((above[0] - ends[0][0]) ** 2 + (above[1] - ends[0][1]) ** 2) ** 0.5
        long = ((ends[1][0] - ends[0][0]) ** 2 + (ends[1][1] - ends[0][1]) ** 2) ** 0.5
        shown = hexed(word.text.rstrip())
        if not shown or size <= 0 or long <= 0:
            continue
        a, b = (ends[1][0] - ends[0][0]) / long, (ends[1][1] - ends[0][1]) / long
        said.append(f"{FONT} {size:.2f} Tf {a:.4f} {b:.4f} {-b:.4f} {a:.4f} {ends[0][0]:.2f} {ends[0][1]:.2f} Tm {100 * long / (size * len(shown) / 4):.2f} Tz <{shown}> Tj")
        if word.text.endswith(" "):
            after = words[number + 1] if number + 1 < len(words) and words[number + 1].line is line else None
            gap = (after.left - word.right) / (word.right - word.left) * long if after else size * SPACE
            said.append(f"{max(1.0, 100 * gap / size):.2f} Tz <0020> Tj")
    said.append("ET Q")
    return "\n".join(said).encode("ascii")


def box_font() -> bytes:
    box = struct.pack(">hhhhh", 1, 0, LOW, 1000, HIGH) + struct.pack(">HH", 3, 0) + b"\x01" * 4 + struct.pack(">hhhh", 0, 1000, 0, -1000) + struct.pack(">hhhh", LOW, 0, HIGH - LOW, 0)
    tables = {
        b"glyf": box,
        b"head": struct.pack(">IIIIHHQQhhhhHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 0, 1000, 0, 0, 0, LOW, 1000, HIGH, 0, 8, 2, 1, 0),
        b"hhea": struct.pack(">IhhhHhhhhhhhhhhhH", 0x10000, HIGH, LOW, 0, 1000, 0, 0, 1000, 1, 0, 0, 0, 0, 0, 0, 0, 1),
        b"hmtx": struct.pack(">HhH", 1000, 0, 0),
        b"loca": struct.pack(">III", 0, 0, len(box)),
        b"maxp": struct.pack(">IHHHHHHHHHHHHHH", 0x10000, 2, 4, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
    }
    head, body = struct.pack(">IHHHH", 0x10000, len(tables), 64, 2, len(tables) * 16 - 64), b""
    for name, data in tables.items():
        padded = data + b"\0" * (-len(data) % 4)
        total = sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF
        head += name + struct.pack(">III", total, 12 + 16 * len(tables) + len(body), len(data))
        body += padded
    return head + body


def font_for(writer):
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject, TextStringObject

    ranges = [f"<{high:02X}00> <{high:02X}FF> <{high:02X}00>" for high in range(256)]
    said = "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def /CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
    said += "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
    for start in range(0, 256, 100):
        some = ranges[start:start + 100]
        said += f"{len(some)} beginbfrange\n" + "\n".join(some) + "\nendbfrange\n"
    said += "endcmap CMapName currentdict /CMap defineresource pop end end"
    unicode = StreamObject()
    unicode.set_data(said.encode("ascii"))
    name, shapes, glyphs = NameObject("/ReadText"), StreamObject(), StreamObject()
    shapes.set_data(box_font())
    shapes[NameObject("/Length1")] = NumberObject(len(box_font()))
    glyphs.set_data(b"\x00\x01" * 0x10000)
    about = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/FontDescriptor"), NameObject("/FontName"): name, NameObject("/Flags"): NumberObject(4),
        NameObject("/FontBBox"): ArrayObject(map(NumberObject, (0, LOW, 1000, HIGH))), NameObject("/ItalicAngle"): NumberObject(0),
        NameObject("/Ascent"): NumberObject(HIGH), NameObject("/Descent"): NumberObject(LOW), NameObject("/CapHeight"): NumberObject(700), NameObject("/StemV"): NumberObject(80),
        NameObject("/FontFile2"): writer._add_object(shapes.flate_encode())}))
    below = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/CIDFontType2"), NameObject("/BaseFont"): name,
        NameObject("/CIDSystemInfo"): DictionaryObject({NameObject("/Registry"): TextStringObject("Adobe"), NameObject("/Ordering"): TextStringObject("Identity"), NameObject("/Supplement"): NumberObject(0)}),
        NameObject("/FontDescriptor"): about, NameObject("/DW"): NumberObject(1000), NameObject("/CIDToGIDMap"): writer._add_object(glyphs.flate_encode())}))
    return writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type0"), NameObject("/BaseFont"): name,
        NameObject("/Encoding"): NameObject("/Identity-H"), NameObject("/DescendantFonts"): ArrayObject([below]), NameObject("/ToUnicode"): writer._add_object(unicode.flate_encode())}))


def inherited(page, name: str):
    at = page
    while at is not None:
        if name in at:
            return at[name].get_object()
        at = at["/Parent"].get_object() if "/Parent" in at else None
    return None


def stream(writer, data: bytes):
    from pypdf.generic import StreamObject

    made = StreamObject()
    made.set_data(data)
    return writer._add_object(made.flate_encode())


def put(writer, page, font, data: bytes) -> None:
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject

    known = DictionaryObject(inherited(page, "/Resources") or {})
    fonts = DictionaryObject(known["/Font"].get_object() if "/Font" in known else {})
    fonts[NameObject(FONT)] = font
    known[NameObject("/Font")] = fonts
    page[NameObject("/Resources")] = known
    before = page.raw_get("/Contents") if "/Contents" in page else None
    inner = before.get_object() if before is not None else None
    parts_before = list(inner) if isinstance(inner, ArrayObject) else [before] if inner is not None else []
    page[NameObject("/Contents")] = ArrayObject([stream(writer, b"q\n"), *parts_before, stream(writer, b"\nQ\n" + data)])


def shown_box(page) -> tuple[float, float, float, float]:
    crop, media = page.cropbox, page.mediabox
    return (max(float(crop.left), float(media.left)), max(float(crop.bottom), float(media.bottom)), min(float(crop.right), float(media.right)), min(float(crop.top), float(media.top)))


def loaded(document, number: int):
    try:
        return document[number]
    except RuntimeError:
        return None


def repaired(library, document, target: Path) -> Path:
    whole = library.PdfDocument.new()
    for number in range(len(document)):
        if loaded(document, number) is None:
            size = document.get_page_size(max(0, number - 1))
            whole.new_page(*size)
        else:
            whole.import_pages(document, [number])
    whole.save(target)
    whole.close()
    return target


def can_be_written(source: Path, count: int) -> bool:
    from pypdf import PdfWriter

    try:
        return len(PdfWriter(clone_from=str(source)).pages) == count
    except Exception:
        return False


def letters(text: str) -> int:
    return sum(mark.isalnum() for mark in text)


def look(document) -> dict:
    count = len(document)
    chosen = range(count) if count <= LOOK_PAGES else [int((step + 0.5) * count / LOOK_PAGES) for step in range(LOOK_PAGES)]

    def is_bare(number: int) -> bool:
        page = loaded(document, number)
        return page is not None and page.get_textpage().count_chars() < FEW_LETTERS

    if not count or sum(map(is_bare, chosen)) < SCAN_SHARE * len(chosen):
        return {"pages": count, "wanted": []}
    return {"pages": count, "wanted": [number for number in range(count) if is_bare(number)]}


def write(document, source: Path, target: Path, answers: dict[int, str]) -> dict[int, int]:
    from pypdf import PdfWriter

    writer = PdfWriter(clone_from=str(source))
    font, expected = font_for(writer), {}
    for number, answer in answers.items():
        if not answer.strip() or loaded(document, number) is None:
            continue
        ink = ink_of(picture(document[number], EDGE))
        words = page_words(answer, ink)
        if words:
            page = writer.pages[number]
            put(writer, page, font, drawing(words, len(ink[0]), len(ink), shown_box(page), page.rotation))
            expected[number] = letters("".join(word.text for word in words))
    if expected:
        writer.write(str(target))
    return expected


def check(before, after, expected: dict[int, int]) -> list[int]:
    if len(before) != len(after):
        raise ValueError("the pages do not add up")
    short = []
    for number in range(len(before)):
        known, made = loaded(before, number), loaded(after, number)
        if known is None:
            continue
        if made is None or picture(known, CHECK_EDGE) != picture(made, CHECK_EDGE):
            raise ValueError(f"page {number + 1} looks different")
        if number in expected and letters(made.get_textpage().get_text_range()) < KEPT_WORDS * expected[number]:
            short.append(number)
    return short


def said_in(path: Path) -> dict[int, str]:
    found = {}
    for row in path.read_text(encoding="utf-8").split("\n") if path.is_file() else ():
        with contextlib.suppress(ValueError):
            number, answer = json.loads(row)
            found[number] = answer
    return found


def main(library: str, task: str, source: str, target: str = "", said: str = "") -> dict:
    sys.path.append(library)
    import pypdfium2

    document = pypdfium2.PdfDocument(source)
    if task == "look":
        return look(document)
    answers, left, whole = said_in(Path(said)), [], Path(source)
    if not can_be_written(whole, len(document)):
        whole = repaired(pypdfium2, document, Path(target).with_name("repaired.pdf"))
    while expected := write(document, whole, Path(target), answers):
        after = pypdfium2.PdfDocument(target)
        short = check(document, after, expected)
        after.close()
        if not short:
            break
        left += short
        answers = {number: answer for number, answer in answers.items() if number not in short}
    if len(left) > MOST_LEFT * (len(expected) + len(left)):
        raise ValueError(f"{len(left)} pages lost words")
    return {"pages": len(document), "written": len(expected), "letters": sum(expected.values()), "left": [number + 1 for number in left]}


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])), flush=True)
