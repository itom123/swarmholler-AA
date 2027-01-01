from __future__ import annotations

import contextlib
import hashlib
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

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-formats-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_READING_ROOM_ROOT"] = str(Path(_TMP) / "room")
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import cut_lane  # noqa: E402
import ebook_convert  # noqa: E402
import format_lane  # noqa: E402
import library_files  # noqa: E402
import server  # noqa: E402
import vault  # noqa: E402
import worker  # noqa: E402

server.init_db()
OLD = "2000-01-01T00:00:00.000Z"


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, {"BABEL_BOX_SETS": "0"}))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Formats(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("page_cuts", "file_sums", "enrichment_jobs", "reading_room_assets", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        for number in (1, 2):
            self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(?,?,?,'A','x')", (number, f"a{number}@example.org", f"a{number}"))
        self.conn.commit()
        self.tries, self.trouble = [], None
        for change in (mock.patch.object(ebook_convert, "convert", self.convert), mock.patch.object(format_lane.editions, "page_count", return_value=7), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            change.__enter__()
            self.addCleanup(change.__exit__, None, None, None)

    def convert(self, source, target, folder, **how):
        self.tries.append(source.name)
        if self.trouble:
            raise self.trouble
        target.write_bytes(b"made of " + source.read_bytes())
        return target

    def add(self, data=b"tides", extension="mobi", owner=1, state="ready", key=None) -> str:
        item_id = str(uuid.uuid4())
        key = key or f"uploads/{item_id}/original.{extension}"
        place = cut_lane.place_of(key)
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_bytes(data)
        now = server.now_iso()
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,metadata_state,created_at,updated_at) VALUES(?,?,'book','A Made Book',?,?,?)", (item_id, owner, state, now, now))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,?,?,'x',?,?,?)",
            (str(uuid.uuid4()), item_id, key, f"Tides, vol. 1.{extension.upper()}", extension, len(data), digest(data), now))
        self.conn.commit()
        return item_id

    def stored(self, item_id):
        return self.conn.execute("SELECT f.*, i.extra, i.metadata_state FROM item_files f JOIN items i ON i.id=f.item_id WHERE i.id=?", (item_id,)).fetchone()

    def work(self) -> int:
        format_lane.fill(self.conn)
        lane, count = format_lane.Lane(server.DATA_DIR), 0
        while lane.step(self.conn):
            count += 1
        return count

    def due(self):
        self.conn.execute("UPDATE page_cuts SET available_at=?", (OLD,))
        self.conn.commit()

    def files(self, item_id):
        return sorted(one.name for one in (server.UPLOADS / item_id).iterdir())

    def test_each_form_becomes_a_book_that_opens_and_the_original_is_kept(self):
        for extension, form, mime in (("mobi", "epub", "application/epub+zip"), ("azw3", "epub", "application/epub+zip"), ("azw", "epub", "application/epub+zip"), ("fb2", "epub", "application/epub+zip"), ("djvu", "pdf", "application/pdf")):
            with self.subTest(extension=extension):
                data = extension.encode()
                item_id = self.add(data, extension)
                self.assertEqual(self.work(), 1)
                now = self.stored(item_id)
                self.assertEqual(
                    (now["storage_key"], now["original_filename"], now["extension"], now["mime_type"], now["page_count"], now["size_bytes"], now["sha256"]),
                    (f"uploads/{item_id}/original.{form}", f"Tides, vol. 1.{form}", form, mime, 7, len(b"made of " + data), digest(b"made of " + data)))
                self.assertEqual(self.files(item_id), [f"original.{form}"])
                kept = json.loads(now["extra"])["replaced_file"]
                self.assertEqual((kept["sha256"], (server.DATA_DIR / kept["kept_as"]).read_bytes()), (digest(data), data))
                self.assertEqual(self.work(), 0)

    def test_books_that_open_already_are_left(self):
        self.add(extension="epub"), self.add(b"b", "pdf"), self.add(b"c", "txt")
        self.assertEqual((self.work(), self.tries), (0, []))

    def test_one_file_of_two_members_is_made_once(self):
        first, second = self.add(), self.add(owner=2)
        self.assertEqual((self.work(), len(self.tries)), (1, 1))
        self.assertEqual({self.stored(one)["extension"] for one in (first, second)}, {"epub"})

    def test_the_same_original_again_is_known(self):
        item_id = self.add()
        self.conn.execute("INSERT INTO file_sums(sha256,md5) VALUES(?,?)", (digest(b"tides"), hashlib.md5(b"tides").hexdigest()))
        self.work()
        made = self.stored(item_id)["sha256"]
        self.assertEqual(vault.after_the_cut(self.conn, digest(b"tides")), made)
        self.assertEqual([row["id"] for row in library_files.holders(self.conn, sha256=digest(b"tides"))], [item_id])
        self.assertEqual([row["id"] for row in library_files.holders(self.conn, md5s=[hashlib.md5(b"tides").hexdigest()])], [item_id])

    def test_a_scan_goes_on_to_the_page_cutting_and_stays_known(self):
        item_id = self.add(extension="djvu")
        self.work()
        made = self.stored(item_id)["sha256"]
        self.assertEqual(self.conn.execute("SELECT status FROM page_cuts WHERE sha256=?", (made,)).fetchone()[0], "queued")

        def cut(source, target):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"single pages of " + source.read_bytes())
            return {"pages": 14, "whole_sheets": []}

        cutter = mock.Mock(data=server.DATA_DIR, folder=server.DATA_DIR / cut_lane.WORK, child=None, cut=cut)
        self.assertTrue(cut_lane.Lane(cutter).step(self.conn))
        self.assertEqual((self.stored(item_id)["sha256"], self.stored(item_id)["page_count"]), (digest(b"single pages of made of tides"), 14))
        for before in (digest(b"tides"), made):
            self.assertEqual(vault.after_the_cut(self.conn, before), digest(b"single pages of made of tides"))

    def test_the_two_lanes_leave_each_other_alone(self):
        self.add()
        format_lane.fill(self.conn)
        self.assertIsNone(cut_lane.claim(self.conn))
        self.conn.execute("UPDATE page_cuts SET status='running', attempts=1")
        cut_lane.recover(self.conn)
        self.assertEqual(self.conn.execute("SELECT status FROM page_cuts").fetchone()[0], "running")
        format_lane.recover(self.conn)
        self.assertEqual(self.conn.execute("SELECT status FROM page_cuts").fetchone()[0], "queued")

    def test_a_damaged_book_ends_with_its_reason_and_keeps_its_file(self):
        item_id, self.trouble = self.add(), ebook_convert.EbookConversionError("it is locked by its shop")
        self.assertEqual(self.work(), 1)
        self.due()
        self.assertEqual(self.work(), 0)
        self.assertEqual(tuple(self.conn.execute("SELECT status, reason FROM page_cuts").fetchone()), ("failed", "it is locked by its shop"))
        self.assertEqual((self.stored(item_id)["extension"], self.files(item_id)), ("mobi", ["original.mobi"]))

    def test_a_missing_tool_is_waited_for_without_an_end(self):
        item_id, self.trouble = self.add(), ebook_convert.ConverterMissing("no tool")
        for _ in range(cut_lane.MAX_ATTEMPTS + 2):
            self.due() if self.tries else None
            self.assertEqual(self.work(), 1)
        self.trouble = None
        self.due()
        self.work()
        self.assertEqual(self.stored(item_id)["extension"], "epub")

    def test_a_short_trouble_is_tried_again_and_then_ends(self):
        self.add()
        self.trouble = OSError("busy")
        for _ in range(cut_lane.MAX_ATTEMPTS):
            self.assertEqual(self.work(), 1)
            self.due()
        self.assertEqual((self.work(), self.conn.execute("SELECT status FROM page_cuts").fetchone()[0]), (0, "failed"))

    def test_nothing_is_lost_when_the_exchange_breaks_off(self):
        item_id = self.add()
        with mock.patch.object(format_lane.server, "audit", side_effect=OSError("no")):
            self.assertEqual(self.work(), 1)
        self.assertEqual((self.stored(item_id)["sha256"], self.files(item_id)), (digest(b"tides"), ["original.mobi"]))

    def test_a_reading_room_file_stays_beside_the_made_one(self):
        key = "reading-room/Coast/Tides, vol. 1.djvu"
        taken = cut_lane.place_of("reading-room/Coast/Tides, vol. 1.pdf")
        taken.parent.mkdir(parents=True, exist_ok=True)
        taken.write_bytes(b"another book")
        item_id = self.add(b"tides", "djvu", key=key)
        self.work()
        made = digest(b"made of tides")
        self.assertEqual(self.stored(item_id)["storage_key"], f"reading-room/Coast/Tides, vol. 1 ({made[:8]}).pdf")
        self.assertEqual((cut_lane.place_of(key).read_bytes(), taken.read_bytes()), (b"tides", b"another book"))
        self.assertEqual(cut_lane.digest(cut_lane.place_of(self.stored(item_id)["storage_key"])), made)

    def test_the_details_wait_for_the_book_that_opens(self):
        item_id = self.add(state="queued")
        self.conn.execute("INSERT INTO enrichment_jobs(item_id,status,available_at,created_at) VALUES(?,'queued',?,?)", (item_id, OLD, OLD))
        self.conn.commit()
        self.assertIsNone(worker.claim_job(self.conn))
        self.work()
        self.assertEqual(worker.claim_job(self.conn)["item_id"], item_id)

    def test_the_details_do_not_wait_for_a_book_that_cannot_be_made(self):
        for trouble in (ebook_convert.EbookConversionError("damaged"), ebook_convert.ConverterMissing("no tool"), OSError("busy")):
            with self.subTest(trouble=trouble):
                item_id, self.trouble = self.add(str(trouble).encode(), state="queued"), trouble
                self.conn.execute("INSERT INTO enrichment_jobs(item_id,status,available_at,created_at) VALUES(?,'queued',?,?)", (item_id, OLD, OLD))
                self.conn.commit()
                self.work()
                self.assertEqual(worker.claim_job(self.conn)["item_id"], item_id)

    def test_a_book_whose_details_failed_before_is_read_again(self):
        item_id = self.add(state="failed")
        self.work()
        self.assertEqual(self.conn.execute("SELECT status FROM enrichment_jobs WHERE item_id=?", (item_id,)).fetchone()[0], "queued")

    def test_a_deleted_book_is_not_made(self):
        item_id = self.add()
        self.conn.execute("UPDATE items SET deleted_at=? WHERE id=?", (OLD, item_id))
        self.conn.commit()
        self.assertEqual(self.work(), 0)

    def test_a_file_that_was_made_on_its_way_in_is_known_by_its_original(self):
        item_id = self.add(b"made elsewhere", "epub")
        for _ in range(2):
            vault.note_origin(self.conn, digest(b"tides"), hashlib.md5(b"tides").hexdigest(), item_id)
        self.assertEqual(vault.after_the_cut(self.conn, digest(b"tides")), digest(b"made elsewhere"))
        self.assertEqual([row["id"] for row in library_files.holders(self.conn, md5s=[hashlib.md5(b"tides").hexdigest()])], [item_id])
        vault.note_origin(self.conn, digest(b"made elsewhere"), "0" * 32, item_id)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM page_cuts WHERE sha256=?", (digest(b"made elsewhere"),)).fetchone())


if __name__ == "__main__":
    unittest.main()
