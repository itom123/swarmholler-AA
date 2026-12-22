"""Offline HTTP contract tests for the local Account Desk UI."""
from __future__ import annotations

import json
import http.client
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest import mock

import zlib_accounts
import zlib_accounts_ui
import zlib_live
import webapp
import babel.server as babel_server
from test_zlib_accounts import FakeAccountsCLI


class AccountDeskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeAccountsCLI(self.root / "fake")
        self.clock = [datetime(2026, 12, 21, 12, 0, 0).timestamp()]
        self.pool = zlib_accounts.AccountPool(
            self.root / "pool",
            binary=self.fake.wrapper,
            min_block_seconds=1,
            reset_hour=0,
            reset_minute=0,
            now_fn=lambda: self.clock[0],
        )
        self.server = zlib_accounts_ui.make_server(self.pool, "127.0.0.1", 0, quiet=True)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def set_accounts(self, accounts):
        self.fake.set(accounts)

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8")
                status = resp.status
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            status = exc.code
            ctype = exc.headers.get("Content-Type", "")
        parsed = json.loads(raw) if "json" in ctype and raw else raw
        return status, parsed, raw

    def test_index_serves_the_desk_html(self):
        status, _, raw = self.call("GET", "/")
        self.assertEqual(status, 200)
        for text in ("Account Desk", "Add &amp; sign in", "Bulk add several accounts", "email,password"):
            self.assertIn(text, raw)

    def test_add_account_stores_plaintext_locally_but_never_returns_password(self):
        self.set_accounts({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 3}}})
        secret = "very-secret-password-123"
        status, data, raw = self.call("POST", "/api/accounts", {"email": "one@example.invalid", "password": secret})
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        self.assertEqual(data["account"]["alias"], "acct01")
        self.assertNotIn(secret, raw)
        self.assertNotIn('"password":', raw)
        creds = self.pool.get_credentials("acct01")
        self.assertEqual(creds["email"], "one@example.invalid")
        self.assertEqual(creds["password"], secret)
        self.assertTrue((Path(self.pool.get("acct01").data_dir) / "session.json").is_file())

        status, snap, raw = self.call("GET", "/api/accounts")
        self.assertEqual(status, 200)
        account = snap["snapshot"]["accounts"][0]
        self.assertEqual(account["email"], "one@example.invalid")
        self.assertTrue(account["has_password"])
        self.assertEqual((account["used"], account["limit"], account["remaining"]), (3, 10, 7))
        self.assertNotIn(secret, raw)
        self.assertNotIn('"password":', raw)

    def test_add_validates_fields_and_duplicate_alias(self):
        status, data, _ = self.call("POST", "/api/accounts", {"email": "not-an-email", "password": "x"})
        self.assertEqual(status, 400)
        status, data, _ = self.call("POST", "/api/accounts", {"email": "a@example.invalid", "password": ""})
        self.assertEqual(status, 400)
        self.set_accounts({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}}})
        self.assertEqual(self.call("POST", "/api/accounts", {"alias": "acct01", "email": "a@example.invalid", "password": "x"})[0], 200)
        status, data, _ = self.call("POST", "/api/accounts", {"alias": "acct01", "email": "b@example.invalid", "password": "x"})
        self.assertEqual(status, 409)
        self.assertEqual(self.pool.count(), 1)

    def test_adds_twenty_five_accounts_with_auto_aliases(self):
        self.set_accounts({f"acct{i:02d}": {"profile": {"daily_allowed": 10, "daily_amount": i % 10}} for i in range(1, 26)})
        for i in range(1, 26):
            status, data, raw = self.call("POST", "/api/accounts", {"email": f"user{i:02d}@example.invalid", "password": f"pw-{i:02d}"})
            self.assertEqual(status, 200, f"account {i}: {raw[:200]}")
            self.assertEqual(data["account"]["alias"], f"acct{i:02d}")
        snap = self.pool.admin_snapshot()
        self.assertEqual(snap["enabled"], 25)
        self.assertEqual([a["alias"] for a in snap["accounts"]], [f"acct{i:02d}" for i in range(1, 26)])
        self.assertEqual(len(self.pool.list_credential_emails()), 25)
        self.assertEqual(self.pool.next_alias(), "acct26")

    def test_probe_reset_relogin_and_delete_endpoints(self):
        self.set_accounts({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 5}}, "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}}})
        self.assertEqual(self.call("POST", "/api/accounts", {"alias": "acct01", "email": "a@example.invalid", "password": "pw1"})[0], 200)
        self.assertEqual(self.call("POST", "/api/accounts", {"alias": "acct02", "email": "b@example.invalid", "password": "pw2"})[0], 200)

        # Probe reflects a changed server profile.
        self.set_accounts({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 7}}, "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}}})
        status, data, _ = self.call("POST", "/api/accounts/acct01/probe", {})
        self.assertEqual(status, 200)
        acct = next(a for a in data["snapshot"]["accounts"] if a["alias"] == "acct01")
        self.assertEqual((acct["used"], acct["remaining"]), (7, 3))

        # Server-limit block then Reset clears it and re-probes.
        self.pool.mark_quota_hit("acct01", "Daily download limit reached")
        self.assertFalse(self.pool.has_available() and self.pool.pick(touch=False).alias == "acct01")
        status, data, _ = self.call("POST", "/api/accounts/acct01/reset", {})
        self.assertEqual(status, 200)
        acct = next(a for a in data["snapshot"]["accounts"] if a["alias"] == "acct01")
        self.assertEqual(acct["state"], "available")
        self.assertEqual(acct["remaining"], 3)

        # Re-login uses the saved password and succeeds.
        logins_before = len([line for line in self.fake.calls() if line.startswith("acct01 login")])
        status, data, _ = self.call("POST", "/api/accounts/acct01/relogin", {})
        self.assertEqual(status, 200)
        logins_after = len([line for line in self.fake.calls() if line.startswith("acct01 login")])
        self.assertEqual(logins_after, logins_before + 1)

        # Delete purges the account, saved credential and session folder.
        folder = Path(self.pool.get("acct02").data_dir)
        self.assertTrue(folder.exists())
        status, data, raw = self.call("DELETE", "/api/accounts/acct02?purge=1")
        self.assertEqual(status, 200)
        self.assertEqual([a["alias"] for a in data["snapshot"]["accounts"]], ["acct01"])
        self.assertIsNone(self.pool.get_credentials("acct02"))
        self.assertFalse(folder.exists())
        self.assertNotIn("pw2", raw)

    def test_probe_all_and_reset_all_endpoints(self):
        self.set_accounts({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 5}}, "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}}})
        self.call("POST", "/api/accounts", {"email": "a@example.invalid", "password": "x"})
        self.call("POST", "/api/accounts", {"email": "b@example.invalid", "password": "y"})
        self.pool.mark_quota_hit("acct01", "Daily download limit reached")
        status, data, _ = self.call("POST", "/api/probe-all", {})
        self.assertEqual(status, 200)
        # Probe preserves an active server-limit block while updating numbers.
        acct = next(a for a in data["snapshot"]["accounts"] if a["alias"] == "acct01")
        self.assertEqual(acct["state"], "blocked")
        status, data, _ = self.call("POST", "/api/reset-all", {})
        self.assertEqual(status, 200)
        self.assertTrue(all(a["state"] == "available" for a in data["snapshot"]["accounts"]))

    def test_unknown_routes_and_imported_account_without_password(self):
        status, _, _ = self.call("GET", "/api/nope")
        self.assertEqual(status, 404)
        # Imported session has no saved credential; Relogin returns a clear error.
        session = self.root / "existing-session.json"
        session.write_text(json.dumps({"cookies": {"remix_userkey": "x"}, "domain": "fixture.invalid"}), encoding="utf-8")
        self.set_accounts({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}}})
        self.pool.import_session("acct01", session)
        status, data, _ = self.call("POST", "/api/accounts/acct01/relogin", {})
        self.assertEqual(status, 400)
        self.assertIn("No saved", data["error"])


class LegacyAdminAccountRouteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeAccountsCLI(self.root / "fake")
        self.fake.set({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 2}}})
        self.pool = zlib_accounts.AccountPool(self.root / "pool", binary=self.fake.wrapper)
        self.flags = self.root / "flags.json"
        self.flags.write_text(json.dumps({"search_enabled": True, "downloads_enabled": True, "auto_fallback": False, "per_client_daily_downloads": 5}), encoding="utf-8")
        config = zlib_live.Config(root=self.root / "project", flags_path=self.flags, cache_path=self.root / "live.db", stage_path=self.root / "stage", binary=self.fake.wrapper, accounts_root=self.pool.root)
        live = zlib_live.ZlibLive(config, runner=zlib_live.Runner(self.fake.wrapper), cache=zlib_live.LiveCache(self.root / "live.db"), accounts=self.pool)
        self.server = webapp.build_server(lambda *args, **kwargs: [], host="127.0.0.1", port=0, downloads_dir=self.root / "downloads", jobs_db=self.root / "jobs.db", workers=1, retention_seconds=0, live=live)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()
        self.server.app.shutdown()

    def call(self, method, path, body=None, admin=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        try:
            headers = {"Host": f"127.0.0.1:{self.server.server_port}", "Accept": "application/json"}
            if admin:
                headers["X-Swarmholler-Admin"] = "1"
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            with mock.patch.object(webapp.Handler, "_is_loopback_client", return_value=True):
                connection.request(method, path, body=data, headers=headers)
                response = connection.getresponse()
                raw = response.read().decode("utf-8")
                return response.status, json.loads(raw) if raw else None, raw
        finally:
            connection.close()

    def test_admin_accounts_crud_over_legacy_loopback_api(self):
        self.assertEqual(self.call("GET", "/api/admin/live/accounts", admin=False)[0], 403)
        status, snap, _ = self.call("GET", "/api/admin/live/accounts")
        self.assertEqual(status, 200)
        self.assertEqual(snap["enabled"], 0)

        secret = "admin-route-secret"
        status, snap, raw = self.call("POST", "/api/admin/live/accounts", {"email": "admin-one@example.invalid", "password": secret})
        self.assertEqual(status, 200, raw)
        self.assertEqual(snap["enabled"], 1)
        self.assertEqual(snap["accounts"][0]["alias"], "acct01")
        self.assertEqual(snap["accounts"][0]["email"], "admin-one@example.invalid")
        self.assertTrue(snap["accounts"][0]["has_password"])
        self.assertNotIn(secret, raw)
        self.assertNotIn('"password":', raw)

        status, snap, _ = self.call("POST", "/api/admin/live/accounts/acct01/reset", {})
        self.assertEqual(status, 200)
        self.assertEqual(snap["accounts"][0]["state"], "available")

        status, snap, _ = self.call("DELETE", "/api/admin/live/accounts/acct01?purge=1")
        self.assertEqual(status, 200)
        self.assertEqual(snap["enabled"], 0)
        self.assertIsNone(self.pool.get_credentials("acct01"))

    def test_admin_accounts_bad_input_returns_compact_error(self):
        status, data, raw = self.call("POST", "/api/admin/live/accounts", {"email": "bad", "password": "x"})
        self.assertEqual(status, 400)
        self.assertIn("e-mail", raw.lower())
        status, data, raw = self.call("POST", "/api/admin/live/accounts/acct99/probe", {})
        self.assertEqual(status, 400)
        self.assertNotIn("acct99@example", raw)


class BabelAdminAuditTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE audit_log(id INTEGER PRIMARY KEY, actor_user_id INTEGER, action TEXT, target_type TEXT, target_id TEXT, detail_json TEXT, created_at TEXT)")
        self.conn.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, role TEXT, status TEXT)")
        self.conn.execute("INSERT INTO users(id,role,status) VALUES(2,'member','active')")
        self.conn.execute("CREATE TABLE user_live_limits(user_id INTEGER PRIMARY KEY, daily_limit INTEGER, updated_at TEXT, updated_by INTEGER)")
        self.handler = babel_server.Handler.__new__(babel_server.Handler)
        self.sent = []
        self.handler.send_json = lambda status, payload: self.sent.append((status, payload))
        self.handler.read_json = lambda: {}

    def test_account_mutations_audit_with_allowed_action_and_return_snapshot(self):
        snapshot = {"enabled": 2, "accounts": [{"alias": "acct01"}, {"alias": "acct02"}]}
        calls = []
        with mock.patch.object(babel_server, "legacy_admin_call", side_effect=lambda method, path, payload=None, timeout=120.0: calls.append((method, path, payload)) or snapshot):
            self.handler.route_admin(self.conn, {"id": 7}, "POST", "/admin/live/accounts", {})
            self.handler.route_admin(self.conn, {"id": 7}, "DELETE", "/admin/live/accounts/acct02", {})
        self.assertEqual(self.sent[0], (200, snapshot))
        self.assertEqual(self.sent[1], (200, snapshot))
        self.assertEqual(calls[0], ("POST", "/api/admin/live/accounts", {}))
        self.assertEqual(calls[1][0:2], ("DELETE", "/api/admin/live/accounts/acct02?purge=1"))
        rows = self.conn.execute("SELECT action,target_type,target_id,detail_json FROM audit_log ORDER BY id").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], "live.settings.update")
        self.assertEqual(rows[0][1], "source-z-account")
        self.assertIn("account.add", rows[0][3])
        self.assertEqual(rows[1][2], "acct02")
        self.assertIn("account.remove", rows[1][3])
        self.assertNotIn("password", json.dumps([tuple(row) for row in rows]))

    def test_audit_failure_does_not_turn_completed_delete_into_500(self):
        snapshot = {"enabled": 1, "accounts": [{"alias": "acct01"}]}
        self.conn.close()
        with mock.patch.object(babel_server, "legacy_admin_call", return_value=snapshot):
            self.handler.route_admin(self.conn, {"id": 7}, "DELETE", "/admin/live/accounts/acct02", {})
        self.assertEqual(self.sent[-1], (200, snapshot))

    def test_admin_sets_and_clears_member_live_limit_with_allowed_audit(self):
        self.handler.read_json = lambda: {"daily_limit": 3}
        self.handler.route_admin(self.conn, {"id": 1}, "PATCH", "/admin/users/2/live-limit", {})
        self.assertEqual(self.conn.execute("SELECT daily_limit FROM user_live_limits WHERE user_id=2").fetchone()[0], 3)
        self.assertEqual(self.sent[-1][0], 200)
        self.assertEqual(self.sent[-1][1]["dailyLimit"], 3)
        row = self.conn.execute("SELECT action,target_type,target_id,detail_json FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row[0], "settings.update")
        self.assertIn("live_daily_download_limit", row[3])
        self.handler.read_json = lambda: {"daily_limit": None}
        self.handler.route_admin(self.conn, {"id": 1}, "PATCH", "/admin/users/2/live-limit", {})
        self.assertIsNone(self.conn.execute("SELECT daily_limit FROM user_live_limits WHERE user_id=2").fetchone())
        self.assertIsNone(self.sent[-1][1]["dailyLimit"])
        self.handler.read_json = lambda: {"daily_limit": 1001}
        with self.assertRaises(babel_server.ApiError) as caught:
            self.handler.route_admin(self.conn, {"id": 1}, "PATCH", "/admin/users/2/live-limit", {})
        self.assertEqual(caught.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
