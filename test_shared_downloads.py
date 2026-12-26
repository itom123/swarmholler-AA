from __future__ import annotations

import base64
import http.client
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import library_files
import webapp
import zlib_live
from test_zlib_live import BOOK_ID, FakeZlib

ROOT = Path(__file__).resolve().parent
FIRST, SECOND = 1, 2
TOKEN = "shared-csrf-token-1234567890"
BOOK = b"PK\x03\x04" + b"made-up words " * 40
RESULT = {"mode": "zlive", "id": BOOK_ID}
DETAILS = {"title": "The Contract Book", "authors": ["A. Author"], "kind": "book"}


class SharedDownloads(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="shared-downloads-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.enterContext(patch.dict(os.environ, {"BABEL_DATA_DIR": str(self.root / "babel"), "BABEL_READING_ROOM_ROOT": str(self.root / "room")}))
        spec = importlib.util.spec_from_file_location("babel_server_shared_test", ROOT / "babel" / "server.py")
        self.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.mod
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(self.mod)
        self.enterContext(patch.object(self.mod, "sniff_file", return_value=True))
        self.mod.init_db()
        self.fake = FakeZlib(self.root / "fake")
        self.fake.set_scenario({"download": {"file_name": "The Contract Book.epub", "file_base64": base64.b64encode(BOOK).decode()}})
        flags = self.root / "flags.json"
        flags.write_text(json.dumps({"search_enabled": True, "downloads_enabled": True, "per_client_daily_downloads": 5}), encoding="utf-8")
        library = library_files.Library(self.mod.DATA_DIR, self.root / "room")
        config = zlib_live.Config(root=self.root, flags_path=flags, cache_path=self.root / "live.db", stage_path=self.root / "downloads" / ".zlive-staging", binary=self.fake.wrapper)
        self.live = zlib_live.ZlibLive(config, runner=self.fake.runner(), cache=zlib_live.LiveCache(self.root / "live.db"), library=library)
        self.service = webapp.build_server(lambda *a, **k: [], host="127.0.0.1", port=0, downloads_dir=self.root / "downloads", jobs_db=self.root / "jobs.db", live=self.live, library=library)
        self.run_server(self.service)
        self.addCleanup(self.service.app.jobs.shutdown)
        self.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{self.service.server_port}"
        with self.mod.db() as conn:
            for uid, name in ((FIRST, "first"), (SECOND, "second")):
                conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,status) VALUES(?,?,?,?,'x','active')", (uid, name, f"{name}@example.invalid", name))
            conn.execute("INSERT INTO user_live_limits(user_id,daily_limit) VALUES(?,0)", (SECOND,))
            self.tokens = {uid: self.mod.make_session(conn, uid) for uid in (FIRST, SECOND)}
        conn.close()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.mod.Handler)
        self.run_server(self.httpd)
        self.addCleanup(self.mod.library_feed().close)
        self.mod.FOLLOWER.start()
        self.addCleanup(self.mod.FOLLOWER.stop)

    def run_server(self, server):
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def ask(self, uid, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        connection.request(method, path, body and json.dumps(body), {"Cookie": f"babel_session={self.tokens[uid]}; babel_csrf={TOKEN}", "X-CSRF-Token": TOKEN, "Content-Type": "application/json"})
        answer = connection.getresponse()
        data = answer.read()
        connection.close()
        return answer.status, json.loads(data) if data[:1] == b"{" else data

    def until(self, look, seconds=15):
        end = time.monotonic() + seconds
        while not (seen := look()):
            self.assertLess(time.monotonic(), end, "It did not happen in time")
            time.sleep(0.02)
        return seen

    def vault(self, uid):
        state = self.ask(uid, "GET", "/api/v2/client-state")[1]["state"]
        return [item for item in state["items"] if item["ownerId"] == uid]

    def test_the_second_member_needs_no_allowance_for_a_book_in_a_private_vault(self):
        self.assertEqual(self.ask(FIRST, "GET", "/api/live/search?q=contract")[1]["rows"][0]["local"]["state"], "none")
        self.assertEqual(self.ask(SECOND, "POST", "/api/jobs", {**RESULT, "confirm": True, "client": "x"})[1]["error"]["code"], "client_cap")
        self.ask(FIRST, "POST", "/api/v2/arrivals", {"result": RESULT, "details": DETAILS})
        [first] = self.until(lambda: self.vault(FIRST))
        for owner, table in ((self.live.cache, "live_fetches"), (self.service.app.jobs, "jobs")):
            with owner._db() as db:
                db.execute(f"DELETE FROM {table}")
                db.commit()
        for path in (self.root / "downloads").glob("*.epub"):
            path.unlink()

        [row] = self.ask(SECOND, "GET", "/api/live/search?q=contract")[1]["rows"]
        self.assertEqual(row["local"], {"state": "verified", "md5": None, "source_id": None, "job_id": None})
        self.ask(SECOND, "POST", "/api/v2/arrivals", {"result": RESULT, "details": DETAILS})
        [second] = self.until(lambda: self.vault(SECOND))
        self.assertEqual((second["visibility"], second["file"]["sha256"], second["id"] == first["id"]), ("private", first["file"]["sha256"], False))

        status, answer = self.ask(SECOND, "POST", "/api/jobs", {**RESULT, "confirm": True, "client": "x", "details": DETAILS})
        self.assertEqual(status, 202, answer)
        job = f"/api/jobs/{answer['job']['id']}"
        self.until(lambda: self.ask(SECOND, "GET", job)[1]["job"]["available"])
        self.assertEqual(self.ask(SECOND, "GET", f"{job}/file"), (200, BOOK))
        self.assertEqual((self.fake.calls("download"), len(self.live.client_usage())), (1, 1))


if __name__ == "__main__":
    unittest.main()
