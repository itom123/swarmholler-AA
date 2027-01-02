from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-clean-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_READING_ROOM_ROOT"] = str(Path(_TMP) / "room")
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

from pypdf import PdfReader, PdfWriter  # noqa: E402
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject  # noqa: E402

import backlog  # noqa: E402
import cut_lane  # noqa: E402
import details  # noqa: E402
import library_files  # noqa: E402
import page_cut  # noqa: E402
import paper_index  # noqa: E402
import plain_title  # noqa: E402
import reading_room  # noqa: E402
import server  # noqa: E402
import vault  # noqa: E402

server.init_db()


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def two_page_book(path: Path, sheets: int = 4, rotation: int = 0) -> Path:
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for sheet in range(sheets):
        page = writer.add_blank_page(800, 600) if rotation % 180 == 0 else writer.add_blank_page(600, 800)
        content = DecodedStreamObject()
        if rotation == 90:
            places = f"0 1 -1 0 500 40 Tm (left{sheet}) Tj 0 1 -1 0 500 460 Tm (right{sheet}) Tj"
        else:
            places = f"1 0 0 1 40 500 Tm (left{sheet}) Tj 1 0 0 1 460 500 Tm (right{sheet}) Tj"
        content.set_data(f"BT /F1 20 Tf {places} ET".encode())
        page[NameObject("/Contents")] = writer._add_object(content)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        if rotation:
            page.rotate(rotation)
    writer.add_outline_item("Second sheet", 1)
    writer.write(str(path))
    return path


def seen(verdict="two", fold=0.5, gap=0.06, left=0.08, right=0.08, scanned=True) -> page_cut.Look:
    return page_cut.Look(verdict, fold, gap, left, right, scanned)


class Start(unittest.TestCase):
    def test_each_new_module_loads_from_the_folder_of_the_worker(self):
        for name in ("cut_lane", "worker", "plain_title", "page_cut"):
            done = subprocess.run([sys.executable, "-B", "-c", f"import {name}"], cwd=ROOT / "babel", env={**os.environ, "PYTHONPATH": ""}, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])


class PlainTitles(unittest.TestCase):
    def test_leftovers_go_and_real_titles_stay(self):
        for given, authors, wanted in (
            ("The Made Book (Ann Writer) 1", ["Ann Writer"], "The Made Book"),
            ("Writer, Friendship", ["Ann Writer"], "Friendship"),
            ("Writer, Ann Listening", ["Ann Writer"], "Listening"),
            ("Made Money by Ann Writer", ["Ann Writer"], "Made Money"),
            ("Ann Writer - Made Papers 1921-1926", ["Ann Writer"], "Made Papers 1921-1926"),
            ("Made States ( PDFDrive ) (2)", [], "Made States"),
            ("Made Data - Libgen.li", [], "Made Data"),
            ("Made Question.pdf Copy", [], "Made Question"),
            ("Made Story copy 2", [], "Made Story"),
            ("Ann Writer", ["Ann Writer"], "Ann Writer"),
            ("Ann Writer by Ann Writer", ["Ann Writer"], "Ann Writer by Ann Writer"),
            ("I, Ann Writer", ["Ann Writer"], "I, Ann Writer"),
            ("The Diary (Ann Writer)", ["Bo Other"], "The Diary (Ann Writer)"),
            ("Hard Copy", [], "Hard Copy"),
            ("Room 13", [], "Room 13"),
            ("Works (Volume 1)", ["Ann Writer"], "Works (Volume 1)"),
        ):
            with self.subTest(given):
                self.assertEqual(plain_title.plain(given, authors), (wanted, False))

    def test_the_mark_of_an_excerpt_becomes_a_keyword(self):
        for mark in ("selected pages", "excerpt", "Chapter 3", "pp. 12-40"):
            self.assertEqual(plain_title.plain(f"A Made Book ({mark})"), ("A Made Book", True))
        found = reading_room.analyze_asset("Academic Library/The Reading Room/Writer, Ann/A Made Book (excerpt) 1.pdf", "Writer, Ann", "A Made Book (excerpt) 1.pdf", "pdf")
        self.assertEqual((found["working"]["title"], found["working"]["keywords"], found["working"]["authors"]), ("A Made Book", ["excerpt"], ["Ann Writer"]))


class Folds(unittest.TestCase):
    def test_a_book_of_two_page_scans_has_a_fold(self):
        sizes = [(800, 600)] * 10
        self.assertAlmostEqual(page_cut.fold_of_book(sizes, [seen(fold=0.5 + step / 1000) for step in range(8)]), 0.5035)
        self.assertEqual(page_cut.fold_of_book(sizes, [seen(scanned=False, gap=0.08)] * 6), 0.5)

    def test_doubtful_books_stay_whole(self):
        sizes = [(800, 600)] * 10
        for reason, given, looks in (
            ("single pages", [(600, 800)] * 10, [seen()] * 6),
            ("columns on a wide page", sizes, [seen(scanned=False, gap=0.043)] * 6),
            ("a picture book", sizes, [seen(left=0.2, right=0.05)] * 6),
            ("the fold moves", sizes, [seen(fold=0.42), seen(fold=0.58)] * 4),
            ("the fold moves", sizes, [seen(fold=0.46, scanned=False, gap=0.1), seen(fold=0.52, scanned=False, gap=0.1)] * 4),
            ("no fold on most sheets", sizes, [seen()] * 3 + [seen("joined")] * 5),
        ):
            with self.subTest(reason), self.assertRaisesRegex(page_cut.Unsure, reason):
                page_cut.fold_of_book(given, looks)


    def test_the_cut_stays_in_the_clear_gap(self):
        for clear, wanted in (((0.45, 0.55), 0.5), ((0.52, 0.6), 0.524), ((0.4, 0.47), 0.466), ((0.5, 0.49), 0.48)):
            self.assertAlmostEqual(page_cut.place_to_cut(None, seen(fold=0.48)._replace(clear=clear), 0.5), wanted)


    def test_a_slanted_shadow_beside_an_empty_page_is_a_fold(self):
        def drawn(*parts):
            rows = [bytearray(400) for _ in range(300)]
            for part in parts:
                for y, row in enumerate(rows):
                    part(y, row)
            return page_cut.Picture(400, 300, 255, b"".join(map(bytes, rows)))

        def shadow(y, row):
            start = 185 + y // 12
            row[start:start + 25] = b"\x01" * 25

        def words(first, last):
            def write(y, row):
                if y % 8 < 4:
                    row[first:last] = b"\x01\x00" * ((last - first) // 2)
            return write

        joined = seen("joined")
        for parts, is_cut in (((shadow, words(240, 380)), True), ((words(20, 160), shadow), True), ((words(20, 380), shadow), False), ((words(150, 380),), False)):
            with self.subTest(len(parts)), mock.patch.object(page_cut, "picture", return_value=drawn(*parts)):
                place = page_cut.place_to_cut(None, joined, 0.5)
                self.assertEqual(place is not None, is_cut)
                if is_cut:
                    self.assertAlmostEqual(place, 0.5, delta=0.041)


class Sheets(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=_TMP))

    def cut(self, rotation: int, folds: dict[int, float]) -> PdfReader:
        source = two_page_book(self.folder / "a.pdf", rotation=rotation)
        self.assertEqual(page_cut.write(source, self.folder / "b.pdf", folds), 4 + len(folds))
        return PdfReader(self.folder / "b.pdf")

    def test_each_page_gets_its_own_text(self):
        made = self.cut(0, {0: 0.5, 1: 0.5, 3: 0.5})
        self.assertEqual([page.extract_text().split() for page in made.pages], [["left0"], ["right0"], ["left1"], ["right1"], ["left2", "right2"], ["left3"], ["right3"]])
        self.assertEqual([round(float(page.mediabox.width)) for page in made.pages], [403, 403, 403, 403, 800, 403, 403])

    def test_contents_still_lead_to_the_right_sheet(self):
        made = self.cut(0, {0: 0.5, 1: 0.5})
        self.assertEqual(made.get_destination_page_number(made.outline[0]), 2)

    def test_a_turned_sheet_is_cut_along_its_fold(self):
        made = self.cut(90, {0: 0.5})
        self.assertEqual([page.extract_text().split() for page in made.pages][:2], [["left0"], ["right0"]])
        self.assertEqual([round(float(page.mediabox.height)) for page in made.pages][:3], [403, 403, 800])

    def test_all_turns_cover_the_whole_sheet(self):
        for rotation in (0, 90, 180, 270):
            first, second = page_cut.halves((10, 20, 810, 620), rotation, 0.4)
            covered = (min(first[0], second[0]), min(first[1], second[1]), max(first[2], second[2]), max(first[3], second[3]))
            self.assertEqual(covered, (10, 20, 810, 620))
            size = lambda box: (box[2] - box[0]) * (box[3] - box[1])
            self.assertAlmostEqual((size(first) + size(second)) / (800 * 600), 1 + 2 * page_cut.OVERLAP)
            self.assertLess(size(first), size(second))

    def test_unpositioned_text_follows_the_text_before_it(self):
        operations = [([], b"BT"), ([1, 0, 0, 1, 40, 500], b"Tm"), (["a"], b"Tj"), (["b"], b"Tj"), ([14], b"TL"), (["c"], b"'"), ([420, 0], b"Td"), (["d"], b"Tj"), ([], b"ET")]
        left = [operands[0] for operands, operator in page_cut.operations_for(operations, lambda x, y: x < 400) if operator in (b"Tj", b"'")]
        self.assertEqual(left, ["a", "b", "c"])


class OnlyALook(unittest.TestCase):
    def test_a_look_says_what_a_cut_would_do_and_writes_nothing(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        source = two_page_book(folder / "a.pdf")

        class Document(list):
            def __init__(self, path):
                super().__init__(PdfReader(path).pages)

            def get_page_size(self, number):
                return float(self[number].mediabox.width), float(self[number].mediabox.height)

        fake = mock.patch.dict(sys.modules, {"pypdfium2": mock.Mock(PdfDocument=Document)})
        with fake, mock.patch.object(page_cut, "look", return_value=seen()), mock.patch.object(page_cut, "write", side_effect=AssertionError):
            self.assertEqual(page_cut.cut("", source), {"can_be_cut": 4})
            with mock.patch.object(page_cut, "fold_of_book", side_effect=page_cut.Unsure("a picture book")), mock.patch.object(page_cut, "words_of_some_pages", return_value=[]):
                self.assertEqual(page_cut.cut("", source), {"whole": "a picture book", "marks": False})
        self.assertEqual([path.name for path in folder.iterdir()], ["a.pdf"])


class FakeCutter:
    def __init__(self, answer):
        self.data, self.folder, self.child, self.answer = server.DATA_DIR, server.DATA_DIR / cut_lane.WORK, None, answer
        self.cuts = 0

    def cut(self, source, target):
        self.cuts += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        if "whole" not in self.answer:
            target.parent.mkdir(parents=True, exist_ok=True)
            page_cut.write(source, target, {number: 0.5 for number in range(4)})
        return self.answer

    def look(self, source):
        return self.answer if "whole" in self.answer else {"can_be_cut": 4}

    def interrupt(self):
        pass


DONE = {"pages": 8, "cut": 4, "whole_sheets": []}


class Cutting(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("remarkable_documents", "reading_shelf", "reading_names", "file_editions", "page_cuts", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        shutil.rmtree(server.DATA_DIR / cut_lane.KEPT, ignore_errors=True)
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(1,'a@example.org','a','A','x')")
        self.conn.commit()

    def add(self, language: str | None = "en", state: str = "ready") -> str:
        item_id = str(uuid.uuid4())
        place = server.UPLOADS / item_id / "original.pdf"
        place.parent.mkdir(parents=True)
        two_page_book(place)
        now = server.now_iso()
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,language,metadata_state,created_at,updated_at) VALUES(?,1,'book','A Made Book',?,?,?,?)", (item_id, language, state, now, now))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'a.pdf','pdf','application/pdf',?,?,?)",
            (str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.pdf", place.stat().st_size, cut_lane.digest(place), now))
        self.conn.commit()
        return item_id

    def stored(self, item_id: str):
        return self.conn.execute("SELECT f.*, i.extra FROM item_files f JOIN items i ON i.id=f.item_id WHERE i.id=?", (item_id,)).fetchone()

    def row(self):
        return self.conn.execute("SELECT * FROM page_cuts WHERE made IS NULL OR status='cut'").fetchone()

    def ledger(self, *files: str) -> Path:
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        with contextlib.closing(sqlite3.connect(folder / paper_index.LEDGER_NAME)) as conn:
            conn.executescript("CREATE TABLE originals(document TEXT, sha256 TEXT); PRAGMA application_id=%d; PRAGMA user_version=%d" % paper_index.LEDGER)
            conn.executemany("INSERT INTO originals VALUES('made-up',?)", [(one,) for one in files])
            conn.commit()
        self.enterContext(mock.patch.object(paper_index, "_place", folder / "notes.sqlite3"))
        return folder / paper_index.LEDGER_NAME

    def step(self, answer) -> bool:
        cut_lane.fill(self.conn)
        self.cutter = FakeCutter(answer)
        return cut_lane.Lane(self.cutter).step(self.conn)

    def test_an_upload_is_cut_and_its_original_is_kept(self):
        item_id = self.add()
        old = self.stored(item_id)
        self.assertTrue(self.step(DONE))
        new = self.stored(item_id)
        place = server.UPLOADS / item_id / "original.pdf"
        self.assertEqual((new["page_count"], new["sha256"], new["size_bytes"]), (8, cut_lane.digest(place), place.stat().st_size))
        self.assertEqual(cut_lane.digest(cut_lane.kept_copy(server.DATA_DIR, old["sha256"])), old["sha256"])
        self.assertEqual(json.loads(new["extra"])["replaced_file"]["sha256"], old["sha256"])
        self.assertFalse(self.step(DONE))
        self.assertEqual(vault.after_the_cut(self.conn, old["sha256"]), new["sha256"])
        self.assertEqual([row["id"] for row in library_files.holders(self.conn, sha256=old["sha256"])], [item_id])

    def test_a_book_waits_for_its_details(self):
        self.add(state="queued")
        self.assertFalse(self.step(DONE))

    def test_whole_and_right_to_left_books_do_not_change(self):
        for language, answer in (("en", {"whole": "single pages"}), ("ja", DONE)):
            item_id = self.add(language)
            old = self.stored(item_id)["sha256"]
            self.assertTrue(self.step(answer))
            self.assertEqual(self.stored(item_id)["sha256"], old)
            self.assertEqual(self.conn.execute("SELECT status FROM page_cuts WHERE sha256=?", (old,)).fetchone()[0], "whole")
            self.conn.execute("DELETE FROM items")
            self.conn.execute("DELETE FROM page_cuts")

    def test_a_database_export_waits_for_a_better_file(self):
        item_id = self.add()
        self.assertTrue(self.step({"whole": "single pages", "marks": True}))
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertEqual(backlog.attention(item, "succeeded", None, None), {"why": "pages", "missing": []})
        held = self.conn.execute(cut_lane.HOLDERS, (self.stored(item_id)["sha256"],)).fetchone()
        better = Path(tempfile.mkdtemp(dir=_TMP)) / "better.pdf"
        page_cut.write(server.UPLOADS / item_id / "original.pdf", better, {0: 0.5})
        cut_lane.exchange(self.conn, server.DATA_DIR, held, better, cut_lane.digest(better), 5)
        self.conn.execute("UPDATE items SET authors='[\"A\"]', year=2000, publisher='P' WHERE id=?", (item_id,))
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertIsNone(backlog.attention(item, "succeeded", None, None))

    def test_export_marks_are_many_on_most_pages(self):
        marks = "a line\r\nPage Break 12\r\nPage 12\r\nPage xiv\r\nwords"
        for texts, wanted in (([marks] * 8, True), ([marks] * 4 + ["plain"] * 4, False), (["words\r\nPage 12"] * 8, False), (["see page 12 and page 13"] * 8, False), ([], False)):
            with self.subTest(texts[:1]):
                self.assertEqual(page_cut.is_full_of_marks(texts), wanted)

    def test_a_failed_cut_changes_nothing_and_ends(self):
        item_id = self.add()
        old = self.stored(item_id)["sha256"]
        with contextlib.redirect_stderr(io.StringIO()):
            for _ in range(cut_lane.MAX_ATTEMPTS):
                self.conn.execute("UPDATE page_cuts SET available_at='2000-01-01T00:00:00.000Z'")
                self.assertTrue(self.step(ValueError("sheet 2 lost ink")))
        self.assertEqual(self.conn.execute("SELECT status, attempts FROM page_cuts").fetchone()[:], ("failed", cut_lane.MAX_ATTEMPTS))
        self.assertEqual((self.stored(item_id)["sha256"], cut_lane.digest(server.UPLOADS / item_id / "original.pdf")), (old, old))

    def test_a_lost_race_leaves_the_file(self):
        item_id = self.add()
        old = self.stored(item_id)["sha256"]
        with mock.patch.object(cut_lane.editions, "make_room_for", side_effect=OSError("no")), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(self.step(DONE))
        self.assertEqual((self.stored(item_id)["sha256"], cut_lane.digest(server.UPLOADS / item_id / "original.pdf")), (old, old))
        self.assertEqual([path.name for path in (server.UPLOADS / item_id).iterdir()], ["original.pdf"])

    def test_a_file_with_notes_or_on_the_tablet_is_never_cut(self):
        def is_on_the_tablet(item_id, sha256):
            self.ledger(sha256)

        def came_from_the_tablet_long_ago(item_id, sha256):
            self.ledger()
            self.conn.execute("INSERT INTO remarkable_documents(id,status,item_id,available_at,created_at) VALUES('made-up','taken',?,'2000','2000')", (item_id,))

        def has_marks_of_a_member(item_id, sha256):
            self.conn.execute("INSERT INTO reading_names(user_id,sha256,book_id) VALUES(1,?,?)", (sha256, item_id))
            self.conn.execute("INSERT INTO reading_shelf(user_id,sha256,book,marks,updated_at) VALUES(1,?,'{}',?,'2000')", (sha256, b"marks"))

        for name, note, stays in (
                ("on the tablet", is_on_the_tablet, True), ("from the tablet", came_from_the_tablet_long_ago, True),
                ("marks", has_marks_of_a_member, True), ("another book on the tablet", lambda *_: self.ledger("d" * 64), False)):
            self.setUp()
            item_id = self.add()
            old, place = self.stored(item_id)["sha256"], server.UPLOADS / item_id / "original.pdf"
            note(item_id, old)
            self.conn.commit()
            self.assertTrue(self.step(DONE))
            with self.subTest(name):
                self.assertEqual((self.stored(item_id)["sha256"] == old, cut_lane.digest(place) == old, cut_lane.kept_copy(server.DATA_DIR, old).exists()), (stays, stays, not stays))
                self.assertEqual((self.cutter.cuts, self.row()["status"], self.row()["reason"]), (0, "whole", cut_lane.NOTED) if stays else (1, "cut", None))
                self.assertFalse(self.step(DONE))

    def test_a_database_export_with_notes_is_still_named(self):
        item_id = self.add()
        self.ledger(self.stored(item_id)["sha256"])
        self.assertTrue(self.step({"whole": "single pages", "marks": True}))
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertEqual((self.row()["reason"], backlog.attention(item, "succeeded", None, None)["why"]), ("single pages", "pages"))

    def test_notes_that_come_during_the_cut_keep_the_file(self):
        item_id = self.add()
        old = self.stored(item_id)["sha256"]
        with mock.patch.object(cut_lane.noted_files, "is_noted", side_effect=[False, True]) as asked:
            self.assertTrue(self.step(DONE))
        self.assertEqual((asked.call_count, self.row()["status"], self.row()["made"], self.stored(item_id)["sha256"]), (2, "whole", None, old))
        self.assertEqual((cut_lane.digest(server.UPLOADS / item_id / "original.pdf"), cut_lane.kept_copy(server.DATA_DIR, old).exists()), (old, False))

    def test_a_cut_waits_while_the_index_of_the_tablet_cannot_be_read(self):
        item_id = self.add()
        old = self.stored(item_id)["sha256"]
        self.ledger().write_bytes(b"no database" * 500)
        for _ in range(cut_lane.MAX_ATTEMPTS + 1):
            self.conn.execute("UPDATE page_cuts SET available_at='2000'")
            self.assertTrue(self.step(DONE))
        self.assertEqual((self.row()["status"], self.row()["attempts"], self.stored(item_id)["sha256"]), ("queued", 0, old))
        self.assertIn("index of the tablet", self.row()["reason"])
        self.assertGreater(self.row()["available_at"], server.iso_after(seconds=cut_lane.AGAIN_SECONDS / 2))
        self.assertFalse(self.step(DONE))
        self.ledger()
        self.conn.execute("UPDATE page_cuts SET available_at='2000'")
        self.assertTrue(self.step(DONE))
        self.assertEqual(self.row()["status"], "cut")

    def test_known_books_are_left_when_the_table_is_new(self):
        first, second = self.add(), self.add()
        before = "b" * 64
        self.conn.execute("UPDATE items SET extra=? WHERE id=?", (json.dumps({"replaced_file": {"sha256": before}}), first))
        self.conn.execute("DROP TABLE page_cuts")
        self.conn.commit()
        with mock.patch.dict(os.environ, {"BABEL_DATA_DIR": str(server.DATA_DIR)}):
            server.init_db()
        rows = {row["sha256"]: (row["status"], row["made"]) for row in self.conn.execute("SELECT * FROM page_cuts")}
        same = self.stored(first)["sha256"]
        self.assertEqual(rows, {before: ("cut", same), same: ("whole", None), self.stored(second)["sha256"]: ("whole", None)})

    def test_found_titles_are_plain(self):
        item_id = self.add()
        self.conn.execute("UPDATE items SET title='A' WHERE id=?", (item_id,))
        details.use(self.conn, item_id, {"title": "The Made Book (excerpt)", "authors": ["Ann Writer"], "keywords": ["time"]}, {})
        row = self.conn.execute("SELECT title, keywords FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertEqual((row["title"], json.loads(row["keywords"])), ("The Made Book", ["excerpt", "time"]))

    def found(self, item_id: str, sure: float = 0.95, **changed) -> dict:
        listed = {"title": "Made Talks: 1972-1990", "authors": ["Ann Writer, Bo Translator"], "year": 1995, "kind": "book"}
        now = server.now_iso()
        self.conn.execute(
            "INSERT INTO arrivals(id,user_id,found,result,details,state,item_id,created_at,changed_at) VALUES(?,1,?,'{}',?,'ready',?,?,?)",
            (item_id, f"zlive:{item_id}", json.dumps(listed), item_id, now, now))
        kept = {"title": listed["title"], "authors": json.dumps(listed["authors"]), "year": 1995, **changed}
        self.conn.execute("UPDATE items SET title=?, authors=?, year=? WHERE id=?", (*kept.values(), item_id))
        printed = {"title": "Made Talks, 1972-1990", "authors": ["Ann Writer"], "year": 1996, "confidence": dict.fromkeys(("title", "authors", "year"), sure)}
        details.use(self.conn, item_id, printed, {})
        return dict(self.conn.execute("SELECT i.title, i.authors, i.year, f.original_filename FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.id=?", (item_id,)).fetchone())

    def test_the_title_page_corrects_the_listing_of_a_found_book(self):
        self.assertEqual(self.found(self.add()), {
            "title": "Made Talks, 1972-1990", "authors": '["Ann Writer"]', "year": 1996, "original_filename": "Ann Writer - Made Talks, 1972-1990.pdf"})

    def test_a_listing_stays_if_the_reading_is_not_sure(self):
        self.assertEqual(self.found(self.add(), sure=0.6)["authors"], '["Ann Writer, Bo Translator"]')

    def test_what_a_person_typed_stays(self):
        row = self.found(self.add(), title="My Own Title", authors='["Me"]')
        self.assertEqual((row["title"], row["authors"]), ("My Own Title", '["Me"]'))


if __name__ == "__main__":
    unittest.main()
