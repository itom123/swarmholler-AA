from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
import zipfile
from array import array
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
_TMP = tempfile.mkdtemp(prefix="babel-intake-test-")
os.environ.update({"BABEL_DATA_DIR": str(Path(_TMP) / "data"), "BABEL_READING_ROOM_ROOT": str(Path(_TMP) / "room")})
if str(ROOT / "babel") not in sys.path:
    sys.path.insert(0, str(ROOT / "babel"))

import book_text  # noqa: E402
import details  # noqa: E402
import excerpts  # noqa: E402
import intake  # noqa: E402
import remarkable  # noqa: E402
import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class Reader:
    child, data = None, None
    share, trouble, drawn = 1.0, None, 0

    def ask(self, task, path, wanted=None):
        if self.trouble:
            raise self.trouble
        if task == "drawn":
            return {"drawn": self.drawn}
        if task == "share":
            return {"pages": 500, "letters": 700_000, "share": self.share}
        return {"pages": 80, "letters": 120_000, "passages": ["made up words"] * 60, "is_pdf": True, "front": []}

    def interrupt(self):
        pass


class Intake(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(dir=_TMP)
        self.enterContext(mock.patch.dict(os.environ, BABEL_DATA_DIR=str(Path(folder, "data")), BABEL_READING_ROOM_ROOT=str(Path(folder, "room"))))
        for name, value in (("DATA_DIR", Path(folder, "data")), ("DB_PATH", Path(folder, "data", "user-library.sqlite3")), ("VAULT", Path(folder, "data", "vault")), ("UPLOADS", Path(folder, "data", "vault", "uploads")), ("READING_ROOM_ROOT", Path(folder, "room"))):
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        server.init_db()
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash,role,status) VALUES(1,'a@example.org','a','A','x','admin','active')")
        self.reader = Reader()
        self.reader.data = server.DATA_DIR
        self.lane = intake.Lane(self.reader)

    def add(self, title, marks=(), arrival=None, extension="pdf", state="ready", **columns):
        item_id, now, sha256 = str(uuid.uuid4()), server.now_iso(), uuid.uuid4().hex * 2
        key = f"reading-room/{'Incoming' if arrival else 'Shelf'}/{item_id}.{extension}"
        place = server.resolve_storage_path(key)
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_bytes(b"made up")
        extra = {"drive_file_id": item_id, **({"arrival": arrival} if arrival else {}), **columns.pop("extra", {})}
        values = {"kind": "book", "authors": "[]", "visibility": "private" if arrival else "public", **columns, "id": item_id, "owner_id": 1, "title": title, "extra": json.dumps(extra), "metadata_state": state, "created_at": now, "updated_at": now}
        self.conn.execute(f"INSERT INTO items({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
        self.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,?,?,'application/pdf',7,?,?)", (str(uuid.uuid4()), item_id, key, f"{title}.{extension}", extension, sha256, now))
        self.conn.execute("INSERT INTO reading_room_remote_files(drive_file_id,relative_path,name,mime_type,state,first_seen_at,last_seen_at) VALUES(?,?,?,'application/pdf','indexed',?,?)", (item_id, key, title, now, now))
        self.conn.execute("INSERT INTO text_marks(sha256,status,words,pages,available_at,created_at) VALUES(?,'done',9000,80,?,?)", (sha256, now, now))
        target = excerpts.file_of(server.DATA_DIR, sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(array("I", marks).tobytes())
        self.conn.commit()
        return item_id

    def item(self, item_id):
        row = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        return row and {**dict(row), "extra": json.loads(row["extra"])}

    def jobs(self):
        return [row["item_id"] for row in self.conn.execute("SELECT item_id FROM enrichment_jobs ORDER BY id")]

    def test_a_second_copy_with_another_title_is_left_out(self):
        whole = self.add("Invented Loam: The Future of Gardens", range(2000), authors='["Ada Maker"]', year=2021, publisher="Made")
        copy = self.add("4 InventedLoam   Complete Book", range(380), arrival="waiting")
        place = server.resolve_storage_path(f"reading-room/Incoming/{copy}.pdf")
        self.assertTrue(self.lane.step(self.conn))
        self.assertIsNone(self.item(copy))
        self.assertIsNotNone(self.item(whole))
        self.assertFalse(place.exists())
        row = self.conn.execute("SELECT state, last_error FROM reading_room_remote_files WHERE drive_file_id=?", (copy,)).fetchone()
        self.assertEqual(tuple(row), ("baseline", f"ignored_duplicate_of:{whole}"))
        self.assertEqual(self.lane.left_out, ["Invented Loam: The Future of Gardens"])

    def test_a_new_book_becomes_public_only_after_the_check(self):
        self.add("Another Tale", range(5000, 7000), authors='["Bo Other"]', year=1999, publisher="Made")
        self.reader.share = 0.0
        item_id = self.add("A New Tale", range(300), arrival="waiting", authors='["Ada Maker"]', year=2020, publisher="Made")
        self.lane.step(self.conn)
        item = self.item(item_id)
        self.assertEqual((item["visibility"], item["extra"]["arrival"], bool(item["published_at"])), ("public", "checked", True))

    def own(self, title="A Book of the Librarian", **columns):
        if not self.conn.execute("SELECT 1 FROM audit_log WHERE action='user.bootstrap_admin'").fetchone():
            server.audit(self.conn, 1, "user.bootstrap_admin", "user", 1)
        return self.add(title, **{"visibility": "private", "authors": '["Ada Maker"]', "year": 2020, "publisher": "Made", **columns})

    def seen(self, item_id):
        self.lane.step(self.conn)
        return self.item(item_id)["visibility"]

    def test_a_book_of_the_librarian_becomes_public_by_itself(self):
        item_id = self.own()
        self.assertEqual(self.seen(item_id), "public")
        self.assertTrue(self.item(item_id)["published_at"])
        said = self.conn.execute("SELECT detail_json FROM audit_log WHERE action='item.publish' AND target_id=?", (item_id,)).fetchone()
        self.assertEqual(json.loads(said["detail_json"]), {"by": "intake"})

    def test_a_file_with_marks_stays_private_and_is_named_once(self):
        self.reader.drawn = 3
        item_id = self.own()
        self.assertEqual((self.seen(item_id), self.lane.marked), ("private", ["A Book of the Librarian"]))
        self.reader.drawn = 0
        self.assertEqual(self.seen(item_id), "private")
        self.conn.execute("UPDATE item_files SET sha256=? WHERE item_id=?", ("ab" * 32, item_id))
        self.conn.execute("INSERT INTO text_marks(sha256,status,available_at,created_at) VALUES(?,'done','2000','2000')", ("ab" * 32,))
        self.conn.commit()
        self.assertEqual(self.seen(item_id), "public")
        told = []
        self.lane.tells_at = 0.0
        with mock.patch.object(intake.notices, "tell", lambda *words: told.append(words)):
            self.lane.tell(), self.lane.tell()
        self.assertEqual([words[1] for words in told], [["A Book of the Librarian"]])

    def test_what_a_person_or_the_rules_keep_private_stays(self):
        kept = [
            self.own("Private again", published_at=server.now_iso()), self.own("An article", kind="journal"), self.own("In the trash", deleted_at=server.now_iso()),
            self.own("Without details", state="queued"), self.own("To be reviewed", state="review"),
        ]
        waits = self.own("Not compared yet")
        self.conn.execute("UPDATE text_marks SET status='queued' WHERE sha256=(SELECT sha256 FROM item_files WHERE item_id=?)", (waits,))
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(2,'b@example.org','b','B','x')")
        other = self.own("Of a member")
        self.conn.execute("UPDATE items SET owner_id=2 WHERE id=?", (other,))
        self.conn.commit()
        with mock.patch.object(excerpts, "is_on", return_value=True):
            self.assertEqual({self.seen(item_id) for item_id in [*kept, waits, other]}, {"private"})

    def test_a_file_that_cannot_be_read_stays_private_and_others_go_on(self):
        first, second = self.own("Damaged"), self.own("Whole")
        self.reader.trouble = ValueError("no")
        with mock.patch("sys.stderr"):
            self.assertEqual(self.seen(first), "private")
        self.reader.trouble = None
        self.assertEqual((self.seen(second), self.seen(first)), ("public", "private"))

    def test_notes_that_calibre_keeps_in_a_book_are_found(self):
        place = Path(_TMP) / "noted.epub"
        for notes, count in (([{"type": "last-read"}], 0), ([{"type": "highlight"}, {"type": "highlight", "removed": True}], 1), (None, 0)):
            with zipfile.ZipFile(place, "w") as book:
                if notes is not None:
                    book.writestr(book_text.CALIBRE, book_text.CALIBRE_CODE + "\n" + base64.b64encode(json.dumps(notes).encode()).decode())
            self.assertEqual(book_text.drawn(place), {"drawn": count})

    def test_nothing_is_judged_before_its_details_are_ready(self):
        for state in ("queued", "enriching", "review", "failed"):
            item_id = self.add(f"A Tale in {state}", arrival="waiting", state=state)
            self.lane.step(self.conn)
            self.assertEqual((self.item(item_id)["visibility"], self.item(item_id)["extra"]["arrival"]), ("private", "waiting"))

    def test_a_copy_with_notes_stays(self):
        self.add("Invented Loam", range(2000), authors='["Ada Maker"]', year=2021, publisher="Made")
        copy = self.add("Loam copy", range(380), arrival="waiting")
        with mock.patch.object(remarkable, "has_notes", return_value=True):
            self.lane.step(self.conn)
        self.assertIsNotNone(self.item(copy))

    def test_a_file_that_cannot_be_read_now_is_tried_later(self):
        item_id = self.add("A New Tale", range(300), arrival="waiting")
        self.reader.trouble = ValueError("busy")
        with mock.patch.object(sys, "stderr"):
            self.assertTrue(self.lane.step(self.conn))
        self.assertEqual((self.item(item_id)["visibility"], self.lane.waits.keys()), ("private", {item_id}))

    def test_a_book_without_details_is_sent_to_the_worker_once(self):
        whole = self.add("A Complete Tale", authors='["Ada Maker"]', year=2020, publisher="Made")
        bare = self.add("A Bare Tale")
        half = self.add("A Half Tale", authors='["Ada Maker"]', year=2020)
        paper = self.add("A Paper", kind="journal", authors='["Ada Maker"]', year=2020, journal_name="Made Studies")
        self.assertTrue(self.lane.step(self.conn))
        self.assertEqual((self.jobs(), self.item(bare)["metadata_state"]), ([bare], "queued"))
        self.assertFalse(self.lane.step(self.conn))
        self.conn.execute("UPDATE enrichment_jobs SET status='needs_review'")
        self.conn.execute("UPDATE items SET metadata_state='review' WHERE id=?", (bare,))
        self.conn.commit()
        self.assertTrue(self.lane.step(self.conn))
        self.assertEqual((self.jobs(), self.item(bare)["metadata_state"], self.item(bare)["extra"]["gaps"], self.item(bare)["visibility"]), ([bare, half], "ready", "looked", "public"))
        self.conn.execute("UPDATE enrichment_jobs SET status='succeeded'")
        self.conn.execute("UPDATE items SET metadata_state='ready' WHERE id=?", (half,))
        self.conn.commit()
        self.assertFalse(self.lane.step(self.conn))
        self.assertEqual({self.item(one)["extra"].get("gaps") for one in (whole, paper)}, {None})

    def test_only_an_article_of_a_named_journal_moves_to_the_journals(self):
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (self.add("A Paper on Gardens", extra={"gaps": "asked"}),)).fetchone()
        paper = {"title": "A Paper on Gardens", "journal_name": "Made Studies"}
        for kind, payload, wanted in (("journal", paper, True), ("journal", {**paper, "journal_name": None}, False), ("journal", {**paper, "title": "Other Matters"}, False), ("book", paper, False)):
            with self.subTest(kind=kind, **payload):
                self.assertEqual(details.may_change_kind(item, kind, payload), wanted)

    def test_a_volume_does_not_take_the_number_of_the_set_from_a_catalogue(self):
        found = {"title": "Made Works", "year": 1984, "isbn": "9780306406157", "confidence": {}}
        for title, sources, wanted in (("Made Works, Volume 2", {"isbn": "open library"}, None), ("Made Works, Volume 2", {}, "9780306406157"), ("Made Works", {"isbn": "open library"}, "9780306406157")):
            item_id = self.add(title, extra={"gaps": "asked"})
            details.use(self.conn, item_id, found, sources)
            with self.subTest(title=title, sources=sources):
                self.assertEqual((self.item(item_id)["isbn"], self.item(item_id)["year"]), (wanted, 1984))

    def test_an_entry_that_was_looked_at_does_not_go_back_to_review(self):
        said = {"detected_kind": "journal", "title": "A Paper", "confidence": {"title": 0.9, "kind": 0.9}}
        for gaps in ("looked", None):
            item_id = self.add("A Paper", extra={"gaps": gaps})
            self.conn.execute("INSERT INTO enrichment_jobs(item_id,status,created_at,available_at) VALUES(?,'succeeded',?,?)", (item_id, server.now_iso(), server.now_iso()))
            self.conn.execute(
                "INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,last_insert_rowid(),?,'{}','model','m','v',?)", (item_id, json.dumps(said), server.now_iso()))
            self.conn.commit()
            with self.subTest(gaps=gaps):
                self.assertEqual((server.reconcile_enrichment_status(self.conn, item_id), self.item(item_id)["metadata_state"]), (0, "ready"))

    def test_the_lane_rests_so_that_a_new_version_can_go_live(self):
        for number in range(intake.ASKED_IN_A_ROW + 1):
            self.add(f"A Tale of {number} Gardens")
        for _ in range(intake.ASKED_IN_A_ROW):
            self.assertTrue(self.lane.step(self.conn))
            self.conn.execute("UPDATE enrichment_jobs SET status='succeeded'")
            self.conn.execute("UPDATE items SET metadata_state='ready'")
            self.conn.commit()
        self.assertFalse(self.lane.step(self.conn))
        self.lane.rests_until = 0.0
        self.assertTrue(self.lane.step(self.conn))

    def test_a_job_that_failed_because_a_service_was_away_is_asked_again(self):
        long_ago, now = server.iso_after(hours=-7), server.now_iso()
        for state, code, finished, warnings, wanted in (
            ("failed", "timeout", long_ago, [], True), ("failed", "file_missing", long_ago, [], True), ("failed", "timeout", now, [], False), ("failed", "no_text_layer", long_ago, [], False),
            ("review", None, long_ago, ["llm_unavailable"], True), ("review", None, long_ago, ["multiple_candidates"], False),
        ):
            item_id = self.add("Tale", state=state, authors='["Ada Maker"]', year=2020, publisher="Made")
            job = self.conn.execute("INSERT INTO enrichment_jobs(item_id,status,last_error_code,finished_at,created_at,available_at) VALUES(?,?,?,?,?,?)", (item_id, "failed" if state == "failed" else "needs_review", code, finished, finished, finished)).lastrowid
            self.conn.execute("INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,?,?,'{}','local','m','v',?)", (item_id, job, json.dumps({"warnings": warnings}), now))
            self.conn.commit()
            with self.subTest(state=state, code=code, finished=finished == now, warnings=warnings):
                self.assertEqual((self.lane.step(self.conn), self.item(item_id)["metadata_state"]), (wanted, "queued" if wanted else state))
            self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
            self.conn.commit()

    def test_gaps_are_filled_and_known_details_stay(self):
        found = {"title": "A Bare Tale of Gardens", "authors": ["Ada Maker"], "year": 2021, "publisher": "Made", "confidence": {}}
        for title, payload, wanted in (
            ("A Bare Tale of Gardens", found, ("A Bare Tale of Gardens", '["Ada Maker"]', 2021, "Known House")),
            ("A Bare Tale of Gardens", {**found, "title": "Quite Different Matters"}, ("A Bare Tale of Gardens", "[]", None, "Known House")),
            ("Scan 12", {**found, "title": "Scan 12 of Gardens"}, ("Scan 12 of Gardens", '["Ada Maker"]', 2021, "Known House")),
            ("Scan 12", {**found, "title": "Scan"}, ("Scan 12", '["Ada Maker"]', 2021, "Known House")),
            ("A Bare Tale of Garde", found, ("A Bare Tale of Gardens", '["Ada Maker"]', 2021, "Known House")),
        ):
            item_id = self.add(title, publisher="Known House", extra={"gaps": "asked"})
            self.conn.execute("UPDATE item_files SET original_filename='scan 12.pdf' WHERE item_id=?", (item_id,))
            details.use(self.conn, item_id, payload, {})
            item = self.item(item_id)
            with self.subTest(title=title, found=payload["title"]):
                self.assertEqual((item["title"], item["authors"], item["year"], item["publisher"]), wanted)


if __name__ == "__main__":
    unittest.main()
