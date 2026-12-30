from __future__ import annotations

import hashlib
import http.client
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
ADMIN, MEMBER, OTHER = 1, 2, 3
TOKEN = "files-csrf-token-1234567890"


class FileActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="babel-files-test-"))
        cls.room = cls.tmp / "reading-room"
        cls.room.mkdir()
        cls.env = patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.tmp / "data"), "BABEL_READING_ROOM_ROOT": str(cls.room)})
        cls.env.start()
        spec = importlib.util.spec_from_file_location("babel_server_files_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.mod
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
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
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def make_item(self, ext="txt", mime="text/plain; charset=utf-8", owner=MEMBER, room=False):
        item_id = str(uuid.uuid4())
        data = f"made-up content {item_id}".encode()
        key = f"reading-room/{item_id}.{ext}" if room else f"uploads/{item_id}/original.{ext}"
        path = self.room / f"{item_id}.{ext}" if room else self.mod.VAULT / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES(?,?,'book','Synthetic','[]','private')", (item_id, owner))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), item_id, key, f"notes.{ext}", ext, mime, len(data), hashlib.sha256(data).hexdigest()),
        )
        self.conn.commit()
        return item_id, path

    def req(self, method, path, uid=MEMBER, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        headers = {"Cookie": f"babel_session={self.tokens[uid]}; babel_csrf={TOKEN}", "X-CSRF-Token": TOKEN, "Connection": "close"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection.request(method, "/api/v2" + path, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        raw = response.read()
        found = {key.lower(): value for key, value in response.getheaders()}
        connection.close()
        payload = json.loads(raw) if found.get("content-type", "").startswith("application/json") else raw
        return response.status, payload, found

    def row(self, item_id):
        return self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()

    def test_safari_icon_addresses_answer_with_images_to_visitors(self):
        for path, kind in (("/favicon.ico", "image/x-icon"), ("/favicon.svg", "image/svg+xml"), ("/apple-touch-icon.png?v=2", "image/png")):
            connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
            connection.request("GET", path, headers={"Connection": "close"})
            response = connection.getresponse()
            self.assertEqual((response.status, response.getheader("Content-Type")), (200, kind), path)
            self.assertTrue(response.read(), path)
            connection.close()

    def test_the_backlog_says_what_is_missing_and_can_be_worked_off_at_once(self):
        ids = [self.make_item()[0] for _ in range(3)]
        self.conn.executemany("UPDATE items SET metadata_state='ready' WHERE id=?", [(one,) for one in ids])
        self.conn.execute("UPDATE items SET year=2001, publisher='Made Press' WHERE id=?", (ids[0],))
        self.conn.execute("UPDATE items SET kind='journal', title='Made & Studied, Issue 4', journal_name='The Made & Studied', year=2001 WHERE id=?", (ids[1],))
        self.conn.execute("INSERT INTO enrichment_jobs(item_id,status) VALUES(?,'needs_review')", (ids[2],))
        self.conn.commit()

        def seen(one):
            item = self.req("GET", f"/items/{one}")[1]["item"]
            return item["job"]["state"], item["attention"] and (item["attention"]["why"], item["attention"]["missing"])

        self.assertEqual([seen(one) for one in ids], [("succeeded", ("missing", ["authors"])), ("succeeded", None), ("succeeded", ("missing", ["authors", "year", "publisher"]))])
        send = lambda action, chosen, uid=ADMIN: self.req("POST", "/admin/worker/entries", uid=uid, body={"action": action, "ids": chosen})
        self.assertEqual(send("retry", ids, MEMBER)[0], 403)
        for bad in (("forget", ids), ("retry", []), ("retry", "all"), ("retry", [1])):
            self.assertEqual(send(*bad)[0], 400, bad)
        self.assertEqual(send("complete", [ids[0], "nothing"])[1]["done"], [ids[0]])
        self.assertIsNone(seen(ids[0])[1])
        self.assertEqual(send("reopen", [ids[0]])[1]["done"], [ids[0]])
        self.assertEqual(seen(ids[0])[1], ("missing", ["authors"]))
        self.assertEqual(send("retry", [ids[0], ids[2], ids[2]])[1]["done"], [ids[0], ids[2]])
        self.assertEqual([seen(ids[0]), seen(ids[2])], [("queued", None)] * 2)
        self.assertEqual((send("retry", ids[:1])[1]["done"], send("complete", ids[:1])[1]["done"]), ([], []))

    def test_two_people_in_a_file_name_stay_two_people(self):
        import reading_room
        for name, wanted in (
            ("Writer, Ada_ Ben Maker (eds.)", ["Ada Writer", "Ben Maker"]), ("Writer, Ada_ Maker, Ben", ["Ada Writer", "Ben Maker"]), ("Writer, Ada; Ben Maker", ["Ada Writer", "Ben Maker"]),
            ("D_Atelier, Ada", ["Ada D'Atelier"]), ("Writer, Ada", ["Ada Writer"]),
        ):
            with self.subTest(name):
                self.assertEqual(reading_room.parse_people(name), wanted)

    def test_a_title_from_a_person_settles_the_review(self):
        item_id, _ = self.make_item()
        self.conn.execute("UPDATE items SET metadata_state='review' WHERE id=?", (item_id,))
        self.conn.execute("INSERT INTO enrichment_jobs(item_id,status) VALUES(?,'needs_review')", (item_id,))
        self.conn.commit()
        before = self.req("GET", f"/items/{item_id}")[1]["item"]
        after = self.req("PATCH", f"/items/{item_id}", body={"title": "My Garden", "authors": ["Ada Maker"], "year": 2020, "publisher": "Made Press"})[1]["item"]
        self.assertEqual((before["job"]["state"], before["attention"]["why"], after["job"]["state"], after["attention"]), ("needs_review", "title", "succeeded", None))

    def test_rename_changes_the_download_name_only(self):
        item_id, path = self.make_item()
        status, payload, _ = self.req("PATCH", f"/items/{item_id}", body={"fileName": "field notes.txt"})
        self.assertEqual((status, payload["item"]["file"]["name"]), (200, "field notes.txt"))
        _, _, headers = self.req("GET", f"/items/{item_id}/download")
        self.assertIn('filename="field notes.txt"', headers["content-disposition"])
        self.assertTrue(path.is_file())

    def test_rename_refuses_bad_names_and_other_members(self):
        item_id, _ = self.make_item()
        for name in ("", "   ", "notes.pdf", "notes", "../notes.txt", "a\\b.txt", 'a"b.txt', "x" * 200 + ".txt", ".txt"):
            with self.subTest(name=name):
                status, _, _ = self.req("PATCH", f"/items/{item_id}", body={"fileName": name})
                self.assertEqual(status, 400)
        status, _, _ = self.req("PATCH", f"/items/{item_id}", uid=OTHER, body={"fileName": "taken.txt"})
        self.assertEqual(status, 404)
        stored = self.conn.execute("SELECT original_filename FROM item_files WHERE item_id=?", (item_id,)).fetchone()[0]
        self.assertEqual(stored, "notes.txt")

    def test_open_is_inline_only_for_safe_types(self):
        text_id, _ = self.make_item()
        other_id, _ = self.make_item("epub", "application/epub+zip")
        _, _, opened = self.req("GET", f"/items/{text_id}/download?inline=1")
        self.assertTrue(opened["content-disposition"].startswith("inline;"))
        self.assertEqual(opened["content-security-policy"], "sandbox")
        for path in (f"/items/{text_id}/download", f"/items/{other_id}/download?inline=1"):
            _, _, headers = self.req("GET", path)
            self.assertTrue(headers["content-disposition"].startswith("attachment;"), path)

    def upload(self, kind, filename, data, uid=MEMBER):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        headers = {"Cookie": f"babel_session={self.tokens[uid]}; babel_csrf={TOKEN}", "X-CSRF-Token": TOKEN, "Connection": "close"}
        connection.request("POST", f"/api/v2/items/upload?kind={kind}&filename={filename}", data, headers)
        response = connection.getresponse()
        payload = json.loads(response.read())
        connection.close()
        return response.status, payload

    def set_quota(self, size):
        self.addCleanup(self.conn.commit)
        self.addCleanup(self.conn.execute, "DELETE FROM settings WHERE key='user_quota_bytes'")
        self.conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('user_quota_bytes',?)", (str(size),))
        self.conn.commit()

    def test_book_and_journal_uploads_keep_their_kind(self):
        for kind in ("book", "journal"):
            with self.subTest(kind=kind):
                status, payload = self.upload(kind, f"{kind}.pdf", b"%PDF-1.4 made-up " + kind.encode())
                self.assertEqual((status, payload["item"]["kind"]), (201, kind))
                self.assertTrue(payload["item"]["file"]["countsTowardQuota"])

    def test_an_uploaded_file_can_switch_between_book_and_journal(self):
        item_id, _ = self.make_item("pdf", "application/pdf")
        for state in ("queued", "enriching", "review", "ready"):
            for kind in ("journal", "book"):
                with self.subTest(state=state, kind=kind):
                    self.conn.execute("UPDATE items SET metadata_state=? WHERE id=?", (state, item_id))
                    self.conn.commit()
                    status, payload, _ = self.req("PATCH", f"/items/{item_id}", body={"kind": kind})
                    self.assertEqual((status, payload["item"]["kind"]), (200, kind))
        self.assertEqual(self.req("PATCH", f"/items/{item_id}", uid=OTHER, body={"kind": "journal"})[0], 404)
        self.req("PATCH", f"/items/{item_id}", body={"kind": "image"})
        self.assertEqual(self.row(item_id)["kind"], "book")

    def test_a_book_only_format_cannot_become_a_journal(self):
        item_id, _ = self.make_item("txt")
        self.assertEqual(self.req("PATCH", f"/items/{item_id}", body={"kind": "journal"})[0], 400)
        self.assertEqual(self.row(item_id)["kind"], "book")

    def test_switching_to_journal_reconciles_a_completed_worker_warning(self):
        item_id, _ = self.make_item("pdf", "application/pdf")
        payload = {
            "schema_version": "1.0", "detected_kind": "journal", "title": "A Journal Article", "subtitle": None,
            "authors": ["A. Writer"], "language": "en", "year": None, "publisher": None, "isbn": None,
            "journal_name": None, "issn": None, "volume": None, "issue": None, "pages": None, "doi": None,
            "abstract": None, "description": None, "keywords": [], "subjects": [],
            "confidence": {"kind": 0.9, "title": 0.92, "authors": 0.9, "language": 0.9, "year": 0.2},
            "warnings": ["missing_journal_masthead"],
        }
        self.conn.execute("UPDATE items SET metadata_state='review' WHERE id=?", (item_id,))
        cur = self.conn.execute("INSERT INTO enrichment_jobs(item_id,status,phase,progress,attempts,max_attempts,worker_id,finished_at) VALUES(?,'needs_review','extract',100,1,3,'worker-old',?)", (item_id, self.mod.now_iso()))
        self.conn.execute(
            "INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,?,?,?,'model','deepseek-flash','metadata-v3',?)",
            (item_id, cur.lastrowid, json.dumps(payload), json.dumps(payload["confidence"]), self.mod.now_iso()),
        )
        self.conn.commit()
        status, result, _ = self.req("PATCH", f"/items/{item_id}", body={"kind": "journal"})
        self.assertEqual(status, 200)
        self.assertEqual(result["item"]["kind"], "journal")
        self.assertEqual(result["item"]["job"]["state"], "succeeded")
        self.assertEqual(self.row(item_id)["metadata_state"], "ready")

    def test_reading_room_files_do_not_use_the_upload_allowance(self):
        room_id, _ = self.make_item(owner=ADMIN, room=True)
        self.conn.execute("UPDATE item_files SET size_bytes=? WHERE item_id=?", (10**12, room_id))
        self.set_quota(10**6)
        status, payload = self.upload("journal", "article.pdf", b"%PDF-1.4 made-up allowance", ADMIN)
        self.assertEqual((status, payload["item"]["kind"]), (201, "journal"))
        _, me, _ = self.req("GET", "/me", uid=ADMIN)
        self.assertLess(me["usage"]["bytes"], me["usage"]["quota"])
        _, room, _ = self.req("GET", f"/items/{room_id}", uid=ADMIN)
        self.assertFalse(room["item"]["file"]["countsTowardQuota"])

    def test_uploads_over_the_allowance_are_still_refused(self):
        self.make_item(owner=OTHER)
        self.set_quota(10)
        status, payload = self.upload("journal", "large.pdf", b"%PDF-1.4 made-up and over", OTHER)
        self.assertEqual((status, payload["error"]), (413, "quota"))

    def test_permanent_delete_needs_the_trash_and_removes_the_upload(self):
        item_id, path = self.make_item()
        status, _, _ = self.req("DELETE", f"/items/{item_id}?permanent=1")
        self.assertEqual(status, 409)
        self.assertEqual(self.req("DELETE", f"/items/{item_id}")[0], 200)
        self.assertEqual(self.req("DELETE", f"/items/{item_id}?permanent=1", uid=OTHER)[0], 404)
        self.assertEqual(self.req("DELETE", f"/items/{item_id}?permanent=1")[0], 200)
        self.assertIsNone(self.row(item_id))
        self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())
        detail = self.conn.execute("SELECT detail_json FROM audit_log WHERE target_id=? ORDER BY id DESC LIMIT 1", (item_id,)).fetchone()[0]
        self.assertEqual(json.loads(detail), {"permanent": True})

    def test_permanent_delete_keeps_reading_room_files(self):
        item_id, path = self.make_item(room=True)
        self.req("DELETE", f"/items/{item_id}")
        self.assertEqual(self.req("DELETE", f"/items/{item_id}?permanent=1")[0], 200)
        self.assertIsNone(self.row(item_id))
        self.assertTrue(path.is_file())

    def test_member_cannot_undo_or_purge_an_admin_removal(self):
        item_id, path = self.make_item()
        self.assertEqual(self.req("POST", f"/admin/items/{item_id}/moderate", uid=ADMIN, body={"action": "remove"})[0], 200)
        self.assertEqual(self.req("DELETE", f"/items/{item_id}")[0], 200)
        self.assertEqual(self.row(item_id)["deleted_by"], ADMIN)
        self.assertEqual(self.req("POST", f"/items/{item_id}/restore", body={})[0], 403)
        self.assertEqual(self.req("DELETE", f"/items/{item_id}?permanent=1")[0], 403)
        self.assertTrue(path.is_file())
        self.assertEqual(self.req("DELETE", f"/items/{item_id}?permanent=1", uid=ADMIN)[0], 200)
        self.assertFalse(path.exists())

    def test_trash_reports_when_and_by_whom(self):
        item_id, _ = self.make_item()
        self.req("DELETE", f"/items/{item_id}")
        _, payload, _ = self.req("GET", "/client-state")
        item = next(entry for entry in payload["state"]["items"] if entry["id"] == item_id)
        self.assertEqual(item["deletedBy"], MEMBER)
        self.assertGreater(item["purgeAfter"], item["deletedAt"])


class TimeStampTests(unittest.TestCase):
    SCRIPT = """
const t = await import(process.argv[1])
const at = Date.UTC(2026, 11, 3, 4, 5)
console.log(JSON.stringify([
  t.stamp(at, at), t.stamp(at, Date.UTC(2027, 0, 1)), t.dayStamp(at), t.monthStamp(at), t.stamp(0), t.stamp(null),
  t.ageStamp(30e3), t.ageStamp(5 * 60e3), t.ageStamp(3 * 3600e3), t.ageStamp(72 * 3600e3),
]))
"""

    def test_times_use_the_short_flight_form(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        module = (ROOT / "babel" / "frontend" / "src" / "library" / "time.ts").as_uri()
        done = subprocess.run(
            [node, "--no-warnings", "--experimental-strip-types", "--input-type=module", "-e", self.SCRIPT, module],
            capture_output=True, text=True, encoding="utf-8", env={**os.environ, "TZ": "UTC"}, timeout=60,
        )
        if "bad option" in done.stderr:
            self.skipTest("Node.js cannot run TypeScript")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), ["03DEC 04:05", "03DEC26", "03DEC26", "DEC26", "—", "—", "now", "5m", "3h", "3d"])


class UploadRefusalTests(unittest.TestCase):
    SCRIPT = """
const { uploadRefusal } = await import(process.argv[1])
console.log(JSON.stringify([
  { error: 'quota' }, { error: 'duplicate' }, { error: 'too_large' }, { error: 'bad_type' },
  { error: { code: 'quota_exceeded' } }, { error: { code: 'file_too_large' } }, { error: { code: 'unsupported_type' } }, null,
].map((reply) => uploadRefusal(reply) ?? null)))
"""

    def test_the_page_reads_the_reason_for_a_refused_upload(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        module = (ROOT / "babel" / "frontend" / "src" / "library" / "upload-refusal.ts").as_uri()
        done = subprocess.run(
            [node, "--no-warnings", "--experimental-strip-types", "--input-type=module", "-e", self.SCRIPT, module],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        if "bad option" in done.stderr:
            self.skipTest("Node.js cannot run TypeScript")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), ["quota", "duplicate", "too_large", "bad_type", "quota", "too_large", "bad_type", None])


if __name__ == "__main__":
    unittest.main()
