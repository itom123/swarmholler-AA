from __future__ import annotations

import collections
import contextlib
import functools
import json
import re
import struct
import sys
from collections.abc import Callable, Iterable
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
LOOKS = {"look": False, "look again": True}
LOOK_PAGES = 24
MOST_FORMS = 6
FEW_LETTERS = 60
SCAN_SHARE = 0.4
LINE_RUN, LEAST_PAGES = 3, 3
LINE_SHARE = 0.25
LONGEST_LINE = 550
REST, LITTLE_TEXT = 20, 300
TALLEST_LINE = 0.05
EDGE = 1600
CHECK_EDGE = 240
KEPT_WORDS, MOST_WORDS = 0.9, 1.02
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
LEAST_SIGNS, FEW_SIGNS = 200, 20
OTHER_SCRIPT = 0.3
MOST_DIGITS = 0.35
READABLE, DOUBTFUL = 0.08, 0.2
GARBLED_SHARE = 0.1
LONGEST_TEXT = 20000
COMMON_PAIRS = frozenset(
    """ac ad al am an ar as at be ca ce ch co ct da de di do ea ec ed ee ei el em en er es et ge ha he hi ho ia ic id ie il in io ir is it la le li ll lo ma me mi nd ne ng ni no ns nt of ol om on or ot ou pa pe po pr qu ra re ri ro
    sc se si so ss st su ta te th ti to tr ts ue un ur us ut ve we wh""".split())
_OTHER_SCRIPT = re.compile(r"[^\W\d_\x00-\u036f]{2,}")
_STRANGE = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f\ue000-\uf8ff\ufffd]")
_UNNAMED = re.compile(r"\(cid:\d+\)")
_REPEATED = re.compile(r"([^\w\s\x00-\x1f\x7f-\x9f\ue000-\uf8ff\ufffd])(?:\s*\1)+")
_NUMBER = re.compile(r"\d+")
_UNCOUNTED = re.compile(r"[\s\d\u00ad\u2000-\u206f\u3000-\u303f\uff00-\uffef]+")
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


def page_words(answer: str, ink: list[bytes], places: Iterable[tuple[float, float, float, float]] = ()) -> list[Placed]:
    height, width = len(ink), len(ink[0])
    found = []
    for _, box, text in parts(answer):
        area = (box[0] * width / 1000 - 3, box[1] * height / 1000 - 3, box[2] * width / 1000 + 3, box[3] * height / 1000 + 3)
        wide, lines = sum(width_of(word) + SPACE * spaced for word, spaced in words_of(text)), lines_in(ink, area)
        if wide > MOST_LETTERS * sum((line.right - line.left) / (line.bottom - line.top) for line in lines):
            lines = even_lines(area, wide)
        words = place(text, lines)
        free = [word for word in words if is_free(word, places)]
        found += free if len(free) > len(words) / 2 else []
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


def standing(words, width: int, height: int, box: tuple[float, float, float, float], rotation: int) -> list[tuple[float, float, float, float]]:
    left, bottom, right, top = box
    turned = {0: lambda s, t: (s, 1 - t), 90: lambda s, t: (t, s), 180: lambda s, t: (1 - s, t), 270: lambda s, t: (1 - t, 1 - s)}[rotation % 360]
    found = []
    for number in range(words.count_rects()):
        x, y, x_end, y_end = words.get_rect(number)
        ends = [turned((at - left) / (right - left), (up - bottom) / (top - bottom)) for at, up in ((x, y), (x_end, y_end))]
        across, down = (sorted(end[side] * long for end in ends) for side, long in enumerate((width, height)))
        if min(across[1] - across[0], down[1] - down[0]) < TALLEST_LINE * max(width, height):
            found.append((across[0], down[0], across[1], down[1]))
    return found


def is_free(word: Placed, places: Iterable[tuple[float, float, float, float]]) -> bool:
    line, across = word.line, (word.left + word.right) / 2
    down = (line.top + line.bottom) / 2 + line.slope * (across - (line.left + line.right) / 2)
    for left, top, right, bottom in places:
        near = min(right - left, bottom - top) / 2
        if left - near < across < right + near and top - near < down < bottom + near:
            return False
    return True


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


def silent_map(digits: int) -> bytes:
    highs = [""] if digits == 2 else [f"{high:02X}" for high in range(256)]
    spaces = " ".join(["<0020>"] * 256)
    ranges = [f"<{high}00> <{high}FF> [{spaces}]" for high in highs]
    blocks = [ranges[start:start + 100] for start in range(0, len(ranges), 100)]
    said = "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def /CMapName /Silent def /CMapType 2 def\n"
    said += f"1 begincodespacerange <{'0' * digits}> <{'F' * digits}> endcodespacerange\n"
    said += "".join(f"{len(some)} beginbfrange\n" + "\n".join(some) + "\nendbfrange\n" for some in blocks)
    return (said + "endcmap CMapName currentdict /CMap defineresource pop end end").encode("ascii")


class NotEmbedded(Exception):
    pass


class Silence:
    def __init__(self, writer):
        self.writer = writer
        self.made: dict[int, object] = {}
        self.maps: dict[int, object] = {}

    def falls_on(self, page) -> bool:
        from pypdf.generic import NameObject

        try:
            page[NameObject("/Resources")] = self.resources(inherited(page, "/Resources"))
        except NotEmbedded:
            return False
        return True

    def resources(self, before, deep: int = 0):
        from pypdf.generic import DictionaryObject, NameObject

        known = DictionaryObject(before or {})
        for kind, silent in (("/Font", self.font), ("/XObject", self.form)):
            if kind in known:
                held = known[kind].get_object()
                known[NameObject(kind)] = DictionaryObject({name: self.once(held.raw_get(name), silent, deep) for name in held})
        return known

    def once(self, held, silent, deep: int):
        key = getattr(held, "idnum", None) or id(held)
        if key not in self.made:
            self.made[key] = held
            try:
                self.made[key] = silent(held, deep)
            except NotEmbedded:
                del self.made[key]
                raise
        return self.made[key]

    def font(self, held, _deep: int):
        from pypdf.generic import DictionaryObject, NameObject

        font = DictionaryObject(held.get_object())
        is_wide = font.get("/Subtype") == "/Type0"
        if is_wide and not is_embedded(font["/DescendantFonts"].get_object()[0].get_object()):
            raise NotEmbedded
        digits = 4 if is_wide else 2
        if digits not in self.maps:
            self.maps[digits] = stream(self.writer, silent_map(digits))
        font[NameObject("/ToUnicode")] = self.maps[digits]
        return self.writer._add_object(font)

    def form(self, held, deep: int):
        from pypdf.generic import NameObject

        before = held.get_object()
        if before.get("/Subtype") != "/Form" or "/Resources" not in before or deep >= MOST_FORMS:
            return held
        made = type(before)()
        made.update(before)
        made._data = before._data
        made[NameObject("/Resources")] = self.resources(before["/Resources"].get_object(), deep + 1)
        return self.writer._add_object(made)


def is_embedded(font) -> bool:
    about = font["/FontDescriptor"].get_object() if "/FontDescriptor" in font else {}
    return any(name in about for name in ("/FontFile", "/FontFile2", "/FontFile3"))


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


def is_garbled(text: str, least: int = LEAST_SIGNS, readable: float = READABLE) -> bool:
    text = _REPEATED.sub(r"\1", _UNNAMED.sub("\ufffd", text[:LONGEST_TEXT]))
    latin = _OTHER_SCRIPT.sub(" ", text)
    signs, digits = len(_UNCOUNTED.sub("", latin)), sum(map(str.isdigit, latin))
    if signs < least or len(text) - len(latin) > OTHER_SCRIPT * len(text) or digits > MOST_DIGITS * (signs + digits) and not _STRANGE.search(text):
        return False
    said = latin.lower()
    return sum(one + two in COMMON_PAIRS for one, two in zip(said, said[1:])) < readable * signs


def sample(count: int) -> list[int]:
    return list(range(count)) if count <= LOOK_PAGES else [int((step + 0.5) * count / LOOK_PAGES) for step in range(LOOK_PAGES)]


def garbled_pages(count: int, text_of: Callable[[int], str]) -> list[int]:
    if not any(is_garbled(text_of(number)) for number in sample(count)):
        return []
    found, with_text = (sum(map(test, map(text_of, range(count)))) for test in (is_garbled, lambda text: len(text) >= FEW_LETTERS))
    return [number for number in range(count) if is_garbled(text_of(number), FEW_SIGNS, DOUBTFUL)] if found >= GARBLED_SHARE * with_text else []


def runs_of(text: str) -> list[tuple[tuple[str, ...], int, int]]:
    words = list(_WORD.finditer(text))
    said = [_NUMBER.sub("0", word.group()) for word in words]
    return [(tuple(said[at:at + LINE_RUN]), words[at].start(), words[min(at + LINE_RUN, len(words)) - 1].end()) for at in range(max(min(1, len(words)), len(words) - LINE_RUN + 1))]


def line_on_the_pages(texts: list[str]) -> set[tuple[str, ...]]:
    seen = collections.Counter(run for text in texts for run in {run for run, _, _ in runs_of(text)})
    least = max(LEAST_PAGES, LINE_SHARE * sum(map(bool, texts)))
    return {run for run, count in seen.items() if count >= least}


def without(line: set[tuple[str, ...]], text: str) -> str:
    kept, at = [], 0
    for run, start, end in runs_of(text):
        if run in line:
            kept.append(text[at:max(at, start)])
            at = end
    return " ".join(" ".join([*kept, text[at:]]).split())


def bare_pages(count: int, text_of: Callable[[int], str | None]) -> list[int]:
    some = [text_of(number) for number in sample(count)]
    line = line_on_the_pages([text or "" for text in some])

    def has_less(text: str | None, most: int) -> bool:
        return text is not None and (len(text) < FEW_LETTERS or len(text) < LONGEST_LINE and len(without(line, text)) < most)

    lined = sum(has_less(text, REST) and len(text) >= FEW_LETTERS for text in some)
    least, most = (REST, LITTLE_TEXT) if lined >= LEAST_PAGES else (0, 0)
    if sum(has_less(text, least) for text in some) < SCAN_SHARE * len(some):
        return []
    return [number for number in range(count) if has_less(text_of(number), most)]


def has_only_a_line(count: int, text_of: Callable[[int], str]) -> bool:
    return any(len(text_of(number)) >= FEW_LETTERS for number in bare_pages(count, text_of))


def look(document, is_read: bool = False) -> dict:
    count = len(document)

    @functools.cache
    def seen(number: int) -> str | None:
        page = loaded(document, number)
        return None if page is None else page.get_textpage().get_text_range()

    wanted = set(garbled_pages(count, lambda number: seen(number) or ""))
    if not is_read:
        wanted.update(bare_pages(count, seen))
    return {"pages": count, "wanted": sorted(wanted)}


def cannot_be_read(page) -> bool:
    return is_garbled(page.get_textpage().get_text_range(), FEW_SIGNS, DOUBTFUL)


def write(document, source: Path, target: Path, answers: dict[int, str]) -> dict[int, int]:
    from pypdf import PdfWriter

    writer = PdfWriter(clone_from=str(source))
    font, silence, expected = font_for(writer), Silence(writer), {}
    for number, answer in answers.items():
        if not answer.strip() or loaded(document, number) is None:
            continue
        ink, page, is_lost = ink_of(picture(document[number], EDGE)), writer.pages[number], cannot_be_read(document[number])
        shape = len(ink[0]), len(ink), shown_box(page), page.rotation
        words = page_words(answer, ink, () if is_lost else standing(document[number].get_textpage(), *shape))
        if words and not (is_lost and (is_garbled("".join(word.text for word in words), FEW_SIGNS) or not silence.falls_on(page))):
            put(writer, page, font, drawing(words, *shape))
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
        is_replaced = number in expected and cannot_be_read(known)
        if made is None or not is_replaced and picture(known, CHECK_EDGE) != picture(made, CHECK_EDGE):
            raise ValueError(f"page {number + 1} looks different")
        if number not in expected:
            continue
        found = letters(made.get_textpage().get_text_range()) - (0 if is_replaced else letters(known.get_textpage().get_text_range()))
        if found < KEPT_WORDS * expected[number] or is_replaced and (found > MOST_WORDS * expected[number] or picture(known, EDGE) != picture(made, EDGE)):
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
    if task in LOOKS:
        return look(document, LOOKS[task])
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
