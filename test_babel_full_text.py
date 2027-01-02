from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, RectangleObject, StreamObject

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-full-text-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import book_pages  # noqa: E402
import covers  # noqa: E402
import cut_lane  # noqa: E402
import editions  # noqa: E402
import full_text  # noqa: E402
import ocr_engine  # noqa: E402
import ocr_queue  # noqa: E402
import ocr_render  # noqa: E402
import page_texts  # noqa: E402
import paper_index  # noqa: E402
import server  # noqa: E402
import text_layer  # noqa: E402
import vault  # noqa: E402

server.init_db()
LIBRARY = os.environ.get("BABEL_TEST_PDFIUM", "")

WIDTH, HEIGHT = 400, 600
SAID = "<|det|>title [250, 80, 750, 120]<|/det|>MADE HEADING\n<|det|>text [100, 200, 900, 360]<|/det|>The amber birch stands near the cedar, and the delta sleeps \\( ^{3} \\) below."


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def bars(*lines: tuple[int, int, int, int], slope: float = 0.0) -> list[bytes]:
    rows = [bytearray(b"\xff" * WIDTH) for _ in range(HEIGHT)]
    for left, top, right, bottom in lines:
        for across in range(left, right):
            for down in range(top, bottom):
                rows[down + round(slope * (across - WIDTH / 2))][across] = 0
    return [bytes(row) for row in rows]


PAGE = ((100, 50, 300, 68), (40, 122, 360, 140), (40, 150, 350, 168), (40, 178, 180, 196))


LICENCE = "Made Press, a made book. Created from a-made-library on 2016-05-{0:02} 16:{0:02}:35, p. {0}. All rights reserved."
ON_THE_PICTURE = "<|det|>text [50, 970, 950, 984]<|/det|>"


def scan(path: Path, pages: int = 3, stamps: tuple[str, ...] = (), rotation: int = 0, box: tuple[int, int, int, int] = (0, 0, 300, 450)) -> Path:
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")}))
    for number in range(pages):
        page = writer.add_blank_page(300, 450)
        to_page = text_layer.ways(box, rotation)
        start, along, up = to_page(0, 1), to_page(1, 1), to_page(0, 0)
        wide, high = [[(end[side] - start[side]) for side in (0, 1)] for end in (along, up)]
        page.mediabox, page.rotation = RectangleObject(box), rotation
        image = StreamObject()
        image.set_data(b"".join(bars(*PAGE, (10, 10, 12 + number, 14))))
        image.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(WIDTH), NameObject("/Height"): NumberObject(HEIGHT),
                      NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8)})
        content = StreamObject()
        said = f"q {wide[0]} {wide[1]} {high[0]} {high[1]} {start[0]} {start[1]} cm /Im Do Q"
        if stamps:
            at = to_page(0.06, 0.98)
            turn = [round(part / (part_x ** 2 + part_y ** 2) ** 0.5) for (part_x, part_y) in (wide, high) for part in (part_x, part_y)]
            said += f" BT /F 5 Tf {' '.join(map(str, turn))} {at[0]} {at[1]} Tm ({stamps[number % len(stamps)].format(number + 1)}) Tj ET"
        content.set_data(said.encode("ascii"))
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/Im"): writer._add_object(image.flate_encode())}), NameObject("/Font"): DictionaryObject({NameObject("/F"): font})})
        page[NameObject("/Contents")] = writer._add_object(content)
    writer.write(str(path))
    return path


PROSE = "The keeper of the quiet road counted the stones of the bridge and wrote nothing down that winter, because the river had taken the older book. " * 4
FORMULAS = "x = a + b (1) y = c / d (2) z = (a + b) / (c - d) (3) f(x) = x + 1, g(y) = y - 1, h(z) = f(g(z)) (4) a < b, b < c => a < c (5) " * 4
SHIFTED = staticmethod(lambda code: code - 29)
CONTROL = staticmethod(lambda code: code % 26 + 1)
PRIVATE = staticmethod(lambda code: 0xF000 + code)


def said_by(text: str, font_map) -> str:
    return "".join(mark if mark == " " else chr(font_map(ord(mark))) for mark in text)


def typed(path: Path, *pages: tuple[str, object], in_a_form: bool = False) -> Path:
    writer = PdfWriter()
    wide = text_layer.font_for(writer)
    for text, font_map in pages:
        page = writer.add_blank_page(300, 450)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
        if font_map:
            pairs = "\n".join(f"<{code:02X}> <{font_map(code):04X}>" for code in range(33, 127))
            unicode = StreamObject()
            unicode.set_data(f"begincmap 1 begincodespacerange <00> <FF> endcodespacerange 94 beginbfchar\n{pairs}\nendbfchar endcmap".encode())
            font[NameObject("/ToUnicode")] = writer._add_object(unicode)
        is_wide = not text.isascii()
        rows = [text[start:start + 50] for start in range(0, len(text), 50)]
        shown = [f"<{text_layer.hexed(row)}>" if is_wide else "(" + row.replace("(", "\\(").replace(")", "\\)") + ")" for row in rows]
        content = StreamObject()
        content.set_data(("BT /F 9 Tf 11 TL 20 420 Td " + " ".join(f"{row} Tj T*" for row in shown) + " ET").encode("ascii"))
        resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F"): wide if is_wide else writer._add_object(font)})})
        if in_a_form:
            content.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): ArrayObject(map(NumberObject, (0, 0, 300, 450))), NameObject("/Resources"): resources})
            resources = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/Fm"): writer._add_object(content)})})
            content = StreamObject()
            content.set_data(b"/Fm Do")
        page[NameObject("/Resources")], page[NameObject("/Contents")] = resources, writer._add_object(content)
    writer.write(str(path))
    return path


class Garbled(unittest.TestCase):
    def test_text_behind_a_broken_font_map_cannot_be_read(self):
        signs = str.maketrans("abcdefghijklmnopqrstuvwxyz", "\u00bf\u00be\u00bd\u00bc\u00bb\u00ba\u00b9\u00b8\u00b7\u00b6\u00b5\u00b4\u00b3\u00b2\u00b1\u00b0\u00af\u00ae\u00ad\u00ac\u00ab\u00aa\u00a9\u00a8\u00a7\u00a6")
        for name, text in {
            "shifted": said_by(PROSE, SHIFTED), "control": said_by(PROSE, CONTROL), "private": said_by(PROSE, PRIVATE), "signs": PROSE.translate(signs),
            "unknown": "\ufffd\ufffd\ufffd \ufffd\ufffd " * 80, "unnamed": "(cid:12)(cid:7)~#0193 " * 200, "noise": "ii==i it, i ; : ; I 1i +ii : E i . i ;:1 i: :Z ii,:i= " * 12,
            "one letter for the spaces": said_by(PROSE, CONTROL).replace(" ", "\u048c"), "letter by letter": " ".join(PROSE),
        }.items():
            with self.subTest(name):
                self.assertTrue(text_layer.is_garbled(text))
                self.assertIs(ocr_queue.is_garbled, text_layer.is_garbled)

    def test_an_honest_page_can_be_read_in_each_script_and_form(self):
        for name, text in {
            "English": PROSE, "capitals": PROSE.upper(),
            "French": "Il \u00e9tait tard lorsque le gardien ferma la porte du jardin et compta les pierres de la route sans rien \u00e9crire. " * 4,
            "German": "Der H\u00fcter der stillen Stra\u00dfe z\u00e4hlte die Steine der Br\u00fccke und schrieb in jenem Winter nichts auf. " * 4,
            "Polish": "Stra\u017cnik cichej drogi liczy\u0142 kamienie mostu i niczego nie zapisa\u0142 tej zimy, bo rzeka zabra\u0142a star\u0105 ksi\u0119g\u0119. " * 4,
            "Turkish": "Sessiz yolun bek\u00e7isi k\u00f6pr\u00fcn\u00fcn ta\u015flar\u0131n\u0131 sayd\u0131 ve o k\u0131\u015f hi\u00e7bir \u015fey yazmad\u0131. " * 5,
            "Finnish": "Hiljaisen tien vartija laski sillan kivet eik\u00e4 kirjoittanut mit\u00e4\u00e4n muistiin sin\u00e4 talvena. " * 5,
            "Vietnamese": "Ng\u01b0\u1eddi g\u00e1c con \u0111\u01b0\u1eddng y\u00ean t\u0129nh \u0111\u1ebfm nh\u1eefng vi\u00ean \u0111\u00e1 c\u1ee7a c\u00e2y c\u1ea7u v\u00e0 kh\u00f4ng vi\u1ebft g\u00ec trong m\u00f9a \u0111\u00f4ng \u1ea5y. " * 5,
            "Korean": "\uc870\uc6a9\ud55c \uae38\uc758 \uc9c0\uae30\ub294 \ub2e4\ub9ac\uc758 \ub3cc\uc744 \uc138\uace0 \uadf8 \uaca8\uc6b8\uc5d0\ub294 \uc544\ubb34\uac83\ub3c4 \uc801\uc9c0 \uc54a\uc558\ub2e4. " * 12,
            "Chinese": "\u5b89\u9759\u9053\u8def\u7684\u5b88\u62a4\u4eba\u6570\u4e86\u6865\u4e0a\u7684\u77f3\u5934\uff0c\u90a3\u5e74\u51ac\u5929\u4ec0\u4e48\u4e5f\u6ca1\u6709\u5199\u3002\u201c\u6cb3\u6c34\u201d\uff01" * 20,
            "Japanese": "\u9759\u304b\u306a\u9053\u306e\u756a\u4eba\u306f\u6a4b\u306e\u77f3\u3092\u6570\u3048\u3001\u305d\u306e\u51ac\u306f\u4f55\u3082\u66f8\u304b\u306a\u304b\u3063\u305f\u3002" * 20,
            "Greek": "\u039f \u03c6\u03cd\u03bb\u03b1\u03ba\u03b1\u03c2 \u03c4\u03bf\u03c5 \u03ae\u03c3\u03c5\u03c7\u03bf\u03c5 \u03b4\u03c1\u03cc\u03bc\u03bf\u03c5 \u03bc\u03ad\u03c4\u03c1\u03b7\u03c3\u03b5 \u03c4\u03b9\u03c2 \u03c0\u03ad\u03c4\u03c1\u03b5\u03c2. " * 10,
            "Russian": "\u0421\u0442\u043e\u0440\u043e\u0436 \u0442\u0438\u0445\u043e\u0439 \u0434\u043e\u0440\u043e\u0433\u0438 \u0441\u0447\u0438\u0442\u0430\u043b \u043a\u0430\u043c\u043d\u0438 \u043c\u043e\u0441\u0442\u0430. " * 10,
            "Arabic": "\u062d\u0627\u0631\u0633 \u0627\u0644\u0637\u0631\u064a\u0642 \u0627\u0644\u0647\u0627\u062f\u0626 \u0639\u062f \u062d\u062c\u0627\u0631\u0629 \u0627\u0644\u062c\u0633\u0631. " * 12,
            "numbers": "1204 17.50 3,118 0.25 99 1204 88.10 4,001 0.75 12 " * 20,
            "a list of manuscripts": "MS 162b 21v : 1939-1940 MS 138 4a : 18.1.1949 MS 138 8b : 23.1.1949 " * 20,
            "contents": "The road ........................ 12\nThe bridge ...................... 48\nThe older book ............ 97\n" * 8,
            "an index": "anchor, 12, 48-51, 97; of stone, 101n3 bridge, 7, 9, 15-18, 203; old, 44 cedar, 19, 88, 140-42, 171 " * 6,
            "an index with odd numerals": "anchor, \uf731\uf732, \uf734\uf738; of stone, \uf731\uf730\uf731 bridge, \uf737, \uf739; older, \uf734\uf734 " * 8,
            "code": "def count(stones):\n    total = 0\n    for stone in stones:\n        total += stone.weight\n    return total\n" * 6,
            "formulas between words": "If (a + b) = c, then the sum (c - b) is a, as in (3): f(x) = x + 1 for each x < n. " * 8,
            "a short note": said_by("A few odd signs", SHIFTED),
        }.items():
            with self.subTest(name):
                self.assertFalse(text_layer.is_garbled(text))

    def test_some_odd_pages_do_not_make_a_garbled_book(self):
        pages = [PROSE] * 46 + [FORMULAS] * 4
        self.assertTrue(text_layer.is_garbled(FORMULAS))
        self.assertEqual(text_layer.garbled_pages(len(pages), pages.__getitem__), [])

    def test_in_a_garbled_book_the_short_pages_count_too(self):
        pages = [PROSE] * 20 + [said_by(PROSE, SHIFTED)] * 8 + [said_by("The older book and the river", SHIFTED), "THE OLDER BOOK AND THE RIVER", ""]
        self.assertEqual(text_layer.garbled_pages(len(pages), pages.__getitem__), list(range(20, 29)))

    def test_only_the_pages_that_cannot_be_read_are_wanted(self):
        korean = "\uc870\uc6a9\ud55c \uae38\uc758 \uc9c0\uae30\ub294 \ub2e4\ub9ac\uc758 \ub3cc\uc744 \uc138\uace0 \uadf8 \uaca8\uc6b8\uc5d0\ub294 \uc544\ubb34\uac83\ub3c4 \uc801\uc9c0 \uc54a\uc558\ub2e4. " * 10
        path = typed(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", (PROSE, None), (PROSE, SHIFTED), (korean, None), (PROSE, CONTROL), (PROSE, PRIVATE), (PROSE, None))
        self.assertEqual(text_layer.look(Looks(path)), {"pages": 6, "wanted": [1, 3, 4]})
        honest = typed(path.with_name("b.pdf"), *[(PROSE, None)] * 12, (FORMULAS, None), (korean, None))
        self.assertEqual(text_layer.look(Looks(honest)), {"pages": 14, "wanted": []})

    def test_a_page_that_keeps_old_text_or_looks_different_is_left_out(self):
        source = typed(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", (PROSE, SHIFTED))
        document, target = Looks(source), source.with_name("b.pdf")
        for name, falls_on, looks, short in (
                ("the old text is gone", text_layer.Silence.falls_on, bars(*PAGE), []), ("the old text is there", lambda silence, page: True, bars(*PAGE), [0]),
                ("another picture", text_layer.Silence.falls_on, None, [0])):
            with self.subTest(name), mock.patch.object(text_layer.Silence, "falls_on", falls_on):
                with mock.patch.object(text_layer, "picture", return_value=bars(*PAGE)):
                    expected = text_layer.write(document, source, target, {0: SAID})
                with mock.patch.object(text_layer, "picture", side_effect=lambda page, edge: looks or [str(id(page)).encode()]):
                    self.assertEqual(text_layer.check(document, Looks(target), expected), short)

    def test_a_file_that_was_read_before_wants_no_empty_page_again(self):
        pages = [mock.Mock(**{"get_textpage.return_value": mock.Mock(count_chars=lambda text=text: len(text), get_text_range=lambda text=text: text)}) for text in ("", "", said_by(PROSE, SHIFTED), PROSE)]
        self.assertEqual([text_layer.look(pages, is_read)["wanted"] for is_read in (False, True)], [[0, 1, 2], [2]])


class OneLineOnEachPage(unittest.TestCase):
    def wanted(self, pages: list[str | None]) -> list[int]:
        return text_layer.bare_pages(len(pages), pages.__getitem__)

    def test_a_page_with_the_same_line_as_the_others_has_no_text_of_its_own(self):
        others = LICENCE, "Made Press offers each reader more made books. Ask the made library about {0} others, by post or at http://made.example/{0}.", "This copy is for the members of a made school. It was sent on day {0} of the year. Do not print it again."
        for name, pages in {
            "numbers and times": [LICENCE.format(number) for number in range(1, 41)],
            "roman numbers": [f"Writer, A Made. A Made Book : Made Press, . p {label} http://made.example/id/10?page={number} Copyright Made Press. . All rights reserved." for number, label in enumerate("i ii iii iv v vi vii viii".split(), 1)],
            "three forms of the line": [others[number % 3].format(number) for number in range(1, 41)],
            "without spaces": ["\u5b89\u9759\u51fa\u7248\u793e\uff1a\u8fd9\u672c\u4e66\u53ea\u4f9b\u9605\u89c8\uff0c\u8bf7\u52ff\u8f6c\u8f7d\u3002" * 4] * 9,
            "most pages empty": ["" if number % 6 else LICENCE.format(number) for number in range(1, 25)],
            "a short article": [LICENCE.format(number) for number in range(1, 4)],
        }.items():
            with self.subTest(name):
                self.assertEqual(self.wanted(pages), list(range(len(pages))))
                self.assertTrue(text_layer.has_only_a_line(len(pages), pages.__getitem__))

    def test_only_pages_without_much_text_are_wanted(self):
        first = LICENCE.format(1) + " A Made Article. A Made Writer. The Made Review; Spring 2009; 29, 1; pg. 33"
        pages = [first, *(LICENCE.format(number) for number in range(2, 30)), LICENCE.format(30) + PROSE, None, ""]
        self.assertEqual(self.wanted(pages), [*range(29), 31])

    def test_an_honest_book_is_left_alone(self):
        words = "anchor birch cedar delta ember frost grove harbor island jasmine kettle lantern meadow nectar orchard pebble quartz river saddle timber".split()
        some = lambda number, count: " ".join(words[(number * 7 + at * (number % 5 + 1)) % len(words)] for at in range(count))
        for name, page in {
            "a running head": lambda number: f"{number} THE OLDER BOOK AND THE QUIET ROAD " + some(number, 60),
            "a licence line under a text": lambda number: some(number, 60) + LICENCE.format(number),
            "slides": lambda number: f"A Made School, a course about roads and bridges {number} " + some(number, 8),
            "forms": lambda number: f"Name: {some(number, 2)} Street: {some(number + 1, 2)} Town: {some(number + 2, 1)} Number of stones: {number} Signed: {some(number + 3, 2)}",
            "tables": lambda number: f"Stones of the bridge, year and weight. {some(number, 3)} {number} 12 14 {some(number + 1, 3)} 17 {number} 88",
            "pictures with captions": lambda number: f"Plate {number}. {some(number, 5)}. Oil on canvas, 20 x 30 cm. Courtesy of the made museum.",
            "the same long page": lambda number: PROSE,
            "two pages": lambda number: LICENCE.format(number) if number < 3 else None,
        }.items():
            pages = [text for number in range(1, 41) if (text := page(number)) is not None]
            with self.subTest(name):
                self.assertEqual(self.wanted(pages), [])

    def test_some_picture_pages_do_not_make_a_scan(self):
        pages = [LICENCE.format(number) + (PROSE if number % 10 > 2 else "") for number in range(40)]
        self.assertEqual(self.wanted(pages), [])

    def test_one_short_page_under_a_running_head_does_not_make_a_scan(self):
        head = "THE OLDER BOOK AND THE QUIET ROAD, A MADE BOOK OF BRIDGES"
        for lined, is_scan in ((1, False), (3, True)):
            pages = [head] * (10 - lined) + [f"{head} {number + 10} XV." for number in range(lined)] + [head + PROSE] * 14
            with self.subTest(lined):
                self.assertEqual(bool(self.wanted(pages)), is_scan)

    def test_a_file_that_was_read_before_is_not_read_again(self):
        path = scan(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", 5, (LICENCE,))
        self.assertEqual([text_layer.look(Looks(path), is_read)["wanted"] for is_read in (False, True)], [[0, 1, 2, 3, 4], []])

    def test_words_that_do_not_come_back_are_noticed_beside_the_old_line(self):
        document = Looks(scan(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", 3, (LICENCE,)))
        with mock.patch.object(text_layer, "picture", return_value=[]):
            self.assertEqual(text_layer.check(document, document, {1: 40}), [1])

    def test_the_place_of_old_text_is_found_on_a_turned_page(self):
        box = (10, 20, 310, 470)
        for rotation in (0, 90, 180, 270):
            to_page = text_layer.ways(box, rotation)
            width, height = (400, 600) if rotation % 180 == 0 else (600, 400)
            ends = to_page(0.1, 0.9), to_page(0.8, 0.92)
            line = [min(end[side] for end in ends) for side in (0, 1)] + [max(end[side] for end in ends) for side in (0, 1)]
            words = mock.Mock(count_rects=lambda: 2, get_rect=[line, box].__getitem__)
            places = text_layer.standing(words, width, height, box, rotation)
            with self.subTest(rotation):
                self.assertEqual([tuple(map(round, place)) for place in places], [tuple(map(round, (0.1 * width, 0.9 * height, 0.8 * width, 0.92 * height)))])
                on, above = (text_layer.Placed("word", 0.3 * width, 0.4 * width, text_layer.Line(0.1 * width, 0.8 * width, top * height, (top + 0.02) * height, 0.0)) for top in (0.9, 0.86))
                self.assertEqual([text_layer.is_free(word, places) for word in (on, above)], [False, True])


    def test_a_paragraph_on_the_old_line_goes_as_a_whole_and_others_lose_only_what_is_there(self):
        ink, said = text_layer.ink_of(bars(*PAGE)), "<|det|>text [100, 200, 900, 360]<|/det|>"
        first, second = (40, 122, 360, 140), (40, 150, 350, 168)
        text = "amber birch cedar delta ember frost grove harbor island jasmine kettle lantern meadow nectar orchard pebble"
        for places, left in (((), 16), ((first,), 9), ((first, second), 0), (((40, 400, 360, 420),), 16)):
            with self.subTest(places):
                self.assertAlmostEqual(len(text_layer.page_words(said + text, ink, places)), left, delta=1 if left not in (0, 16) else 0)


class Places(unittest.TestCase):
    def test_the_words_come_with_their_places(self):
        parts = text_layer.parts(SAID + "<|det|>image [1, 1, 9, 9]<|/det|><|end|>")
        self.assertEqual([(kind, box) for kind, box, _ in parts], [("title", (250, 80, 750, 120)), ("text", (100, 200, 900, 360))])
        self.assertIn("sleeps3 below", parts[1][2])

    def test_each_word_stands_on_its_line(self):
        for slope in (0.0, 0.02, -0.02):
            words = text_layer.page_words(SAID, text_layer.ink_of(bars(*PAGE, slope=slope)))
            lines = sorted({word.line for word in words}, key=lambda line: line.top)
            with self.subTest(slope):
                self.assertEqual("".join(word.text for word in words).split(), "MADE HEADING The amber birch stands near the cedar, and the delta sleeps3 below.".split())
                self.assertEqual(len(lines), 4)
                for line, (left, top, right, bottom) in zip(lines, PAGE):
                    self.assertLess(max(abs(line.left - left), abs(line.right - right), abs(line.top - top), abs(line.bottom - bottom)), 6)
                self.assertTrue(all(word.line.left - 1 <= word.left < word.right <= word.line.right + 1 for word in words))

    def test_light_letters_on_a_dark_page_are_found(self):
        light = [bytes(130 - value // 3 for value in row) for row in bars(*PAGE)]
        self.assertEqual(len({word.line for word in text_layer.page_words(SAID, text_layer.ink_of(light))}), 4)

    def test_words_without_visible_lines_are_spread_over_their_box(self):
        blank = [bytes(WIDTH)] * HEIGHT
        words = text_layer.page_words("<|det|>text [100, 200, 900, 400]<|/det|>" + "some words here " * 8, blank)
        self.assertEqual(len(words), 24)
        self.assertGreater(len({word.line for word in words}), 2)
        self.assertTrue(all(110 < word.line.top < word.line.bottom < 250 for word in words))

    def test_a_shadow_at_the_edge_does_not_join_the_lines(self):
        ink = text_layer.ink_of(bars(*PAGE[1:], (340, 100, 366, 220)))
        self.assertEqual(len(text_layer.lines_in(ink, (30, 110, 370, 210))), 3)

    def test_a_damaged_page_is_passed_over(self):
        class Damaged(Looks):
            def __getitem__(self, number):
                if number == 1:
                    raise RuntimeError("Failed to load page.")
                return self.pages[number]

        path = scan(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf")
        self.assertEqual(text_layer.look(Damaged(path)), {"pages": 3, "wanted": [0, 2]})
        with mock.patch.object(text_layer, "picture", return_value=[]):
            self.assertEqual(text_layer.check(Damaged(path), Damaged(path), {0: 5}), [0])
            self.assertEqual(text_layer.check(Damaged(path), Looks(path), {}), [])
            with self.assertRaisesRegex(ValueError, "page 2 looks different"):
                text_layer.check(Looks(path), Damaged(path), {})

    def test_a_pencil_mark_is_not_a_line(self):
        ink = text_layer.ink_of(bars(*PAGE[1:], (60, 143, 200, 145)))
        self.assertEqual(len(text_layer.lines_in(ink, (30, 110, 370, 210))), 3)

    def test_chinese_has_no_spaces(self):
        self.assertEqual(text_layer.words_of("古典 Francisco de"), [("古", False), ("典", False), ("Francisco", True), ("de", True)])

    def test_an_answer_that_repeats_itself_is_not_used(self):
        self.assertEqual(text_layer.page_words("<|det|>text [250, 80, 750, 120]<|/det|>" + "again and " * 200, text_layer.ink_of(bars(*PAGE))), [])

    def test_a_paragraph_that_the_engine_invents_on_an_empty_page_is_not_used(self):
        invented = "<|det|>text [224, 107, 504, 252]<|/det|>1. 某公司于2017年1月1日审议通过了《关于使用部分闲置募集资金进行现金管理的议案》。<|end|>\n"
        self.assertEqual(text_layer.parts(invented), [])
        self.assertEqual([text.strip() for _, _, text in text_layer.parts(invented + "<|det|>title [255, 529, 920, 604]<|/det|>古典时代")], ["古典时代"])
        self.assertEqual(text_layer.parts(invented.replace("闲置", "置闲")), [])
        self.assertEqual(ocr_engine.plain_text(invented), "")

    def test_a_part_that_comes_again_is_used_once(self):
        again = "<|det|>text [100, 100, 200, 120]<|/det|>1960\n"
        self.assertEqual(len(text_layer.parts(again * 5 + again.replace("1960", "1961"))), 2)

    def test_a_page_that_never_ends_is_read_in_halves(self):
        rows = [b"\x00" * 60 if at in (10, 11, 80, 81) or at < 55 and at % 4 == 0 else b"\xff" * 60 for at in range(100)]
        image = ocr_render.png(20, 100, rows)
        self.assertEqual(ocr_render.unpacked(image), (20, 100, rows))
        upper, lower, share = ocr_render.halves(image)
        self.assertGreaterEqual(share, 0.55)
        self.assertEqual(ocr_render.unpacked(upper)[2] + ocr_render.unpacked(lower)[2], rows)
        engine, asked = ocr_engine.Engine(Path(_TMP)), []

        def answer(part, tokens):
            asked.append(tokens)
            return f"{ocr_engine.BLOCK}text [0, 500, 1000, 1000]<|/det|>part {len(asked)}", part != image

        with mock.patch.object(engine, "answer", side_effect=answer):
            parts = text_layer.parts(engine.whole_answer(image))
        self.assertEqual([text.strip() for _, _, text in parts], ["part 2", "part 3"])
        self.assertEqual([box[1::2] for _, box, _ in parts], [(round(500 * share), round(1000 * share)), (round(1000 * share + 500 * (1 - share)), 1000)])
        with mock.patch.object(engine, "answer", return_value=("again", False)) as never:
            engine.whole_answer(ocr_render.png(20, 100, rows))
        self.assertEqual(never.call_count, 2 ** (ocr_engine.MOST_HALVINGS + 1) - 1)

    def test_a_turned_page_is_written_upright(self):
        for rotation in (0, 90, 180, 270):
            to_page = text_layer.ways((10, 20, 110, 220), rotation)
            corners = {tuple(map(round, to_page(u, v))) for u in (0, 1) for v in (0, 1)}
            self.assertEqual(corners, {(10, 20), (110, 20), (10, 220), (110, 220)})
        self.assertEqual(text_layer.ways((0, 0, 100, 200), 90)(0, 0), (0, 0))


class Looks:
    def __init__(self, path):
        self.pages = [Page(page) for page in PdfReader(path).pages]

    def __len__(self):
        return len(self.pages)

    def __getitem__(self, number):
        return self.pages[number]


class Page:
    def __init__(self, page):
        self.page = page

    def get_textpage(self):
        text = self.page.extract_text() or ""
        rects = []
        self.page.extract_text(visitor_text=lambda said, _, at, font, size: rects.append((at[4], at[5] - size / 5, at[4] + size * len(said.strip()) / 2, at[5] + size)) if said.strip() else None)
        return mock.Mock(count_chars=lambda: len(text), get_text_range=lambda: text, count_rects=lambda: len(rects), get_rect=rects.__getitem__)


class Writer:
    def __init__(self, trouble: Exception | None = None):
        self.data, self.folder, self.child, self.trouble = server.DATA_DIR, server.DATA_DIR / full_text.WORK, None, trouble

    def ask(self, script, task, source, target="", said=""):
        if self.trouble:
            raise self.trouble
        document = Looks(source)
        if task in text_layer.LOOKS:
            return text_layer.look(document, text_layer.LOOKS[task])
        self.folder.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(text_layer, "picture", return_value=bars(*PAGE)):
            expected = text_layer.write(document, Path(source), Path(target), text_layer.said_in(Path(said)))
            if expected:
                text_layer.check(document, Looks(target), expected)
        return {"pages": len(document), "written": len(expected), "letters": sum(expected.values()), "left": []}

    def interrupt(self):
        pass


class Engine:
    running = False

    def __init__(self, *troubles):
        self.troubles, self.asked, self.stops = list(troubles), [], 0

    def answers(self, path, chosen):
        for number in chosen:
            if self.troubles and (trouble := self.troubles.pop(0)):
                raise trouble
            self.asked.append(number)
            yield number, SAID

    def stop(self):
        self.stops += 1


class Reading(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("remarkable_documents", "reading_shelf", "reading_names", "file_editions", "full_texts", "page_cuts", "covers", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(1,'a@example.org','a','A','x')")
        self.conn.commit()
        for folder in (full_text.folder_of(server.DATA_DIR), server.DATA_DIR / cut_lane.KEPT, server.DATA_DIR / covers.FOLDER, server.DATA_DIR / page_texts.FOLDER):
            shutil.rmtree(folder, ignore_errors=True)
        for target in (mock.patch.object(full_text, "is_on", return_value=True), mock.patch.object(full_text, "RETRY_SECONDS", 0)):
            target.start()
            self.addCleanup(target.stop)
        self.lane, self.reading = full_text.Lane(Writer()), full_text.Reading()

    def add(self, pages: int = 3, extra: dict | None = None, state: str = "ready", texts: tuple = (), stamps: tuple = ()) -> str:
        item_id, now = str(uuid.uuid4()), server.now_iso()
        place = server.UPLOADS / item_id / "original.pdf"
        place.parent.mkdir(parents=True)
        typed(place, *texts) if texts else scan(place, pages, stamps)
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,extra,metadata_state,created_at,updated_at) VALUES(?,1,'book','A Made Book',?,?,?,?)", (item_id, json.dumps(extra or {}), state, now, now))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'a.pdf','pdf','application/pdf',?,?,?)",
            (str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.pdf", place.stat().st_size, cut_lane.digest(place), now))
        self.conn.commit()
        return item_id

    def stored(self, item_id: str):
        return self.conn.execute("SELECT f.*, i.extra FROM item_files f JOIN items i ON i.id=f.item_id WHERE i.id=?", (item_id,)).fetchone()

    def row(self):
        return self.conn.execute("SELECT * FROM full_texts").fetchone()

    def work(self, engine) -> None:
        full_text.fill(self.conn)
        for _ in range(12):
            if not (self.lane.step(self.conn) or self.reading.step(self.conn, engine)):
                break

    def test_a_scan_gets_its_text_and_keeps_its_original(self):
        item_id = self.add(pages=30)
        old = self.stored(item_id)["sha256"]
        engine = Engine()
        self.work(engine)
        new, place = self.stored(item_id), server.UPLOADS / item_id / "original.pdf"
        self.assertEqual((self.row()["status"], engine.asked), ("done", list(range(30))))
        self.assertEqual((new["sha256"], new["page_count"]), (cut_lane.digest(place), 30))
        self.assertIn("amber birch", " ".join(PdfReader(place).pages[7].extract_text().split()))
        self.assertEqual(cut_lane.digest(cut_lane.kept_copy(server.DATA_DIR, old)), old)
        self.assertEqual(json.loads(new["extra"])["replaced_file"]["reason"], full_text.REASON)
        self.assertEqual(vault.after_the_cut(self.conn, old), new["sha256"])
        self.assertEqual(list(full_text.folder_of(server.DATA_DIR).iterdir()), [])
        full_text.fill(self.conn)
        cut_lane.fill(self.conn)
        self.assertEqual([self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("full_texts", "page_cuts")], [1, 1])

    def test_the_cover_stays_when_the_text_comes(self):
        for status, reason, hidden in (("made", "found: page 7 of the file", 0), ("made", None, 1), ("none", "plain cloth", 0), ("queued", None, 0)):
            self.setUp()
            (server.DATA_DIR / covers.FOLDER).mkdir()
            item_id, is_made = self.add(), status == "made"
            old = self.stored(item_id)["sha256"]
            size = (320, 400, "a0b0c0") if is_made else (None, None, None)
            self.conn.execute("INSERT OR REPLACE INTO covers(sha256,status,reason,hidden,width,height,tint,available_at,created_at) VALUES(?,?,?,?,?,?,?,'2000','2000')", (old, status, reason, hidden, *size))
            self.conn.commit()
            if is_made:
                covers.file_of(server.DATA_DIR, old, 160).write_bytes(b"the picture")
            self.work(Engine())
            new = self.stored(item_id)["sha256"]
            row = self.conn.execute("SELECT status, reason, hidden FROM covers WHERE sha256=?", (new,)).fetchone()
            with self.subTest(status=status, hidden=hidden):
                self.assertNotEqual(old, new)
                self.assertEqual(row and tuple(row), None if status == "queued" else (status, reason, hidden))
                self.assertIs(covers.file_of(server.DATA_DIR, new, 160).is_file(), is_made)

    def test_a_book_that_was_cut_keeps_the_record_of_its_original(self):
        before = {"sha256": "b" * 64, "kept_as": "somewhere"}
        item_id = self.add(extra={"replaced_file": before})
        old = self.stored(item_id)["sha256"]
        self.conn.execute("INSERT INTO page_cuts(sha256,status,made,available_at,created_at) VALUES(?,'cut',?,'2000','2000')", (before["sha256"], old))
        self.work(Engine())
        new = self.stored(item_id)
        self.assertEqual(json.loads(new["extra"])["replaced_file"], before)
        self.assertEqual((vault.after_the_cut(self.conn, before["sha256"]), vault.after_the_cut(self.conn, old)), (new["sha256"],) * 2)
        self.assertFalse(cut_lane.kept_copy(server.DATA_DIR, old).exists())

    def test_the_pages_with_notes_are_still_the_same_pages(self):
        item_id = self.add()
        place = server.UPLOADS / item_id / "original.pdf"
        before = Path(_TMP) / "before.pdf"
        shutil.copyfile(place, before)
        self.work(Engine())
        self.assertEqual(editions.keeps_its_pages(before, place, "pdf", [{1, 2, 3}]), [True])
        self.assertEqual(editions.keeps_its_pages(place, before, "pdf", [{1}]), [False])

    def test_a_book_with_text_is_left_alone(self):
        item_id = self.add(texts=((PROSE, None), (PROSE.upper(), None), (PROSE[::-1], None)))
        now, engine = self.stored(item_id)["sha256"], Engine()
        self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked, self.stored(item_id)["sha256"]), ("has_text", [], now))

    def index(self, **books) -> sqlite3.Connection:
        book_pages.create(server.DATA_DIR)
        index = self.enterContext(contextlib.closing(book_pages.connect(server.DATA_DIR)))
        index.executescript("DELETE FROM words; DELETE FROM pages; DELETE FROM books")
        for sha256, pages in books.items():
            book_pages.add(index, sha256, pages, 1.0)
        return index

    def ledger(self, *files: str) -> Path:
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        with contextlib.closing(sqlite3.connect(folder / paper_index.LEDGER_NAME)) as conn:
            conn.executescript("CREATE TABLE originals(sha256 TEXT); CREATE TABLE listed(sha256 TEXT); PRAGMA application_id=%d; PRAGMA user_version=%d" % paper_index.LEDGER)
            conn.executemany("INSERT INTO listed VALUES(?)", [(one,) for one in files])
            conn.commit()
        target = mock.patch.object(paper_index, "_place", folder / "notes.sqlite3")
        target.start()
        self.addCleanup(target.stop)
        return folder

    def test_words_of_the_page_take_the_place_of_scrambled_text(self):
        item_id = self.add(texts=((PROSE, None), (PROSE, SHIFTED), (PROSE, CONTROL)))
        old, engine = self.stored(item_id)["sha256"], Engine()
        self.work(engine)
        new = PdfReader(server.UPLOADS / item_id / "original.pdf")
        self.assertEqual((self.row()["status"], engine.asked), ("done", [1, 2]))
        self.assertEqual([" ".join(new.pages[number].extract_text().split()) for number in (1, 2)], ["MADE HEADING The amber birch stands near the cedar, and the delta sleeps3 below."] * 2)
        self.assertIn("keeper of the quiet road", " ".join(new.pages[0].extract_text().split()))
        self.assertEqual(cut_lane.digest(cut_lane.kept_copy(server.DATA_DIR, old)), old)

    def test_a_line_that_stands_on_each_page_stays_and_comes_only_once(self):
        item_id = self.add(pages=4, stamps=(LICENCE,))
        old, engine = self.stored(item_id)["sha256"], Engine()
        with mock.patch.object(sys.modules[__name__], "SAID", SAID + ON_THE_PICTURE + "Made Pres, a made book. Created frorn a-made-library on 2016-05-02 16:02:35, p. 2. All rights reserved."):
            self.work(engine)
        pages = [" ".join(page.extract_text().split()) for page in PdfReader(server.UPLOADS / item_id / "original.pdf").pages]
        self.assertEqual((self.row()["status"], engine.asked), ("done", [0, 1, 2, 3]))
        self.assertNotEqual(self.stored(item_id)["sha256"], old)
        for number, text in enumerate(pages, 1):
            self.assertEqual(text.replace(LICENCE.format(number), "").strip(), "MADE HEADING The amber birch stands near the cedar, and the delta sleeps3 below.")
            self.assertEqual(text.count("Made Pre"), 1)

    def test_a_file_stays_if_the_engine_reads_only_the_line(self):
        item_id = self.add(pages=4, stamps=(LICENCE,))
        old = self.stored(item_id)["sha256"]
        with mock.patch.object(sys.modules[__name__], "SAID", ON_THE_PICTURE + LICENCE.format(1)):
            self.work(Engine())
        self.assertEqual((self.row()["status"], self.row()["reason"], self.stored(item_id)["sha256"]), ("has_text", "no words on the pages", old))

    def test_a_file_with_notes_and_only_a_line_gives_its_words_to_the_search(self):
        item_id = self.add(pages=4, stamps=(LICENCE,))
        old = self.stored(item_id)["sha256"]
        self.ledger(old)
        self.work(Engine())
        self.assertEqual((self.row()["status"], self.row()["made"], self.row()["reason"], self.stored(item_id)["sha256"]), ("done", old, full_text.FOR_THE_SEARCH, old))
        self.assertIn("amber birch", page_texts.put_in(server.DATA_DIR, old, [""] * 4)[3])

    def test_files_with_only_a_line_are_found_among_the_known_words(self):
        lined, honest, made = (self.add(pages=4 + number) for number in range(3))
        names = [self.stored(item_id)["sha256"] for item_id in (lined, honest, made)]
        self.conn.execute("INSERT INTO full_texts(sha256,status,rule,available_at,created_at) SELECT sha256,'has_text',1,'2000','2000' FROM item_files WHERE sha256<>?", (names[2],))
        self.conn.execute("INSERT INTO full_texts(sha256,status,made,rule,available_at,created_at) VALUES(?,'done',?,1,'2000','2000')", ("a" * 64, names[2]))
        self.conn.commit()
        lines = [LICENCE.format(number) for number in range(1, 9)]
        self.index(**{names[0]: lines, names[1]: [PROSE + line for line in lines], names[2]: lines})
        self.lane.before = self.conn.execute(full_text.LOOKED_AT_BEFORE, (full_text.RULE,)).fetchall()
        with mock.patch.object(self.lane.writer, "ask", side_effect=AssertionError("no file is opened")):
            while self.lane.look_again(self.conn):
                pass
        rows = {row["sha256"]: (row["status"], row["rule"]) for row in self.conn.execute("SELECT * FROM full_texts")}
        self.assertEqual(rows, {names[0]: ("queued", full_text.RULE), names[1]: ("has_text", full_text.RULE), "a" * 64: ("done", full_text.RULE)})

    def test_text_stays_if_the_engine_finds_nothing_better(self):
        item_id = self.add(texts=((PROSE, SHIFTED), (PROSE, SHIFTED)))
        old = self.stored(item_id)["sha256"]
        with mock.patch.object(sys.modules[__name__], "SAID", "<|det|>text [100, 200, 900, 360]<|/det|>" + "ii==i ; I 1i +ii : E i . ;:1 i: :Z " * 3):
            self.work(Engine())
        self.assertEqual((self.row()["status"], self.stored(item_id)["sha256"]), ("has_text", old))

    def test_a_book_from_before_is_looked_at_once_more_by_its_known_words(self):
        broken, honest, late = (self.add(texts=((PROSE, font_map), (PROSE + str(number), None))) for number, font_map in enumerate((SHIFTED, None, SHIFTED)))
        names = [self.stored(item_id)["sha256"] for item_id in (broken, honest, late)]
        self.conn.execute("INSERT INTO full_texts(sha256,status,available_at,created_at) SELECT sha256,'has_text','2000','2000' FROM item_files")
        self.conn.commit()
        self.index(**{names[0]: [said_by(PROSE * 4, CONTROL), PROSE], names[1]: [PROSE, PROSE]})

        def look_again() -> dict:
            self.lane.before = self.conn.execute(full_text.LOOKED_AT_BEFORE, (full_text.RULE,)).fetchall()
            asked = len(self.lane.before)
            while self.lane.look_again(self.conn):
                pass
            rows = {row["sha256"]: (row["status"], row["rule"]) for row in self.conn.execute("SELECT * FROM full_texts")}
            return asked, [rows[name] for name in names]

        with mock.patch.object(self.lane.writer, "ask", side_effect=AssertionError("no file is opened")):
            self.assertEqual(look_again(), (3, [("queued", full_text.RULE), ("has_text", full_text.RULE), ("has_text", 0)]))
            self.assertEqual(look_again()[0], 1)
        self.work(Engine())
        self.assertEqual(self.conn.execute("SELECT status FROM full_texts WHERE sha256=?", (names[0],)).fetchone()[0], "done")

    def test_a_scan_with_text_from_before_is_looked_at_as_it_is_now(self):
        item_id = self.add(texts=(("", None), ("", None), (PROSE, SHIFTED)))
        now = self.stored(item_id)["sha256"]
        self.conn.execute("INSERT INTO full_texts(sha256,status,made,available_at,created_at) VALUES(?,'done',?,'2000','2000')", ("a" * 64, now))
        self.conn.commit()
        self.index(**{now: ["", "", said_by(PROSE, SHIFTED)]})
        self.lane.before = self.conn.execute(full_text.LOOKED_AT_BEFORE, (full_text.RULE,)).fetchall()
        self.assertTrue(self.lane.look_again(self.conn))
        engine = Engine()
        self.work(engine)
        self.assertEqual(engine.asked, [2])
        self.assertNotEqual(self.stored(item_id)["sha256"], now)
        self.assertEqual({row["status"] for row in self.conn.execute("SELECT status FROM full_texts")}, {"done"})
        self.assertEqual(self.conn.execute(full_text.LOOKED_AT_BEFORE, (full_text.RULE,)).fetchall(), [])

    def test_a_file_with_notes_stays_and_only_the_search_gets_the_words(self):
        def came_from_the_tablet(item_id, sha256):
            self.conn.execute("UPDATE items SET extra='{\"remarkable_id\":\"made-up\"}' WHERE id=?", (item_id,))

        def has_a_row_of_the_tablet(item_id, sha256):
            self.conn.execute("INSERT INTO remarkable_documents(id,status,item_id,available_at,created_at) VALUES('made-up','taken',?,'2000','2000')", (item_id,))

        def is_on_the_tablet(item_id, sha256):
            self.ledger(sha256)

        def was_on_the_tablet_before_a_change(item_id, sha256):
            self.ledger("b" * 64)
            self.conn.execute("INSERT INTO page_cuts(sha256,status,made,available_at,created_at) VALUES(?,'cut',?,'2000','2000')", ("b" * 64, sha256))

        def was_on_the_tablet_before_an_exchange(item_id, sha256):
            self.ledger("c" * 64)
            self.conn.execute("UPDATE items SET extra=? WHERE id=?", (json.dumps({"replaced_file": {"sha256": "c" * 64}}), item_id))

        def read(book, marks):
            def noted(item_id, sha256):
                self.conn.execute("INSERT INTO reading_names(user_id,sha256,book_id) VALUES(1,?,?)", (sha256, item_id))
                self.conn.execute("INSERT INTO reading_shelf(user_id,sha256,book,marks,updated_at) VALUES(1,?,?,?,'2000')", (sha256, json.dumps(book), marks))
            return noted

        for name, note, stays in (
                ("came from the tablet", came_from_the_tablet, True), ("known to the intake", has_a_row_of_the_tablet, True), ("on the tablet", is_on_the_tablet, True),
                ("on the tablet before a cut", was_on_the_tablet_before_a_change, True), ("on the tablet before an exchange", was_on_the_tablet_before_an_exchange, True),
                ("marks", read({}, b"marks"), True), ("a bookmark", read({"bookmarks": [2]}, None), True), ("opened only", read({"near": 3}, None), False),
                ("another book on the tablet", lambda item_id, sha256: self.ledger("d" * 64), False)):
            self.setUp()
            item_id = self.add(texts=((PROSE, None), (PROSE, SHIFTED)))
            old, place = self.stored(item_id)["sha256"], server.UPLOADS / item_id / "original.pdf"
            index = self.index(**{old: [PROSE, said_by(PROSE, SHIFTED)]})
            note(item_id, old)
            self.conn.commit()
            self.work(Engine())
            pages = page_texts.put_in(server.DATA_DIR, old, ["first", "second"])
            with self.subTest(name):
                self.assertEqual((self.row()["status"], self.stored(item_id)["sha256"] == old, cut_lane.digest(place) == old), ("done", stays, stays))
                self.assertEqual((self.row()["made"] == old, pages[0], "amber birch" in pages[1]), (stays, "first", stays))
                self.assertEqual(index.execute("SELECT COUNT(*) FROM books WHERE sha256=?", (old,)).fetchone()[0], 0 if stays else 1)
                self.assertEqual(list(full_text.folder_of(server.DATA_DIR).iterdir()), [])
            mock.patch.stopall()

    def test_notes_that_come_during_the_work_keep_the_file(self):
        item_id = self.add(texts=((PROSE, SHIFTED),))
        old = self.stored(item_id)["sha256"]
        with mock.patch.object(full_text.noted_files, "is_noted", side_effect=[False, True]):
            self.work(Engine())
        self.assertEqual((self.row()["status"], self.row()["made"], self.stored(item_id)["sha256"]), ("done", old, old))

    def test_nothing_changes_while_the_index_of_the_tablet_cannot_be_read(self):
        item_id = self.add(texts=((PROSE, SHIFTED),))
        old, engine = self.stored(item_id)["sha256"], Engine()
        (self.ledger() / paper_index.LEDGER_NAME).write_bytes(b"no database" * 500)
        self.work(engine)
        self.assertEqual((self.row()["status"], self.row()["attempts"], self.stored(item_id)["sha256"]), ("read", 0, old))
        self.assertIn("index of the tablet", self.row()["reason"])
        self.assertGreater(self.row()["available_at"], server.iso_after(seconds=full_text.LEDGER_SECONDS / 2))
        self.ledger()
        self.conn.execute("UPDATE full_texts SET available_at='2000'")
        self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked), ("done", [0]))

    def test_the_work_goes_on_where_it_stopped(self):
        self.add(pages=8)
        engine = Engine(None, None, None, ocr_engine.Unavailable("in use"))
        self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked), ("scan", [0, 1, 2]))
        self.reading.resume_at = 0.0
        with full_text.answers_file(server.DATA_DIR, self.row()["sha256"]).open("a") as out:
            out.write("\n[3, \"half")
        self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked), ("done", list(range(8))))

    def test_a_page_that_cannot_be_read_is_passed_over(self):
        self.add(pages=3)
        engine = Engine(None, *[ValueError("no")] * (full_text.MAX_ATTEMPTS + 1))
        with contextlib.redirect_stderr(io.StringIO()):
            self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked, engine.stops), ("done", [0, 2], full_text.MAX_ATTEMPTS + 1))

    def test_a_failed_check_changes_nothing(self):
        item_id = self.add()
        old = self.stored(item_id)["sha256"]
        self.work(Engine(ocr_engine.Unavailable("later")))
        self.reading.resume_at = 0.0
        with mock.patch.object(text_layer, "check", side_effect=ValueError("page 2 looks different")), contextlib.redirect_stderr(io.StringIO()):
            self.work(Engine())
        self.assertEqual((self.row()["status"], self.stored(item_id)["sha256"]), ("failed", old))
        self.assertIn("page 2 looks different", self.row()["reason"])

    def test_a_better_recipe_tries_the_failed_books_again(self):
        self.add()
        engine = Engine()
        with mock.patch.object(text_layer, "check", side_effect=ValueError("no")), contextlib.redirect_stderr(io.StringIO()):
            self.work(engine)
        full_text.try_again(self.conn)
        self.assertEqual(self.row()["status"], "failed")
        with mock.patch.object(full_text, "RECIPE", "recipe 9: "):
            full_text.try_again(self.conn)
        self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked), ("done", [0, 1, 2]))

    def test_looking_for_new_books_never_compares_each_book_with_each_book(self):
        import sqlite3

        class Watched(sqlite3.Connection):
            asked = []

            def execute(self, sql, *values):
                self.asked.append((sql, *values))
                return super().execute(sql, *values)

        with contextlib.closing(sqlite3.connect(server.DB_PATH, factory=Watched)) as conn:
            cut_lane.fill(conn)
            full_text.fill(conn)
            for sql, *values in list(conn.asked):
                steps = [row[3] for row in sqlite3.Connection.execute(conn, "EXPLAIN QUERY PLAN " + sql, *values)]
                self.assertEqual([step for step in steps if step.startswith(("SCAN c", "SCAN t"))], [], steps)
        self.assertEqual(len(Watched.asked), 2)

    def test_uploads_and_the_cut_go_first(self):
        self.add(state="queued")
        full_text.fill(self.conn)
        self.assertIsNone(full_text.next_row(self.conn, "queued"))
        self.conn.execute("UPDATE items SET metadata_state='ready'")
        self.conn.execute("INSERT INTO page_cuts(sha256,status,available_at,created_at) SELECT sha256,'queued','2000','2000' FROM item_files")
        self.assertIsNone(full_text.next_row(self.conn, "queued"))
        self.conn.execute("UPDATE page_cuts SET status='whole'")
        self.assertIsNotNone(full_text.next_row(self.conn, "queued"))
        engine = Engine()
        other = mock.Mock(step=mock.Mock(return_value=True))
        self.assertTrue(full_text.Reading(other).step(self.conn, engine))
        self.assertEqual(engine.asked, [])
        self.assertIsNotNone(ocr_queue.Lane(mock.Mock(), full_text.Reading()))


@unittest.skipUnless(LIBRARY, "needs the PDF renderer")
class RealFile(unittest.TestCase):
    def test_both_scripts_come_back_and_the_picture_stays(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        source, target, said = scan(folder / "a.pdf"), folder / "b.pdf", folder / "said.jsonl"
        said.write_text(json.dumps([1, SAID + "<|det|>text [100, 500, 450, 540]<|/det|>古典时代的词与物"]), encoding="utf-8")
        with mock.patch.object(sys, "path", list(sys.path)):
            self.assertEqual(text_layer.main(LIBRARY, "look", str(source))["wanted"], [0, 1, 2])
            self.assertEqual(text_layer.main(LIBRARY, "write", str(source), str(target), str(said))["written"], 1)
            import pypdfium2

            text = pypdfium2.PdfDocument(target)[1].get_textpage().get_text_range()
        self.assertIn("amber birch", text)
        self.assertIn("古典时代的词与物", text)

    def words_after(self, source: Path, answers: dict[int, str]):
        target, said = source.with_name("made.pdf"), source.with_name("said.jsonl")
        said.write_text("\n".join(json.dumps([number, answer]) for number, answer in answers.items()), encoding="utf-8")
        with mock.patch.object(sys, "path", list(sys.path)):
            wanted, answer = text_layer.main(LIBRARY, "look", str(source))["wanted"], text_layer.main(LIBRARY, "write", str(source), str(target), str(said))
            import pypdfium2

            before, after = pypdfium2.PdfDocument(source), pypdfium2.PdfDocument(target) if target.is_file() else None
            same = after and all(text_layer.picture(before[number], 2000) == text_layer.picture(after[number], 2000) for number in range(len(before)))
            return wanted, answer, same, after and [" ".join(page.get_textpage().get_text_range().split()) for page in after]

    def test_scrambled_text_goes_and_the_picture_stays(self):
        for in_a_form in (False, True):
            source = typed(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", (PROSE, None), (PROSE, SHIFTED), (PROSE, CONTROL), (PROSE, PRIVATE), in_a_form=in_a_form)
            wanted, answer, same, words = self.words_after(source, {number: SAID for number in (1, 2, 3)})
            with self.subTest(in_a_form=in_a_form):
                self.assertEqual((wanted, answer["written"], answer["left"], same), ([1, 2, 3], 3, [], True))
                self.assertEqual(words[1:], ["MADE HEADING The amber birch stands near the cedar, and the delta sleeps3 below."] * 3)
                self.assertIn("keeper of the quiet road", words[0])

    def test_a_line_on_each_page_comes_only_once_and_the_picture_stays(self):
        heard = "Made Pres, a made book. Created frorn a-made-library on 2016-05-02 16:02:35, p. 2. All rights reserved."
        for rotation, box in ((0, (0, 0, 300, 450)), (90, (0, 0, 450, 300)), (180, (0, 0, 300, 450)), (270, (20, 30, 470, 330))):
            source = scan(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", 4, (LICENCE,), rotation, box)
            wanted, answer, same, words = self.words_after(source, {number: SAID + ON_THE_PICTURE + heard for number in range(3)})
            with self.subTest(rotation):
                self.assertEqual((wanted, answer["written"], answer["left"], same), ([0, 1, 2, 3], 3, [], True))
                for number, text in enumerate(words[:3], 1):
                    self.assertEqual(text.replace(LICENCE.format(number), "").split(), "MADE HEADING The amber birch stands near the cedar, and the delta sleeps3 below.".split())
                self.assertEqual(words[3], LICENCE.format(4))

    def test_a_font_that_is_drawn_by_its_map_keeps_it(self):
        source = typed(Path(tempfile.mkdtemp(dir=_TMP)) / "a.pdf", (PROSE, SHIFTED), (PROSE, SHIFTED))
        writer = PdfWriter(clone_from=str(source))
        below = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/CIDFontType2"), NameObject("/BaseFont"): NameObject("/Elsewhere"), NameObject("/FontDescriptor"): DictionaryObject()})
        font = writer.pages[0]["/Resources"]["/Font"]["/F"]
        font.update({NameObject("/Subtype"): NameObject("/Type0"), NameObject("/Encoding"): NameObject("/Identity-H"), NameObject("/DescendantFonts"): ArrayObject([writer._add_object(below)])})
        silence = text_layer.Silence(writer)
        self.assertEqual([silence.falls_on(writer.pages[number]) for number in (0, 0, 1)], [False, False, True])
        self.assertIs(writer.pages[0]["/Resources"]["/Font"]["/F"], font)

    def test_a_file_with_a_damaged_page_is_repaired_first(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        source, target, said = scan(folder / "a.pdf"), folder / "b.pdf", folder / "said.jsonl"
        said.write_text(json.dumps([2, SAID]), encoding="utf-8")
        real = text_layer.loaded
        with mock.patch.object(sys, "path", list(sys.path)), mock.patch.object(text_layer, "can_be_written", return_value=False), mock.patch.object(text_layer, "loaded", side_effect=lambda document, number: None if number == 1 else real(document, number)):
            answer = text_layer.main(LIBRARY, "write", str(source), str(target), str(said))
        self.assertEqual((answer["pages"], answer["written"], len(PdfReader(target).pages)), (3, 1, 3))
        self.assertIn("amber birch", " ".join(PdfReader(target).pages[2].extract_text().split()))

    def test_a_file_with_an_object_that_only_names_another_is_repaired_first(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        source, target, said = scan(folder / "a.pdf"), folder / "b.pdf", folder / "said.jsonl"
        said.write_text(json.dumps([0, SAID]), encoding="utf-8")
        writer = PdfWriter(clone_from=str(source))
        named = writer._add_object(DictionaryObject())
        writer.root_object[NameObject("/Made")] = named
        writer.write(str(source))
        data = source.read_bytes()
        number = str(PdfReader(source).trailer["/Root"].raw_get("/Made").idnum).encode()
        body = data[data.index(b"\n" + number + b" 0 obj"):]
        body = body[:body.index(b"endobj")]
        source.write_bytes(data.replace(body, (b"\n" + number + b" 0 obj\n1 0 R").ljust(len(body) - 1) + b"\n"))
        self.assertFalse(text_layer.can_be_written(source, 3))
        with mock.patch.object(sys, "path", list(sys.path)):
            answer = text_layer.main(LIBRARY, "write", str(source), str(target), str(said))
        self.assertEqual((answer["pages"], answer["written"]), (3, 1))
        self.assertIn("amber birch", " ".join(PdfReader(target).pages[0].extract_text().split()))

    def test_a_page_that_loses_letters_is_left_out(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        source, target, said = scan(folder / "a.pdf", 6), folder / "b.pdf", folder / "said.jsonl"
        said.write_text("\n".join(json.dumps([number, SAID]) for number in range(6)), encoding="utf-8")
        with mock.patch.object(sys, "path", list(sys.path)), mock.patch.object(text_layer, "check", side_effect=[[2], []]):
            answer = text_layer.main(LIBRARY, "write", str(source), str(target), str(said))
        self.assertEqual((answer["written"], answer["left"]), (5, [3]))
        with mock.patch.object(sys, "path", list(sys.path)), mock.patch.object(text_layer, "check", side_effect=[[0, 1], []]), self.assertRaisesRegex(ValueError, "2 pages lost words"):
            text_layer.main(LIBRARY, "write", str(source), str(target), str(said))


if __name__ == "__main__":
    unittest.main()
