from __future__ import annotations

import http.client
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


class FakeLegacy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests: list[dict] = []
    jobs: list[dict] = []
    flags = {"search_enabled": True, "downloads_enabled": True, "auto_fallback": False, "per_client_daily_downloads": 5}
    copies = {"search_enabled": False, "downloads_enabled": False}
    cleared = 0
    checked = 0

    def log_message(self, *args):
        pass

    def _send(self, status, obj):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _record(self, body=None):
        entry = {"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
        type(self).requests.append(entry)
        return entry

    def do_GET(self):
        entry = self._record()
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if path == "/api/live/status":
            admin = entry["headers"].get("x-swarmholler-admin") == "1"
            self._send(200, {"search_enabled": True, "downloads_enabled": True, "available": "ready", "quota": "available", "admin": admin})
        elif path == "/api/live/search":
            self._send(200, {"state": "fresh", "cached_at": None, "page": 1, "total_pages": 1, "rows": [{"id": "1:abcd", "title": "Synthetic Live Title", "authors": ["Test Author"], "local": {"state": "none"}}], "notice": None})
        elif path == "/api/jobs":
            self._send(200, {"jobs": type(self).jobs, "cursor": 1.0})
        elif path == "/api/admin/manycopies":
            self._send(200, {"flags": dict(type(self).copies)})
        elif path == "/api/admin/live":
            if entry["headers"].get("x-swarmholler-admin") != "1":
                self._send(403, {"error": {"code": "forbidden", "message": "Admin routes are local-only"}})
                return
            self._send(200, {"flags": dict(type(self).flags), "version": "v-test", "binary_found": True, "signed_in": True, "last_doctor": {"working": 2, "checked_at": 100.0, "error": None}, "quota": {"known": True, "remaining": 7, "limit": 10}, "cache": {"books": 3, "queries": 2, "fetches": 1, "size_bytes": 4096}, "circuit": {"state": "closed", "open_until": None, "consecutive_failures": 0}, "events": []})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "no"}})

    def do_DELETE(self):
        self._record()
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/jobs":
            self._send(200, {"cleared": 2, "remaining": 1, "files_removed": 1})
        elif path.startswith("/api/jobs/"):
            self._send(200, {"job": {"id": path.rsplit("/", 1)[-1], "status": "failed"}})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "no"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            body = None
        entry = self._record(body)
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/jobs":
            job = {"id": "a" * 32, "mode": body.get("mode") if isinstance(body, dict) else None, "title": body.get("title") if isinstance(body, dict) else None, "status": "queued", "client": body.get("client") if isinstance(body, dict) else None}
            if body.get("mode") == "zlive":
                self._send(202, {"job": job, "reused": False})
            else:
                self._send(202, {"job": job})
        elif path == "/api/admin/live":
            if entry["headers"].get("x-swarmholler-admin") != "1":
                self._send(403, {"error": {"code": "forbidden", "message": "Admin routes are local-only"}})
                return
            merged = dict(type(self).flags)
            for key in merged:
                if key in body:
                    merged[key] = body[key]
            if merged["downloads_enabled"] and not merged["search_enabled"]:
                self._send(400, {"error": "downloads_enabled requires search_enabled"})
                return
            type(self).flags = merged
            self._send(200, merged)
        elif path == "/api/admin/manycopies":
            type(self).copies = {**type(self).copies, **body}
            self._send(200, type(self).copies)
        elif path == "/api/admin/live/check":
            if entry["headers"].get("x-swarmholler-admin") != "1":
                self._send(403, {"error": {"code": "forbidden", "message": "Admin routes are local-only"}})
                return
            type(self).checked += 1
            self._send(200, {"flags": dict(type(self).flags), "version": "v-test", "binary_found": True, "signed_in": True, "last_doctor": {"working": 2, "checked_at": 101.0, "error": None}, "quota": {"known": True, "remaining": 7, "limit": 10}, "cache": {"books": 3, "queries": 2, "fetches": 1, "size_bytes": 4096}, "circuit": {"state": "closed", "open_until": None, "consecutive_failures": 0}, "events": []})
        elif path == "/api/admin/live/clear-cache":
            if entry["headers"].get("x-swarmholler-admin") != "1":
                self._send(403, {"error": {"code": "forbidden", "message": "Admin routes are local-only"}})
                return
            type(self).cleared += 1
            self._send(200, {"ok": True})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "no"}})


class BabelLiveIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-live-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp}))
        spec = importlib.util.spec_from_file_location("babel_server_live_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeLegacy)
        cls.fake_port = cls.fake.server_address[1]
        cls.fake_thread = threading.Thread(target=cls.fake.serve_forever, daemon=True)
        cls.fake_thread.start()
        cls.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{cls.fake_port}"
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3")
        conn.row_factory = sqlite3.Row
        for uid, name, role in ((1, "admin_synth", "admin"), (2, "member_a", "member"), (3, "member_b", "member")):
            conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,?,?,'active')", (uid, name, name + "@example.invalid", name, "x", role))
        conn.commit()
        cls.tokens = {uid: cls.mod.make_session(conn, uid) for uid in (1, 2, 3)}
        conn.commit()
        cls.conn = conn

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.httpd.shutdown(); cls.httpd.server_close()
        cls.fake.shutdown(); cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        FakeLegacy.requests.clear()
        FakeLegacy.jobs = []
        FakeLegacy.cleared = 0
        FakeLegacy.checked = 0
        FakeLegacy.flags = {"search_enabled": True, "downloads_enabled": True, "auto_fallback": False, "per_client_daily_downloads": 5}

    def req(self, method, path, uid=None, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        hdrs = {"Accept": "application/json", "Connection": "close"}
        if uid is not None:
            hdrs["Cookie"] = f"babel_session={self.tokens[uid]}"
        if body is not None:
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        conn.request(method, path, body=None if body is None else json.dumps(body), headers=hdrs)
        res = conn.getresponse(); raw = res.read(); conn.close()
        try:
            data = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            data = raw
        return res.status, data

    def admin_post(self, path, body=None):
        csrf = "synthetic-csrf-token-1234567890"
        return self.req("POST", path, uid=1, body=body or {}, headers={"Cookie": f"babel_session={self.tokens[1]}; babel_csrf={csrf}", "X-CSRF-Token": csrf})

    def member_unsafe(self, method, path, uid=2, body=None):
        csrf = "synthetic-csrf-token-member-0987654321"
        return self.req(method, path, uid=uid, body=body, headers={"Cookie": f"babel_session={self.tokens[uid]}; babel_csrf={csrf}", "X-CSRF-Token": csrf})

    def audit_rows(self, action):
        return self.conn.execute("SELECT actor_user_id,target_id,detail_json FROM audit_log WHERE action=? ORDER BY id", (action,)).fetchall()

    def wait_active(self, wanted):
        deadline = time.monotonic() + 10
        while self.req("GET", "/api/v2/health")[1]["active"] != wanted:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def test_00_health_answers_only_direct_local_requests(self):
        with patch.dict(os.environ, {"SWARMHOLLER_RELEASE": "abc"}):
            self.wait_active(0)
            self.assertEqual(self.req("GET", "/api/v2/health"), (200, {"ok": True, "release": "abc", "active": 0}))
        status, _ = self.req("GET", "/api/v2/health", headers={"CF-Connecting-IP": "192.0.2.1"})
        self.assertEqual(status, 404)

    def test_00_an_unfinished_upload_counts_as_active(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as upload:
            token = "synthetic-csrf-token-upload-1234567890"
            upload.sendall((
                "POST /api/v2/items/upload?kind=book&filename=a.txt HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n"
                f"X-CSRF-Token: {token}\r\nCookie: babel_session={self.tokens[2]}; babel_csrf={token}\r\n\r\npart"
            ).encode())
            self.wait_active(1)
        self.wait_active(0)

    def test_00_a_second_server_cannot_share_the_port_or_the_data(self):
        with self.mod.LibraryServer(("127.0.0.1", 0), self.mod.Handler) as first:
            with self.assertRaises(OSError):
                self.mod.LibraryServer(first.server_address, self.mod.Handler)
        lock = self.mod.claim_service("server")
        try:
            with patch.object(self.mod, "SERVICE_LOCK_WAIT_SECONDS", 0), self.assertRaisesRegex(SystemExit, "already running"):
                self.mod.claim_service("server")
        finally:
            self.mod.instance_lock.release(lock)

    def test_00_a_new_server_waits_for_the_old_one_to_end(self):
        lock = self.mod.claim_service("server")
        ending = threading.Timer(0.6, self.mod.instance_lock.release, (lock,))
        ending.start()
        self.addCleanup(ending.join)
        self.mod.instance_lock.release(self.mod.claim_service("server"))

    def test_01_visitor_has_no_live_access(self):
        status, data = self.req("GET", "/api/live/status")
        self.assertEqual(status, 401)
        status, _ = self.req("POST", "/api/jobs", body={"mode": "zlive", "id": "1:abcd", "confirm": True})
        self.assertEqual(status, 401)
        self.assertEqual(FakeLegacy.requests, [])

    def test_02_member_status_forwarded_with_member_identity_not_admin(self):
        status, data = self.req("GET", "/api/live/status", uid=2, headers={"X-Swarmholler-Admin": "1", "X-Swarmholler-Client": "spoof"})
        self.assertEqual(status, 200)
        self.assertFalse(data["admin"])
        seen = FakeLegacy.requests[-1]
        expected = self.mod.legacy_client_id({"id": 2})
        self.assertEqual(seen["headers"].get("x-swarmholler-client"), expected)
        self.assertNotIn("x-swarmholler-admin", seen["headers"])
        self.assertRegex(expected, r"^babel-[0-9a-f]{40}$")

    def test_03_per_member_identity_stable_and_distinct(self):
        self.req("GET", "/api/live/status", uid=2)
        a1 = FakeLegacy.requests[-1]["headers"]["x-swarmholler-client"]
        self.req("GET", "/api/live/status", uid=3)
        b1 = FakeLegacy.requests[-1]["headers"]["x-swarmholler-client"]
        self.req("GET", "/api/live/status", uid=2)
        a2 = FakeLegacy.requests[-1]["headers"]["x-swarmholler-client"]
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b1)

    def test_04_member_cannot_reach_live_settings(self):
        status, _ = self.req("GET", "/api/admin/live", uid=2, headers={"X-Swarmholler-Admin": "1"})
        self.assertEqual(status, 403)
        status, _ = self.req("POST", "/api/admin/live", uid=2, body={"search_enabled": False}, headers={"X-CSRF-Token": "synthetic-csrf-token-1234567890", "Cookie": f"babel_session={self.tokens[2]}; babel_csrf=synthetic-csrf-token-1234567890"})
        self.assertEqual(status, 403)
        self.assertEqual(FakeLegacy.requests, [])

    def test_05_live_search_returns_rows_and_member_rate_identity(self):
        status, data = self.req("GET", "/api/live/search?q=synthetic", uid=2, headers={"X-Swarmholler-Client": "rotatable"})
        self.assertEqual(status, 200)
        self.assertEqual(data["rows"][0]["title"], "Synthetic Live Title")
        self.assertEqual(FakeLegacy.requests[-1]["headers"]["x-swarmholler-client"], self.mod.legacy_client_id({"id": 2}))

    def test_06_jobs_listing_uses_member_identity(self):
        status, data = self.req("GET", "/api/jobs?client=browser-token-123&limit=14", uid=2, headers={"X-Swarmholler-Client": "browser-token-123"})
        self.assertEqual(status, 200)
        seen = FakeLegacy.requests[-1]
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(seen["path"]).query)
        self.assertEqual(q["client"][0], self.mod.legacy_client_id({"id": 2}))
        self.assertEqual(seen["headers"]["x-swarmholler-client"], self.mod.legacy_client_id({"id": 2}))

    def test_07_zlive_fetch_injects_member_client_and_audits_request(self):
        status, data = self.member_unsafe("POST", "/api/jobs", body={"mode": "zlive", "id": "1:abcd", "confirm": True, "client": "attacker-token-123", "title": "Synthetic Live Title"})
        self.assertEqual(status, 202)
        sent = FakeLegacy.requests[-1]["body"]
        self.assertEqual(sent["client"], self.mod.legacy_client_id({"id": 2}))
        self.assertEqual(sent["mode"], "zlive")
        rows = self.audit_rows("live.fetch.request")
        self.assertTrue(any(r["actor_user_id"] == 2 and r["target_id"] == "a" * 32 for r in rows))

    def test_08_polling_jobs_audits_ready_and_failed_once(self):
        FakeLegacy.jobs = [
            {"id": "b" * 32, "mode": "zlive", "status": "ready", "title": "Synthetic Ready"},
            {"id": "c" * 32, "mode": "zlive", "status": "failed", "title": "Synthetic Failed", "error": "Outcome uncertain"},
            {"id": "d" * 32, "mode": "file", "status": "ready", "title": "Not live"},
        ]
        for _ in range(2):
            status, _ = self.req("GET", "/api/jobs?client=x&limit=14", uid=3)
            self.assertEqual(status, 200)
        ready = [r for r in self.audit_rows("live.fetch.ready") if r["target_id"] == "b" * 32]
        failed = [r for r in self.audit_rows("live.fetch.failed") if r["target_id"] == "c" * 32]
        self.assertEqual(len(ready), 1)
        self.assertEqual(len(failed), 1)
        self.assertEqual(ready[0]["actor_user_id"], 3)
        self.assertFalse(any(r["target_id"] == "d" * 32 for r in self.audit_rows("live.fetch.ready") + self.audit_rows("live.fetch.failed")))

    def test_09_admin_reads_settings_via_server_side_admin_header(self):
        status, data = self.req("GET", "/api/v2/admin/live", uid=1)
        self.assertEqual(status, 200)
        self.assertIn("flags", data)
        seen = FakeLegacy.requests[-1]
        self.assertEqual(seen["headers"].get("x-swarmholler-admin"), "1")
        self.assertNotIn("x-forwarded-for", seen["headers"])
        self.assertNotIn("forwarded", seen["headers"])

    def test_10_admin_member_forbidden_on_v2_settings(self):
        status, _ = self.req("GET", "/api/v2/admin/live", uid=2)
        self.assertEqual(status, 403)
        self.assertEqual(FakeLegacy.requests, [])

    def test_11_admin_update_audited_and_returns_full_status(self):
        status, data = self.admin_post("/api/v2/admin/live", {"downloads_enabled": False, "auto_fallback": True})
        self.assertEqual(status, 200)
        self.assertFalse(data["flags"]["downloads_enabled"])
        self.assertTrue(data["flags"]["auto_fallback"])
        self.assertEqual(FakeLegacy.requests[-1]["headers"].get("x-swarmholler-admin"), "1")
        rows = self.audit_rows("live.settings.update")
        self.assertTrue(rows and rows[-1]["actor_user_id"] == 1 and rows[-1]["target_id"] == "source-z-live")
        self.assertEqual(json.loads(rows[-1]["detail_json"]), {"keys": ["auto_fallback", "downloads_enabled"]})

    def test_11b_many_copies_has_its_own_switches_for_the_librarian_only(self):
        for path in ("/api/v2/admin/manycopies", "/api/admin/manycopies"):
            self.assertEqual(self.req("GET", path, uid=2)[0], 403, path)
        self.assertEqual(FakeLegacy.requests, [])
        self.assertEqual(self.admin_post("/api/v2/admin/manycopies", {"max_rows": 5})[0], 400)
        status, data = self.admin_post("/api/v2/admin/manycopies", {"search_enabled": True, "max_rows": 5})
        self.assertEqual((status, data["flags"]), (200, {"search_enabled": True, "downloads_enabled": False}))
        rows = self.audit_rows("live.settings.update")
        self.assertEqual((rows[-1]["target_id"], json.loads(rows[-1]["detail_json"])), ("many-copies-live", {"keys": ["search_enabled"]}))

    def test_12_admin_check_and_clear_cache_audited(self):
        status, data = self.admin_post("/api/v2/admin/live/check")
        self.assertEqual(status, 200)
        self.assertEqual(FakeLegacy.checked, 1)
        status, data = self.admin_post("/api/v2/admin/live/clear-cache")
        self.assertEqual(status, 200)
        self.assertEqual(FakeLegacy.cleared, 1)
        self.assertIn("flags", data)
        rows = self.audit_rows("live.cache.clear")
        self.assertTrue(rows and rows[-1]["actor_user_id"] == 1 and rows[-1]["target_id"] == "source-z-live")

    def test_13_admin_save_requires_csrf(self):
        status, _ = self.req("POST", "/api/v2/admin/live", uid=1, body={"search_enabled": False})
        self.assertEqual(status, 403)
        self.assertEqual(FakeLegacy.requests, [])

    def test_14_suspended_or_unknown_session_denied(self):
        status, _ = self.req("GET", "/api/live/status", uid=None, headers={"Cookie": "babel_session=not-a-real-token"})
        self.assertEqual(status, 401)
        self.assertEqual(FakeLegacy.requests, [])

    def test_15_unsafe_legacy_calls_require_csrf(self):
        for method, path, body in (("POST", "/api/jobs", {"mode": "file", "md5": "0" * 32, "id": "x"}), ("DELETE", "/api/jobs?ids=" + "a" * 32, None), ("DELETE", "/api/jobs/" + "a" * 32, None)):
            status, _ = self.req(method, path, uid=2, body=body)
            self.assertEqual(status, 403, (method, path))
        self.assertEqual(FakeLegacy.requests, [])

    def test_16_clear_jobs_forwarded_with_member_identity(self):
        ids = ",".join(("a" * 32, "b" * 32))
        status, data = self.member_unsafe("DELETE", "/api/jobs?client=someone-else&ids=" + ids)
        self.assertEqual(status, 200)
        self.assertEqual(data, {"cleared": 2, "remaining": 1, "files_removed": 1})
        seen = FakeLegacy.requests[-1]
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(seen["path"]).query)
        self.assertEqual(q["client"], [self.mod.legacy_client_id({"id": 2})])
        self.assertEqual(q["ids"], [ids])
        self.assertEqual(seen["headers"]["x-swarmholler-client"], self.mod.legacy_client_id({"id": 2}))

    def test_17_cancel_job_forwarded_with_member_identity_not_browser_value(self):
        job = "c" * 32
        status, _ = self.member_unsafe("DELETE", f"/api/jobs/{job}?client=" + self.mod.legacy_client_id({"id": 3}), uid=2)
        self.assertEqual(status, 200)
        seen = FakeLegacy.requests[-1]
        parsed = urllib.parse.urlsplit(seen["path"])
        self.assertEqual(parsed.path, f"/api/jobs/{job}")
        q = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(q["client"], [self.mod.legacy_client_id({"id": 2})])
        self.assertEqual(seen["headers"]["x-swarmholler-client"], self.mod.legacy_client_id({"id": 2}))

    def test_18_cancel_for_two_members_uses_distinct_identities(self):
        job = "d" * 32
        self.member_unsafe("DELETE", f"/api/jobs/{job}", uid=2)
        self.member_unsafe("DELETE", f"/api/jobs/{job}", uid=3)
        clients = [urllib.parse.parse_qs(urllib.parse.urlsplit(r["path"]).query)["client"][0] for r in FakeLegacy.requests[-2:]]
        self.assertNotEqual(clients[0], clients[1])

    def test_19_admin_manages_member_live_limit_and_forwarding_enforces_it(self):
        status, data = self.admin_post("/api/v2/admin/users/2/live-limit", {"daily_limit": 3})
        self.assertEqual(status, 200)
        self.assertEqual(data["dailyLimit"], 3)

        status, _ = self.req("GET", "/api/live/status", uid=2)
        self.assertEqual(status, 200)
        seen = FakeLegacy.requests[-1]
        self.assertEqual(seen["headers"].get("x-swarmholler-live-limit"), "3")
        self.req("GET", "/api/live/status", uid=1)
        self.assertEqual(FakeLegacy.requests[-1]["headers"].get("x-swarmholler-live-limit"), "-1")

        status, _ = self.member_unsafe("POST", "/api/jobs", body={"mode": "zlive", "id": "1:abcd", "confirm": True, "client": "spoof", "client_limit": 999})
        self.assertEqual(status, 202)
        sent = FakeLegacy.requests[-1]["body"]
        self.assertEqual(sent["client"], self.mod.legacy_client_id({"id": 2}))
        self.assertEqual(sent["client_limit"], 3)

        status, state = self.req("GET", "/api/v2/client-state", uid=1)
        self.assertEqual(status, 200)
        member = next(u for u in state["state"]["users"] if u["id"] == 2)
        self.assertEqual(member["liveLimitOverride"], 3)
        self.assertEqual(member["liveLimit"], 3)
        self.assertEqual(member["liveUsed"], 0)
        self.assertEqual(member["liveRemaining"], 3)
        self.assertFalse(member["liveUnlimited"])
        admin_user = next(u for u in state["state"]["users"] if u["id"] == 1)
        self.assertTrue(admin_user["liveUnlimited"])
        self.assertIsNone(admin_user["liveLimit"])

        status, data = self.admin_post("/api/v2/admin/users/2/live-limit", {"daily_limit": None})
        self.assertEqual(status, 200)
        self.assertIsNone(data["dailyLimit"])
        self.req("GET", "/api/live/status", uid=2)
        self.assertNotIn("x-swarmholler-live-limit", FakeLegacy.requests[-1]["headers"])


if __name__ == "__main__":
    unittest.main()
