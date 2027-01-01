from __future__ import annotations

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
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

import deep_index  # noqa: E402

CENT = deep_index.NANO // 100


class FakeIndex(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    asked: list[dict] = []
    answer: tuple = (200, [{"title": "Glass Towns"}], "7000000")
    account: tuple = (200, {"has_key": True, "credit": 4_020_999_885, "error": None})
    during = None

    def log_message(self, *args):
        pass

    def reply(self, status, obj, cost=None):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if cost is not None:
            self.send_header(deep_index.COST_HEADER, cost)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/catalogs":
            return self.reply(200, ["all", "books", "archive"])
        if self.path == "/api/admin/deep-index":
            return self.reply(*type(self).account)
        self.reply(404, {"error": "no"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).asked.append({"path": self.path, "body": body, "client": self.headers.get("X-Swarmholler-Client")})
        if type(self).during:
            type(self).during()
        self.reply(*type(self).answer)


class DeepIndex(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-deep-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp}))
        spec = importlib.util.spec_from_file_location("babel_server_deep_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.servers = []
        for handler in (FakeIndex, cls.mod.Handler):
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.servers.append(server)
        cls.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{cls.servers[0].server_address[1]}"
        cls.conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3", timeout=10)
        cls.conn.row_factory = sqlite3.Row
        for uid, name, role in ((1, "admin_synth", "admin"), (2, "member_a", "member"), (3, "member_b", "member")):
            cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,?,?,'active')", (uid, name, name + "@example.invalid", name, "x", role))
        cls.tokens = {uid: cls.mod.make_session(cls.conn, uid) for uid in (1, 2, 3)}
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        for server in cls.servers:
            server.shutdown()
            server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        FakeIndex.asked = []
        FakeIndex.answer = (200, [{"title": "Glass Towns"}], "7000000")
        FakeIndex.account = (200, {"has_key": True, "credit": 4_020_999_885, "error": None})
        FakeIndex.during = None
        self.conn.execute("DELETE FROM deep_searches")
        self.conn.execute("DELETE FROM guides_seen")
        self.conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=?", (deep_index.NANO,))
        self.conn.commit()

    def req(self, method, path, uid, body=None):
        csrf = "synthetic-csrf-token-1234567890"
        conn = http.client.HTTPConnection("127.0.0.1", self.servers[1].server_address[1], timeout=15)
        conn.request(method, path, None if body is None else json.dumps(body), {"Connection": "close", "Content-Type": "application/json", "Cookie": f"babel_session={self.tokens[uid]}; babel_csrf={csrf}", "X-CSRF-Token": csrf})
        answer = conn.getresponse()
        data = json.loads(answer.read() or b"null")
        conn.close()
        return answer.status, data

    def search(self, uid=2):
        return self.req("POST", "/archive", uid, {"q": "glass"})

    def budget(self, uid=2):
        return self.req("GET", "/api/v2/client-state", uid)[1]["state"]["deepIndex"]

    def rows(self):
        return [tuple(row) for row in self.conn.execute("SELECT user_id, nanodollars, results, outcome FROM deep_searches ORDER BY id")]

    def test_a_search_is_paid_from_the_members_own_budget(self):
        self.assertEqual({key: self.budget()[key] for key in ("enabled", "limit", "left", "taught")}, {"enabled": True, "limit": 1, "left": 1, "taught": False})
        self.assertEqual(self.search(), (200, [{"title": "Glass Towns"}]))
        self.assertEqual(self.rows(), [(2, 7_000_000, 1, "ok")])
        self.assertEqual((self.budget()["left"], self.budget(3)["left"]), (0.993, 1))
        self.assertEqual(FakeIndex.asked[0]["client"], self.mod.legacy_client_id({"id": 2}))

    def test_a_used_up_budget_stops_before_the_index_is_asked(self):
        FakeIndex.answer = (200, [], str(deep_index.NANO))
        self.search()
        status, told = self.search()
        self.assertEqual((status, told["error"]["code"]), (402, "deep_budget"))
        self.assertIn("starts again at 00:00", told["error"]["message"])
        self.assertEqual((len(FakeIndex.asked), self.budget()["left"]), (1, 0))
        self.assertEqual(self.search(3)[0], 200)

    def test_a_running_search_already_holds_its_money(self):
        self.conn.execute("UPDATE deep_rules SET daily_nanodollars=?", (deep_index.RESERVED,))
        self.conn.commit()
        second = []

        def during():
            FakeIndex.during = None
            second.append(self.search())

        FakeIndex.during = during
        self.assertEqual(self.search()[0], 200)
        self.assertEqual(second[0][0], 402)

    def test_a_refusal_costs_what_was_spent_and_a_lost_answer_costs_nothing(self):
        FakeIndex.answer = (400, {"error": "too wide"}, "21000000")
        self.assertEqual(self.search(), (400, {"error": "too wide"}))
        with patch.object(self.mod, "LEGACY_ORIGIN", "http://127.0.0.1:9"):
            self.assertEqual(self.search()[0], 502)
        self.assertEqual(self.rows(), [(2, 21_000_000, None, "refused"), (2, 0, None, "failed")])

    def test_a_new_day_starts_with_the_full_budget(self):
        now = datetime(2026, 7, 14, 21, 30, tzinfo=timezone.utc)
        made = deep_index.begin(self.conn, 2, now)
        deep_index.settle(self.conn, made, "ok", str(30 * CENT))
        self.assertEqual(deep_index.budget(self.conn, 2, now)["left"], 0.7)
        start, end = deep_index.day(now)
        self.assertEqual(deep_index.budget(self.conn, 2, end + timedelta(minutes=1))["left"], 1)
        self.assertEqual(deep_index.budget(self.conn, 2, now)["resetAt"], int(end.timestamp() * 1000))
        self.assertEqual((start.hour, start.minute, end.hour, end.minute), (0, 0, 0, 0))

    def test_old_searches_are_forgotten_and_no_words_are_kept(self):
        now = datetime.now(timezone.utc)
        deep_index.begin(self.conn, 2, now - timedelta(days=deep_index.KEPT_DAYS + 1))
        deep_index.begin(self.conn, 2, now)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual({row[1] for row in self.conn.execute("PRAGMA table_info(deep_searches)")}, {"id", "user_id", "at", "nanodollars", "results", "duration_ms", "outcome"})

    def test_the_librarian_sees_and_changes_the_budget(self):
        self.search()
        self.search(3)
        status, seen = self.req("GET", "/api/v2/admin/deep-index", 1)
        self.assertEqual((status, seen["credit"], seen["spent"], seen["searches"]), (200, 4.021, 0.014, 2))
        self.assertEqual([(m["username"], m["searches"], m["left"]) for m in seen["members"]], [("member_a", 1, 0.993), ("member_b", 1, 0.993)])
        self.assertEqual(seen["events"][0]["results"], 1)
        status, seen = self.req("POST", "/api/v2/admin/deep-index", 1, {"daily_dollars": 2.5})
        self.assertEqual((status, seen["flags"]), (200, {"search_enabled": True, "daily_dollars": 2.5}))
        self.assertEqual(self.budget()["limit"], 2.5)
        for wrong in ({}, {"daily_dollars": -1}, {"daily_dollars": 101}, {"daily_dollars": True}, {"daily_dollars": "3"}, {"search_enabled": 1}):
            self.assertEqual(self.req("POST", "/api/v2/admin/deep-index", 1, wrong)[0], 400, wrong)
        self.assertEqual(self.req("GET", "/api/v2/admin/deep-index", 2)[0], 403)
        self.assertEqual(self.req("POST", "/api/v2/admin/deep-index", 2, {"daily_dollars": 50})[0], 403)

    def test_the_page_stays_if_the_account_does_not_answer(self):
        FakeIndex.account = (500, {"error": "no"})
        status, seen = self.req("GET", "/api/v2/admin/deep-index", 1)
        self.assertEqual((status, seen["credit"], seen["flags"]["daily_dollars"]), (200, None, 1))
        self.assertTrue(seen["error"])

    def test_off_is_off_for_everyone(self):
        self.assertIn("archive", self.req("GET", "/catalogs", 2)[1])
        self.req("POST", "/api/v2/admin/deep-index", 1, {"search_enabled": False})
        self.assertEqual(self.req("GET", "/catalogs", 2)[1], ["all", "books"])
        self.assertEqual((self.search()[0], FakeIndex.asked), (403, []))
        self.assertIs(self.budget()["enabled"], False)

    def test_the_guide_is_shown_once_to_each_member(self):
        self.assertEqual(self.req("POST", "/api/v2/me/deep-index/taught", 2, {})[0], 200)
        self.assertEqual(self.req("POST", "/api/v2/me/deep-index/taught", 2, {})[0], 200)
        self.assertEqual((self.budget()["taught"], self.budget(3)["taught"]), (True, False))


if __name__ == "__main__":
    unittest.main()
