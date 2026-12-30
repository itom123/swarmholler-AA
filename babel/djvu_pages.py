from __future__ import annotations

import ctypes
import json
import re
import sys
import zlib
from ctypes import POINTER, Structure, byref, c_char, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p
from pathlib import Path
from typing import NamedTuple

sys.path.append(str(Path(__file__).resolve().parent))
import text_layer  # noqa: E402

COLOR, BLACK, _, MASK, BACKGROUND, FOREGROUND = range(6)
RGB24, GREY8, BITS = 1, 4, 6
DONE, FAILED = 2, 3
BITONAL, PHOTO = 1, 2
POINTS = 72.0
USUAL_DPI = 300
CHECK_EDGE = 840
FOREGROUND_EDGE = 840
BLOCK = 12
LEAST_INK = 255 * 6
MOSTLY = 0.97
MOST_COLOURS = 40
BLACK_INK = (0, 0, 0)
JPEG_QUALITY = 78
SAME_COLOUR = 30
GREY_ENOUGH = 10
NEAR_BLACK = 40
MOST_BROKEN = 0.05
MOST_DIFFERENT = 6.0
CHECKED_PAGES = 12
MOST_EDGE = 20000
MOST_LINKS = 4000
_TOKEN = re.compile(rb'\s*(?:([()])|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)
_ESCAPE = re.compile(rb"\\([0-7]{1,3}|.)", re.S)
_NAMED = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"b": b"\b", b"f": b"\f", b"v": b"\v", b"a": b"\a"}
_LAYER = re.compile(r"\b(BG44|FG44|BGjp|FGjp|BG2k|FG2k|FGbz|Sjbz|Smmr)\b[^\n]*?(?:,\s*(\d+)x(\d+))?\s*$", re.M)


class Unreadable(Exception):
    pass


class Text(str):
    pass


class Rect(Structure):
    _fields_ = [("x", c_int), ("y", c_int), ("w", c_uint), ("h", c_uint)]


class PageInfo(Structure):
    _fields_ = [("width", c_int), ("height", c_int), ("dpi", c_int), ("rotation", c_int), ("version", c_int)]


class FileInfo(Structure):
    _fields_ = [("type", c_char), ("pageno", c_int), ("size", c_int), ("id", c_char_p), ("name", c_char_p), ("title", c_char_p)]


class Page(NamedTuple):
    width: int
    height: int
    dpi: int
    rotation: int


def unescaped(raw: bytes) -> str:
    def one(found: re.Match) -> bytes:
        sign = found[1]
        return bytes([int(sign, 8) & 255]) if sign[:1].isdigit() else _NAMED.get(sign, sign)

    return _ESCAPE.sub(one, raw).decode("utf-8", "replace")


def parsed(said: bytes):
    stack: list[list] = [[]]
    for bracket, text, word in _TOKEN.findall(said):
        if bracket == b"(":
            stack.append([])
        elif bracket == b")":
            if len(stack) > 1:
                done = stack.pop()
                stack[-1].append(done)
        elif word:
            stack[-1].append(int(word) if re.fullmatch(rb"-?\d+", word) else word.decode("utf-8", "replace"))
        else:
            stack[-1].append(Text(unescaped(text)))
    return stack[0][0] if stack[0] else None


class Decoder:
    def __init__(self, folder: Path):
        libraries = [ctypes.CDLL(str(folder / name)) for name in ("libwinpthread-1.dll", "libgcc_s_seh-1.dll", "libstdc++-6.dll", "libjpeg-8.dll", "libdjvulibre-21.dll", "libturbojpeg.dll")]
        self.djvu, self.jpeg = libraries[-2:]
        for name, result, takes in (
            ("ddjvu_context_create", c_void_p, [c_char_p]),
            ("ddjvu_document_create_by_filename_utf8", c_void_p, [c_void_p, c_char_p, c_int]),
            ("ddjvu_document_job", c_void_p, [c_void_p]),
            ("ddjvu_page_job", c_void_p, [c_void_p]),
            ("ddjvu_job_status", c_int, [c_void_p]),
            ("ddjvu_message_wait", c_void_p, [c_void_p]),
            ("ddjvu_message_peek", c_void_p, [c_void_p]),
            ("ddjvu_message_pop", None, [c_void_p]),
            ("ddjvu_document_get_pagenum", c_int, [c_void_p]),
            ("ddjvu_document_get_filenum", c_int, [c_void_p]),
            ("ddjvu_document_get_pageinfo_imp", c_int, [c_void_p, c_int, POINTER(PageInfo), c_uint]),
            ("ddjvu_document_get_fileinfo_imp", c_int, [c_void_p, c_int, POINTER(FileInfo), c_uint]),
            ("ddjvu_document_get_pagedump", c_void_p, [c_void_p, c_int]),
            ("ddjvu_document_get_pagetext", c_void_p, [c_void_p, c_int, c_char_p]),
            ("ddjvu_document_get_pageanno", c_void_p, [c_void_p, c_int]),
            ("ddjvu_document_get_outline", c_void_p, [c_void_p]),
            ("ddjvu_document_get_anno", c_void_p, [c_void_p, c_int]),
            ("ddjvu_miniexp_release", None, [c_void_p, c_void_p]),
            ("ddjvu_page_create_by_pageno", c_void_p, [c_void_p, c_int]),
            ("ddjvu_job_release", None, [c_void_p]),
            ("ddjvu_page_get_type", c_int, [c_void_p]),
            ("ddjvu_page_set_rotation", None, [c_void_p, c_int]),
            ("ddjvu_page_render", c_int, [c_void_p, c_int, POINTER(Rect), POINTER(Rect), c_void_p, c_ulong, c_void_p]),
            ("ddjvu_format_create", c_void_p, [c_int, c_int, c_void_p]),
            ("ddjvu_format_set_row_order", None, [c_void_p, c_int]),
            ("miniexp_pname", c_void_p, [c_void_p, c_int]),
            ("miniexp_to_str", c_char_p, [c_void_p]),
        ):
            function = getattr(self.djvu, name)
            function.restype, function.argtypes = result, takes
        self.jpeg.tjInitCompress.restype = c_void_p
        self.jpeg.tjCompress2.argtypes = [c_void_p, c_char_p, c_int, c_int, c_int, c_int, POINTER(c_void_p), POINTER(c_ulong), c_int, c_int, c_int]
        self.jpeg.tjFree.argtypes = [c_void_p]
        self.press = self.jpeg.tjInitCompress()
        self.context = self.djvu.ddjvu_context_create(b"library")
        self.formats = {}
        for style in (RGB24, GREY8, BITS):
            self.formats[style] = self.djvu.ddjvu_format_create(style, 0, None)
            self.djvu.ddjvu_format_set_row_order(self.formats[style], 1)

    def wait(self, job) -> bool:
        while (state := self.djvu.ddjvu_job_status(job)) < DONE:
            self.djvu.ddjvu_message_wait(self.context)
            while self.djvu.ddjvu_message_peek(self.context):
                self.djvu.ddjvu_message_pop(self.context)
        return state == DONE

    def smaller(self, width: int, height: int, data: bytes, channels: int) -> bytes:
        place, size = c_void_p(), c_ulong()
        kind, shape = (6, 3) if channels == 1 else (0, 2)
        if self.jpeg.tjCompress2(self.press, data, width, width * channels, height, kind, byref(place), byref(size), shape, JPEG_QUALITY, 0):
            raise ValueError("the picture could not be packed")
        try:
            return ctypes.string_at(place, size.value)
        finally:
            self.jpeg.tjFree(place)


class Book:
    def __init__(self, decoder: Decoder, path: Path):
        self.decoder, self.api = decoder, decoder.djvu
        self.document = self.api.ddjvu_document_create_by_filename_utf8(decoder.context, str(path).encode("utf-8"), 0)
        if not self.document or not decoder.wait(self.api.ddjvu_document_job(self.document)):
            raise Unreadable("the file could not be opened")
        self.count = self.api.ddjvu_document_get_pagenum(self.document)

    def said(self, ask) -> list | None:
        while (found := ask()) == 2:
            self.api.ddjvu_message_wait(self.decoder.context)
            while self.api.ddjvu_message_peek(self.decoder.context):
                self.api.ddjvu_message_pop(self.decoder.context)
        if not found or found & 3:
            return None
        written = self.api.miniexp_to_str(self.api.miniexp_pname(found, 0))
        self.api.ddjvu_miniexp_release(self.document, found)
        answer = parsed(written or b"")
        return answer if isinstance(answer, list) else None

    def text(self, number: int) -> list | None:
        return self.said(lambda: self.api.ddjvu_document_get_pagetext(self.document, number, b"word"))

    def notes(self, number: int) -> list | None:
        return self.said(lambda: self.api.ddjvu_document_get_pageanno(self.document, number))

    def outline(self) -> list | None:
        return self.said(lambda: self.api.ddjvu_document_get_outline(self.document))

    def about(self) -> list | None:
        return self.said(lambda: self.api.ddjvu_document_get_anno(self.document, 1))

    def info(self, number: int) -> Page | None:
        info = PageInfo()
        while (state := self.api.ddjvu_document_get_pageinfo_imp(self.document, number, byref(info), ctypes.sizeof(info))) < DONE:
            self.api.ddjvu_message_wait(self.decoder.context)
            while self.api.ddjvu_message_peek(self.decoder.context):
                self.api.ddjvu_message_pop(self.decoder.context)
        if state != DONE or not (0 < info.width <= MOST_EDGE and 0 < info.height <= MOST_EDGE):
            return None
        return Page(info.width, info.height, info.dpi if 25 <= info.dpi <= 6000 else USUAL_DPI, info.rotation % 4)

    def names(self) -> list[tuple[str, str]]:
        found = [("", "")] * self.count
        for number in range(self.api.ddjvu_document_get_filenum(self.document)):
            info = FileInfo()
            if self.api.ddjvu_document_get_fileinfo_imp(self.document, number, byref(info), ctypes.sizeof(info)) == DONE and info.type == b"P" and 0 <= info.pageno < self.count:
                found[info.pageno] = tuple((one or b"").decode("utf-8", "replace") for one in (info.id, info.title))
        return found

    def layers(self, number: int) -> dict[str, tuple[int, int]]:
        place = self.api.ddjvu_document_get_pagedump(self.document, number)
        said = ctypes.string_at(place).decode("utf-8", "replace") if place else ""
        found: dict[str, tuple[int, int]] = {}
        for name, width, height in _LAYER.findall(said):
            found.setdefault(name, (int(width or 0), int(height or 0)))
        return found

    def open(self, number: int):
        page = self.api.ddjvu_page_create_by_pageno(self.document, number)
        if page and self.decoder.wait(self.api.ddjvu_page_job(page)):
            self.api.ddjvu_page_set_rotation(page, 0)
            return page
        return None

    def close(self, page) -> None:
        self.api.ddjvu_job_release(self.api.ddjvu_page_job(page))

    def drawn(self, page, mode: int, style: int, width: int, height: int) -> bytes | None:
        line = (width + 7) // 8 if style == BITS else width * (3 if style == RGB24 else 1)
        room, whole = ctypes.create_string_buffer(line * height), Rect(0, 0, width, height)
        done = self.api.ddjvu_page_render(page, mode, byref(whole), byref(whole), self.decoder.formats[style], line, room)
        return room.raw[:line * height] if done else None


def is_grey(data: bytes) -> bool:
    step = max(1, len(data) // 3 // 20000) * 3
    return all(abs(red - green) <= GREY_ENOUGH and abs(green - blue) <= GREY_ENOUGH for red, green, blue in zip(data[::step], data[1::step], data[2::step]))


def fitted(width: int, height: int, edge: int) -> tuple[int, int]:
    share = min(1.0, edge / max(width, height))
    return max(1, round(width * share)), max(1, round(height * share))


def is_close(one, two) -> bool:
    return max(abs(ours - theirs) for ours, theirs in zip(one, two)) <= SAME_COLOUR


def inks(book: Book, page, width: int, height: int) -> tuple[int, int, bytes, tuple[int, int, int] | None]:
    wide, high = fitted(width, height, FOREGROUND_EDGE)
    mixed, cover = book.drawn(page, FOREGROUND, RGB24, wide, high), book.drawn(page, MASK, GREY8, wide, high)
    if not mixed or not cover:
        return 1, 1, b"", BLACK_INK
    across, down = (wide + BLOCK - 1) // BLOCK, (high + BLOCK - 1) // BLOCK
    cells: list[tuple[int, int, int] | None] = []
    for top in range(0, high, BLOCK):
        rows = range(top, min(high, top + BLOCK))
        for left in range(0, wide, BLOCK):
            right = min(wide, left + BLOCK)
            paper = sum(sum(cover[row * wide + left:row * wide + right]) for row in rows)
            ink = 255 * len(rows) * (right - left) - paper
            if ink < LEAST_INK:
                cells.append(None)
                continue
            cells.append(tuple(max(0, min(255, (sum(sum(mixed[3 * (row * wide + left) + part:3 * (row * wide + right):3]) for row in rows) - paper) * 255 // ink)) for part in range(3)))
    seen = [cell for cell in cells if cell]
    if not seen:
        return 1, 1, b"", BLACK_INK
    middle = tuple(sorted(cell[part] for cell in seen)[len(seen) // 2] for part in range(3))
    if sum(is_close(cell, middle) for cell in seen) >= MOSTLY * len(seen):
        return 1, 1, b"", BLACK_INK if max(middle) < NEAR_BLACK else middle
    for at in range(len(cells)):
        cells[at] = cells[at] or (cells[at - 1] if at % across else None)
    for at in range(len(cells) - 1, -1, -1):
        cells[at] = cells[at] or (cells[at + 1] if (at + 1) % across else None) or (cells[at + across] if at + across < len(cells) else None)
    for at in range(len(cells)):
        cells[at] = cells[at] or cells[at - across] if at >= across else cells[at] or middle
    return across, down, b"".join(map(bytes, cells)), None


def colours(data: bytes, bits: bytes, width: int, height: int) -> list[tuple[tuple[int, int, int], bytes]] | None:
    line, spare = (width + 7) // 8, -width % 8
    mask = int.from_bytes(bits, "big")
    planes = [data[part::3] for part in range(3)]
    known: dict[tuple[int, int], int] = {}

    def where(part: int, value: int) -> int:
        if (part, value) not in known:
            table = bytes(49 if one == value else 48 for one in range(256))
            digits = planes[part].translate(table)
            known[part, value] = int(b"".join(digits[row * width:(row + 1) * width] + b"0" * spare for row in range(height)), 2)
        return known[part, value]

    found, left = [], mask
    while left:
        place = len(bits) * 8 - left.bit_length()
        at = place // (line * 8) * width + place % (line * 8)
        if place % (line * 8) >= width:
            left &= ~(1 << (left.bit_length() - 1))
            continue
        colour = tuple(plane[at] for plane in planes)
        here = left & where(0, colour[0]) & where(1, colour[1]) & where(2, colour[2])
        if len(found) == MOST_COLOURS or not here:
            return None
        found.append((colour, here.to_bytes(len(bits), "big")))
        left &= ~here
    return found


def words_of(zones: list | None, height: int) -> list:
    placed = []

    def line_at(zone: list):
        left, bottom, right, top = zone[1:5]
        return text_layer.Line(top=height - top, bottom=height - bottom, left=left, right=right, slope=0.0)

    def walk(zone) -> None:
        if not isinstance(zone, list) or len(zone) < 6 or not all(isinstance(one, int) for one in zone[1:5]):
            return
        kind, inner = zone[0], zone[5:]
        if kind == "word" or isinstance(inner[0], Text):
            zone_line = line_at(zone)
            add([(zone, inner[0])], zone_line)
        elif kind == "line":
            add([(one, one[5]) for one in inner if isinstance(one, list) and len(one) > 5 and isinstance(one[5], Text)], line_at(zone))
        else:
            for one in inner:
                walk(one)

    def add(words: list, line) -> None:
        for zone, text in words:
            text = " ".join(str(text).split())
            if text and zone[3] > zone[1]:
                placed.append(text_layer.Placed(text + " ", zone[1], zone[3], line))

    walk(zones)
    return placed


def target_of(address: str, book: Book, names: dict[str, int], here: int) -> int | str | None:
    if address.startswith("#"):
        said = address[1:]
        if said in names:
            return names[said]
        moved = re.fullmatch(r"([+-]?)(\d+)", said)
        if not moved:
            return None
        number = int(moved[2]) - 1 if not moved[1] else here + int(moved[0])
        return number if 0 <= number < book.count else None
    return address if re.match(r"(?i)(?:https?://|mailto:)", address) else None


def links_of(notes: list | None) -> list[tuple[str, tuple[int, int, int, int]]]:
    found = []
    for note in notes or []:
        if not isinstance(note, list) or len(note) < 4 or note[0] != "maparea":
            continue
        address = note[1][1] if isinstance(note[1], list) and len(note[1]) > 1 else note[1]
        shape = note[3]
        if not isinstance(address, Text) or not address or not isinstance(shape, list) or not all(isinstance(one, int) for one in shape[1:]):
            continue
        if shape[0] in ("rect", "oval") and len(shape) == 5:
            left, bottom, width, height = shape[1:]
            found.append((str(address), (left, bottom, left + width, bottom + height)))
        elif shape[0] == "poly" and len(shape) >= 7:
            across, up = shape[1::2], shape[2::2]
            found.append((str(address), (min(across), min(up), max(across), max(up))))
    return found[:MOST_LINKS]


def facts_of(about: list | None) -> dict[str, str]:
    found = {}
    for part in about or []:
        if isinstance(part, list) and part and part[0] == "metadata":
            found.update({str(pair[0]).lower(): str(pair[1]).strip() for pair in part[1:] if isinstance(pair, list) and len(pair) == 2 and isinstance(pair[1], Text)})
    return found


def printed_names(names: list[tuple[str, str]]) -> list[str] | None:
    titles = [title if title and title != name and not re.search(r"(?i)\.(?:djvu?|tiff?|jpe?g|png)$", title) else "" for name, title in names]
    return titles if sum(map(bool, titles)) >= max(3, len(titles) // 2) else None


class Maker:
    def __init__(self, book: Book):
        from pypdf import PdfWriter

        self.book, self.writer = book, PdfWriter()
        self.font = None
        self.letters, self.broken = 0, []

    def picture(self, width: int, height: int, data: bytes, kind: str, **more):
        from pypdf.generic import DecodedStreamObject, NameObject, NumberObject, StreamObject

        made = StreamObject() if kind == "jpeg" else DecodedStreamObject()
        made.set_data(data if kind == "jpeg" else zlib.compress(data, 9))
        made.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(width), NameObject("/Height"): NumberObject(height),
                     NameObject("/Filter"): NameObject("/DCTDecode" if kind == "jpeg" else "/FlateDecode"), NameObject("/BitsPerComponent"): NumberObject(1 if kind == "bits" else 8)})
        made.update({NameObject(f"/{name}"): value for name, value in more.items()})
        return self.writer._add_object(made)

    def packed(self, width: int, height: int, data: bytes, **more):
        from pypdf.generic import NameObject

        grey = is_grey(data)
        pixels = data[1::3] if grey else data
        return self.picture(width, height, self.book.decoder.smaller(width, height, pixels, 1 if grey else 3), "jpeg", ColorSpace=NameObject("/DeviceGray" if grey else "/DeviceRGB"), **more)

    def stencil(self, width: int, height: int, bits: bytes):
        from pypdf.generic import ArrayObject, BooleanObject, NumberObject

        return self.picture(width, height, bits, "bits", ImageMask=BooleanObject(True), Decode=ArrayObject([NumberObject(1), NumberObject(0)]))

    def print(self, page, known: dict, size: Page) -> list[tuple[str, object, str]]:
        width, height = size.width, size.height
        bits = self.book.drawn(page, MASK, BITS, width, height) or self.book.drawn(page, BLACK, BITS, width, height)
        if not bits or not any(bits):
            return []
        shown = "{:.3f} {:.3f} {:.3f} rg "
        if "FGbz" in known and (data := self.book.drawn(page, FOREGROUND, RGB24, width, height)):
            if parts := colours(data, bits, width, height):
                return [(f"/Print{number}", self.stencil(width, height, part), shown.format(*(value / 255 for value in colour))) for number, (colour, part) in enumerate(parts)]
        stencil = self.stencil(width, height, bits)
        across, down, cells, ink = inks(self.book, page, width, height) if any(name.startswith("FG") for name in known) else (1, 1, b"", BLACK_INK)
        if ink:
            return [("/Print", stencil, shown.format(*(value / 255 for value in ink)))]
        return [("/Print", self.packed(across, down, cells, Mask=stencil), "")]

    def layers(self, number: int, page, size: Page) -> tuple[dict, list[str]]:
        kind, known = self.book.api.ddjvu_page_get_type(page), self.book.layers(number)
        behind = next((known[name] for name in ("BG44", "BGjp", "BG2k") if name in known), None)
        has_mask = "Sjbz" in known or "Smmr" in known
        pictures, drawing = {}, []
        if behind is not None or kind == PHOTO or not has_mask and kind != BITONAL:
            wide, high = behind if behind and all(behind) else fitted(size.width, size.height, max(size.width, size.height) // (3 if has_mask else 1))
            if data := self.book.drawn(page, BACKGROUND if has_mask else COLOR, RGB24, wide, high):
                pictures["/Behind"] = self.packed(wide, high, data)
                drawing.append("/Behind Do")
        if has_mask or kind == BITONAL:
            for name, made, colour in self.print(page, known, size):
                pictures[name] = made
                drawing.append(f"{colour}{name} Do")
        return pictures, drawing

    def add(self, number: int, size: Page) -> None:
        from pypdf.generic import DictionaryObject, NameObject, NumberObject

        width, height = (round(edge * POINTS / size.dpi, 2) for edge in (size.width, size.height))
        sheet = self.writer.add_blank_page(width, height)
        if size.rotation:
            sheet[NameObject("/Rotate")] = NumberObject((360 - 90 * size.rotation) % 360)
        page = self.book.open(number)
        if not page:
            self.broken.append(number + 1)
            return
        try:
            pictures, drawing = self.layers(number, page, size)
        finally:
            self.book.close(page)
        sheet[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject(name): made for name, made in pictures.items()})})
        content = f"q {width} 0 0 {height} 0 0 cm\n{'\n'.join(drawing)}\nQ".encode("ascii") if drawing else b""
        words = words_of(self.book.text(number), size.height)
        if words:
            self.font = self.font or text_layer.font_for(self.writer)
            content += b"\n" + text_layer.drawing(words, size.width, size.height, (0.0, 0.0, width, height), 0)
            self.letters += sum(text_layer.letters(word.text) for word in words)
            sheet[NameObject("/Resources")][NameObject("/Font")] = DictionaryObject({NameObject(text_layer.FONT): self.font})
        sheet[NameObject("/Contents")] = text_layer.stream(self.writer, content)

    def link(self, names: dict[str, int], sizes: list[Page]) -> int:
        from pypdf.annotations import Link
        from pypdf.generic import Fit

        count = 0
        for number, size in enumerate(sizes):
            share = POINTS / size.dpi
            for address, box in links_of(self.book.notes(number)):
                to = target_of(address, self.book, names, number)
                if to is None or to == number:
                    continue
                area = tuple(round(edge * share, 2) for edge in box)
                self.writer.add_annotation(number, Link(rect=area, border=[0, 0, 0], **({"url": to} if isinstance(to, str) else {"target_page_index": to, "fit": Fit.fit()})))
                count += 1
        return count

    def list_contents(self, names: dict[str, int]) -> int:
        count = 0

        def walk(entries: list, parent, depth: int) -> None:
            nonlocal count
            for entry in entries:
                if not isinstance(entry, list) or len(entry) < 2 or not isinstance(entry[0], str):
                    continue
                to = target_of(str(entry[1]), self.book, names, 0)
                title, within = " ".join(entry[0].split()), parent
                if title and isinstance(to, int):
                    within, count = self.writer.add_outline_item(title=title, page_number=to, parent=parent), count + 1
                if depth < 8:
                    walk(entry[2:], within, depth + 1)

        walk((self.book.outline() or [])[1:], None, 0)
        return count

    def name_pages(self, titles: list[str] | None) -> None:
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

        if not titles:
            return
        rows = ArrayObject()
        for number, title in enumerate(titles):
            rows += [NumberObject(number), DictionaryObject({NameObject("/P"): TextStringObject(title or f"[{number + 1}]")})]
        self.writer._root_object[NameObject("/PageLabels")] = DictionaryObject({NameObject("/Nums"): rows})

    def describe(self) -> None:
        known = facts_of(self.book.about())
        said = {f"/{name.title()}": known[name] for name in ("title", "author", "subject", "keywords") if known.get(name)}
        if known.get("year", known.get("creationdate")):
            said["/CreationDate"] = known.get("creationdate", "") or f"D:{known['year']}"
        self.writer.metadata = {**said, "/Producer": "DjVuLibre"}


def blocks(rows: list[bytes]) -> list[float]:
    found = []
    for top in range(0, len(rows) - BLOCK + 1, BLOCK):
        for left in range(0, len(rows[0]) - BLOCK + 1, BLOCK):
            found.append(sum(sum(row[left:left + BLOCK]) for row in rows[top:top + BLOCK]) / BLOCK ** 2)
    return found


def compared(book: Book, target: Path, library: str, broken: list[int]) -> float:
    sys.path.append(library)
    import pypdfium2

    made = pypdfium2.PdfDocument(target)
    if len(made) != book.count:
        raise ValueError("the pages do not add up")
    worst = 0.0
    for number in sorted({int((step + 0.5) * book.count / CHECKED_PAGES) for step in range(CHECKED_PAGES)} | {0}):
        if number + 1 in broken:
            continue
        size, page = book.info(number), book.open(number)
        wide, high = fitted(size.width, size.height, CHECK_EDGE)
        before = book.drawn(page, COLOR, GREY8, wide, high)
        book.close(page)
        sheet = made[number]
        sheet.set_rotation(0)
        bitmap = sheet.render(scale=CHECK_EDGE / max(sheet.get_size()), grayscale=True)
        after = bytes(bitmap.buffer)
        if before:
            columns, rows = min(wide, bitmap.width), min(high, bitmap.height)
            pairs = list(zip(blocks([before[row * wide:row * wide + columns] for row in range(rows)]), blocks([after[row * bitmap.stride:row * bitmap.stride + columns] for row in range(rows)])))
            apart = sum(abs(one - two) for one, two in pairs) / max(1, len(pairs))
            worst = max(worst, apart)
    made.close()
    return worst


def main(folder: str, source: str, target: str, library: str = "") -> dict:
    try:
        book = Book(Decoder(Path(folder)), Path(source))
        if not book.count:
            raise Unreadable("the file has no pages")
        maker, sizes = Maker(book), []
        for number in range(book.count):
            size = book.info(number)
            if not size:
                maker.broken.append(number + 1)
                size = sizes[-1] if sizes else Page(1800, 2700, USUAL_DPI, 0)
                maker.writer.add_blank_page(size.width * POINTS / size.dpi, size.height * POINTS / size.dpi)
            else:
                maker.add(number, size)
            sizes.append(size)
            print(json.dumps({"share": round((number + 1) / book.count, 3)}), flush=True)
        if len(maker.broken) > MOST_BROKEN * book.count:
            raise Unreadable(f"{len(maker.broken)} of {book.count} pages are damaged")
        names = book.names()
        places = {name: number for number, pair in enumerate(names) for name in pair[::-1] if name}
        links, contents = maker.link(places, sizes), maker.list_contents(places)
        maker.name_pages(printed_names(names))
        maker.describe()
        maker.writer.write(target)
        apart = compared(book, Path(target), library, maker.broken) if library else 0.0
        if apart > MOST_DIFFERENT:
            raise ValueError(f"the pages look different: {apart:.1f}")
    except Unreadable as exc:
        return {"unreadable": str(exc)}
    return {"done": {"pages": book.count, "letters": maker.letters, "links": links, "contents": contents, "broken": maker.broken, "apart": round(apart, 1), "size": Path(target).stat().st_size}}


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])), flush=True)
