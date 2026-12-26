from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import uuid
import zipfile
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-pages-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import closed_browser  # noqa: E402
import epub_print  # noqa: E402
import epub_source  # noqa: E402
import ocr_engine  # noqa: E402
import original_pages  # noqa: E402
import pages_lane  # noqa: E402
import server  # noqa: E402
import worker  # noqa: E402

from tools import go_live  # noqa: E402
from tools.made_up_books import Line, epub, page, png  # noqa: E402

server.init_db()
MEMBER, OTHER = 1, 2
TOKEN = "pages-csrf-token-1234567890"
TEXT = "The harbour kept its lanterns lit until the tide had turned and the last boat was home. "
MATH = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>a</mi><mi>b</mi></mfrac></math>'
FIXED = '<meta property="rendition:layout">pre-paginated</meta>'
CHROME = closed_browser.program()
ENGINE = {
    "js/type/epub.js": """
        export async function readEpub(bytes) {
          const whole = new TextDecoder().decode(bytes)
          if (whole.includes('impossible')) throw new Error('made up')
          const words = [...whole.matchAll(/<(h1|p|figcaption)>(.*?)<\\/\\1>/g)].map((found) => ({ k: 'p', runs: [{ t: found[2] }] }))
          const plates = [...whole.matchAll(/<img src="(.*?)"/g)].map((found) => ({ k: 'img', key: `OPS/${found[1]}` }))
          return { blocks: [...words, ...plates], notes: new Map(), rights: [], title: '', subtitle: '', author: '' }
        }""",
    "js/type/scenes.js": "export const setScenes = () => {}",
    "assets/type/scenes.txt": "-",
}


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def lock(kind: str, name: str) -> dict[str, str]:
    return {"META-INF/encryption.xml": (
        '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
        f'<EncryptionMethod Algorithm="{kind}"/><CipherData><CipherReference URI="{name}"/></CipherData></EncryptedData></encryption>')}


LOCKED = lock("http://www.w3.org/2001/04/xmlenc#aes128-cbc", "OPS/c1.xhtml")


def with_false_entry(book: bytes, name: str, packing: int | None = None, checksum: int | None = None, size: int | None = None) -> bytes:
    changed = bytearray(book)
    header, entry = changed.index(name.encode()) - 30, changed.rindex(name.encode()) - 46
    for place, kind, value in ((header + 8, "<H", packing), (entry + 10, "<H", packing), (entry + 16, "<I", checksum), (entry + 24, "<I", size)):
        if value is not None:
            struct.pack_into(kind, changed, place, value)
    return bytes(changed)


def plain(chapters: int = 2) -> dict[str, str]:
    return {f"c{n}.xhtml": page(f"<h1>{n}</h1>" + f"<p>{TEXT * 4}</p>" * 6) for n in range(1, chapters + 1)}


class Books(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="pages-", dir=_TMP))

    def book(self, files, **more) -> Path:
        path = self.folder / f"{uuid.uuid4()}.epub"
        path.write_bytes(epub(files, **more))
        return path

    def opened(self, files, **more) -> epub_source.Epub:
        book = epub_source.Epub(self.book(files, **more))
        self.addCleanup(book.close)
        return book


class RuleTests(Books):
    def reason(self, body, files=None, **more):
        return epub_source.shown_by_the_file(self.opened({**plain(), "x.xhtml": page(body), **(files or {})}, **more))

    def test_a_book_of_text_is_set_anew(self):
        self.assertIsNone(self.reason(f"<p>{TEXT}</p>"))

    def test_fixed_pages_formulas_and_code_keep_their_layout(self):
        self.assertEqual(self.reason("", metas=FIXED), "fixed pages")
        self.assertEqual(self.reason("", metas='<meta name="fixed-layout" content="true"/>'), "fixed pages")
        self.assertEqual(self.reason(MATH * 3), "formulas")
        self.assertIsNone(self.reason(MATH * 2))
        self.assertEqual(self.reason("<pre>a</pre>" * 3), "program code")
        self.assertEqual(self.reason("<p><code>f(x) = {1}</code></p>" * 20), "program code")

    def test_a_memoir_with_plain_words_in_code_marks_is_text(self):
        self.assertIsNone(self.reason("<p><code>a word</code></p>" * 50))

    def test_pictures_in_a_table_count_once_each(self):
        cells = lambda count: "<table><tr>" + "".join(f'<td><img src="p{n}.png" alt=""/></td>' for n in range(count)) + "</tr></table>"
        self.assertEqual(self.reason(cells(5)), "pictures in tables")
        self.assertIsNone(self.reason(cells(4) * 3))

    def test_a_book_of_many_pictures_and_few_words(self):
        pictures = '<p><img src="p.png" alt=""/></p>' * 70
        self.assertEqual(self.reason(pictures), "more pictures than words")
        self.assertIsNone(self.reason(pictures + f"<p>{TEXT}</p>" * 250))

    def test_small_formula_pictures_inside_sentences_that_the_engine_leaves_out(self):
        body = "".join(f'<p>The price {n} is given by <img src="f{n}.png" alt=""/> in this case.</p>' for n in range(4)) + '<div><img src="plate.png" alt=""/></div>'
        book = self.opened({**plain(), "x.xhtml": page(body)})
        whole = " ".join(book.holdings.words.elements())
        self.assertEqual(epub_source.shown_by_the_story(book, whole, ["OPS/plate.png"]), "formulas as pictures")
        self.assertIsNone(epub_source.shown_by_the_story(book, whole, ["OPS/F0.png", "OPS/f1.png"]))

    def test_words_that_the_engine_loses(self):
        book = self.opened(plain(8))
        words = list(book.holdings.words.elements())
        self.assertIsNone(epub_source.shown_by_the_story(book, " ".join(words[: int(len(words) * 0.98)]), []))
        self.assertEqual(epub_source.shown_by_the_story(book, " ".join(words[: int(len(words) * 0.95)]), []), "missing words")


class SourceTests(Books):
    def test_the_contents_of_both_kinds_of_epub(self):
        lines = [Line("One", "c1.xhtml", (Line("Below", "c1.xhtml#low%20place"),)), Line("Two", "c2.xhtml")]
        for old in (False, True):
            with self.subTest(old=old):
                found = self.opened(plain(), contents=lines, old_contents=old).contents
                self.assertEqual([tuple(entry) for entry in found], [("One", 0, "OPS/c1.xhtml", ""), ("Below", 1, "OPS/c1.xhtml", "low place"), ("Two", 0, "OPS/c2.xhtml", "")])

    def test_the_direction_of_reading(self):
        for language, direction, expected in (("en", "", False), ("ar", "", True), ("ja", "rtl", True), ("he", "ltr", False), ("zh", "default", False)):
            with self.subTest(language=language, direction=direction):
                self.assertEqual(self.opened(plain(), language=language, direction=direction).right_to_left, expected)

    def test_a_locked_font_is_opened_and_a_locked_book_is_refused(self):
        font = bytes(range(256)) * 8
        key = hashlib.sha1(b"urn:uuid:12345678-1234-4234-8234-123456789abc").digest()
        locked = bytes(value ^ key[n % 20] for n, value in enumerate(font[:1040])) + font[1040:]
        self.assertEqual(self.opened({**plain(), "f.otf": locked}, extra=lock("http://www.idpf.org/2008/embedding", "OPS/f.otf")).read("OPS/f.otf"), font)
        with self.assertRaisesRegex(epub_source.Unreadable, "locked"):
            epub_source.shown_by_the_file(self.opened(plain(), extra=LOCKED))

    def test_a_small_book_cannot_take_much_memory(self):
        for packing in (zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2):
            path = self.folder / f"{packing}.epub"
            path.write_bytes(with_false_entry(epub({"c1.xhtml": page("<p>words</p>") + " " * 2 ** 25}, packing=packing), "OPS/c1.xhtml", size=200))
            for read in (epub_print.look, worker.extract_epub):
                with self.subTest(packing=packing, read=read.__name__):
                    tracemalloc.start()
                    self.addCleanup(tracemalloc.stop)
                    with contextlib.suppress(epub_source.Unreadable):
                        read(path) if read is worker.extract_epub else read(path, None)
                    self.assertLess(tracemalloc.get_traced_memory()[1], 2 ** 22)
                    tracemalloc.stop()

    def test_a_file_that_is_too_large_is_left_out(self):
        book = self.opened({**plain(), "p.png": png(50, 50)})
        with mock.patch.object(epub_source, "MOST_FILE", 50):
            self.assertEqual(book.read("OPS/p.png"), b"")
        with mock.patch.object(epub_source, "MOST_DOCUMENT", 50):
            self.assertEqual(book.plain_text("OPS/c1.xhtml"), "")
            with self.assertRaisesRegex(epub_source.Unreadable, "too large"):
                book.page("OPS/c1.xhtml")

    def test_a_damaged_file_keeps_what_can_be_read(self):
        text, packer = page(f"<p>{TEXT * 1000}</p>").encode(), zlib.compressobj(wbits=-zlib.MAX_WBITS)
        broken_off = packer.compress(text) + packer.flush(zlib.Z_FULL_FLUSH) + b"\7"
        book = with_false_entry(epub({"c1.xhtml": broken_off, "p.png": png(9, 9)}, packing=zipfile.ZIP_STORED), "OPS/c1.xhtml", packing=zipfile.ZIP_DEFLATED, size=2 * len(text))
        half = epub_source.Epub(io.BytesIO(with_false_entry(book, "OPS/p.png", checksum=1)))
        self.assertGreater(len(half.read("OPS/c1.xhtml")), len(text) / 2)
        self.assertTrue(text.startswith(half.read("OPS/c1.xhtml")))
        self.assertEqual(half.read("OPS/p.png"), png(9, 9))

    def test_damaged_lists_are_left_out(self):
        for name, more in (("META-INF/encryption.xml", {}), ("OPS/nav.xhtml", {}), ("OPS/toc.ncx", {"old_contents": True})):
            for data in (b"", b"no list"):
                with self.subTest(name=name, data=data):
                    book = self.opened(plain(), extra={name: data}, **more)
                    self.assertIsNone(epub_source.shown_by_the_file(book))
                    self.assertEqual(len(book.contents), 2 if "encryption" in name else 0)

    def test_an_odd_address_is_outside_the_book(self):
        body = "<p><a href='http://[email&#160;protected]/x'>write</a> <img src='http://[x]/a.png' alt=''/></p>"
        book = self.opened({"c1.xhtml": page(body)}, contents=[Line("Odd", "http://[x]/"), Line("One", "c1.xhtml")])
        self.assertEqual([entry.title for entry in book.contents], ["One"])
        self.assertEqual([picture.name for picture in book.holdings.pictures], ["http://[x]/a.png"])

    def test_files_that_are_not_an_epub(self):
        for name, data in (("text", b"words"), ("empty", b""), ("other", epub({}).replace(b"OPS/book.opf", b"OPS/gone.opf"))):
            with self.subTest(name=name), self.assertRaises(epub_source.Unreadable):
                path = self.folder / name
                path.write_bytes(data)
                epub_source.Epub(path)

    def test_a_broken_page_keeps_its_words_and_becomes_well_formed(self):
        for body, expected in (
            ("<p>First<br>line<p>Second &copy; <b>bold <i>both</b> open</i><hr>last", "FirstlineSecond©boldbothopenlast"),
            ("<p>One &nbsp;&amp; two</p><p>three", "One&twothree"),
            ("<title/><a id='x'/><p>a < b</p>", "a<b"),
        ):
            with self.subTest(body=body):
                data = epub_source.well_formed(f"<html><head></head><body>{body}</body></html>".encode())
                root = epub_source.parsed(data, forgiving=False)
                self.assertEqual("".join("".join(root.itertext()).split()), expected)
                self.assertEqual(root.tag, f"{{{epub_source.XHTML}}}html")
                self.assertFalse([part for part in root.iter() if epub_source.local(part) in epub_source.VOID and (len(part) or part.text)])

    def test_every_file_becomes_a_page_that_a_browser_can_show(self):
        space = f"xmlns='{epub_source.XHTML}'"
        for text, expected in (
            ("", ""), ("\0\1", ""), ("only words", "onlywords"), (f"<div {space}>a</div>", "a"), (f"<html {space}><p>a</p></html>", "a"),
            ("<html xmlns='urn:other'><body>a</body></html>", "a"), (f"<html {space}><body>&unknown;a&#1;</body></html>", "&unknown;a"),
            ("<html><body><o:p>a<br>b</o:p><p x:y='z'>c<!-- d -- e --></p></body></html>", "abc"),
        ):
            with self.subTest(text=text):
                root = epub_source.parsed(epub_source.well_formed(text.encode()), forgiving=False)
                self.assertEqual(root.tag, f"{{{epub_source.XHTML}}}html")
                self.assertEqual("".join("".join(root.find(f"{{{epub_source.XHTML}}}body").itertext()).split()), expected)
        self.assertIn(b"half", epub_source.well_formed(f"<html {space}><body>half</body></html>".encode("utf-16")[:-1]))

    def test_names_without_a_declared_space_keep_their_meaning(self):
        body = "<section epub:type='note' xml:lang='cy'><svg xmlns='http://www.w3.org/2000/svg'><image xlink:href='a.png'/></svg></section>"
        root = epub_source.parsed(epub_source.well_formed(f"<html xmlns='{epub_source.XHTML}'><body>{body}</body></html>".encode()), forgiving=False)
        section, image = root.find(f".//{{{epub_source.XHTML}}}section"), root.find(f".//{{{epub_source.SVG}}}image")
        self.assertEqual(sorted(section.attrib.values()), ["cy", "note"])
        self.assertEqual((section.get("{http://www.idpf.org/2007/ops}type"), image.get(epub_source.XLINK)), ("note", "a.png"))


class TextTests(Books):
    def test_the_worker_reads_the_text_and_the_data_of_a_book(self):
        files = {"c1.xhtml": page("<h1>One</h1><p>First<br/>line</p><script>no()</script>", "Not this"), "c2.xhtml": page("<p>Last</p>")}
        metas = "<dc:date>2019-03-01</dc:date><dc:publisher>No Press</dc:publisher>"
        said = worker.extract_epub(self.book(files, title="Made & Up", language="cy", metas=metas, contents=[Line("Contents", "c1.xhtml")]))
        self.assertEqual({name: said[name] for name in ("title", "authors", "language", "year")}, {"title": "Made & Up", "authors": ["A. Writer"], "language": "cy", "year": 2019})
        self.assertEqual(said["text"].split(), ["One", "First", "line", "Last", "Contents"])
        self.assertIn("Publisher: No Press", said["imprint"])

    def test_a_locked_book_still_says_what_it_is(self):
        said = worker.extract_epub(self.book(plain(), extra=LOCKED))
        self.assertEqual((said["title"], said["authors"], said["text"]), ("A Made-up Book", ["A. Writer"], ""))


@unittest.skipUnless(os.name == "nt", "the limits are those of Windows")
class JobTests(unittest.TestCase):
    def test_only_a_print_has_a_limit_for_its_memory(self):
        with mock.patch.object(ocr_engine, "MOST_MEMORY", 2 ** 27):
            for is_print in (True, False):
                with self.subTest(is_print=is_print):
                    child = subprocess.Popen(
                        [sys.executable, "-c", "input(); bytearray(2 ** 28); print('taken')"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, creationflags=ocr_engine.hidden())
                    self.addCleanup(ocr_engine.close_job, ocr_engine.end_with_this_process(child, stay_low=is_print))
                    self.assertEqual(child.communicate(b"\n")[0].split(), [] if is_print else [b"taken"])


@unittest.skipUnless(CHROME, "no browser is installed")
class PrintTests(Books):
    def printed(self, files, **more):
        from pypdf import PdfReader

        source, target = self.book(files, **more), self.folder / f"{uuid.uuid4()}.pdf"
        self.shares: list[float] = []
        made = epub_print.make(source, target, self.shares.append)
        self.assertEqual(made["size"], target.stat().st_size)
        reader = PdfReader(io.BytesIO(target.read_bytes()))
        self.assertEqual(made["pages"], len(reader.pages))
        return reader

    def words(self, reader, number: int) -> str:
        return " ".join(reader.pages[number].extract_text().split())

    def shape(self, reader, number: int) -> tuple[int, int]:
        box = reader.pages[number].mediabox
        return round(box.width), round(box.height)

    def test_links_and_contents_lead_to_the_right_pages(self):
        long = f"<p>{TEXT * 5}</p>" * 14
        files = {
            "one.xhtml": page(f"<h1>First</h1><p><a href='two.xhtml#deep'>deep</a> <a href='#low'>low</a> <a href='https://made-up.example/x'>far</a> <a href='note.xhtml#n'>1</a> <a href='gone.xhtml'>gone</a></p>{long}<h2 id='low'>Low</h2><p>end</p>"),
            "two.xhtml": page(f"<h1>Second</h1>{long}<h2 id='deep'>Deep</h2><p>here</p>"),
            "note.xhtml": page("<p id='n'>The only note.</p>"),
        }
        reader = self.printed(files, aside=("note.xhtml",), contents=[Line("First", "one.xhtml", (Line("Low", "one.xhtml#low"),)), Line("Second", "two.xhtml", (Line("Deep", "two.xhtml#deep"),))])
        page_of = {name: next(n for n in range(len(reader.pages)) if name in self.words(reader, n)) for name in ("First", "Low", "Second", "Deep", "The only note.")}
        self.assertEqual(sorted(page_of.values()), list(page_of.values()))
        self.assertEqual(len(set(page_of.values())), 5)
        numbers = {reader.pages[n].indirect_reference.idnum: n for n in range(len(reader.pages))}
        links = [entry.get_object() for entry in reader.pages[0]["/Annots"]]
        self.assertEqual([numbers[entry["/Dest"][0].idnum] for entry in links if "/Dest" in entry], [page_of["Deep"], page_of["Low"], page_of["The only note."]])
        self.assertEqual([entry["/A"]["/URI"] for entry in links if "/A" in entry], ["https://made-up.example/x"])
        first, below, second, beneath = reader.outline
        self.assertEqual([(line.title, reader.get_destination_page_number(line)) for line in (first, *below, second, *beneath)], [("First", 0), ("Low", page_of["Low"]), ("Second", page_of["Second"]), ("Deep", page_of["Deep"])])
        self.assertEqual(self.shares, sorted(self.shares))
        self.assertNotIn("/ViewerPreferences", reader.trailer["/Root"])

    def test_scripts_do_not_run_and_nothing_is_fetched_from_outside(self):
        hits = []

        class Outside(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_error(404)

            def log_message(self, *_):
                pass

        outside = ThreadingHTTPServer(("127.0.0.1", 0), Outside)
        threading.Thread(target=outside.serve_forever, daemon=True).start()
        self.addCleanup(outside.server_close)
        self.addCleanup(outside.shutdown)
        far = f"http://127.0.0.1:{outside.server_address[1]}"
        body = (
            f"<p id='a'>quiet</p><script src='s.js'></script><script>document.getElementById('a').textContent = 'loud'</script><img src='{far}/p.png' alt='' onerror=\"document.getElementById('a').textContent='loud'\"/>"
            f"<iframe src='{far}/frame'></iframe><object data='{far}/object'></object><link rel='stylesheet' href='{far}/s.css'/><meta http-equiv='refresh' content='0;url={far}/away'/>")
        reader = self.printed({"a.xhtml": page(body, head=f"<style>@import url('{far}/i.css'); @font-face {{ font-family: far; src: url('{far}/f.woff') }} p {{ font-family: far }}</style>"), "s.js": "document.getElementById('a').textContent = 'loud'"})
        self.assertIn("quiet", self.words(reader, 0))
        self.assertEqual(hits, [])

    def test_the_cover_is_shown_once_and_fills_its_page(self):
        cover, plate = png(600, 900), png(300, 300, (200, 60, 60))
        alone, chapter = page("<div><img src='cover.png' alt=''/></div>"), page(f"<p>{TEXT}</p>")
        for name, files, more, expected in (
            ("in no page", {"a.xhtml": chapter}, {}, 2),
            ("as the first page", {"c.xhtml": alone, "a.xhtml": chapter}, {}, 2),
            ("twice", {"c.xhtml": alone, "d.xhtml": alone, "a.xhtml": chapter}, {}, 2),
            ("outside the order", {"c.xhtml": alone, "a.xhtml": chapter}, {"aside": ("c.xhtml",)}, 2),
            ("above a line", {"c.xhtml": page("<img src='cover.png' alt=''/><p>Made for a reader</p>"), "a.xhtml": chapter}, {}, 3),
            ("after a small mark", {"m.xhtml": page("<img src='mark.png' alt='' style='width: 20%'/>"), "a.xhtml": chapter}, {}, 3),
        ):
            with self.subTest(name=name):
                reader = self.printed({**files, "cover.png": cover, "mark.png": plate}, cover="cover.png", **more)
                self.assertEqual(len(reader.pages), expected)
                self.assertEqual(self.shape(reader, 0), (432, 648))
                self.assertEqual(self.words(reader, 0), "")
                self.assertEqual([len(reader.pages[n].images) for n in range(expected)].count(0), expected - (2 if "mark" in name else 1))

    def test_pages_of_a_picture_book_take_the_shape_of_the_pictures(self):
        files = {f"p{n}.xhtml": page(f"<img src='i{n}.png' alt=''/>") for n in range(6)} | {f"i{n}.png": png(800, 600, (n * 40, 90, 90)) for n in range(6)}
        reader = self.printed(files)
        self.assertEqual({self.shape(reader, n) for n in range(6)}, {(432, 324)})

    def test_fixed_pages_have_the_size_that_the_book_states_or_shows(self):
        drawn = '<div style="position:absolute;left:0;top:0;width:900px;height:600px;background:#dde">Page</div>'
        for name, head, metas, expected in (
            ("on the page", '<meta name="viewport" content="width=800, height=1000"/>', "", (600, 750)),
            ("in the package", "", '<meta name="original-resolution" content="400x800"/>', (300, 600)),
            ("without a size", "", '<meta name="original-resolution" content="0x0"/>', (675, 450)),
            ("nowhere", "", "", (675, 450)),
        ):
            with self.subTest(name=name):
                reader = self.printed({f"p{n}.xhtml": page(drawn, head=head) for n in range(3)}, metas=FIXED + metas)
                self.assertEqual([self.shape(reader, n) for n in range(len(reader.pages))], [expected] * 3)

    def test_a_book_that_is_read_from_the_right(self):
        reader = self.printed({"a.xhtml": page("<p>縦書きの本文です。</p>" * 60, head="<style>html { writing-mode: vertical-rl }</style>")}, language="ja", direction="rtl")
        self.assertEqual(reader.trailer["/Root"]["/ViewerPreferences"]["/Direction"], "/R2L")
        self.assertGreater(len(reader.pages), 1)

    def test_a_wide_table_does_not_shrink_the_type_of_its_chapter(self):
        wide = "<table>" + "".join(f"<td>column {n}</td>" for n in range(24)) + "</table>"
        sizes = []
        for more in ("", wide):
            seen = []
            self.printed({"a.xhtml": page(f"<p>Measured {TEXT}</p>{more}")}).pages[0].extract_text(visitor_text=lambda text, cm, tm, font, size: seen.append(size * tm[3] * cm[3]) if "Measured" in text else None)
            sizes.append(abs(seen[0]))
        self.assertAlmostEqual(*sizes, places=2)

    def colours(self, reader, number: int) -> set[bytes]:
        return set(re.findall(rb"([\d.]+ [\d.]+ [\d.]+) rg", reader.pages[number].get_contents().get_data()))

    def test_links_have_the_colour_of_the_text_around_them(self):
        blue = "<style>.blue { color: #00f; text-decoration: underline }</style>"
        bodies = {
            "a note number": "<p>Words<span class='blue'><sup><a href='#n'>1</a></sup></span></p><p id='n'>The note.</p>",
            "a link in blue words": "<p>Words <span class='blue'>and more <a href='#n'>1</a></span></p><p id='n'>The note.</p>",
            "a blue heading": "<h2 class='blue'><a href='#n'>One</a></h2><p id='n'>The note.</p>",
        }
        reader = self.printed({f"c{n}.xhtml": page(body, head=blue) for n, body in enumerate(bodies.values())})
        self.assertEqual({name: b"0 0 1" in self.colours(reader, n) for n, name in enumerate(bodies)}, {"a note number": False, "a link in blue words": True, "a blue heading": True})

    def test_a_floating_picture_leaves_nothing_on_the_page_before(self):
        beside = "<div><img src='p.png' alt='' style='float: left; height: 200px; margin: -20px 8px 8px 0'/><p>beside</p></div>"
        reader = self.printed({"a.xhtml": page(f"<div style='height: 620px'>above</div>{beside}"), "p.png": png(100, 200)})
        self.assertEqual([len(page.images) for page in reader.pages], [0, 1])

    def test_a_page_with_only_a_drawing_stays_and_a_blank_one_goes(self):
        new = "<div style='break-before: page; height: 1in'>"
        lines = "<svg xmlns='http://www.w3.org/2000/svg' width='90' height='90'><path d='M9 9L80 80' stroke='black'/></svg>"
        shape = "<svg xmlns='http://www.w3.org/2000/svg' width='90' height='90'><path d='M9 9L80 80L9 80z'/></svg>"
        self.assertEqual(len(self.printed({"a.xhtml": page(f"<p>{TEXT}</p>{new}</div>{new}{lines}</div>{new}</div>{new}{shape}</div>")}).pages), 3)

    def test_one_bad_file_does_not_end_the_book(self):
        words = lambda name: f"<p>{name} {TEXT}</p>"
        files = {
            "a.xhtml": page(words("Alpha") + "<p><a href='http://[email&#160;protected]/x'>write</a><img src='http://[x]/a.png' alt=''/><img src='p.png' alt=''/></p>"),
            "empty.xhtml": "", "b.xhtml": f"<html xmlns='{epub_source.XHTML}'><body epub:type='chapter'>{words('Beta')}</body></html>",
            "c.xhtml": page("<div><img src='100%.png' alt=''/></div>"), "d.xhtml": page("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 9 9'><image href='http://[x]/a.png'/></svg>"),
            "e.xhtml": page(words("Gamma")).encode("utf-16")[:-1], "p.png": png(9, 9), "100%.png": png(300, 300, (200, 60, 60)),
        }
        path, target = self.folder / "bad.epub", self.folder / "bad.pdf"
        path.write_bytes(with_false_entry(epub(files, extra={"META-INF/encryption.xml": b""}), "OPS/p.png", checksum=1))
        epub_print.make(path, target, lambda share: None)
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(target.read_bytes()))
        whole = " ".join(self.words(reader, number) for number in range(len(reader.pages)))
        self.assertEqual([name for name in ("Alpha", "Beta", "Gamma") if name in whole], ["Alpha", "Beta", "Gamma"])
        self.assertEqual(sum(len(page.images) for page in reader.pages), 2)

    def test_a_print_that_grows_too_large_is_stopped(self):
        book = self.book(plain(4))
        with mock.patch.multiple(epub_print, LEAST_ROOM=0, ROOM_FOR_EACH_BYTE=500):
            self.assertGreaterEqual(epub_print.make(book, self.folder / "a.pdf", lambda share: None)["pages"], 4)
        (self.folder / "a.pdf").unlink()
        with mock.patch.multiple(epub_print, LEAST_ROOM=20_000, ROOM_FOR_EACH_BYTE=0), mock.patch.object(tempfile, "tempdir", str(self.folder)):
            with self.assertRaisesRegex(epub_source.Unreadable, "too much space"):
                epub_print.make(book, self.folder / "a.pdf", lambda share: None)
        self.assertEqual([path.name for path in self.folder.iterdir()], [book.name])

    def test_the_pages_of_a_print_lie_together_in_the_file(self):
        reader = self.printed({f"c{n}.xhtml": page(f"<p>{TEXT}</p><img src='p{n}.png' alt=''/>") for n in range(5)} | {f"p{n}.png": png(90 + n, 90) for n in range(5)})
        places = [reader.xref[0][page.indirect_reference.idnum] for page in reader.pages]
        self.assertEqual(places, sorted(places))
        self.assertLess(places[-1] - places[0], 5 * 500)

    def look(self, book: Path, **changes) -> dict:
        engine = Path(tempfile.mkdtemp(dir=self.folder))
        for name, text in {**ENGINE, **changes}.items():
            (engine / name).parent.mkdir(parents=True, exist_ok=True)
            if text:
                (engine / name).write_text(text, encoding="utf-8")
        return epub_print.look(book, engine)

    def test_a_change_of_the_engine_marks_no_book(self):
        story = ENGINE["js/type/epub.js"]
        good, hard = (self.book({"c1.xhtml": page(f"<p>{words}</p>")}, packing=zipfile.ZIP_STORED) for words in ("possible", "impossible"))
        self.assertEqual(self.look(good), {"needed": False, "reason": None})
        self.assertEqual(self.look(hard), {"needed": True, "reason": "the engine cannot set it"})
        for name, changes in (
            ("another name", {"js/type/epub.js": story.replace("readEpub", "openEpub")}),
            ("a file has moved", {"assets/type/scenes.txt": ""}),
            ("an answer without rights", {"js/type/epub.js": story.replace("rights: [], ", "")}),
            ("other names of pictures", {"js/type/epub.js": story.replace("OPS/", "")}),
            ("no book can be read", {"js/type/epub.js": story.replace("impossible", "")}),
        ):
            with self.subTest(name=name), self.assertRaises(closed_browser.NoBrowser):
                self.look(good, **changes)
        with self.assertRaises(closed_browser.Trouble) as caught:
            self.look(hard, **{"js/type/epub.js": story.replace("throw new Error('made up')", "return { blocks: [] }")})
        self.assertNotIsInstance(caught.exception, closed_browser.NoBrowser)

    def test_a_failure_ends_the_work_at_once_and_has_a_name(self):
        def answer(address):
            raise MemoryError

        for name, work in (("a page has crashed", lambda tab: tab.ask("Page.crash", 60)), ("MemoryError", lambda tab: tab.visit(epub_print.BOOK, 60))):
            with self.subTest(name=name), mock.patch.object(closed_browser, "END_SECONDS", 90):
                started = time.monotonic()
                with closed_browser.Browser(CHROME) as browser, self.assertRaisesRegex(closed_browser.Trouble, name):
                    work(browser.tab(answer))
                self.assertLess(time.monotonic() - started, 45)

    def test_a_script_cannot_call_out(self):
        call = """async (port) => {
          const frame = document.body.appendChild(document.createElement('iframe'))
          for (const { RTCPeerConnection: Call } of [window, frame.contentWindow]) {
            if (!Call) continue
            const call = new Call({ iceServers: [{ urls: `stun:127.0.0.1:${port}` }] })
            call.createDataChannel('made up')
            await call.setLocalDescription(await call.createOffer())
          }
          await new Promise((done) => setTimeout(done, 700))
        }"""
        rules = closed_browser.Answer("text/html", b"<!doctype html><body>", epub_print.ENGINE_RULES)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ear:
            ear.bind(("127.0.0.1", 0))
            ear.settimeout(0.3)
            for barrier, nothing in (("SETTINGS", {}), ("NO_CALLS", "")):
                with self.subTest(without=barrier), mock.patch.object(closed_browser, barrier, nothing), closed_browser.Browser(CHROME) as browser:
                    tab = browser.tab(lambda address: rules, scripts=True)
                    tab.visit(epub_print.ENGINE, 20)
                    tab.run(call, ear.getsockname()[1])
                    with self.assertRaises(TimeoutError):
                        ear.recvfrom(2048)

    def test_the_child_process_answers_in_lines(self):
        lines = []
        with mock.patch.object(sys, "stdout", mock.Mock(write=lines.append)):
            epub_print.main("make", str(self.book(plain())), str(self.folder / "a.pdf"))
            epub_print.main("look", str(self.book({**plain(), "x.xhtml": page(MATH * 3)})), "")
            (self.folder / "no.epub").write_bytes(b"no")
            epub_print.main("look", str(self.folder / "no.epub"), "")
            with mock.patch.object(closed_browser, "program", return_value=str(self.folder / "none.exe")):
                epub_print.main("make", str(self.book(plain())), str(self.folder / "b.pdf"))
        said = [json.loads(line) for line in lines]
        self.assertEqual([next(iter(one)) for one in said], ["share", "share", "done", "done", "unreadable", "later"])
        self.assertEqual(said[3]["done"], {"needed": True, "reason": "formulas"})


class FakePress:
    def __init__(self, folder: Path):
        self.data = folder
        self.folder = folder / original_pages.FOLDER
        self.folder.mkdir(parents=True, exist_ok=True)
        self.looks = {"done": {"needed": False, "reason": None}}
        self.prints = {"done": {"pages": 12, "size": 7, "right_to_left": False}}
        self.calls: list[str] = []

    def look(self, source):
        return self.answer("look", source, self.looks)

    def make(self, source, target, tell):
        tell(0.5)
        answer = self.answer("make", source, self.prints)
        target.write_bytes(b"%PDF-1.")
        return answer

    def answer(self, task, source, said):
        self.calls.append(f"{task} {source.parent.name[:8]}")
        if isinstance(said, Exception):
            raise said
        return said

    def interrupt(self):
        pass


class Library(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        for table in ("original_pages", "item_files", "items", "sessions"):
            self.conn.execute(f"DELETE FROM {table}")
        for number in (MEMBER, OTHER):
            self.conn.execute("INSERT OR IGNORE INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,'Member','x','member','active')", (number, f"member{number}", f"m{number}@example.invalid"))
        self.conn.commit()
        self.addCleanup(self.conn.close)
        shutil.rmtree(server.DATA_DIR / original_pages.FOLDER, ignore_errors=True)
        self.requests = 0
        self.press = FakePress(server.DATA_DIR)
        self.lane = pages_lane.Lane(self.press)
        self.lane.halt.set()
        on = mock.patch.object(original_pages, "is_on", return_value=True)
        self.on = on.start()
        self.addCleanup(on.stop)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        loud = contextlib.redirect_stderr(io.StringIO())
        loud.__enter__()
        self.addCleanup(loud.__exit__, None, None, None)

    def add(self, data=None, owner=MEMBER, extension="epub", visibility="private", at="2026-01-01T00:00:00.000Z"):
        item = str(uuid.uuid4())
        data = data or item.encode()
        key = f"uploads/{item}/original.{extension}"
        (server.VAULT / key).parent.mkdir(parents=True)
        (server.VAULT / key).write_bytes(data)
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,visibility,created_at) VALUES(?,?,'book','Made up',?,?)", (item, owner, visibility, at))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'made up.epub',?,'application/epub+zip',?,?,?)",
            (str(uuid.uuid4()), item, key, extension, len(data), hashlib.sha256(data).hexdigest(), at))
        self.conn.commit()
        return item

    def sha(self, item):
        return self.conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (item,)).fetchone()[0]

    def row(self, item):
        return self.conn.execute("SELECT * FROM original_pages WHERE sha256=?", (self.sha(item),)).fetchone()

    def state(self, item):
        return original_pages.state(self.conn, server.DATA_DIR, self.sha(item))

    def want(self, item, ask=False, member=MEMBER):
        self.requests += 1
        original_pages.want(self.conn, server.DATA_DIR, self.sha(item), member, ask, server.moment(self.requests - 1000))

    def pdf(self, item):
        return original_pages.file_of(server.DATA_DIR, self.sha(item))

    def make_due(self):
        self.conn.execute("UPDATE original_pages SET available_at='2000-01-01T00:00:00.000Z' WHERE status='queued'")
        self.conn.commit()

    def work(self, most=50):
        pages_lane.fill(self.conn)
        done = 0
        while done < most and self.lane.step(self.conn):
            done += 1
        return done


class LaneTests(Library):
    def test_every_epub_is_looked_at_once(self):
        first, copy, other = self.add(b"same"), self.add(b"same", OTHER), self.add(extension="pdf")
        self.assertEqual(self.state(first), {"state": "unknown"})
        self.assertEqual(self.work(), 1)
        self.assertEqual(self.work(), 0)
        self.assertEqual([self.state(item)["state"] for item in (first, copy)], ["text", "text"])
        self.assertIsNone(self.row(other))

    def test_a_designed_book_is_printed_without_being_asked(self):
        item = self.add()
        self.press.looks = {"done": {"needed": True, "reason": "formulas"}}
        self.assertEqual(self.work(), 2)
        self.assertEqual(self.state(item), {"state": "ready", "size": 7, "pages": 12, "rightToLeft": False})
        self.assertEqual([path.name for path in self.press.folder.iterdir()], [self.pdf(item).name])
        self.assertEqual((self.row(item)["reason"], self.row(item)["wanted_at"]), ("formulas", None))

    def test_the_share_of_the_print_is_told_while_it_goes_on(self):
        item, seen = self.add(), []
        self.press.looks = {"done": {"needed": True, "reason": "formulas"}}
        real = self.press.make

        def make(source, target, tell):
            tell(0.25)
            seen.append(self.state(item))
            return real(source, target, tell)

        self.press.make = make
        with mock.patch.object(pages_lane.time, "monotonic", side_effect=range(0, 10_000, 5)):
            self.work()
        self.assertEqual(seen, [{"state": "coming", "share": 0.25}])

    def test_a_member_who_waits_comes_first_and_the_newest_book_next(self):
        old, new, waited = self.add(at="2026-01-01T00:00:00.000Z"), self.add(at="2026-03-01T00:00:00.000Z"), self.add(at="2025-01-01T00:00:00.000Z")
        pages_lane.fill(self.conn)
        self.want(waited)
        self.work()
        self.assertEqual(self.press.calls, [f"look {item[:8]}" for item in (waited, new, old)])

    def test_members_who_wait_take_turns(self):
        mine, theirs = [self.add() for _ in range(3)], self.add(owner=OTHER)
        pages_lane.fill(self.conn)
        for item in mine:
            self.want(item)
        self.want(theirs, member=OTHER)
        self.assertEqual(self.work(), 4)
        self.assertEqual(self.press.calls.index(f"look {theirs[:8]}"), 1)

    def test_a_request_does_not_take_the_place_of_an_earlier_one(self):
        shared, theirs = self.add(visibility="public"), self.add(owner=OTHER)
        pages_lane.fill(self.conn)
        self.want(shared, member=OTHER)
        self.want(shared, member=MEMBER)
        self.want(theirs, member=OTHER)
        self.assertEqual([self.row(item)["wanted_by"] for item in (shared, theirs)], [OTHER, OTHER])
        self.work()
        self.assertEqual(self.press.calls, [f"look {shared[:8]}", f"look {theirs[:8]}"])

    def test_any_epub_can_be_asked_for_its_pages(self):
        looked, new = self.add(), self.add()
        self.conn.execute("DELETE FROM original_pages")
        self.want(looked)
        self.lane.step(self.conn)
        self.assertEqual(self.state(looked), {"state": "text"})
        for item in (looked, new):
            self.want(item, ask=True)
            self.assertEqual(self.state(item), {"state": "coming", "share": 0})
        self.work()
        self.assertEqual([self.state(item)["state"] for item in (looked, new)], ["ready", "ready"])
        self.assertEqual([self.row(item)["needed"] for item in (looked, new)], [0, 0])

    def test_a_book_that_is_asked_for_during_the_look_is_printed(self):
        item = self.add()

        def look(source):
            self.want(item, ask=True)
            return {"done": {"needed": False, "reason": None}}

        self.press.look = look
        self.assertEqual(self.work(), 2)
        self.assertEqual(self.state(item)["state"], "ready")

    def test_three_failures_are_the_end_until_somebody_asks_again(self):
        item = self.add()
        self.press.looks = {"done": {"needed": True, "reason": "formulas"}}
        self.press.prints = RuntimeError("made up")
        self.assertEqual(self.work(), 2)
        self.assertEqual(self.state(item)["state"], "coming")
        for _ in range(2):
            self.make_due()
            self.assertEqual(self.work(), 1)
        self.assertEqual(self.state(item), {"state": "failed"})
        self.assertIn("made up", self.row(item)["last_error"])
        self.press.prints = {"done": {"pages": 3, "size": 7, "right_to_left": True}}
        self.want(item, ask=True)
        self.work()
        self.assertEqual(self.state(item), {"state": "ready", "size": 7, "pages": 3, "rightToLeft": True})

    def test_an_unreadable_book_is_not_tried_again(self):
        item = self.add()
        self.press.looks = {"unreadable": "the file is locked"}
        self.assertEqual(self.work(), 1)
        self.make_due()
        self.assertEqual((self.work(), self.state(item)), (0, {"state": "text"}))

    def test_without_a_browser_or_an_engine_every_book_waits_without_a_failure(self):
        first, second = self.add(), self.add()
        self.press.looks = pages_lane.Later("the browser did not start")
        self.assertEqual(self.work(), 1)
        for item in (first, second):
            self.assertEqual((self.row(item)["status"], self.row(item)["attempts"]), ("queued", 0))
        for _ in range(4):
            self.make_due()
            self.lane.step(self.conn)
        self.assertEqual([self.state(item)["state"] for item in (first, second)], ["text", "text"])
        self.press.looks = {"done": {"needed": False, "reason": None}}
        self.make_due()
        self.assertEqual((self.work(), self.lane.pauses), (2, 0))

    def test_a_missing_file_is_looked_for_later(self):
        item = self.add()
        shutil.rmtree(server.UPLOADS / item)
        self.assertEqual(self.work(), 1)
        self.assertEqual((self.row(item)["status"], self.row(item)["attempts"], self.press.calls), ("queued", 0, []))

    def test_a_stopped_worker_counts_as_an_attempt_and_goes_on(self):
        item = self.add()
        pages_lane.fill(self.conn)
        pages_lane.claim(self.conn)
        with mock.patch.object(pages_lane, "Press", return_value=self.press):
            pages_lane.make_lane()
        self.assertEqual((self.row(item)["status"], self.row(item)["attempts"]), ("queued", 1))

    def test_a_locked_database_costs_no_print(self):
        item = self.add()
        pages_lane.fill(self.conn)
        self.want(item, ask=True)
        self.conn.execute("PRAGMA busy_timeout=0")
        other = server.db()
        self.addCleanup(other.close)

        def make(source, target, tell):
            other.execute("BEGIN IMMEDIATE")
            tell(0.5)
            other.rollback()
            tell(0.75)
            target.write_bytes(b"%PDF-1.")
            return self.press.prints

        self.press.make = make
        with mock.patch.object(pages_lane.time, "monotonic", side_effect=range(0, 10_000, 5)):
            self.work()
        self.assertEqual((self.state(item)["state"], self.row(item)["attempts"]), ("ready", 1))

    def test_work_that_could_not_be_written_down_is_done_again(self):
        item = self.add()
        pages_lane.fill(self.conn)
        pages_lane.claim(self.conn)
        self.lane.keep_up(self.conn)
        self.assertEqual((self.row(item)["status"], self.row(item)["attempts"]), ("queued", 1))
        self.make_due()
        self.work()
        self.assertEqual(self.state(item), {"state": "text"})

    def test_a_book_in_the_trash_waits_and_a_deleted_one_leaves_nothing(self):
        item, copy = self.add(b"same"), self.add(b"same", OTHER)
        trash = self.add()
        self.conn.execute("UPDATE items SET deleted_at='2026-01-01T00:00:00.000Z' WHERE id=?", (trash,))
        self.conn.commit()
        self.press.looks = {"done": {"needed": True, "reason": "formulas"}}
        self.assertEqual(self.work(), 2)
        self.assertIsNone(self.row(trash))
        sha, pdf = self.sha(item), self.pdf(item)
        for last, one in enumerate((item, copy)):
            self.conn.execute("DELETE FROM items WHERE id=?", (one,))
            self.conn.commit()
            original_pages.forget(self.conn, server.DATA_DIR, sha)
            self.assertEqual(pdf.exists(), not last)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM original_pages").fetchone()[0], 0)

    def test_the_folder_and_the_list_agree_after_a_sweep(self):
        kept, lost = self.add(), self.add()
        self.press.looks = {"done": {"needed": True, "reason": "formulas"}}
        self.work()
        self.pdf(lost).unlink()
        self.assertEqual(self.state(lost)["state"], "failed")
        strays = [self.press.folder / name for name in ("0" * 64 + ".pdf", "1" * 64 + ".part")]
        for stray in strays:
            stray.write_bytes(b"x")
        pages_lane.sweep(self.conn, self.press.folder)
        self.assertEqual([stray.exists() for stray in strays], [False, False])
        self.assertEqual([self.state(item)["state"] for item in (kept, lost)], ["ready", "coming"])
        self.work()
        self.assertEqual(self.state(lost)["state"], "ready")

    def test_what_the_page_learns_about_a_file(self):
        item = self.add()
        told = lambda: server.item_from_row(self.conn, self.conn.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone())["file"]["designed"]
        self.assertIsNone(told())
        self.press.looks = {"done": {"needed": True, "reason": "formulas"}}
        self.work(1)
        self.assertIs(told(), True)
        self.work()
        self.on.return_value = False
        self.assertIs(told(), True)
        self.conn.execute("UPDATE original_pages SET status='failed'")
        self.assertIs(told(), False)
        self.conn.execute("DELETE FROM original_pages")
        self.assertIs(told(), False)
        self.assertEqual(self.state(item), {"state": "off"})


class RouteTests(Library):
    def setUp(self):
        super().setUp()
        self.tokens = {number: server.make_session(self.conn, number) for number in (MEMBER, OTHER)}
        self.conn.commit()
        self.site = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        log = mock.patch.object(server.Handler, "log_message")
        log.start()
        self.addCleanup(log.stop)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)

    def ask(self, method, path, member=MEMBER, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.site.server_address[1], timeout=20)
        cookie = f"babel_csrf={TOKEN}" + (f"; babel_session={self.tokens[member]}" if member else "")
        connection.request(method, f"/api/v2/items/{path}", None if body is None else json.dumps(body), {"X-CSRF-Token": TOKEN, "Cookie": cookie, **headers})
        answer = connection.getresponse()
        data = answer.read()
        connection.close()
        return answer.status, json.loads(data) if data[:1] == b"{" else data, dict(answer.headers)

    def test_a_reader_asks_waits_and_gets_the_pages(self):
        item = self.add()
        self.assertEqual(self.ask("GET", f"{item}/pages")[:2], (200, {"state": "unknown"}))
        self.assertEqual(self.ask("GET", f"{item}/pages.pdf")[0], 404)
        self.assertEqual(self.ask("POST", f"{item}/pages", body={"ask": True})[:2], (200, {"state": "coming", "share": 0}))
        self.work()
        self.assertEqual(self.ask("GET", f"{item}/pages")[1]["state"], "ready")
        status, data, headers = self.ask("GET", f"{item}/pages.pdf")
        self.assertEqual((status, data, headers["Content-Type"], headers["Accept-Ranges"]), (200, b"%PDF-1.", "application/pdf", "bytes"))
        self.assertIn('inline; filename="made up.pdf"', headers["Content-Disposition"])
        status, data, headers = self.ask("GET", f"{item}/pages.pdf", Range="bytes=1-3")
        self.assertEqual((status, data, headers["Content-Range"]), (206, b"PDF", "bytes 1-3/7"))

    def test_the_download_stays_the_epub(self):
        item = self.add(b"the book itself")
        self.want(item, ask=True)
        self.work()
        self.assertEqual(self.ask("GET", f"{item}/download")[1], b"the book itself")
        used = self.conn.execute("SELECT SUM(size_bytes) FROM item_files").fetchone()[0]
        self.assertEqual(server.uploaded_bytes(self.conn, MEMBER), used)

    def test_only_who_may_see_the_book_may_see_its_pages(self):
        private, shared, other = self.add(), self.add(visibility="public"), self.add(extension="pdf")
        for item, member, expected in ((private, OTHER, 404), (shared, OTHER, 200), (private, None, 401), (other, MEMBER, 404), (str(uuid.uuid4()), MEMBER, 404)):
            for method, path in (("GET", "pages"), ("POST", "pages")):
                with self.subTest(member=member, method=method):
                    self.assertEqual(self.ask(method, f"{item}/{path}", member, {} if method == "POST" else None)[0], expected)
        self.assertEqual(self.ask("GET", f"{private}/pages.pdf", OTHER)[0], 404)
        self.assertEqual(self.ask("POST", f"{private}/pages.pdf", body={})[0], 404)

    def test_the_pages_go_when_the_item_is_deleted_for_good(self):
        item = self.add()
        self.want(item, ask=True)
        self.work()
        pdf = self.pdf(item)
        self.assertEqual(self.ask("DELETE", item)[0], 200)
        self.assertTrue(pdf.exists())
        self.assertEqual(self.ask("DELETE", f"{item}?permanent=1")[0], 200)
        self.assertFalse(pdf.exists())


class ReleaseTests(unittest.TestCase):
    def test_going_live_follows_every_file_of_the_print(self):
        wanted = {f"babel/{name}" for name in ("original_pages.py", "pages_lane.py", "epub_print.py", "epub_source.py", "closed_browser.py", "press/page.js", "press/story.js")}
        tree = {path.relative_to(ROOT).as_posix(): "blob" for folder in ("babel", "babel/press") for path in (ROOT / folder).iterdir() if path.is_file()}
        found, waiting = set(), ["babel/worker.py"]
        while waiting:
            name = waiting.pop()
            found.add(name)
            if name.endswith(".py"):
                waiting += go_live.loaded_names((ROOT / name).read_text(encoding="utf-8"), ("babel/", ""), tree) - found
        self.assertEqual(wanted - found, set())

    def test_the_feature_can_be_switched_off(self):
        for name in ("BABEL_ORIGINAL_PAGES", "BABEL_READER"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "0"}):
                self.assertFalse(original_pages.is_on.__wrapped__())
        with mock.patch.object(closed_browser, "program", return_value=None):
            self.assertFalse(original_pages.is_on.__wrapped__())


if __name__ == "__main__":
    unittest.main()
