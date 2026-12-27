from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-covers-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import closed_browser  # noqa: E402
import cover_lane  # noqa: E402
import cover_make  # noqa: E402
import cover_sense  # noqa: E402
import covers  # noqa: E402
import ocr_render  # noqa: E402
import pages_lane  # noqa: E402
import server  # noqa: E402

from tools import go_live  # noqa: E402
from tools.made_up_books import epub, page, png  # noqa: E402

server.init_db()
MEMBER, OTHER = 8301, 8302
TOKEN = "covers-csrf-token-1234567890"
CHROME = closed_browser.program()
PICTURE = b"RIFF\0\0\0\0WEBPmade up"
MADE = {"width": 1000, "height": 1500, "tint": "1e3c78"}
WHITE, INK = (250, 250, 250), (20, 20, 20)


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def artwork(x, y):
    return (220, 180, 40) if 0.3 < x < 0.7 and 0.3 < y < 0.5 else (30 + int(90 * x), 40 + int(150 * y), 120)


def print_on(paper):
    return lambda x, y: INK if int(y * 60) % 5 == 0 else paper


class FakePage:
    def __init__(self, paint, size=(600, 900), text="", boxes=(), pixels=None):
        self.paint, self.size, self.text, self.boxes, self.pixels = paint, size, text, boxes, pixels

    def get_size(self):
        return self.size

    def get_textpage(self):
        return SimpleNamespace(count_chars=lambda: len(self.text), get_text_range=lambda: self.text)

    def get_objects(self, **_):
        return [SimpleNamespace(get_bounds=lambda box=box: box, get_px_size=lambda: self.pixels) for box in self.boxes]

    def render(self, scale, crop=(0, 0, 0, 0), **_):
        left, bottom, right, top = crop
        wide, high = self.size[0] - left - right, self.size[1] - bottom - top
        width, height = round(wide * scale), round(high * scale)
        data = bytes(value for y in range(height) for x in range(width) for value in self.paint((left + wide * (x + 0.5) / width) / self.size[0], (top + high * (y + 0.5) / height) / self.size[1]))
        return SimpleNamespace(buffer=data, width=width, height=height, stride=width * 3, n_channels=3)


WORDS = "\n".join(["the words of a page run on from line to line and say what a book has to say"] * 30)


def inside():
    return FakePage(print_on(WHITE), text=WORDS)


def shape_of(picture: bytes) -> tuple[int, int]:
    return struct.unpack_from(">II", picture, 16)


class PdfTests(unittest.TestCase):
    def setUp(self):
        quick = mock.patch.object(cover_make, "LONG_EDGE", 240)
        quick.start()
        self.addCleanup(quick.stop)

    def cover(self, *first, count=24, others=inside):
        return cover_make.cover_of([*first, *(others() for _ in range(count - len(first)))], 0)

    def test_a_first_page_with_artwork_is_the_cover_in_its_own_shape(self):
        for size, wanted in (((600, 900), (160, 240)), ((540, 900), (144, 240)), ((780, 900), (208, 240))):
            with self.subTest(size=size):
                self.assertEqual(shape_of(self.cover(FakePage(artwork, size), others=lambda: FakePage(print_on(WHITE), size, WORDS))), wanted)

    def test_a_page_of_text_or_nothing_is_no_cover(self):
        for name, first in (("text", inside()), ("nothing", FakePage(lambda x, y: WHITE)), ("a sheet of an archive", FakePage(print_on(WHITE), text=f"Source: a journal\nStable URL: https://example.invalid\n{WORDS}"))):
            with self.subTest(name=name), self.assertRaises(cover_make.NoCover):
                self.cover(first)

    def test_a_cover_on_the_second_page_must_be_certain(self):
        blank = FakePage(lambda x, y: WHITE)
        with mock.patch.object(cover_sense, "chance", side_effect=[0.2, 0.995]):
            self.assertEqual(cover_make.cover_page([blank, FakePage(artwork), *(inside() for _ in range(22))], 0), 1)
        for chances, second in (([0.2, 0.9], artwork), ([0.2, 0.995], print_on(WHITE))):
            with mock.patch.object(cover_sense, "chance", side_effect=chances), self.assertRaises(cover_make.NoCover):
                cover_make.cover_page([blank, FakePage(second), *(inside() for _ in range(22))], 0)

    def test_a_cover_is_not_drawn_larger_than_its_picture(self):
        small = FakePage(artwork, boxes=[(0, 0, 600, 900)], pixels=(100, 150))
        self.assertEqual(shape_of(self.cover(small)), (100, 150))


def rows_of(paint, width, height):
    return width, height, [bytes(value for x in range(width) for value in paint((x + 0.5) / width, (y + 0.5) / height)) for y in range(height)]


def boxed(left, top, right, bottom, around):
    return lambda x, y: artwork((x - left) / (right - left), (y - top) / (bottom - top)) if left <= x < right and top <= y < bottom else around


def strip(x, y):
    if y < 0.92:
        return artwork(x, y / 0.92)
    i, j = int((x - 0.1) / 0.8 * 48), int((y - 0.935) / 0.055 * 8)
    if not (0.1 <= x < 0.9 and 0.935 <= y < 0.99):
        return (0, 0, 0)
    cell = int(cover_sense.STRIP[j][i])
    return (min(255, cell * 28),) * 3


class FrameTests(unittest.TestCase):
    def near(self, box, wanted):
        for got, right in zip(box, wanted):
            self.assertAlmostEqual(got, right, delta=0.02)

    def test_a_cover_that_fills_the_page_stays_whole(self):
        self.assertEqual(cover_sense.frame(*rows_of(artwork, 200, 300), 0.66), (0, 0, 1, 1))
        self.assertEqual(cover_sense.frame(*rows_of(lambda x, y: INK if 0.3 < x < 0.7 and 0.2 < y < 0.24 else WHITE, 200, 300), 0.66), (0, 0, 1, 1))

    def test_paper_and_shadow_around_a_cover_are_cut_off(self):
        for wanted, around in (((0.1, 0.05, 0.9, 0.95), WHITE), ((0.12, 0, 1, 1), (4, 4, 4)), ((0.3, 0.3, 0.7, 0.7), (255, 255, 255))):
            with self.subTest(wanted=wanted):
                self.near(cover_sense.frame(*rows_of(boxed(*wanted, around), 200, 300), 0.66), wanted)

    def test_white_inside_a_black_edge_is_part_of_the_cover(self):
        def cover(x, y):
            return (0, 0, 0) if x < 0.05 or x > 0.95 else INK if 0.3 < x < 0.6 and 0.4 < y < 0.45 else WHITE

        self.near(cover_sense.frame(*rows_of(cover, 200, 300), 0.66), (0.05, 0, 0.95, 1))

    def test_a_scan_of_front_and_back_shows_the_front(self):
        def scan(x, y):
            return (90, 20, 30) if x < 0.48 else (30, 30, 30) if x < 0.52 else artwork((x - 0.52) / 0.48, y)

        self.near(cover_sense.frame(*rows_of(scan, 420, 300), 0.66), (0.529, 0, 1, 1))
        self.near(cover_sense.frame(*rows_of(lambda x, y: artwork(x * 2, y) if x < 0.5 else (40, 40, 44), 420, 300), 0.66), (0, 0, 0.471, 1))
        self.assertEqual(cover_sense.frame(*rows_of(artwork, 420, 300), 1.4), (0, 0, 1, 1))

    def test_the_strip_of_a_digital_edition_is_cut_off(self):
        width, height, rows = rows_of(strip, 320, 480)
        self.assertLess(cover_sense.frame(width, height, rows, 0.66).bottom, 0.94)
        self.assertGreater(cover_sense.frame(width, height, rows, 0.66).bottom, 0.86)


class ModelTests(unittest.TestCase):
    def test_the_model_and_the_signals_belong_together(self):
        found = {**cover_sense.seen(*rows_of(artwork, 40, 60)), **cover_sense.said(0, ""), **cover_sense.pictured(600, 900, [])}
        model = cover_sense.model()
        self.assertEqual(set(model["names"]), set(found))
        count = len(cover_sense.signals(found, [], 10))
        for signal, border, less, more, result in model["trees"]:
            self.assertEqual({len(part) for part in (signal, border, less, more, result)}, {len(signal)})
            self.assertLess(max(signal), count)
            self.assertTrue(all(at < less[at] < len(signal) and at < more[at] < len(signal) for at, name in enumerate(signal) if name >= 0))


def mobi(picture: bytes, place: int = 1) -> bytes:
    first = bytearray(16 + 232)
    first[16:20] = b"MOBI"
    for at, value in ((20, 232), (108, 2), (128, cover_make.MOBI_HAS_EXTH)):
        struct.pack_into(">I", first, at, value)
    first += b"EXTH" + struct.pack(">II", 24, 1) + struct.pack(">III", cover_make.MOBI_COVER, 12, place)
    records = [bytes(first), b"text", b"another picture", picture]
    head = bytearray(78)
    head[60:68] = b"BOOKMOBI"
    struct.pack_into(">H", head, 76, len(records))
    at, listed = 78 + 8 * len(records), b""
    for record in records:
        listed += struct.pack(">II", at, 0)
        at += len(record)
    return bytes(head) + listed + b"".join(records)


def fb2(picture: bytes, name: str = "front.png") -> bytes:
    return (
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><description><title-info>'
        f'<coverpage><image l:href="#front.png"/></coverpage></title-info></description><body/><binary id="{name}" content-type="image/png">'
        f'{base64.b64encode(picture).decode()}</binary></FictionBook>').encode()


class NamedCoverTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp(dir=_TMP)) / "book"
        self.picture, self.text = png(400, 600), page("<p>Words</p>")

    def found(self, extension, data):
        self.path.write_bytes(data)
        return cover_make.picture_in(self.path, extension)

    def test_the_cover_that_the_file_names_is_used_as_it_is(self):
        guide = '<reference type="cover" href="front.xhtml"/>'
        for name, extension, data in (
            ("declared", "epub", epub({"a.xhtml": self.text, "front.png": self.picture}, cover="front.png")),
            ("guide", "epub", epub({"front.xhtml": page('<img src="front.png" alt=""/>'), "front.png": self.picture, "a.xhtml": self.text}, metas=guide)),
            ("fb2", "fb2", fb2(self.picture)),
            ("mobi", "mobi", mobi(self.picture)),
            ("azw3", "azw3", mobi(self.picture)),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.found(extension, data), self.picture)

    def test_nothing_is_guessed(self):
        two = page('<img src="front.png" alt=""/><img src="other.png" alt=""/>')
        for name, extension, data in (
            ("a picture that is not named", "epub", epub({"a.xhtml": page('<img src="front.png" alt=""/>'), "front.png": self.picture})),
            ("two pictures", "epub", epub({"front.xhtml": two, "front.png": self.picture, "other.png": self.picture}, metas='<reference type="cover" href="front.xhtml"/>')),
            ("a damaged package", "epub", b"no"),
            ("a name without a picture", "fb2", fb2(self.picture, "other.png")),
            ("an empty file", "fb2", b""),
            ("no cover", "mobi", mobi(self.picture, cover_make.MOBI_NOTHING)),
            ("a place outside", "mobi", mobi(self.picture, 9)),
            ("a short file", "mobi", mobi(self.picture)[:90]),
            ("plain text", "txt", b"Words"),
        ):
            with self.subTest(name=name), self.assertRaises(cover_make.NoCover):
                self.found(extension, data)


@unittest.skipUnless(CHROME, "no browser is installed")
class DrawnTests(unittest.TestCase):
    def test_a_cover_keeps_its_shape_and_is_never_enlarged(self):
        for size, wanted, widths in (((400, 600), (400, 600), [160, 320, 640]), ((2000, 3000), (1067, 1600), [160, 320, 640, 1200]), ((150, 300), (150, 300), [160])):
            with self.subTest(size=size):
                said = cover_make.as_pictures(png(*size))
                self.assertEqual(((said["width"], said["height"]), [width for width, _ in said["pictures"]]), (wanted, widths))
                self.assertRegex(said["tint"], r"^[0-9a-f]{6}$")
                self.assertEqual({cover_make.kind_of(base64.b64decode(data)) for _, data in said["pictures"]}, {covers.MIME})

    def test_a_line_around_a_picture_is_cut_off_and_a_frame_is_not(self):
        def framed(left, top, right, bottom):
            edge, inner = bytes((12, 12, 10)), bytes((240, 236, 220))
            return ocr_render.png(500, 750, [b"".join(edge if x < left or y < top or x >= 500 - right or y >= 750 - bottom else inner for x in range(500)) for y in range(750)])

        for edges, wanted in (((1, 1, 1, 1), (498, 748)), ((0, 0, 0, 2), (500, 748)), ((3, 0, 1, 0), (496, 750)), ((9, 9, 9, 9), (500, 750)), ((0, 0, 0, 0), (500, 750))):
            with self.subTest(edges=edges):
                said = cover_make.as_pictures(framed(*edges))
                self.assertEqual((said["width"], said["height"]), wanted)

    def test_a_picture_that_cannot_be_a_cover_is_refused(self):
        for reason, picture in (
            ("too small", png(100, 150)), ("shape", png(900, 300)), ("cannot be drawn", b"\x89PNG\r\n\x1a\nbroken"), ("not a picture", b"<svg/>"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(cover_make.NoCover, reason):
                cover_make.as_pictures(picture)


class FakeMaker:
    def __init__(self, data: Path):
        self.data, self.folder = data, data / covers.FOLDER
        self.folder.mkdir(parents=True, exist_ok=True)
        self.answer = {"done": MADE}
        self.library = data
        self.calls: list[str] = []

    def pdf_library(self):
        return self.library

    def cover(self, source, extension, target):
        self.calls.append(source.parent.name)
        if isinstance(self.answer, Exception):
            raise self.answer
        if "done" in self.answer:
            for width in covers.WIDTHS:
                covers.part_of(target, width).write_bytes(PICTURE + str(width).encode())
        return self.answer

    def interrupt(self):
        pass


class Library(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("covers", "item_files", "items", "sessions"):
            self.conn.execute(f"DELETE FROM {table}")
        for number in (MEMBER, OTHER):
            self.conn.execute(
                "INSERT OR IGNORE INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,'Member','x','member','active')",
                (number, f"member{number}", f"m{number}@example.invalid"))
        self.conn.commit()
        shutil.rmtree(server.DATA_DIR / covers.FOLDER, ignore_errors=True)
        self.maker = FakeMaker(server.DATA_DIR)
        self.lane = cover_lane.Lane(self.maker)
        self.lane.halt.set()
        for quiet in (contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            quiet.__enter__()
            self.addCleanup(quiet.__exit__, None, None, None)

    def add(self, data=None, owner=MEMBER, extension="epub", visibility="private", at="2026-01-01T00:00:00.000Z"):
        item = str(uuid.uuid4())
        data = data or item.encode()
        key = f"uploads/{item}/original.{extension}"
        (server.VAULT / key).parent.mkdir(parents=True)
        (server.VAULT / key).write_bytes(data)
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,visibility,created_at) VALUES(?,?,'book','Made up',?,?)", (item, owner, visibility, at))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'made up',?,'application/x',?,?,?)",
            (str(uuid.uuid4()), item, key, extension, len(data), hashlib.sha256(data).hexdigest(), at))
        self.conn.commit()
        return item

    def sha(self, item):
        return self.conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (item,)).fetchone()[0]

    def row(self, item):
        return self.conn.execute("SELECT * FROM covers WHERE sha256=?", (self.sha(item),)).fetchone()

    def file(self, item, width=160):
        return covers.file_of(server.DATA_DIR, self.sha(item), width)

    def cover(self, item, made=MADE):
        return {**made, "version": f"{self.sha(item)[:10]}-{covers.RECIPE}"}

    def told(self, item):
        return server.item_from_row(self.conn, self.conn.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone())["file"]["cover"]

    def work(self):
        cover_lane.fill(self.conn)
        done = 0
        while done < 50 and self.lane.step(self.conn):
            done += 1
        return done

    def make_due(self):
        self.conn.execute("UPDATE covers SET available_at='2000-01-01T00:00:00.000Z'")
        self.conn.commit()


class LaneTests(Library):
    def test_books_of_the_library_and_new_books_get_a_cover_once_and_the_newest_first(self):
        old, new = self.add(b"same"), self.add(extension="pdf", at="2026-02-01T00:00:00.000Z")
        copy, text = self.add(b"same", OTHER), self.add(extension="txt")
        self.assertEqual((self.work(), self.work()), (2, 0))
        self.assertEqual(self.maker.calls[0], new)
        self.assertEqual([self.told(item) for item in (old, copy, new, text)], [*(self.cover(item) for item in (old, copy, new)), None])
        self.assertEqual({path.name for path in self.maker.folder.iterdir()}, {self.file(item, width).name for item in (old, new) for width in covers.WIDTHS})

    def test_a_book_without_a_reliable_cover_keeps_the_drawn_one(self):
        item = self.add()
        self.maker.answer = {"none": "the first page is plain paper"}
        self.assertEqual((self.work(), self.work()), (1, 0))
        self.assertEqual((self.row(item)["status"], self.told(item), self.file(item).exists()), ("none", None, False))

    def test_a_pdf_waits_for_its_reader_and_other_books_do_not(self):
        waits, goes = self.add(extension="pdf"), self.add()
        self.maker.library = None
        self.assertEqual(self.work(), 1)
        self.assertEqual([self.row(item)["status"] for item in (waits, goes)], ["queued", "made"])

    def test_three_failures_are_the_end(self):
        item = self.add()
        self.maker.answer = RuntimeError("made up")
        for _ in range(cover_lane.MAX_ATTEMPTS):
            self.assertEqual(self.work(), 1)
            self.make_due()
        self.assertEqual((self.work(), self.row(item)["status"], self.told(item)), (0, "failed", None))

    def test_a_missing_browser_or_file_costs_no_attempt(self):
        item = self.add()
        self.maker.answer = pages_lane.Later("the browser did not start")
        self.assertEqual((self.work(), self.row(item)["status"], self.row(item)["attempts"]), (1, "queued", 0))
        self.make_due()
        shutil.rmtree(server.UPLOADS / item)
        self.assertEqual((self.work(), self.row(item)["status"], self.row(item)["attempts"]), (1, "queued", 0))

    def test_the_folder_and_the_list_agree_after_a_sweep(self):
        kept, lost = self.add(), self.add()
        self.work()
        self.file(lost).unlink()
        stray = self.maker.folder / f"{'0' * 64}-160.webp"
        stray.write_bytes(PICTURE)
        cover_lane.sweep(self.conn, self.maker.folder)
        self.assertEqual((stray.exists(), self.row(kept)["status"], self.row(lost)["status"]), (False, "made", "queued"))
        self.work()
        self.assertTrue(self.file(lost).exists())

    def test_a_better_recipe_makes_each_cover_again_and_the_old_one_shows_until_then(self):
        item, new = self.add(), self.add()
        self.work()
        self.conn.execute("DELETE FROM covers WHERE sha256=?", (self.sha(new),))
        self.conn.commit()
        with mock.patch.object(covers, "RECIPE", covers.RECIPE + 1):
            self.assertIsNotNone(self.told(item))
            self.maker.calls.clear()
            self.assertEqual((self.work(), self.maker.calls), (2, [new, item]))
            self.assertEqual(self.told(item), self.cover(item))
            self.assertEqual(self.work(), 0)

    def test_a_cover_stays_while_and_after_a_better_recipe_fails(self):
        item = self.add()
        self.work()
        old = self.cover(item)
        self.maker.answer = RuntimeError("made up")
        with mock.patch.object(covers, "RECIPE", covers.RECIPE + 1):
            for _ in range(cover_lane.MAX_ATTEMPTS):
                self.assertEqual(self.told(item), old)
                self.assertEqual(self.work(), 1)
                cover_lane.sweep(self.conn, self.maker.folder)
                self.make_due()
            self.assertEqual((self.work(), self.told(item), self.file(item).exists()), (0, self.cover(item), True))

    def test_a_cover_goes_with_the_last_item(self):
        item, copy = self.add(b"same"), self.add(b"same", OTHER)
        self.work()
        sha, file = self.sha(item), self.file(item)
        for is_last, one in enumerate((item, copy)):
            self.conn.execute("DELETE FROM items WHERE id=?", (one,))
            self.conn.commit()
            covers.forget(self.conn, server.DATA_DIR, sha)
            self.assertEqual(file.exists(), not is_last)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM covers").fetchone()[0], 0)

    @unittest.skipUnless(CHROME, "no browser is installed")
    def test_the_worker_makes_a_cover_from_a_real_file(self):
        item = self.add(epub({"a.xhtml": page("<p>Words</p>"), "front.png": png(500, 800)}, cover="front.png"))
        plain = self.add(epub({"a.xhtml": page("<p>Words</p>")}))
        self.lane = cover_lane.Lane(cover_lane.Maker(server.DATA_DIR))
        with mock.patch.object(pages_lane, "FREE_DISK_BYTES", 0):
            self.assertEqual(self.work(), 2)
        self.assertEqual((self.told(item), self.row(plain)["status"]), ({"width": 500, "height": 800, "tint": self.told(item)["tint"], "version": self.cover(item)["version"]}, "none"))
        self.assertEqual(cover_make.kind_of(self.file(item).read_bytes()), covers.MIME)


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
        connection.request(method, f"/api/v2/{path}", body and json.dumps(body), {"Content-Type": "application/json", "X-CSRF-Token": TOKEN, "Cookie": cookie, **headers})
        answer = connection.getresponse()
        data = answer.read()
        connection.close()
        return answer.status, data, dict(answer.headers)

    def test_a_cover_has_the_access_rules_of_its_file(self):
        private, shared, without = self.add(), self.add(visibility="public"), self.add(extension="txt")
        self.work()
        for item, member in ((private, MEMBER), (private, OTHER), (private, None), (shared, OTHER), (shared, None), (str(uuid.uuid4()), MEMBER)):
            with self.subTest(member=member):
                status, data, _ = self.ask("GET", f"items/{item}/cover/320", member)
                self.assertEqual(status, self.ask("GET", f"items/{item}/download", member)[0])
                self.assertEqual(data == PICTURE + b"320", status == 200)
        for path in (f"items/{without}/cover/320", f"items/{shared}/cover/321", f"items/{shared}/cover"):
            self.assertEqual(self.ask("GET", path)[0], 404)

    def test_a_browser_keeps_a_cover_as_long_as_its_version_is_right(self):
        item = self.add(visibility="public")
        self.work()
        version = self.told(item)["version"]
        for path, kept in ((f"items/{item}/cover/160?v={version}", "private, max-age=31536000, immutable"), (f"items/{item}/cover/160?v=old", "private, no-cache"), (f"items/{item}/cover/160", "private, no-cache")):
            _, _, headers = self.ask("GET", path, OTHER)
            self.assertEqual((headers["Content-Type"], headers["Cache-Control"]), (covers.MIME, kept))
        known = {"If-None-Match": headers["ETag"]}
        self.assertEqual(self.ask("GET", f"items/{item}/cover/160", OTHER, **known)[:2], (304, b""))
        self.conn.execute("UPDATE items SET visibility='private' WHERE id=?", (item,))
        self.conn.commit()
        self.assertEqual(self.ask("GET", f"items/{item}/cover/160", OTHER, **known)[0], 404)

    def test_a_small_cover_answers_for_a_larger_size(self):
        item = self.add()
        self.work()
        for width in (640, 1200):
            self.file(item, width).unlink()
        self.assertEqual(self.ask("GET", f"items/{item}/cover/1200")[1], PICTURE + b"320")

    def test_only_an_administrator_rejects_a_cover_and_can_take_it_back(self):
        item = self.add()
        self.work()
        self.assertEqual(self.ask("PATCH", f"items/{item}/cover", body={"shown": False})[0], 403)
        self.conn.execute("UPDATE users SET role='admin' WHERE id=?", (OTHER,))
        self.conn.commit()
        self.addCleanup(lambda: (self.conn.execute("UPDATE users SET role='member' WHERE id=?", (OTHER,)), self.conn.commit()))
        self.assertEqual(self.ask("PATCH", f"items/{item}/cover", OTHER, {"shown": "no"})[0], 400)
        for is_shown in (False, True):
            self.assertEqual(self.ask("PATCH", f"items/{item}/cover", OTHER, {"shown": is_shown})[0], 200)
            self.assertEqual((self.told(item) is not None, self.ask("GET", f"items/{item}/cover/160")[0]), (is_shown, 200 if is_shown else 404))

    def test_a_page_learns_which_books_have_a_cover(self):
        item, without = self.add(), self.add(extension="txt")
        self.work()
        items = json.loads(self.ask("GET", "client-state")[1])["state"]["items"]
        self.assertEqual({one["id"]: one["file"]["cover"] for one in items}, {item: self.cover(item), without: None})

    def test_a_cover_is_deleted_with_its_item(self):
        item = self.add()
        self.work()
        file = self.file(item)
        self.assertEqual(self.ask("DELETE", f"items/{item}")[0], 200)
        self.assertTrue(file.exists())
        self.assertEqual(self.ask("DELETE", f"items/{item}?permanent=1")[0], 200)
        self.assertFalse(file.exists())


class ReleaseTests(unittest.TestCase):
    def test_going_live_follows_every_file_of_the_covers(self):
        tree = {path.relative_to(ROOT).as_posix(): "blob" for folder in ("babel", "babel/press") for path in (ROOT / folder).iterdir() if path.is_file()}
        found, waiting = set(), ["babel/worker.py"]
        while waiting:
            name = waiting.pop()
            found.add(name)
            if name.endswith(".py"):
                waiting += go_live.loaded_names((ROOT / name).read_text(encoding="utf-8"), ("babel/", ""), tree) - found
        self.assertEqual({f"babel/{name}" for name in ("covers.py", "cover_lane.py", "cover_make.py", "cover_sense.py", "cover_model.json", "press/cover.js")} - found, set())

    def test_the_feature_can_be_switched_off(self):
        with mock.patch.object(closed_browser, "program", return_value="chrome"):
            self.assertTrue(covers.is_on())
            with mock.patch.dict(os.environ, {"BABEL_COVERS": "0"}):
                self.assertFalse(covers.is_on())
        with mock.patch.object(closed_browser, "program", return_value=None):
            self.assertFalse(covers.is_on())


if __name__ == "__main__":
    unittest.main()
