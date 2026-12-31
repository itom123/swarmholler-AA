from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, StreamObject

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-full-text-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import covers  # noqa: E402
import cut_lane  # noqa: E402
import editions  # noqa: E402
import full_text  # noqa: E402
import ocr_engine  # noqa: E402
import ocr_queue  # noqa: E402
import ocr_render  # noqa: E402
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


def scan(path: Path, pages: int = 3) -> Path:
    writer = PdfWriter()
    for number in range(pages):
        page = writer.add_blank_page(300, 450)
        image = StreamObject()
        image.set_data(b"".join(bars(*PAGE, (10, 10, 12 + number, 14))))
        image.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(WIDTH), NameObject("/Height"): NumberObject(HEIGHT),
                      NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8)})
        content = StreamObject()
        content.set_data(b"300 0 0 450 0 0 cm /Im Do")
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/Im"): writer._add_object(image.flate_encode())})})
        page[NameObject("/Contents")] = writer._add_object(content)
    writer.write(str(path))
    return path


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
        return mock.Mock(count_chars=lambda: len(text), get_text_range=lambda: text)


class Writer:
    def __init__(self, trouble: Exception | None = None):
        self.data, self.folder, self.child, self.trouble = server.DATA_DIR, server.DATA_DIR / full_text.WORK, None, trouble

    def ask(self, script, task, source, target="", said=""):
        if self.trouble:
            raise self.trouble
        document = Looks(source)
        if task == "look":
            return text_layer.look(document)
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
        for table in ("full_texts", "page_cuts", "covers", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(1,'a@example.org','a','A','x')")
        self.conn.commit()
        for folder in (full_text.folder_of(server.DATA_DIR), server.DATA_DIR / cut_lane.KEPT, server.DATA_DIR / covers.FOLDER):
            shutil.rmtree(folder, ignore_errors=True)
        for target in (mock.patch.object(full_text, "is_on", return_value=True), mock.patch.object(full_text, "RETRY_SECONDS", 0)):
            target.start()
            self.addCleanup(target.stop)
        self.lane, self.reading = full_text.Lane(Writer()), full_text.Reading()

    def add(self, pages: int = 3, extra: dict | None = None, state: str = "ready") -> str:
        item_id, now = str(uuid.uuid4()), server.now_iso()
        place = server.UPLOADS / item_id / "original.pdf"
        place.parent.mkdir(parents=True)
        scan(place, pages)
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
        item_id = self.add()
        self.work(Engine())
        self.conn.execute("DELETE FROM full_texts")
        self.conn.execute("DELETE FROM page_cuts")
        now, engine = self.stored(item_id)["sha256"], Engine()
        self.work(engine)
        self.assertEqual((self.row()["status"], engine.asked, self.stored(item_id)["sha256"]), ("has_text", [], now))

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
