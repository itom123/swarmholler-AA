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

import download_jobs
import webapp
from proquest_live import Config, ProQuestLive
from test_proquest_client import ProQuestSite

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
        self.site = ProQuestSite()
        self.addCleanup(self.site.close)
        self.site.sign_in(self.root / "proquest-data")
        config = Config(
            self.root,
            flags_path=self.root / "proquest_live.json",
            cache_path=self.root / "proquest_live.db",
            stage_path=self.root / "proquest-stage",
            data_dir=self.root / "proquest-data",
        )
        self.live = ProQuestLive(config)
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

    def order(self, **more):
        status, _, raw = self.request("POST", "/api/jobs", {"mode": "proquest", "title": "A Synthetic Book", "client": CLIENT, **more})
        return status, json.loads(raw)

    def until(self, job_id, done):
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            status, _, raw = self.request("GET", f"/api/jobs/{job_id}")
            self.assertEqual(status, 200)
            job = json.loads(raw)["job"]
            if done(job):
                return job
            time.sleep(0.02)
        self.fail(job)

    def test_a_book_goes_from_the_search_to_the_finished_file(self):
        status, _, raw = self.request("GET", "/api/live/proquest/status")
        self.assertEqual((status, json.loads(raw)["available"]), (200, "ready"))
        status, _, raw = self.request("GET", "/api/live/proquest/search?q=synthetic&page=1")
        self.assertEqual((status, [row["doc_id"] for row in json.loads(raw)["rows"]]), (200, ["2001", "2002", "2003", "2004"]))
        status, _, raw = self.request("GET", "/api/live/proquest/search?q=synthetic&page=1&downloadable=1")
        self.assertEqual((status, [row["doc_id"] for row in json.loads(raw)["rows"]]), (200, ["2001", "2003"]))
        status, said = self.order(id="2001")
        self.assertEqual((status, said["error"]["code"]), (412, "confirm_required"))
        captured_pdf = b"%PDF-1.4\n" + b"0" * 700 + b"\n%%EOF\n"

        def fake_capture(doc_id, target, **kwargs):
            Path(target).write_bytes(captured_pdf)
            return {"pages": 6}

        self.live.capture = fake_capture
        status, said = self.order(id="2002", confirm=True)
        self.assertEqual(status, 202, said)
        job = self.until(said["job"]["id"], lambda job: job["status"] in ("ready", "failed", "expired"))
        self.assertEqual((job["status"], job["mode"]), ("ready", "proquest"), job)
        status, headers, raw = self.request("GET", f"/api/jobs/{job['id']}/file")
        self.assertEqual((status, raw, headers["content-type"]), (200, captured_pdf, "application/pdf"))
        for doc_id, start, kind in (("2001", b"%PDF-", "application/pdf"), ("2003", b"PK", "application/epub+zip")):
            status, said = self.order(id=doc_id, confirm=True)
            self.assertEqual(status, 202, said)
            job = self.until(said["job"]["id"], lambda job: job["status"] in ("ready", "failed", "expired"))
            self.assertEqual((job["status"], job["mode"]), ("ready", "proquest"), job)
            status, headers, raw = self.request("GET", f"/api/jobs/{job['id']}/file")
            self.assertEqual((status, raw, headers["content-type"]), (200, self.site.books[doc_id]["file"], kind))
            self.assertTrue(raw.startswith(start))

    def test_a_cancelled_download_says_so_and_the_next_one_starts(self):
        gate = self.site.hold = threading.Semaphore(0)
        gate.wait = lambda seconds: gate.acquire(timeout=seconds)
        self.request("GET", "/api/live/proquest/search?q=synthetic&page=1")
        _, said = self.order(id="2001", confirm=True)
        self.until(said["job"]["id"], lambda job: job["status"] == "downloading")
        self.assertEqual(self.request("DELETE", f"/api/jobs/{said['job']['id']}")[0], 200)
        gate.release(20)
        job = self.until(said["job"]["id"], lambda job: job["status"] in ("ready", "failed"))
        self.assertEqual((job["status"], job["error"]), ("failed", "Cancelled"))
        _, said = self.order(id="2003", confirm=True)
        self.assertEqual(self.until(said["job"]["id"], lambda job: job["status"] in ("ready", "failed"))["status"], "ready")

    def test_a_running_download_shows_its_size_and_its_end(self):
        gate = self.site.hold = threading.Semaphore(0)
        gate.wait = lambda seconds: gate.acquire(timeout=seconds)
        self.request("GET", "/api/live/proquest/search?q=synthetic&page=1")
        _, said = self.order(id="2001", confirm=True)
        total = len(self.site.books["2001"]["file"]) + 500
        with patch.object(download_jobs, "ETA_WARMUP_SECONDS", 0.3):
            for _ in range(3):
                time.sleep(0.3)
                gate.release()
            job = self.until(said["job"]["id"], lambda job: job["eta_seconds"])
        self.assertEqual((job["status"], job["bytes_total"]), ("downloading", total))
        self.assertTrue(0 < job["bytes_downloaded"] < total and 0 < job["progress"] < 99, job)
        gate.release(20)
        self.assertEqual(self.until(said["job"]["id"], lambda job: job["status"] in ("ready", "failed"))["status"], "ready")


if __name__ == "__main__":
    unittest.main()
