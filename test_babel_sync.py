from __future__ import annotations

import gzip
import hashlib
import http.client
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
ADMIN, MEMBER, OTHER = 1, 2, 3
TOKEN = "sync-csrf-token-1234567890"
JOB = "a" * 32
BROKEN = "b" * 32
FILE = bytes(range(256)) * 4096


class FakeCatalogue(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/search"):
            body = json.dumps([{"title": "Made-up record", "n": n} for n in range(200)]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        broken = BROKEN in self.path
        wanted = self.headers.get("Range")
        body = FILE[100:200] if wanted == "bytes=100-199" else FILE
        self.send_response(206 if wanted else 200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", 'attachment; filename="made-up.pdf"')
        if wanted:
            self.send_header("Content-Range", f"bytes 100-199/{len(FILE)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[:1000] if broken else body)
        if broken:
            self.close_connection = True


class LibrarySyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="babel-sync-test-"))
        (cls.tmp / "room").mkdir()
        cls.page = cls.tmp / "page.html"
        cls.page.write_text("<!doctype html><title>Made-up page</title>" + "x" * 5000, encoding="utf-8")
        cls.env = patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.tmp / "data"), "BABEL_READING_ROOM_ROOT": str(cls.tmp / "room"), "BABEL_PAGE": str(cls.page)})
        cls.env.start()
        spec = importlib.util.spec_from_file_location("babel_server_sync_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.mod
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.catalogue = ThreadingHTTPServer(("127.0.0.1", 0), FakeCatalogue)
        cls.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{cls.catalogue.server_address[1]}"
        cls.conn = sqlite3.connect(cls.mod.DB_PATH, timeout=10)
        cls.conn.row_factory = sqlite3.Row
        cls.tokens = {}
        for uid, name, role in ((ADMIN, "admin_synth", "admin"), (MEMBER, "member_synth", "member"), (OTHER, "other_synth", "member")):
            cls.conn.execute(
                "INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'fake-secret',?,'active')",
                (uid, name, f"{name}@example.invalid", name, role),
            )
            cls.tokens[uid] = cls.mod.make_session(cls.conn, uid)
        cls.conn.commit()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        for service in (cls.httpd, cls.catalogue):
            threading.Thread(target=service.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        for service in (cls.httpd, cls.catalogue):
            service.shutdown()
            service.server_close()
        cls.mod.library_feed().close()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def change(self, sql, *values):
        self.conn.execute(sql, values)
        self.conn.commit()

    def make_item(self, owner=MEMBER, visibility="private"):
        item_id = str(uuid.uuid4())
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES(?,?,'book','Synthetic','[]',?)", (item_id, owner, visibility))
        self.change(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'notes.txt','txt','text/plain',10,?)",
            str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.txt", hashlib.sha256(item_id.encode()).hexdigest(),
        )
        return item_id

    def get(self, path, uid=MEMBER, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        cookie = f"babel_session={self.tokens[uid]}; babel_csrf={TOKEN}" if uid else f"babel_csrf={TOKEN}"
        connection.request("GET", path, headers={"Cookie": cookie, **{key.replace("_", "-"): value for key, value in headers.items()}})
        response = connection.getresponse()
        try:
            raw = response.read()
        except http.client.IncompleteRead as cut:
            raw = cut.partial
        connection.close()
        return response.status, raw, {key.lower(): value for key, value in response.getheaders()}

    def state(self, uid=MEMBER, since=""):
        status, raw, _ = self.get(f"/api/v2/client-state?since={since}" if since else "/api/v2/client-state", uid)
        return json.loads(raw) if status == 200 else None

    def test_nothing_is_sent_when_nothing_changed(self):
        self.make_item()
        cursor = self.state()["cursor"]
        status, raw, _ = self.get(f"/api/v2/client-state?since={cursor}")
        self.assertEqual((status, raw), (204, b""))

    def test_only_the_changed_item_is_sent(self):
        kept, renamed = self.make_item(), self.make_item()
        first = self.state()
        self.assertLessEqual({kept, renamed}, {item["id"] for item in first["state"]["items"]})
        self.change("UPDATE items SET title='New title' WHERE id=?", renamed)
        after = self.state(since=first["cursor"])
        self.assertEqual([(item["id"], item["meta"]["title"]) for item in after["items"]], [(renamed, "New title")])
        self.assertEqual((after["changes"], after["gone"]), ({}, []))
        self.assertIsNone(self.state(since=after["cursor"]))

    def test_file_and_worker_changes_reach_the_reader(self):
        item_id = self.make_item()
        cursor = self.state()["cursor"]
        self.change("UPDATE item_files SET page_count=12 WHERE item_id=?", item_id)
        after = self.state(since=cursor)
        self.assertEqual(after["items"][0]["file"]["pages"], 12)
        self.change("INSERT INTO enrichment_jobs(item_id,status,phase,progress,available_at) VALUES(?,'running','extract',40,'2026-12-25T00:00:00Z')", item_id)
        working = self.state(since=after["cursor"])
        self.assertEqual((working["items"][0]["job"]["state"], working["items"][0]["job"]["progress"]), ("extracting", 40))

    def test_an_item_made_private_leaves_other_members(self):
        item_id = self.make_item(owner=OTHER, visibility="public")
        cursor = self.state()["cursor"]
        self.change("UPDATE items SET visibility='private' WHERE id=?", item_id)
        after = self.state(since=cursor)
        self.assertEqual((after["items"], after["gone"]), ([], [item_id]))
        self.change("UPDATE items SET visibility='public' WHERE id=?", item_id)
        back = self.state(since=cursor)
        self.assertEqual(([item["id"] for item in back["items"]], back["gone"]), ([item_id], []))

    def test_private_items_of_others_are_never_named(self):
        cursor = self.state()["cursor"]
        item_id = self.make_item(owner=OTHER)
        self.assertIsNone(self.state(since=cursor))
        self.change("UPDATE items SET title='Still private' WHERE id=?", item_id)
        self.change("DELETE FROM items WHERE id=?", item_id)
        self.assertIsNone(self.state(since=cursor))

    def test_deleted_items_leave_their_owner_and_the_admin(self):
        item_id = self.make_item()
        before = {uid: self.state(uid)["cursor"] for uid in (MEMBER, ADMIN)}
        self.change("DELETE FROM items WHERE id=?", item_id)
        for uid, cursor in before.items():
            with self.subTest(uid=uid):
                self.assertEqual(self.state(uid, cursor)["gone"], [item_id])

    def test_a_cursor_only_works_for_the_person_it_was_made_for(self):
        self.make_item(owner=ADMIN)
        cursor = self.state(ADMIN)["cursor"]
        for uid in (MEMBER, None):
            with self.subTest(uid=uid):
                answer = self.state(uid, cursor)
                self.assertEqual(answer["state"]["viewerId"], uid)
        for wrong in ("x", "a/b", cursor.replace("admin", "member"), cursor + ".1"):
            with self.subTest(cursor=wrong):
                self.assertIn("state", self.state(ADMIN, wrong))

    def test_only_the_changed_section_is_sent(self):
        cursor = self.state()["cursor"]
        self.change("INSERT OR REPLACE INTO settings(key,value) VALUES('invite_ttl_hours','48')")
        after = self.state(since=cursor)
        self.assertEqual(list(after["changes"]), ["settings"])
        self.assertEqual(after["changes"]["settings"]["inviteDays"], 2)

    def test_a_heartbeat_is_news_only_when_the_worker_stops(self):
        beat = "INSERT INTO worker_heartbeats(worker_id,version,model_label,last_seen,state) VALUES('made-up','1','made-up-model',?,?) ON CONFLICT(worker_id) DO UPDATE SET last_seen=excluded.last_seen, state=excluded.state"
        self.change(beat, self.mod.iso_after(seconds=-9), "idle")
        cursor = self.state()["cursor"]
        self.change(beat, self.mod.iso_after(seconds=-3), "idle")
        self.assertIsNone(self.state(since=cursor))
        self.change(beat, self.mod.iso_after(seconds=-2), "offline")
        worker = self.state(since=cursor)["changes"]["worker"]
        self.assertFalse(worker["online"])
        self.assertGreater(worker["lastHeartbeat"], 0)

    def test_the_admin_reads_a_message_as_it_was_sent_without_its_link(self):
        details = {"display_name": "Reader One", "invitation_url": "https://library.invalid/register?token=secret-link", "expiry_hours": 168, "expires_at": "2026-12-31T10:00:00Z"}
        number, _ = self.mod.enqueue_mail(self.conn, "waitlist_approved", "reader.one@example.invalid", details)
        self.conn.commit()
        listed = next(mail for mail in self.state(ADMIN)["state"]["outbox"] if mail["id"] == number)
        self.assertEqual(set(listed), {"id", "template", "recipient", "status", "createdAt"})
        status, raw, _ = self.get(f"/api/v2/admin/outbox/{number}", ADMIN)
        letter = json.loads(raw)
        self.assertEqual((status, letter["subject"]), (200, "Your invitation to The Library of Babel"))
        for part in ("Hello Reader One", "for reader.one@example.invalid", "on 31 December 2026", "[link hidden]"):
            self.assertIn(part, letter["body"])
        self.assertNotIn("secret-link", raw.decode())
        self.assertEqual(self.get(f"/api/v2/admin/outbox/{number}", MEMBER)[0], 403)
        self.assertEqual(self.get("/api/v2/admin/outbox/999999", ADMIN)[0], 404)

    def test_a_sent_message_keeps_its_words_but_not_its_link(self):
        kept = self.mod.mail_details({"display_name": "Reader One", "reset_url": "https://library.invalid/reset-password?token=secret-link", "expiry_minutes": 60})
        self.assertEqual(kept, {"display_name": "Reader One", "expiry_minutes": 60})

    def test_answers_are_compressed_for_browsers(self):
        for _ in range(4):
            self.make_item()
        _, plain, headers = self.get("/api/v2/client-state")
        self.assertNotIn("content-encoding", headers)
        _, packed, headers = self.get("/api/v2/client-state", Accept_Encoding="gzip, br")
        self.assertEqual(headers["content-encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(packed))["state"], json.loads(plain)["state"])
        self.assertLess(len(packed), len(plain) / 2)

    def test_the_page_is_sent_once(self):
        status, packed, headers = self.get("/", uid=None, Accept_Encoding="gzip")
        self.assertEqual((status, gzip.decompress(packed)), (200, self.page.read_bytes()))
        for mark in (headers["etag"], "W/" + headers["etag"]):
            with self.subTest(mark=mark):
                status, raw, _ = self.get("/me", uid=None, Accept_Encoding="gzip", If_None_Match=mark)
                self.assertEqual((status, raw), (304, b""))
        status, raw, _ = self.get("/", uid=None, If_None_Match=headers["etag"])
        self.assertEqual((status, raw), (200, self.page.read_bytes()))

    def test_downloads_pass_through_whole_and_in_parts(self):
        status, raw, headers = self.get(f"/api/jobs/{JOB}/file")
        self.assertEqual((status, raw, headers["content-disposition"]), (200, FILE, 'attachment; filename="made-up.pdf"'))
        status, raw, headers = self.get(f"/api/jobs/{JOB}/file", Range="bytes=100-199")
        self.assertEqual((status, raw, headers["content-range"]), (206, FILE[100:200], f"bytes 100-199/{len(FILE)}"))

    def test_a_download_that_breaks_off_is_not_padded(self):
        status, raw, headers = self.get(f"/api/jobs/{BROKEN}/file")
        self.assertEqual((status, raw, headers["content-length"]), (200, FILE[:1000], str(len(FILE))))

    def test_catalogue_answers_are_compressed(self):
        _, plain, _ = self.get("/search?q=made-up")
        _, packed, headers = self.get("/search?q=made-up", Accept_Encoding="gzip")
        self.assertEqual((headers["content-encoding"], gzip.decompress(packed)), ("gzip", plain))


if __name__ == "__main__":
    unittest.main()
