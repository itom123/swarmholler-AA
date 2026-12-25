from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import uuid
import zipfile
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
import original_pages  # noqa: E402
import pages_lane  # noqa: E402
import server  # noqa: E402

from tools import go_live  # noqa: E402
from tools.made_up_books import Line, epub, page, png  # noqa: E402

server.init_db()
MEMBER, OTHER = 1, 2
TOKEN = "pages-csrf-token-1234567890"
TEXT = "The harbour kept its lanterns lit until the tide had turned and the last boat was home. "
MATH = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>a</mi><mi>b</mi></mfrac></math>'
FIXED = '<meta property="rendition:layout">pre-paginated</meta>'
CHROME = closed_browser.program()


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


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
        entry = lambda kind, name: (
            '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
            f'<EncryptionMethod Algorithm="{kind}"/><CipherData><CipherReference URI="{name}"/></CipherData></EncryptedData></encryption>')
        font = bytes(range(256)) * 8
        key = hashlib.sha1(b"urn:uuid:12345678-1234-4234-8234-123456789abc").digest()
        locked = bytes(value ^ key[n % 20] for n, value in enumerate(font[:1040])) + font[1040:]
        lock = {"META-INF/encryption.xml": entry("http://www.idpf.org/2008/embedding", "OPS/f.otf")}
        self.assertEqual(self.opened({**plain(), "f.otf": locked}, extra=lock).read("OPS/f.otf"), font)
        with self.assertRaisesRegex(epub_source.Unreadable, "locked"):
            self.opened(plain(), extra={"META-INF/encryption.xml": entry("http://www.w3.org/2001/04/xmlenc#aes128-cbc", "OPS/c1.xhtml")})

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

    def want(self, item, ask=False):
        original_pages.want(self.conn, server.DATA_DIR, self.sha(item), ask, server.now_iso())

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
