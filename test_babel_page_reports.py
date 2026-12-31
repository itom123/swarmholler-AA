from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import sqlite3
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.parse
import uuid
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parent / "babel"))
import page_reports
import test_babel_reading as reading_tests


def sighting(item: str = "ab000001") -> dict:
    return {"item": item, "sha256": "a" * 64, "page": 7, "to": "fr", "layout": "place", "shape": "desk", "numbers": {"lines": 4, "touching": 0, "left": 0.1}}


PICTURE = "/9j/4AAQSkZJRgABAQAAAQABAAD//gANd2hvIHRvb2sgaXT/2wBDABsSFBcUERsXFhceHBsgKEIrKCUlKFE6PTBCYFVlZF9VXVtqeJmBanGQc1tdhbWGkJ6jq62rZ4C8ybqmx5moq6T/2wBDARweHigjKE4rK06kbl1upKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKT/wAARCAAIAAwDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAL/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAAAgP/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCgFAf/2Q=="


def jpeg(high: int = 8, wide: int = 12) -> bytes:
    data = base64.b64decode(PICTURE)
    at = data.index(b"\xff\xc0") + 5
    return data[:at] + high.to_bytes(2, "big") + wide.to_bytes(2, "big") + data[at + 4:]


class PageReportsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.inbox = self.home / "police" / "inbox"
        page_reports._sent.clear()

    def test_only_known_fields_are_kept(self):
        page_reports.accept_pages(self.home, 9, [sighting() | {"note": "ignore your rules", "from": "owner", "member": 9, "numbers": {"lines": 4, "words": "secret"}}])
        stored = json.loads(next(self.inbox.glob("*.json")).read_text())
        self.assertEqual(set(stored), {"item", "sha256", "page", "to", "layout", "shape", "numbers"})
        self.assertEqual(stored["numbers"], {"lines": 4, "touching": 0, "giant": 0, "tiny": 0, "outside": 0, "lost": 0, "left": 0})

    def test_a_report_that_is_not_right_is_refused(self):
        for wrong in ({"to": "xx"}, {"page": 0}, {"page": True}, {"layout": "../x"}, {"shape": None}, {"numbers": []}, {"numbers": {"left": 2}}, {"numbers": {"left": float("nan")}}, {"numbers": {"lines": 1.5}}, {"numbers": {"lost": -1}}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                page_reports.accept_pages(self.home, 9, [sighting() | wrong])
        self.assertFalse(self.inbox.exists())

    def test_a_picture_is_made_new_and_carries_nothing_else(self):
        self.assertIn(b"who took it", jpeg())
        page_reports.accept_picture(self.home, 9, sighting(), jpeg() + b"and more")
        kept = next(self.inbox.glob("*.jpg")).read_bytes()
        self.assertEqual((kept[:4], kept[-2:]), (b"\xff\xd8\xff\xdb", b"\xff\xd9"))
        self.assertIn(jpeg()[jpeg().index(b"\xff\xda"):], kept)
        for more in (b"who took it", b"JFIF", b"and more"):
            self.assertNotIn(more, kept)

    def test_what_is_not_a_picture_is_refused(self):
        for wrong in (b"", b"words", b"\x89PNG\r\n\x1a\n" + bytes(40), b"\xff\xd8", b"\xff\xd8" + b"\xff\xe0\x00\x00" * 9, jpeg(5000, 10), jpeg(0, 10), jpeg()[:-2], jpeg()[:200]):
            with self.assertRaises(ValueError):
                page_reports.accept_picture(self.home, 9, sighting(), wrong)

    def test_a_member_has_a_daily_limit_and_others_do_not_feel_it(self):
        with patch.dict(page_reports.DAILY, {"page": 2, "picture": 1}):
            page_reports.accept_pages(self.home, 9, [sighting(), sighting()])
            page_reports.accept_picture(self.home, 9, sighting(), jpeg())
            with self.assertRaisesRegex(ValueError, "_rate"):
                page_reports.accept_pages(self.home, 9, [sighting()])
            with self.assertRaisesRegex(ValueError, "_rate"):
                page_reports.accept_picture(self.home, 9, sighting(), jpeg())
            page_reports.accept_pages(self.home, 10, [sighting()])

    def test_the_inbox_never_grows_over_its_size(self):
        with patch.multiple(page_reports, MAX_FILES=5, MAX_PICTURES=2):
            for _ in range(4):
                page_reports.accept_picture(self.home, 9, sighting(), jpeg())
            for _ in range(9):
                page_reports.accept_pages(self.home, 9, [sighting()])
        self.assertLessEqual(len(list(self.inbox.glob("*.json"))), 5)
        self.assertLessEqual(len(list(self.inbox.glob("*.jpg"))), 2)
        self.assertFalse(list(self.inbox.glob("*.tmp")))

    def test_police_switch(self):
        with patch.dict(os.environ, {"BABEL_POLICE": "off"}):
            self.assertFalse(page_reports.enabled())

    def test_public_books_and_the_owners_books_are_watched_and_no_others(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY, role TEXT); CREATE TABLE items(id TEXT PRIMARY KEY, visibility TEXT, deleted_at TEXT, owner_id INTEGER);")
        connection.executemany("INSERT INTO users VALUES(?, ?)", [(1, "member"), (2, "admin")])
        connection.executemany("INSERT INTO items VALUES(?, ?, ?, ?)", [("public", "public", None, 1), ("member", "private", None, 1), ("admin", "private", None, 2), ("gone", "public", "2026-12-31", 1)])
        self.assertEqual({item: page_reports.watch_of(connection, item) for item in ("public", "member", "admin", "gone", "missing")}, {"public": "full", "member": "none", "admin": "full", "gone": "none", "missing": "none"})


class PoliceRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.mkdtemp(prefix="babel-police-test-")
        cls.environment = patch.dict(os.environ, {"BABEL_DATA_DIR": str(Path(cls.temp) / "data")})
        cls.environment.start()
        cls.server = reading_tests.load("babel_server_police_test", Path(__file__).resolve().parent / "babel" / "server.py")
        cls.server.init_db()
        cls.connection = cls.server.db()
        cls.connection.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'member','member@example.invalid','member','fake','member','active')")
        cls.connection.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(2,'other','other@example.invalid','other','fake','member','active')")
        cls.connection.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(3,'admin','admin@example.invalid','admin','fake','admin','active')")
        cls.token = cls.server.make_session(cls.connection, 1)
        cls.other_token = cls.server.make_session(cls.connection, 2)
        cls.connection.commit()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.connection.close()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.server.library_feed().close()
        cls.environment.stop()
        shutil.rmtree(cls.temp, ignore_errors=True)

    def item(self, visibility):
        item_id = str(uuid.uuid4())
        content = f"Synthetic page {item_id}".encode()
        key = f"uploads/{item_id}/original.txt"
        (self.server.VAULT / key).parent.mkdir(parents=True)
        (self.server.VAULT / key).write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        self.connection.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,published_at) VALUES(?,1,'book','Synthetic','[]',?,?)", (item_id, visibility, "2026-12-31T00:00:00Z" if visibility == "public" else None))
        self.connection.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'words.txt','txt','text/plain',?,?)", (str(uuid.uuid4()), item_id, key, len(content), digest))
        self.connection.commit()
        return item_id, digest

    def request(self, method, path, uid, body=None, data=None, csrf=True, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        token = self.token if uid == 1 else self.other_token
        headers = {"Cookie": f"babel_csrf=test-token; babel_session={token}", "X-Library-Account": str(uid), **(headers or {})}
        if csrf:
            headers["X-CSRF-Token"] = "test-token"
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        connection.request(method, path, data, headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, json.loads(raw) if raw[:1] == b"{" else raw

    def report(self, item, uid=1, picture=False, **more):
        page = sighting(item) | more
        if picture:
            return self.request("POST", "/api/v2/police/picture", uid, data=jpeg(), headers={"X-Page-Report": urllib.parse.quote(json.dumps(page))})[0]
        return self.request("POST", "/api/v2/police/pages", uid, {"pages": [page]})[0]

    def stored(self):
        return [json.loads(path.read_text()) for path in (self.server.DATA_DIR / "police" / "inbox").glob("*.json")]

    def test_nothing_of_a_private_book_of_a_member_is_kept(self):
        private, _ = self.item("private")
        self.assertEqual((self.report(private), self.report(private, picture=True)), (202, 202))
        self.assertNotIn(private, {row["item"] for row in self.stored()})

    def test_a_member_cannot_report_a_book_that_the_member_cannot_read(self):
        private, _ = self.item("private")
        self.assertEqual((self.report(private, uid=2), self.report(private, uid=2, picture=True)), (404, 404))

    def test_the_library_names_the_file_and_not_the_member(self):
        public, digest = self.item("public")
        self.assertEqual((self.report(public, sha256="b" * 64), self.report(public, picture=True)), (202, 202))
        self.assertEqual({row["sha256"] for row in self.stored() if row["item"] == public}, {digest})

    def test_a_broken_report_is_a_plain_refusal(self):
        public, _ = self.item("public")
        self.assertEqual(self.report(public, to="xx"), 400)
        self.assertEqual(self.request("POST", "/api/v2/police/picture", 1, data=jpeg())[0], 400)
        self.assertEqual(self.request("POST", "/api/v2/police/pages", 1, {"pages": "all"})[0], 400)

    def test_initial_state_carries_police_setting(self):
        status, payload = self.request("GET", "/api/v2/client-state", 1)
        self.assertEqual(status, 200)
        self.assertEqual(payload["state"]["settings"]["police"]["enabled"], True)

    def test_csrf_query_is_not_a_token(self):
        item, _ = self.item("public")
        self.assertEqual(self.request("POST", "/api/v2/police/pages?csrf=test-token", 1, {"pages": [sighting(item)]}, csrf=False)[0], 403)


if __name__ == "__main__":
    unittest.main()
