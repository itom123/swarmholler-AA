from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import http.client
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import httpx

ROOT = Path(__file__).resolve().parent
if str(ROOT / "babel") not in sys.path:
    sys.path.insert(0, str(ROOT / "babel"))

import editions
import reading_room
import reading_room_cleanup
import reading_room_sync as sync
import reading_shelf
import server
import vault


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeDriveClient:
    def __init__(self, payloads: dict[str, bytes], metadata: dict[str, dict]):
        self.payloads = payloads
        self.metadata = metadata

    def get_file(self, file_id: str):
        return dict(self.metadata[file_id])

    def download_to(self, file_id: str, metadata: dict, destination: Path):
        data = self.payloads[file_id]
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_name(f".{destination.name}.fake.part")
        temp.write_bytes(data)
        return {
            "temp": temp,
            "sha256": hashlib.sha256(data).hexdigest(),
            "md5": hashlib.md5(data).hexdigest(),
            "bytes": len(data),
            "export_mime": None,
            "export_ext": None,
        }


class ReadingRoomImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-reading-room-test-")
        cls.data_dir = Path(cls.tmp) / "data"
        cls.room = Path(cls.tmp) / "room"
        (cls.room / "00_Manifests").mkdir(parents=True)
        cls.old_env = {key: os.environ.get(key) for key in ("BABEL_DATA_DIR", "BABEL_READING_ROOM_ROOT")}
        cls.old_globals = (server.DATA_DIR, server.DB_PATH, server.VAULT, server.UPLOADS, server.READING_ROOM_ROOT)
        os.environ["BABEL_DATA_DIR"] = str(cls.data_dir)
        os.environ["BABEL_READING_ROOM_ROOT"] = str(cls.room)
        server.init_db()
        cls.conn = sqlite3.connect(str(cls.data_dir / "user-library.sqlite3"))
        cls.conn.row_factory = sqlite3.Row
        cls.conn.execute("PRAGMA foreign_keys=ON")
        cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'librarian_synth','librarian@example.invalid','Librarian','fake-hash','admin','active')")
        cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(2,'member_synth','member@example.invalid','Member','fake-member-hash','member','active')")
        cls.conn.commit()
        cls.tokens = {uid: server.make_session(cls.conn, uid) for uid in (1, 2)}
        cls.conn.commit()
        cls.rows = []
        specs = [
            ("DL00003", "Academic Library/The Reading Room/Wittgenstein, Ludwig/Wittgenstein, Ludwig - On Certainty.pdf", "Wittgenstein, Ludwig", "collection_file", "The Reading Room /Wittgenstein, Ludwig/Wittgenstein, Ludwig - On Certainty.pdf", b"%PDF-1.4 wittgenstein\n"),
            ("DL00004", "Academic Library/The Reading Room/Adorno, Theodor/Adorno, Benjamin, Bloch, Brecht, Lukacs - Aesthetics and Politics.pdf", "Adorno, Theodor", "collection_file", "The Reading Room /Adorno, Theodor/Adorno, Benjamin, Bloch, Brecht, Lukacs - Aesthetics and Politics.pdf", b"%PDF-1.4 aesthetics\n"),
            ("DL00005", "Academic Library/The Reading Room/___MFA - Synthetic Encounters 2023-24/Outline.docx", "___MFA - Synthetic Encounters 2023-24", "collection_file", "", b"PK\x03\x04docx-bytes"),
            ("DL00006", "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - 2021-05-27.mp4", "Entanglement Research Lab", "loose_media", "", b"fake-mp4-bytes"),
        ]
        for index, (asset_id, rel, collection, role, member, data) in enumerate(specs, start=3):
            path = cls.room / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            ext = path.suffix.lstrip(".").lower()
            cls.rows.append({
                "asset_id": asset_id,
                "relative_path": rel,
                "top_level": rel.split("/")[0],
                "collection": collection,
                "role": role,
                "extension": ext,
                "bytes": str(len(data)),
                "sha256": sha(data),
                "suggested_index_action": "index_primary",
                "duplicate_group": "",
                "duplicate_of": "",
                "original_filename": path.name,
                "source_container": "snapshot.zip",
                "source_member": member,
                "mtime_utc": "2026-12-22T00:00:00Z",
                "media_duration_s": "12.5" if ext == "mp4" else "",
                "media_created_utc": "",
                "notes": "",
            })
        manifest = cls.room / "00_Manifests" / "asset_manifest.csv"
        with manifest.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(cls.rows[0].keys()))
            writer.writeheader()
            writer.writerows(cls.rows)
        cls.stats = reading_room.import_manifest(cls.conn, cls.room, owner_id=1)
        cls.conn.commit()
        cls.second_stats = reading_room.import_manifest(cls.conn, cls.room, owner_id=1)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.conn.close()
        for key, value in cls.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        server.DATA_DIR, server.DB_PATH, server.VAULT, server.UPLOADS, server.READING_ROOM_ROOT = cls.old_globals
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, method: str, path: str, uid: int | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Accept": "application/json", "Connection": "close"}
        if uid is not None:
            headers["Cookie"] = f"babel_session={self.tokens[uid]}"
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body

    def test_01_naming_is_local_and_chicago_styled(self):
        pdf = reading_room.analyze_asset(
            "Academic Library/The Reading Room/Adorno, Theodor/Adorno, Benjamin, Bloch, Brecht, Lukacs - Aesthetics and Politics.pdf",
            "Adorno, Theodor",
            "Adorno, Benjamin, Bloch, Brecht, Lukacs - Aesthetics and Politics.pdf",
            "pdf",
        )
        self.assertEqual(pdf["kind"], "book")
        self.assertEqual(pdf["working"]["title"], "Aesthetics and Politics")
        self.assertEqual(pdf["working"]["authors"], ["Adorno", "Benjamin", "Bloch", "Brecht", "Lukacs"])
        self.assertEqual(pdf["working"]["keywords"], [])
        self.assertEqual(pdf["working"]["subjects"], [])
        self.assertEqual(pdf["suggestion"]["title"], "Aesthetics and Politics")
        self.assertEqual(pdf["naming"]["suggested_filename"], "Adorno - Aesthetics and Politics.pdf")
        self.assertIn("no_full_text_read", pdf["suggestion"]["warnings"])
        named = reading_room.analyze_asset(
            "Academic Library/The Reading Room/_Decolonialism Materials/Copy of Saidiya Hartman. Venus in Two Acts (2008).pdf",
            "_Decolonialism Materials",
            "Copy of Saidiya Hartman. Venus in Two Acts (2008).pdf",
            "pdf",
        )
        self.assertEqual(named["working"]["title"], "Venus in Two Acts")
        self.assertEqual(named["working"]["authors"], ["Saidiya Hartman"])
        self.assertEqual(named["working"]["year"], 2008)
        annex = reading_room.analyze_asset(
            "Academic Library/The Reading Room/Example - Inquiry/VOL 12/VOL 12 - Annex 1- Subject 1583 to 1960.pdf",
            "", "VOL 12 - Annex 1- Subject 1583 to 1960.pdf", "pdf",
        )
        self.assertIsNone(annex["working"]["year"])
        post_conflict = reading_room.analyze_asset(
            "Academic Library/The Reading Room/Example - Inquiry/VOL 11/VOL 11 - 14.2 Conclusions- Military equipment (post-conflict).pdf",
            "", "VOL 11 - 14.2 Conclusions- Military equipment (post-conflict).pdf", "pdf",
        )
        self.assertEqual(post_conflict["working"]["authors"], [])
        media = reading_room.analyze_asset("Media/Recordings/Entanglement - 2021-05-27.mp4", "Entanglement Research Lab", "Entanglement - 2021-05-27.mp4", "mp4")
        self.assertEqual(media["kind"], "media")
        self.assertEqual(media["working"]["title"], "Entanglement - 2021-05-27")
        self.assertEqual(media["working"]["authors"], [])
        doc = reading_room.analyze_asset("Academic Library/The Reading Room/Admin/Handbook.DOCX", "Admin", "Handbook.DOCX", "docx")
        self.assertEqual(doc["kind"], "document")

    def test_02_import_is_idempotent_public_and_indexed(self):
        self.assertEqual(self.stats["imported"], 2)
        self.assertEqual(self.stats["filtered_non_book"], 2)
        self.assertEqual(self.stats["skipped_existing"], 0)
        self.assertEqual(self.second_stats["imported"], 0)
        self.assertEqual(self.second_stats["filtered_non_book"], 2)
        self.assertEqual(self.second_stats["skipped_existing"], 2)
        items = self.conn.execute("SELECT * FROM items ORDER BY id").fetchall()
        self.assertEqual(len(items), 2)
        self.assertTrue(all(row["visibility"] == "public" for row in items))
        self.assertTrue(all(row["metadata_state"] == "ready" for row in items))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM reading_room_assets").fetchone()[0], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM enrichment_suggestions WHERE source='local'").fetchone()[0], 2)
        kinds = {row["kind"] for row in items}
        self.assertEqual(kinds, {"book"})
        first = server.item_from_row(self.conn, items[0])
        self.assertEqual(first["job"]["state"], "succeeded")
        self.assertEqual(first["visibility"], "public")
        self.assertEqual(first["extra"]["collection_id"], "reading-room")
        self.assertIn("naming", first["extra"])
        hit = self.conn.execute("SELECT rowid FROM items_fts WHERE items_fts MATCH 'Certainty'").fetchone()
        self.assertIsNotNone(hit)
        member = self.conn.execute("SELECT * FROM users WHERE id=2").fetchone()
        state = server.client_state(self.conn, member)
        self.assertEqual(len(state["items"]), 2)

    def test_03_public_member_can_read_and_download(self):
        item = self.conn.execute("SELECT i.id FROM items i JOIN item_files f ON f.item_id=i.id WHERE f.extension='pdf' ORDER BY i.id LIMIT 1").fetchone()
        status, body = self.req("GET", f"/api/v2/items/{item['id']}", uid=2)
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["item"]["visibility"], "public")
        status, body = self.req("GET", f"/api/v2/items/{item['id']}/download", uid=None)
        self.assertEqual(status, 401)
        status, body = self.req("GET", f"/api/v2/items/{item['id']}/download", uid=2)
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"%PDF-1.4"))

    def test_04_external_reading_room_storage_path_is_bounded(self):
        path = server.resolve_storage_path("reading-room/Academic Library/The Reading Room/Wittgenstein, Ludwig/Wittgenstein, Ludwig - On Certainty.pdf")
        self.assertTrue(str(path).startswith(str(self.room.resolve())))
        self.assertTrue(path.is_file())
        with self.assertRaises(server.ApiError):
            server.resolve_storage_path("reading-room/../outside.txt")
        with self.assertRaises(server.ApiError):
            server.resolve_storage_path("uploads/../../outside.txt")

    def test_05_monitor_baseline_new_changed_removed_and_download(self):
        def remote_for(row, index):
            path = self.room / row["relative_path"]
            data = path.read_bytes()
            return {
                "drive_file_id": f"drv-{index}",
                "relative_path": (row["source_member"].removeprefix("The Reading Room /") if row["source_member"] else Path(row["relative_path"]).name),
                "name": Path(row["relative_path"]).name,
                "mime_type": "application/pdf" if row["extension"] == "pdf" else ("video/mp4" if row["extension"] == "mp4" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                "size_bytes": len(data),
                "md5": hashlib.md5(data).hexdigest(),
                "sha256": None,
                "version": "1",
                "modified_time": "2026-12-20T10:00:00.000Z",
            }
        eligible_rows = [row for row in self.rows if row["extension"] == "pdf"]
        remote = [remote_for(row, index) for index, row in enumerate(eligible_rows, start=1)]
        baseline = sync.upsert_remote_files(self.conn, remote, baseline=True)
        self.assertEqual(baseline["new_baseline"], 2)
        matched = sync.match_local_assets(self.conn, remote)
        self.assertEqual(matched, 2)
        self.conn.commit()
        states = [row["state"] for row in self.conn.execute("SELECT state FROM reading_room_remote_files")]
        self.assertEqual(states, ["indexed"] * 2)

        new_bytes = b"%PDF-1.4 new upload\n"
        changed_bytes = b"%PDF-1.4 wittgenstein revised\n"
        changed = dict(remote[0], version="2", size_bytes=len(changed_bytes), md5=hashlib.md5(changed_bytes).hexdigest())
        new_remote = {
            "drive_file_id": "drv-new",
            "relative_path": "Wittgenstein, Ludwig/Wittgenstein, Ludwig - New Notes.pdf",
            "name": "Wittgenstein, Ludwig - New Notes.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(new_bytes),
            "md5": hashlib.md5(new_bytes).hexdigest(),
            "sha256": None,
            "version": "1",
            "modified_time": "2026-12-22T12:00:00.000Z",
        }
        bad_remote = {
            "drive_file_id": "drv-bad",
            "relative_path": "RP2-9 Research Questions.pdf",
            "name": "RP2-9 Research Questions.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 100,
            "md5": "a" * 32,
            "sha256": None,
            "version": "1",
            "modified_time": "2026-12-22T12:00:00.000Z",
        }
        duplicate_remote = {
            "drive_file_id": "drv-dup",
            "relative_path": "Wittgenstein, Ludwig/Wittgenstein, Ludwig - On Certainty copy.pdf",
            "name": "Wittgenstein, Ludwig - On Certainty copy.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 200,
            "md5": "b" * 32,
            "sha256": None,
            "version": "1",
            "modified_time": "2026-12-22T12:00:00.000Z",
        }
        after = sync.upsert_remote_files(self.conn, [changed, remote[1], new_remote, bad_remote, duplicate_remote], baseline=False)
        self.assertEqual(after["new_pending"], 1)
        self.assertEqual(after["changed_pending"], 1)
        self.assertEqual(after["ignored"], 2)
        bad_row = self.conn.execute("SELECT state,last_error FROM reading_room_remote_files WHERE drive_file_id='drv-bad'").fetchone()
        self.assertEqual(bad_row["state"], "baseline")
        self.assertIn("ignored_research_proposal_or_questions", bad_row["last_error"])
        duplicate_row = self.conn.execute("SELECT state,last_error FROM reading_room_remote_files WHERE drive_file_id='drv-dup'").fetchone()
        self.assertEqual(duplicate_row["state"], "baseline")
        self.assertIn("ignored_duplicate_of:", duplicate_row["last_error"])
        self.conn.commit()

        fake = FakeDriveClient({"drv-new": new_bytes, "drv-1": changed_bytes}, {"drv-new": new_remote, "drv-1": changed})
        downloads = sync.process_pending_downloads(self.conn, fake, self.room, owner_id=1, limit=10)
        self.assertEqual(downloads["downloaded"], 1)
        self.assertEqual(downloads["updated"], 1)
        self.assertEqual(downloads["failed"], 0)
        self.conn.commit()
        new_row = self.conn.execute("SELECT * FROM reading_room_remote_files WHERE drive_file_id='drv-new'").fetchone()
        self.assertEqual(new_row["state"], "indexed")
        asset = self.conn.execute("SELECT * FROM reading_room_assets WHERE drive_file_id='drv-new'").fetchone()
        self.assertIsNotNone(asset)
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (asset["item_id"],)).fetchone()
        self.assertEqual((item["visibility"], item["metadata_state"], item["published_at"], json.loads(item["extra"])["arrival"]), ("private", "queued", None, "waiting"))
        self.assertEqual([row["status"] for row in self.conn.execute("SELECT status FROM enrichment_jobs WHERE item_id=?", (item["id"],))], ["queued"])
        self.assertIn("Wittgenstein", json.loads(item["authors"])[0])
        local_path = self.room / asset["relative_path"]
        self.assertTrue(str(asset["relative_path"]).startswith("Incoming/"))
        self.assertEqual(local_path.read_bytes(), new_bytes)
        original = self.room / self.rows[0]["relative_path"]
        self.assertEqual(original.read_bytes(), changed_bytes)
        updated_asset = self.conn.execute("SELECT * FROM reading_room_assets WHERE drive_file_id='drv-1'").fetchone()
        self.assertEqual(updated_asset["sha256"], hashlib.sha256(changed_bytes).hexdigest())


    def test_06_only_books_and_journals_are_eligible(self):
        self.assertFalse(reading_room.is_indexable_asset("Academic Library/The Reading Room/RP2-9 Research Questions.pdf", "RP2-9 Research Questions", "pdf")[0])
        self.assertFalse(reading_room.is_indexable_asset("Academic Library/The Reading Room/Proposal.pdf", "Research Proposal", "pdf")[0])
        self.assertFalse(reading_room.is_indexable_asset("Academic Library/The Reading Room/___MFA - Synthetic Encounters 2023-24/Portfolio.pdf", "Portfolio", "pdf")[0])
        self.assertFalse(reading_room.is_indexable_asset("Academic Library/The Reading Room/Golding, Johnny/Gramsci_s Democratic Theory/13. Index.pdf", "13. Index", "pdf")[0])
        self.assertFalse(reading_room.is_indexable_asset("Academic Library/The Reading Room/Paganelli Mattia Thesis.pdf", "Paganelli Mattia Thesis", "pdf")[0])
        self.assertFalse(reading_room.is_indexable_asset("Media/Recordings/Lecture.mp4", "Lecture", "mp4")[0])
        self.assertFalse(reading_room.is_indexable_asset("Academic Library/The Reading Room/Book/Book.docx", "Book", "docx")[0])
        self.assertTrue(reading_room.is_indexable_asset("Academic Library/The Reading Room/Wittgenstein, Ludwig/Wittgenstein, Ludwig - On Certainty.pdf", "On Certainty", "pdf")[0])
        winner, losers = reading_room.dedupe_records([
            {"asset_id": "a", "relative_path": "Academic Library/The Reading Room/Kant, Immanuel/Kant - Critique of Pure Reason.pdf", "extension": "pdf", "bytes": 1000, "working": {"title": "Critique of Pure Reason", "authors": ["Immanuel Kant"]}},
            {"asset_id": "b", "relative_path": "Academic Library/The Reading Room/Kant, Immanuel/Kant, Immanuel - Critique of Pure Reason.pdf", "extension": "pdf", "bytes": 5000, "working": {"title": "The Critique of Pure Reason", "authors": ["Immanuel Kant"]}},
        ])
        self.assertEqual([item["asset_id"] for item in winner], ["b"])
        self.assertEqual(losers[0][0]["asset_id"], "a")


class EmptyReadingRoom(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="babel-reading-room-refresh-")
        self.old_env = {key: os.environ.get(key) for key in ("BABEL_DATA_DIR", "BABEL_READING_ROOM_ROOT")}
        self.old_globals = (server.DATA_DIR, server.DB_PATH, server.VAULT, server.UPLOADS, server.READING_ROOM_ROOT)
        os.environ["BABEL_DATA_DIR"] = str(Path(self.tmp) / "data")
        os.environ["BABEL_READING_ROOM_ROOT"] = str(Path(self.tmp) / "room")
        server.DATA_DIR = Path(os.environ["BABEL_DATA_DIR"]).resolve()
        server.DB_PATH = server.DATA_DIR / "user-library.sqlite3"
        server.VAULT = server.DATA_DIR / "vault"
        server.UPLOADS = server.VAULT / "uploads"
        server.READING_ROOM_ROOT = Path(os.environ["BABEL_READING_ROOM_ROOT"]).resolve()
        server.init_db()
        self.conn = server.db()
        self.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'refresh_admin','refresh@example.invalid','Refresh','fake','admin','active')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        server.DATA_DIR, server.DB_PATH, server.VAULT, server.UPLOADS, server.READING_ROOM_ROOT = self.old_globals
        shutil.rmtree(self.tmp, ignore_errors=True)


class ReadingRoomDerivedRefresh(EmptyReadingRoom):
    def add_old_item(self, asset_id: str, rel: str, filename: str, *, title: str, authors: list[str], keywords: list[str], suggested_title: str | None = None):
        row = {
            "asset_id": asset_id, "relative_path": rel, "top_level": "Academic Library", "collection": "_Decolonialism Materials",
            "role": "collection_file", "extension": "pdf", "bytes": "100", "sha256": sha(asset_id.encode()),
            "suggested_index_action": "index_primary", "duplicate_group": "", "duplicate_of": "",
            "original_filename": filename, "source_container": "snapshot.zip", "source_member": "",
            "mtime_utc": "2026-12-22T00:00:00Z", "media_duration_s": "", "media_created_utc": "", "notes": "",
        }
        record = reading_room.build_item_record(row, asset_id, reading_room.deterministic_uuid("reading-room-item", asset_id), reading_room.deterministic_uuid("reading-room-file", asset_id))
        stamp = server.now_iso()
        reading_room.insert_item(self.conn, record, 1, stamp, "reading-room/" + rel)
        payload = json.loads(json.dumps(record["suggestion"]))
        payload.update({"title": suggested_title or title, "subtitle": None, "authors": authors, "year": None, "keywords": keywords, "subjects": []})
        self.conn.execute(
            "UPDATE items SET title=?,subtitle=NULL,authors=?,year=NULL,keywords=?,subjects=?,updated_at=? WHERE id=?",
            (title, json.dumps(authors), json.dumps(keywords), "[]", stamp, record["item_id"]),
        )
        self.conn.execute(
            "UPDATE enrichment_suggestions SET payload=?,confidence=?,prompt_version='reading-room-filename-v1' WHERE item_id=?",
            (json.dumps(payload), json.dumps(payload.get("confidence") or {}), record["item_id"]),
        )
        self.conn.commit()
        return record["item_id"]

    def test_refresh_styles_old_records_and_drops_format_keywords_from_the_index(self):
        item_id = self.add_old_item(
            "OLD1", "Academic Library/The Reading Room/_Decolonialism Materials/Copy of Saidiya Hartman. Venus in Two Acts (2008).pdf",
            "Copy of Saidiya Hartman. Venus in Two Acts (2008).pdf", title="Copy of Saidiya Hartman. Venus in Two Acts (2008)", authors=[], keywords=["PDF"],
        )
        edited_id = self.add_old_item(
            "OLD2", "Academic Library/The Reading Room/_Decolonialism Materials/panpsychism.pdf",
            "panpsychism.pdf", title="My Edited Title", authors=[], keywords=[], suggested_title="Panpsychism",
        )
        first = reading_room.refresh_derived_metadata(self.conn)
        self.conn.commit()
        self.assertEqual((first["seen"], first["updated"], first["skipped_edited"]), (2, 1, 1))
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertEqual(item["title"], "Venus in Two Acts")
        self.assertEqual(json.loads(item["authors"]), ["Saidiya Hartman"])
        self.assertEqual(item["year"], 2008)
        self.assertEqual(json.loads(item["keywords"]), [])
        self.assertEqual(self.conn.execute("SELECT title FROM items WHERE id=?", (edited_id,)).fetchone()[0], "My Edited Title")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH 'PDF'").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH 'Venus'").fetchone()[0], 1)
        second = reading_room.refresh_derived_metadata(self.conn)
        self.assertEqual((second["updated"], second["unchanged"], second["skipped_edited"]), (0, 1, 1))


class RecordingDrive(FakeDriveClient):
    def __init__(self, payloads: dict[str, bytes]):
        super().__init__(payloads, {})
        self.asked: list[str] = []

    def download_to(self, file_id: str, metadata: dict, destination: Path):
        self.asked.append(file_id)
        if file_id not in self.payloads:
            raise sync.DriveError("Google Drive download 404: File not found", 404)
        return super().download_to(file_id, metadata, destination)


class MadeUpAuth:
    def access_token(self, force: bool = False) -> str:
        return "made-up-token"


class DriveQueue(EmptyReadingRoom):
    SEEN = "2026-12-20T00:00:00.000Z"

    def remote(self, index: int, data: bytes, version: str = "1", **changes) -> dict:
        name = f"Maker, Ada - Invented Tale {chr(97 + index // 26)}{chr(97 + index % 26)}.pdf"
        return {
            "drive_file_id": f"made-up-{index:02d}", "relative_path": f"Maker, Ada/{name}", "name": name,
            "mime_type": "application/pdf", "size_bytes": len(data), "md5": hashlib.md5(data).hexdigest(),
            "sha256": None, "version": version, "modified_time": self.SEEN, **changes,
        }

    def scan(self, *remotes: dict) -> dict:
        counts = sync.upsert_remote_files(self.conn, list(remotes), baseline=False)
        self.conn.commit()
        return counts

    def download(self, client, limit: int = 25) -> dict:
        return sync.process_pending_downloads(self.conn, client, server.READING_ROOM_ROOT, 1, limit=limit)

    def row(self, index: int):
        return self.conn.execute("SELECT * FROM reading_room_remote_files WHERE drive_file_id=?", (f"made-up-{index:02d}",)).fetchone()

    def asset(self, index: int):
        return self.conn.execute("SELECT * FROM reading_room_assets WHERE drive_file_id=?", (f"made-up-{index:02d}",)).fetchone()

    def arrive(self, index: int, data: bytes) -> None:
        self.scan(self.remote(index, data))
        self.assertEqual(self.download(RecordingDrive({f"made-up-{index:02d}": data}))["downloaded"], 1)

    def assert_settled(self, index: int, version: str) -> None:
        drive = RecordingDrive({})
        self.download(drive)
        self.assertEqual(drive.asked, [])
        self.assertEqual((self.row(index)["state"], self.row(index)["version"], self.row(index)["last_error"]), ("indexed", version, None))
        self.assertEqual(self.asset(index)["remote_version"], version)


class ReadingRoomQueue(DriveQueue):
    def test_new_version_with_the_same_checksum_is_not_downloaded(self):
        data = b"%PDF-1.4 same\n"
        self.arrive(0, data)
        self.assertEqual(self.scan(self.remote(0, data, "2"))["changed_pending"], 0)
        self.assert_settled(0, "2")

    def test_missing_local_checksum_is_calculated_once_and_stored(self):
        data = b"%PDF-1.4 no checksum\n"
        self.arrive(0, data)
        self.conn.execute("UPDATE reading_room_assets SET md5=NULL")
        self.conn.commit()
        with mock.patch.object(sync, "file_md5", wraps=sync.file_md5) as calculated:
            self.scan(self.remote(0, data, "2"))
            self.scan(self.remote(0, data, "3"))
        self.assertEqual(calculated.call_count, 1)
        self.assertEqual(self.asset(0)["md5"], hashlib.md5(data).hexdigest())
        self.assert_settled(0, "3")

    def test_an_exchanged_book_is_not_overwritten_by_its_old_file(self):
        old, better = b"%PDF-1.4 two pages on a sheet\n", b"%PDF-1.4 single pages\n"
        for index, place in enumerate((server.DATA_DIR, server.READING_ROOM_ROOT, None)):
            with self.subTest(place=place):
                self.arrive(index, old)
                asset = self.asset(index)
                path = server.READING_ROOM_ROOT / asset["relative_path"]
                path.write_bytes(better)
                sha256 = hashlib.sha256(old).hexdigest()
                self.conn.execute("DELETE FROM file_sums")
                if place:
                    (place / "kept").mkdir(exist_ok=True)
                    (place / "kept" / "old.pdf").write_bytes(old)
                else:
                    shutil.rmtree(server.DATA_DIR / "kept")
                    shutil.rmtree(server.READING_ROOM_ROOT / "kept")
                    self.conn.execute("INSERT INTO file_sums(sha256,md5) VALUES(?,?)", (sha256, hashlib.md5(old).hexdigest()))
                self.conn.execute("UPDATE reading_room_assets SET md5=NULL,bytes=?,sha256=? WHERE asset_id=?", (len(better), hashlib.sha256(better).hexdigest(), asset["asset_id"]))
                self.conn.execute("UPDATE items SET extra=? WHERE id=?", (json.dumps({"replaced_file": {"kept_as": "kept/old.pdf", "sha256": sha256, "size_bytes": len(old)}}), asset["item_id"]))
                self.conn.commit()
                self.assertEqual(self.scan(self.remote(index, old, "2"))["changed_pending"], 0)
                self.assertEqual(path.read_bytes(), better)
                self.assertEqual(self.scan(self.remote(index, old + b"new", "3"))["changed_pending"], 1)

    def test_queued_files_with_the_same_checksum_leave_the_queue(self):
        data = b"%PDF-1.4 queued\n"
        self.arrive(0, data)
        for state in ("pending_download", "download_failed"):
            for md5 in (None, hashlib.md5(data).hexdigest()):
                with self.subTest(state=state, md5=md5):
                    self.conn.execute("UPDATE reading_room_remote_files SET state=?,version='2',last_error='404'", (state,))
                    self.conn.execute("UPDATE reading_room_assets SET md5=?", (md5,))
                    self.conn.commit()
                    self.scan(self.remote(0, data, "2"))
                    self.assert_settled(0, "2")

    def test_different_checksum_is_downloaded(self):
        old, new = b"%PDF-1.4 text one\n", b"%PDF-1.4 text two\n"
        self.arrive(0, old)
        self.assertEqual(self.scan(self.remote(0, new, "2"))["changed_pending"], 1)
        self.assertEqual(self.download(RecordingDrive({"made-up-00": new}))["updated"], 1)
        self.assertEqual((server.READING_ROOM_ROOT / self.asset(0)["relative_path"]).read_bytes(), new)
        self.assertEqual(self.row(0)["state"], "indexed")

    def test_missing_local_file_is_downloaded_again(self):
        data = b"%PDF-1.4 lost\n"
        self.arrive(0, data)
        path = server.READING_ROOM_ROOT / self.asset(0)["relative_path"]
        path.unlink()
        self.scan(self.remote(0, data, "2"))
        self.assertEqual(self.download(RecordingDrive({"made-up-00": data}))["updated"], 1)
        self.assertEqual(path.read_bytes(), data)

    def test_file_without_a_checksum_follows_the_version(self):
        data = b"%PDF-1.4 exported\n"
        self.arrive(0, data)
        self.scan(self.remote(0, data, "1", md5=None))
        self.download(RecordingDrive({"made-up-00": data}))
        self.assertEqual(self.scan(self.remote(0, data, "1", md5=None))["unchanged"], 1)
        self.assertEqual(self.scan(self.remote(0, data, "2", md5=None))["changed_pending"], 1)
        self.assertEqual(self.row(0)["state"], "pending_download")

    def test_a_google_document_is_not_a_book(self):
        document = self.remote(0, b"converted", md5=None, name="Invented Tale - Complete Book", relative_path="Maker, Ada/Invented Tale - Complete Book", mime_type="application/vnd.google-apps.document")
        sync.upsert_remote_files(self.conn, [document], baseline=True)
        self.scan({**document, "version": "2"})
        self.assertEqual(self.download(RecordingDrive({"made-up-00": b"%PDF-1.4 converted"}))["skipped"], 1)
        self.assertEqual((self.row(0)["state"], self.row(0)["last_error"]), ("baseline", "ignored_non_book_google_type"))
        self.assertEqual(self.scan({**document, "version": "3"})["changed_pending"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 0)

    def test_a_book_is_known_by_its_file_name_after_its_title_changed(self):
        self.arrive(0, b"%PDF-1.4 first\n")
        self.conn.execute("UPDATE items SET title='A Wholly Different Printed Title', authors='[]'")
        self.conn.commit()
        self.assertEqual(self.scan(self.remote(0, b"%PDF-1.4 first\n"), self.remote(0, b"%PDF-1.4 second\n", drive_file_id="made-up-77"))["ignored"], 1)

    def test_new_files_arrive_before_files_that_failed(self):
        failing = [self.remote(index, b"%PDF-1.4 unreachable\n") for index in range(30)]
        self.scan(*failing)
        self.conn.execute("UPDATE reading_room_remote_files SET state='download_failed',last_error='404',last_synced_at=?", (self.SEEN,))
        payloads = {f"made-up-{index}": f"%PDF-1.4 new {index}\n".encode() for index in (30, 31, 32)}
        fresh = [self.remote(index, payloads[f"made-up-{index}"]) for index in (30, 31, 32)]
        self.scan(*(dict(item, version="2", size_bytes=99) for item in failing), *fresh)
        self.conn.execute("UPDATE reading_room_remote_files SET first_seen_at=?", (self.SEEN,))
        self.conn.commit()
        drive = RecordingDrive(payloads)
        result = self.download(drive)
        self.assertEqual((result["downloaded"], result["failed"]), (3, 22))
        self.assertEqual(drive.asked[:3], sorted(payloads))

    def test_files_that_fail_take_turns(self):
        self.scan(*(self.remote(index, b"%PDF-1.4 unreachable\n") for index in range(7)))
        drive = RecordingDrive({})
        moments = (f"2026-12-21T00:{index // 60:02d}:{index % 60:02d}.000Z" for index in range(3600))
        with mock.patch.object(server, "now_iso", lambda: next(moments)):
            for _ in range(7):
                self.download(drive, limit=3)
        self.assertEqual(drive.asked, [f"made-up-{index % 7:02d}" for index in range(21)])

    def test_a_file_that_cannot_be_classified_does_not_stop_the_run(self):
        data = b"%PDF-1.4 behind\n"
        self.scan(self.remote(0, data), self.remote(1, data))
        classify = sync.classify_remote_for_index

        def refuse_first(remote, *args, **kwargs):
            if remote["name"] == self.remote(0, data)["name"]:
                raise ValueError("made-up fault")
            return classify(remote, *args, **kwargs)

        with mock.patch.object(sync, "classify_remote_for_index", refuse_first):
            result = self.download(RecordingDrive({"made-up-01": data}))
        self.assertEqual((result["downloaded"], result["failed"]), (1, 1))
        self.assertEqual(self.row(0)["state"], "download_failed")

    def drive_that_needs_keys(self, items: dict[str, dict], keys: dict[str, str], data: bytes):
        def answer(request):
            if request.url.path.endswith("/files"):
                return httpx.Response(200, json={"files": [item for item in items.values() if item.get("listed")]})
            file_id = request.url.path.rsplit("/", 1)[-1]
            expected = f"{file_id}/{keys[file_id]}" if file_id in keys else None
            if request.headers.get("X-Goog-Drive-Resource-Keys") != expected:
                return httpx.Response(404, text="File not found")
            if request.url.params.get("alt") == "media":
                return httpx.Response(200, content=data)
            return httpx.Response(200, json=items[file_id])

        real_client = httpx.Client
        patcher = mock.patch.object(sync.httpx, "Client", lambda **options: real_client(transport=httpx.MockTransport(answer), **options))
        patcher.start()
        self.addCleanup(patcher.stop)
        client = sync.DriveClient.__new__(sync.DriveClient)
        client.auth = MadeUpAuth()
        return client

    def test_resource_keys_are_kept_and_sent(self):
        data = b"%PDF-1.4 behind a key\n"

        def item(file_id: str, title: str, **extra) -> dict:
            return {"id": file_id, "name": f"Maker, Ada - {title}.pdf", "mimeType": "application/pdf", "size": str(len(data)), "md5Checksum": hashlib.md5(data).hexdigest(), "version": "1", **extra}

        items = {
            "keyed": item("keyed", "Locked Orchard", listed=True, resourceKey="key-one"),
            "open": item("open", "Unlocked Meadow", listed=True),
        }
        client = self.drive_that_needs_keys(items, {"keyed": "key-one"}, data)
        found = sync.scan_remote_tree(client, "made-up-root")
        self.assertEqual(found["errors"], [])
        self.scan(*found["files"])
        result = self.download(client)
        self.assertEqual((result["downloaded"], result["failed"]), (2, 0))
        states = {row["drive_file_id"]: row["state"] for row in self.conn.execute("SELECT * FROM reading_room_remote_files")}
        self.assertEqual(states, {"keyed": "indexed", "open": "indexed"})
        self.assertIn("resourceKey", sync.FILE_FIELDS.split(","))

    def test_shortcut_and_its_target_use_their_own_resource_keys(self):
        old, new = b"%PDF-1.4 before\n", b"%PDF-1.4 after\n"
        self.arrive(0, old)
        self.conn.execute(
            "UPDATE reading_room_remote_files SET state='pending_download',mime_type=?,md5=NULL,resource_key='key-two'", (sync.SHORTCUT_MIME,)
        )
        self.conn.commit()
        items = {
            "made-up-00": {"id": "made-up-00", "mimeType": sync.SHORTCUT_MIME, "shortcutDetails": {"targetId": "target", "targetResourceKey": "key-three"}},
            "target": {"id": "target", "name": "Target.pdf", "mimeType": "application/pdf", "md5Checksum": hashlib.md5(new).hexdigest()},
        }
        client = self.drive_that_needs_keys(items, {"made-up-00": "key-two", "target": "key-three"}, new)
        result = self.download(client)
        self.assertEqual((result["updated"], result["failed"]), (1, 0))
        self.assertEqual((server.READING_ROOM_ROOT / self.asset(0)["relative_path"]).read_bytes(), new)

    def test_older_database_gets_the_resource_key_column(self):
        self.conn.execute("ALTER TABLE reading_room_remote_files DROP COLUMN resource_key")
        self.conn.commit()
        server.init_db()
        self.assertIn("resource_key", {column["name"] for column in self.conn.execute("PRAGMA table_info(reading_room_remote_files)")})


def made_pdf(*pages, size=(300, 400), note="") -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for words in pages:
        picture = isinstance(words, bytes)
        layer = words[words.find(b"|") + 1:].decode() if picture and b"|" in words else "" if picture else words
        drawn = f"BT /F1 12 Tf 20 200 Td ({layer}) Tj ET".encode() if layer else b""
        resources = b"/Font << /F1 3 0 R >>"
        if picture:
            grey = hashlib.sha256(words.split(b"|")[0]).digest()[:16]
            objects.append(b"<< /Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 16 >>\nstream\n" + grey + b"\nendstream")
            resources += b" /XObject << /Im0 %d 0 R >>" % len(objects)
            drawn += b" q 300 0 0 400 0 0 cm /Im0 Do Q"
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawn), drawn))
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << %s >> /Contents %d 0 R >>" % (*size, resources, len(objects)))
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % kid for kid in kids))
    out, places = bytearray(b"%PDF-1.4\n%" + note.encode() + b"\n"), []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, table))


def made_epub(*chapters, title="Invented", cover=b"one") -> bytes:
    names = [f"c{number}.xhtml" for number in range(len(chapters))]
    items = "".join(f'<item id="i{number}" href="{name}" media-type="application/xhtml+xml"/>' for number, name in enumerate(names))
    refs = "".join(f'<itemref idref="i{number}"/>' for number in range(len(names)))
    package = f'<package xmlns="http://www.idpf.org/2007/opf"><metadata><title>{title}</title><meta name="cover" content="cover"/></metadata><manifest><item id="cover" href="cover.png" media-type="image/png"/>{items}</manifest><spine>{refs}</spine></package>'
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        book.writestr("book.opf", package)
        book.writestr("cover.png", cover)
        for name, words in zip(names, chapters):
            book.writestr(name, f"<html><body><p>{words}</p></body></html>")
    return made.getvalue()


class Scripts(unittest.TestCase):
    def test_each_script_starts_without_the_search_path_of_the_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"} | {"BABEL_DATA_DIR": folder}
            for name in ("reading_room_sync.py", "reading_room_cleanup.py", "reading_room_scans.py"):
                with self.subTest(name=name):
                    done = subprocess.run([sys.executable, "-B", str(ROOT / "babel" / name), "--help"], cwd=folder, env=env, capture_output=True, text=True, timeout=60)
                    self.assertEqual(done.returncode, 0, done.stderr[-600:])


class YearsInFileNames(unittest.TestCase):
    def test_a_year_of_the_title_is_not_the_year_of_publication(self):
        for name, year in (
            ("Writer - Letters, 1759-1799.pdf", None), ("Writer - Works 6 (1926 – 1932).pdf", None), ("Writer - Art Since 1945.pdf", None), ("Writer - Philosophy After 1781.pdf", None),
            ("Writer - A Book (1968).pdf", 1968), ("Writer_A_Book_1985.pdf", 1985),
        ):
            with self.subTest(name):
                self.assertEqual(reading_room.publication_year_from_name(name), year)


class ComparedEditions(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def same(self, before: bytes, after: bytes, *pages: int, extension: str = "pdf") -> bool:
        old, new = self.folder / "old", self.folder / "new"
        old.write_bytes(before)
        new.write_bytes(after)
        with self.assertNoLogs("editions") if before[:2] != b"no" else self.assertLogs("editions"):
            return editions.keeps_its_pages(old, new, extension, [set(pages)]) == [True]

    def test_only_the_pages_with_notes_must_be_the_same(self):
        before = made_pdf("one", "two", "three")
        for after, same in (
            (made_pdf("one", "two", "three", note="saved again"), True), (made_pdf("ONE", "two", "three"), True),
            (made_pdf("one", "2", "three"), False), (made_pdf("one", "two"), False), (made_pdf("new", "one", "two", "three"), False),
            (made_pdf("one", "two", "three", size=(300, 420)), False),
        ):
            with self.subTest(after=after[-200:]):
                self.assertIs(self.same(before, after, 2), same)
        self.assertFalse(self.same(before, before, 0))

    def test_a_scan_is_known_by_its_pictures(self):
        before = made_pdf(b"scan of one", b"scan of two")
        self.assertTrue(self.same(before, made_pdf(b"scan of one|words of one", b"scan of two|words of two"), 1, 2))
        self.assertFalse(self.same(before, made_pdf(b"scan of one", b"a better scan of two"), 1, 2))
        self.assertFalse(self.same(made_pdf(""), made_pdf("", note="blank"), 1))
        stamped = made_pdf(b"scan of one|stamp")
        self.assertTrue(self.same(stamped, made_pdf(b"scan of one|stamp and the words"), 1))
        self.assertFalse(self.same(stamped, made_pdf(b"scan of one|other words"), 1))

    def test_an_epub_is_known_by_its_chapters(self):
        before = made_epub("One", "Two")
        self.assertTrue(self.same(before, made_epub("One", "Two", title="Corrected", cover=b"two"), 1, extension="epub"))
        self.assertFalse(self.same(before, made_epub("One", "Two, corrected"), 1, extension="epub"))
        self.assertFalse(self.same(before, made_epub("Two", "One"), 1, extension="epub"))

    def test_what_cannot_be_compared_is_not_the_same(self):
        self.assertFalse(self.same(b"no book", b"no book", 1))
        self.assertFalse(self.same(b"words", b"words", 1, extension="txt"))


class NewEditions(DriveQueue):
    OLD = made_pdf("one", "two", "three")

    def setUp(self):
        super().setUp()
        for number, name in ((2, "reader"), (3, "marker"), (4, "keeper")):
            self.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'fake','member','active')", (number, name, f"{name}@example.invalid", name))
        self.arrive(0, self.OLD)
        self.item_id = self.conn.execute("SELECT id FROM items").fetchone()["id"]
        self.conn.execute("UPDATE items SET visibility='public', metadata_state='ready'")
        self.conn.commit()

    def user(self, number: int):
        return self.conn.execute("SELECT * FROM users WHERE id=?", (number,)).fetchone()

    def read(self, number: int, marks: dict | None = None, **book) -> None:
        body = {"base": 0, "by": "made-up", "book": {"pages": 3, "spread": 1, "look": {}, **book}}
        if marks:
            body["marks"] = {"tag": "made-up", "data": base64.b64encode(gzip.compress(json.dumps([*marks.items()]).encode())).decode()}
        reading_shelf.save(self.conn, self.user(number), self.item_id, "book", body, server.now_iso())

    def replace(self, data: bytes, version: str = "2") -> None:
        self.scan(self.remote(0, data, version))
        self.assertEqual(self.download(RecordingDrive({"made-up-00": data}))["updated"], 1)

    def records(self) -> dict[int, str]:
        return {row["user_id"]: row["sha256"] for row in self.conn.execute("SELECT user_id, sha256 FROM reading_shelf")}

    def own(self, number: int) -> list:
        return self.conn.execute("SELECT i.*, f.sha256, f.storage_key FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.owner_id=? AND i.id<>? ORDER BY i.id", (number, self.item_id)).fetchall()

    def test_an_edition_with_the_same_pages_reaches_everybody_with_their_notes(self):
        vault.keep(server, self.conn, self.user(3), self.item_id)
        self.read(2)
        self.read(3, {2: [{"tool": "pen"}]}, bookmarks=[1])
        self.read(1, {2: [{"tool": "pen"}]})
        kept = "SELECT user_id, revision, book, marks, marks_tag FROM reading_shelf ORDER BY user_id"
        before = [tuple(row) for row in self.conn.execute(kept)]
        new = made_pdf("ONE", "two", "three", note="corrected")
        self.replace(new)
        self.assertEqual((self.records(), [tuple(row) for row in self.conn.execute(kept)]), (dict.fromkeys((1, 2, 3), sha(new)), before))
        self.assertEqual([self.own(number) for number in (1, 2, 3)], [[], [], []])
        self.assertIsNotNone(vault.reference(self.conn, 3, self.item_id))

    def test_the_notes_keep_their_edition_if_the_pages_are_others(self):
        vault.keep(server, self.conn, self.user(3), self.item_id)
        vault.keep(server, self.conn, self.user(4), self.item_id)
        self.conn.execute("UPDATE kept_books SET details='{\"title\":\"My title\"}' WHERE user_id=3")
        self.conn.commit()
        for number, marks in ((1, {1: [{"tool": "pen"}]}), (2, None), (3, {3: [{"tool": "pencil"}]}), (4, None)):
            self.read(number, marks)
        new = made_pdf("preface", "one", "two", "three")
        self.replace(new)
        self.assertEqual(self.records(), {1: sha(self.OLD), 2: sha(new), 3: sha(self.OLD), 4: sha(new)})
        [mine], [admins] = self.own(3), self.own(1)
        self.assertEqual((mine["title"], mine["visibility"], admins["sha256"], self.own(2), self.own(4)), ("My title", "private", sha(self.OLD), [], []))
        self.assertEqual([server.resolve_storage_path(row["storage_key"]).read_bytes() for row in (mine, admins)], [self.OLD, self.OLD])
        self.assertEqual([tuple(row) for row in self.conn.execute("SELECT user_id, item_id FROM kept_books")], [(4, self.item_id)])
        self.assertEqual(self.conn.execute("SELECT page_count FROM item_files WHERE item_id=?", (self.item_id,)).fetchone()[0], 4)
        self.assertEqual(len(reading_shelf.books(self.conn, self.user(3))), 1)

    def test_a_bookmark_is_a_note_too_and_a_removed_book_is_none(self):
        self.read(2, bookmarks=[1])
        self.read(3, {1: [{"tool": "pen"}]})
        reading_shelf.remove(self.conn, self.user(3), self.item_id, "2027-01-01T00:00:00.000Z")
        self.replace(made_pdf("one", "2", "three"))
        self.assertEqual((len(self.own(2)), self.own(3)), (1, []))

    def test_a_book_from_right_to_left_counts_its_pages_from_the_other_end(self):
        self.read(2, {1: [{"tool": "pen"}]}, rtl=True, turned=3)
        self.replace(made_pdf("ONE", "two", "three"))
        self.assertEqual(self.own(2), [])
        self.replace(made_pdf("ONE", "two", "THREE"), "3")
        self.assertEqual(len(self.own(2)), 1)

    def test_a_double_that_a_member_has_already_becomes_the_file_of_the_library(self):
        data = made_pdf("a", "b", note="double")
        item_id = "00000000-0000-4000-8000-000000000001"
        with vault.arriving(server, item_id) as path:
            vault.store(server, self.conn, self.user(4), item_id, vault.write(path, [data]), "mine.pdf", {"kind": "book", "title": "Mine", "metadata_state": "ready"})
        self.replace(data)
        vault.tidy(server, self.conn)
        self.assertEqual((self.own(4), [row["item_id"] for row in self.conn.execute("SELECT item_id FROM kept_books WHERE user_id=4")]), ([], [self.item_id]))

    def test_a_book_that_the_clean_up_removes_stays_with_its_keepers(self):
        vault.keep(server, self.conn, self.user(4), self.item_id)
        asset = self.asset(0)
        record = {"item_id": self.item_id, "asset_id": asset["asset_id"], "drive_file_id": asset["drive_file_id"]}
        reading_room_cleanup.apply_cleanup(self.conn, {"removals": [{"record": record, "reason": "made up"}], "by_reason": {}, "removed_bytes": 0})
        self.conn.commit()
        self.assertEqual([own["sha256"] for own in self.own(4)], [sha(self.OLD)])


if __name__ == "__main__":
    unittest.main()
