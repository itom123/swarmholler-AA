from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="reading-room-scans-test-")
os.environ["BABEL_DATA_DIR"] = str(Path(_TMP) / "data")
os.environ["BABEL_READING_ROOM_ROOT"] = str(Path(_TMP) / "room")
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import ocr_engine  # noqa: E402
import ocr_queue  # noqa: E402
import reading_room  # noqa: E402
import reading_room_scans  # noqa: E402
import server  # noqa: E402

server.init_db()

TEXT = "THE MADE-UP GARDEN\nAda Writer\nInvented Press, London\n1968\nISBN 978-0-306-40615-7"


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def answer(**changes):
    fields = {
        "schema_version": "1.0", "detected_kind": "book", "title": "The Made-Up Garden", "subtitle": None, "authors": ["Ada Writer"], "language": "en",
        "year": 1968, "publisher": "Invented Press", "isbn": "9780306406157", "journal_name": None, "issn": None, "volume": None, "issue": None,
        "pages": None, "doi": None, "abstract": None, "description": "An invented summary.", "keywords": [], "subjects": ["Gardening"], "warnings": [],
        "confidence": {"kind": 0.9, "title": 0.95, "authors": 0.9, "language": 0.9, "year": 0.9, "identifiers": 0.9, "subjects": 0.8},
    }
    return {**fields, **changes}


class Engine:
    running = False
    last_used = 0.0

    def __init__(self):
        self.reads = 0
        self.stops = 0
        self.result = TEXT

    def read(self, path):
        self.reads += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def stop(self):
        self.stops += 1


class PassTests(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("reading_room_scans", "ocr_jobs", "enrichment_jobs", "enrichment_suggestions", "reading_room_assets", "item_files", "items"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("INSERT OR IGNORE INTO users(id,username,email,display_name,password_hash,role) VALUES(1,'keeper','k@example.invalid','Keeper','x','admin')")
        self.conn.commit()
        self.engine = Engine()
        self.answer = answer()
        self.asked = []
        self.task = reading_room_scans.Pass(self.extract, self.ask, lambda conn: True, 30)
        for patch in (mock.patch.object(ocr_engine, "free_gpu_mib", return_value=9000), mock.patch("sys.stderr", io.StringIO())):
            patch.start()
            self.addCleanup(patch.stop)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def extract(self, path, extension):
        return {"title": None, "authors": [], "page_count": 100, "text": path.read_text(encoding="utf-8")}

    def ask(self, conn, kind, name, known):
        self.asked.append((name, known["text"]))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def add(self, name="Made-Up Garden.pdf", content=""):
        target = server.READING_ROOM_ROOT / "Shelf" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        asset = f"A{self.conn.execute('SELECT count(*) FROM items').fetchone()[0]}"
        row = {"asset_id": asset, "relative_path": f"Shelf/{name}", "original_filename": name, "collection": "Shelf", "extension": "pdf", "bytes": "1", "sha256": asset.rjust(64, "0")}
        record = reading_room.build_item_record(row, asset, reading_room.deterministic_uuid("reading-room-item", asset), reading_room.deterministic_uuid("reading-room-file", asset))
        reading_room.insert_item(self.conn, record, 1, server.now_iso(), f"reading-room/Shelf/{name}")
        self.conn.commit()
        return record["item_id"]

    def item(self, item):
        return self.conn.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone()

    def status(self, item):
        return self.conn.execute("SELECT status FROM reading_room_scans WHERE item_id=?", (item,)).fetchone()[0]

    def sort_all(self):
        while self.task.sort_one(self.conn):
            pass

    def run_all(self):
        self.sort_all()
        while self.task.step(self.conn, self.engine):
            pass

    def test_a_scan_gets_the_printed_details_and_stays_public_and_ready(self):
        item = self.add()
        title = self.item(item)["title"]
        self.run_all()
        row = self.item(item)
        self.assertEqual((self.status(item), row["title"], row["year"], row["isbn"]), ("done", title, 1968, "9780306406157"))
        self.assertIn("Invented", row["publisher"])
        self.assertEqual((row["metadata_state"], row["visibility"], row["description"]), ("ready", "public", None))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM enrichment_jobs").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT text FROM reading_room_scans").fetchone()[0], "")

    def test_a_book_with_text_is_neither_read_nor_sent(self):
        item = self.add(content="Readable words. " * 200)
        self.run_all()
        self.assertEqual((self.status(item), self.engine.reads, self.asked), ("has_text", 0, []))

    def test_books_with_text_are_skipped_while_the_engine_is_away(self):
        scan = self.add("Made-Up Garden.pdf")
        books = [self.add(f"Readable {number}.pdf", content="Readable words. " * 200) for number in range(5)]
        self.engine.result = ocr_engine.Unavailable("busy")
        self.run_all()
        self.assertEqual({self.status(book) for book in books}, {"has_text"})
        self.assertEqual(self.status(scan), "queued")

    def test_a_finished_book_is_never_opened_again(self):
        self.add()
        self.add("Readable.pdf", content="Readable words. " * 200)
        self.run_all()
        again = reading_room_scans.Pass(lambda *args: self.fail("opened again"), self.ask, lambda conn: True, 30)
        self.assertFalse(again.sort_one(self.conn))
        self.assertFalse(again.step(self.conn, self.engine))
        self.assertEqual(self.engine.reads, 1)

    def test_the_sorter_ends_when_every_book_is_sorted(self):
        self.add(content="Readable words. " * 200)
        sorter = reading_room_scans.Sorter(self.task)
        sorter.start()
        sorter.join(timeout=10)
        self.assertTrue(sorter.finished)

    def test_a_table_from_the_first_version_gets_the_new_column(self):
        self.conn.executescript("ALTER TABLE reading_room_scans RENAME TO kept; CREATE TABLE reading_room_scans(item_id TEXT PRIMARY KEY, status TEXT, attempts INTEGER, text TEXT, last_error TEXT, finished_at TEXT);")
        self.conn.execute("INSERT INTO reading_room_scans VALUES('made-up','has_text',1,'',NULL,NULL)")
        server._add_scan_mark(self.conn)
        server._add_scan_mark(self.conn)
        self.assertEqual(tuple(self.conn.execute("SELECT status,is_scan FROM reading_room_scans").fetchone()), ("has_text", None))
        self.conn.executescript("DROP TABLE reading_room_scans; ALTER TABLE kept RENAME TO reading_room_scans;")

    def test_an_edited_entry_is_never_touched(self):
        before, during = self.add("Made-Up Garden.pdf"), self.add("Made-Up Garden Two.pdf")
        self.conn.execute("UPDATE items SET publisher='My own note' WHERE id=?", (before,))
        self.conn.commit()

        def edited_meanwhile(conn, kind, name, known):
            other = server.db()
            other.execute("UPDATE items SET year=2001 WHERE id=?", (during,))
            other.commit()
            other.close()
            return answer()

        self.task.ask = edited_meanwhile
        self.run_all()
        self.assertEqual((self.status(before), self.item(before)["year"]), ("skipped", None))
        self.assertEqual((self.status(during), self.item(during)["year"], self.item(during)["publisher"]), ("skipped", 2001, None))
        self.assertEqual(self.engine.reads, 1)

    def test_another_title_changes_nothing(self):
        item = self.add()
        self.answer = answer(title="A Different Subject Entirely")
        self.run_all()
        self.assertEqual((self.status(item), self.item(item)["year"]), ("unsure", None))

    def test_details_that_are_not_printed_or_not_sure_are_left_out(self):
        item = self.add()
        self.answer = answer(year=1975, isbn="9780306406158", publisher="Elsewhere Books", language="en",
                             confidence={**answer()["confidence"], "language": 0.3})
        self.run_all()
        row = self.item(item)
        self.assertEqual((self.status(item), row["year"], row["isbn"], row["publisher"], row["language"]), ("done", None, None, None, None))

    def test_the_details_survive_a_later_refresh_of_file_names(self):
        item = self.add()
        self.run_all()
        with mock.patch.object(reading_room, "PARSER_VERSION", "reading-room-filename-next"):
            stats = reading_room.refresh_derived_metadata(self.conn)
        self.assertEqual((stats["updated"], stats["skipped_edited"]), (1, 0))
        self.assertEqual(self.item(item)["year"], 1968)
        self.conn.execute("UPDATE items SET year=1999 WHERE id=?", (item,))
        with mock.patch.object(reading_room, "PARSER_VERSION", "reading-room-filename-after"):
            self.assertEqual(reading_room.refresh_derived_metadata(self.conn)["skipped_edited"], 1)

    def test_a_silent_model_service_keeps_the_text_and_the_attempts(self):
        item = self.add()
        self.answer = RuntimeError("llm_rate_limited")
        self.sort_all()
        for _ in range(5):
            self.task.resume_at = 0
            self.task.step(self.conn, self.engine)
        self.assertFalse(self.task.step(self.conn, self.engine))
        self.assertEqual((self.status(item), self.engine.reads), ("queued", 1))
        self.answer, self.task.resume_at = answer(), 0
        self.run_all()
        self.assertEqual((self.status(item), self.engine.reads), ("done", 1))

    def test_a_busy_card_or_a_missing_folder_only_delays_the_pass(self):
        item = self.add()
        self.engine.result = ocr_engine.Unavailable("busy")
        self.sort_all()
        self.task.step(self.conn, self.engine)
        self.assertGreater(self.task.resume_at, time.monotonic())
        self.task.resume_at = 0
        with mock.patch.object(server, "READING_ROOM_ROOT", Path(_TMP) / "gone"):
            self.assertFalse(self.task.step(self.conn, self.engine))
        self.assertEqual(tuple(self.conn.execute("SELECT status,attempts FROM reading_room_scans WHERE item_id=?", (item,)).fetchone()), ("queued", 0))

    def test_the_card_is_given_back_when_another_program_needs_it(self):
        item = self.add()
        self.sort_all()
        with mock.patch.object(ocr_engine, "free_gpu_mib", return_value=100):
            self.task.step(self.conn, self.engine)
        self.assertEqual((self.status(item), self.engine.stops), ("done", 1))
        self.assertGreater(self.task.resume_at, time.monotonic())

    def test_a_broken_book_is_given_up_and_the_rest_continues(self):
        broken, good = self.add("Broken Garden.pdf"), self.add("Made-Up Garden.pdf")
        self.engine.read = lambda path: TEXT if "Made-Up" in str(path) else (_ for _ in ()).throw(RuntimeError("crash"))
        self.run_all()
        self.assertEqual((self.status(broken), self.status(good)), ("failed", "done"))

    def test_the_list_is_made_once_and_not_extended(self):
        self.add()
        self.run_all()
        self.add("Later Garden.pdf")
        self.task.listed = False
        self.run_all()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM reading_room_scans").fetchone()[0], 1)

    def test_an_upload_goes_before_the_reading_room(self):
        self.add()
        upload = self.add("Upload.pdf")
        self.conn.execute("INSERT INTO ocr_jobs(item_id,available_at,created_at) VALUES(?,'2000-01-01T00:00:00.000Z','2000-01-01T00:00:00.000Z')", (upload,))
        self.conn.commit()
        self.sort_all()
        lane = ocr_queue.Lane(self.engine, self.task)
        lane.step(self.conn)
        self.assertEqual((ocr_queue.entry(self.conn, upload)["status"], self.asked), ("done", []))
        lane.step(self.conn)
        self.assertEqual(len(self.asked), 1)


class RuleTests(unittest.TestCase):
    def test_isbn_check_digits(self):
        self.assertEqual([reading_room_scans.valid_isbn(value) for value in ("9780306406157", "9780306406158", "0306406152", "080442957X", "123")], [True, False, True, True, False])

    def test_titles_match_without_accents_and_with_a_shorter_file_name(self):
        same = reading_room_scans.same_work
        self.assertTrue(same("Golding, Pariah Bodies", "Pariah bodies"))
        self.assertTrue(same("Écrits", "Ecrits: A Selection"))
        self.assertFalse(same("Languages of Art", "The Undecidable"))
        self.assertFalse(same("", "Anything"))


if __name__ == "__main__":
    unittest.main()
