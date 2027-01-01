from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import webapp
from proquest_live import Config, ProQuestLive
from test_proquest_live import FakeRunner

CLIENT = "testclient0123456789"


class ProQuestApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        temp = stack.enter_context(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        stack.enter_context(patch.dict(os.environ, {
            "SWARMHOLLER_ZLIB_CACHE": str(self.root / "zlib_live.db"),
            "SWARMHOLLER_ZLIB_FLAGS": str(self.root / "zlib_live.json"),
            "SWARMHOLLER_MANYCOPIES_CACHE": str(self.root / "manycopies_live.db"),
            "SWARMHOLLER_MANYCOPIES_FLAGS": str(self.root / "manycopies_live.json"),
        }))
        self.runner = FakeRunner()
        config = Config(
            self.root,
            flags_path=self.root / "proquest_live.json",
            cache_path=self.root / "proquest_live.db",
            stage_path=self.root / "proquest-stage",
            data_dir=self.root / "proquest-data",
            binary=["proquest_cli.py"],
        )
        self.live = ProQuestLive(config, runner=self.runner)
        self.server = webapp.build_server(
            lambda *args, **kwargs: [],
            host="127.0.0.1",
            port=0,
            downloads_dir=self.root / "downloads",
            jobs_db=self.root / "jobs.db",
            timeout=10,
            workers=2,
            proquest=self.live,
        )
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.app.shutdown()
        self.thread.join(2)

    def request(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": f"127.0.0.1:{self.port}", "X-Swarmholler-Client": CLIENT}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            return response.status, {key.lower(): value for key, value in response.getheaders()}, raw
        finally:
            connection.close()

    def test_status_search_admission_and_job_delivery(self):
        status, _, raw = self.request("GET", "/api/live/proquest/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["available"], "ready")

        status, _, raw = self.request("GET", "/api/live/proquest/search?q=synthetic&page=1")
        self.assertEqual(status, 200)
        found = json.loads(raw)
        self.assertEqual(found["rows"][0]["doc_id"], "6234902")
        self.assertEqual(found["rows"][0]["source"], "proquest")

        status, _, raw = self.request("POST", "/api/jobs", {"mode": "proquest", "id": "6234902", "title": "A Synthetic Book"})
        self.assertEqual(status, 412, raw)
        self.assertEqual(json.loads(raw)["error"]["code"], "confirm_required")

        status, _, raw = self.request("POST", "/api/jobs", {"mode": "proquest", "id": "6234902", "title": "A Synthetic Book", "confirm": True, "client": CLIENT})
        self.assertEqual(status, 202, raw)
        job_id = json.loads(raw)["job"]["id"]
        deadline = time.time() + 8.0
        current = None
        while time.time() < deadline:
            status, _, raw = self.request("GET", f"/api/jobs/{job_id}")
            self.assertEqual(status, 200)
            current = json.loads(raw)["job"]
            if current["status"] in ("ready", "failed", "expired"):
                break
            time.sleep(0.05)
        self.assertEqual(current["status"], "ready", current)
        self.assertEqual(current["mode"], "proquest")
        status, headers, raw = self.request("GET", f"/api/jobs/{job_id}/file")
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"%PDF-"))
        self.assertEqual(headers["content-type"], "application/pdf")


if __name__ == "__main__":
    unittest.main()
