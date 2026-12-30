import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import manycopies_live as mc
import webapp

BOOK = "libgenrs:nonfiction:2418439"
ARTICLE = "PMC10174307"


class FakeStream:
    def __init__(self, body, total=None, filename="book.epub"):
        self.body = body
        self.total = len(body) if total is None else total
        self.filename = filename
        self.status = 200
        self._at = 0

    def read(self, size=65536):
        chunk = self.body[self._at:self._at + size]
        self._at += len(chunk)
        return chunk

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeAPI:
    def __init__(self):
        self.search_calls = []
        self.downloads = []
        self.fail = None
        self.download_error = None
        self.stream = FakeStream(b"PK\x03\x04" + b"0" * 20)
        self.page = {
            "rows": [
                {"kind": "book", "key": BOOK, "title": "A Test Book", "author": "A Writer", "year": "2020", "lang": "English", "format": "epub", "bytes": 24, "doi": "", "status": "size_checked", "btih": ""},
                {"kind": "pg", "key": "84", "title": "A Test Text", "author": "A Writer", "year": "", "lang": "en", "format": "", "bytes": 0, "doi": "", "status": "", "btih": ""},
            ],
            "more": False,
        }

    def search(self, group, q, offset=0):
        self.search_calls.append((group, q, offset))
        if self.fail:
            raise self.fail
        return self.page

    def summary(self):
        if self.fail:
            raise self.fail
        return {"counts": {"book": 10, "article": 20, "pg": 30}, "updated": "2026-12-30T00:00:00+00:00"}

    def open_download(self, key):
        self.downloads.append(key)
        if self.download_error:
            raise self.download_error
        return FakeStream(self.stream.body, self.stream.total, self.stream.filename)


class ManyCopiesServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.flags = self.root / "flags.json"
        self.cache_path = self.root / "manycopies.db"
        self.stage = self.root / "stage"
        self.api = FakeAPI()

    def write_flags(self, **overrides):
        values = dict(mc.Config.DEFAULTS)
        values.update(overrides)
        self.flags.write_text(json.dumps(values), encoding="utf-8")

    def service(self, search=True, downloads=True, **overrides):
        self.write_flags(search_enabled=search, downloads_enabled=downloads, **overrides)
        config = mc.Config(root=self.root, flags_path=self.flags, cache_path=self.cache_path, stage_path=self.stage)
        return mc.ManyCopiesLive(config=config, api=self.api, cache=mc.ManyCopiesCache(self.cache_path))

    def test_disabled_refuses_search(self):
        live = self.service(search=False, downloads=False)
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.search("test")
        self.assertEqual(caught.exception.code, "disabled")

    def test_search_normalises_and_caches(self):
        live = self.service()
        self.api.page["more"] = True
        first = live.search("  Frankenstein  ", "books", 0, client="member")
        self.assertEqual(first["state"], "fresh")
        self.assertEqual(first["rows"][0]["title"], "A Test Book")
        self.assertEqual(first["rows"][0]["source"], "manycopies")
        self.assertEqual(first["next_offset"], 2)
        self.assertEqual(self.api.search_calls, [("books", "frankenstein", 0)])
        second = live.search("FRANKENSTEIN", "books", 0, client="member")
        self.assertEqual(second["state"], "cached")
        self.assertEqual(len(self.api.search_calls), 1)

    def test_stale_results_survive_upstream_failure(self):
        live = self.service(cache_fresh_seconds=0)
        live.search("test", "articles", 0, client="a")
        self.api.fail = mc.ManyCopiesError("network")
        result = live.search("test", "articles", 0, client="b")
        self.assertEqual(result["state"], "stale")
        self.assertEqual(result["notice"], "network")
        self.assertEqual(len(result["rows"]), 2)

    def test_unknown_group_is_rejected(self):
        live = self.service()
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.search("x", "all")
        self.assertEqual(caught.exception.code, "invalid_key")

    def test_key_validation(self):
        self.assertEqual(mc.validate_key("book", BOOK), ("book", BOOK))
        self.assertEqual(mc.validate_key("article", ARTICLE), ("article", ARTICLE))
        for kind, key in (("book", "libgenrs:nonfiction:../x"), ("article", "PMC12/xx"), ("pg", "84x"), ("book", "")):
            with self.assertRaises(mc.ManyCopiesError):
                mc.validate_key(kind, key)

    def test_download_is_verified(self):
        live = self.service()
        live.search("test", "books", 0)
        result = live.download("book", BOOK, self.stage, client="member")
        self.assertEqual(result["extension"], "epub")
        self.assertEqual(result["size"], 24)
        self.assertTrue(Path(result["path"]).is_file())
        self.assertEqual(result["sha256"], __import__("hashlib").sha256(b"PK\x03\x04" + b"0" * 20).hexdigest())

    def test_download_size_mismatch(self):
        live = self.service()
        live.search("test", "books", 0)
        self.api.stream = FakeStream(b"PK\x03\x04" + b"0" * 5, total=10)
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.download("book", BOOK, self.stage, client="member")
        self.assertIn(caught.exception.code, {"size_mismatch", "verification_failed"})

    def test_gutenberg_has_no_download(self):
        live = self.service()
        live.search("test", "gutenberg", 0)
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.download("pg", "84", self.stage, client="member")
        self.assertEqual(caught.exception.code, "unsupported_format")

    def test_oversized_record_is_refused(self):
        live = self.service(max_download_bytes=10)
        live.search("test", "books", 0)
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.check_download_admission("book", BOOK, confirm=True)
        self.assertEqual(caught.exception.code, "too_large")

    def test_missing_download_is_not_found(self):
        live = self.service()
        live.search("test", "books", 0)
        self.api.download_error = mc.ManyCopiesError("not_found")
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.download("book", BOOK, self.stage)
        self.assertEqual(caught.exception.code, "not_found")


class ManyCopiesWebTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.flags = self.root / "flags.json"
        values = dict(mc.Config.DEFAULTS)
        values.update(search_enabled=True, downloads_enabled=True)
        self.flags.write_text(json.dumps(values), encoding="utf-8")
        self.api = FakeAPI()
        self.live = mc.ManyCopiesLive(
            config=mc.Config(root=self.root, flags_path=self.flags, cache_path=self.root / "manycopies.db", stage_path=self.root / "stage"),
            api=self.api,
            cache=mc.ManyCopiesCache(self.root / "manycopies.db"),
        )
        self.enterContext(patch.dict(os.environ, {"SWARMHOLLER_ZLIB_CACHE": str(self.root / "zlib.db")}))
        self.server = webapp.build_server(
            lambda *a, **k: [],
            host="127.0.0.1",
            port=0,
            downloads_dir=self.root / "downloads",
            jobs_db=self.root / "jobs.db",
            timeout=10,
            workers=1,
            manycopies=self.live,
        )
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.app.shutdown()
        self.thread.join(2)

    def request(self, method, path, body=None, headers=None):
        import http.client
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        request_headers = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        try:
            connection.request(method, path, body=data, headers=request_headers)
            response = connection.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
        finally:
            connection.close()

    def test_status_and_search_routes(self):
        status, body = self.request("GET", "/api/live/manycopies/status")
        self.assertEqual(status, 200)
        self.assertTrue(body["enabled"])
        status, body = self.request("GET", "/api/live/manycopies/search?q=test&group=books&offset=0")
        self.assertEqual(status, 200)
        self.assertEqual(body["rows"][0]["kind"], "book")

    def test_search_rejects_bad_offset(self):
        status, body = self.request("GET", "/api/live/manycopies/search?q=test&group=books&offset=-1")
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_job_flows_to_ready_file(self):
        self.request("GET", "/api/live/manycopies/search?q=test&group=books&offset=0")
        status, body = self.request("POST", "/api/jobs", {"mode": "manycopies", "kind": "book", "key": BOOK, "confirm": True})
        self.assertEqual(status, 202)
        job_id = body["job"]["id"]
        deadline = time.time() + 10
        job = None
        while time.time() < deadline:
            status, body = self.request("GET", f"/api/jobs/{job_id}")
            job = body["job"] if isinstance(body, dict) else None
            if job and job["status"] in ("ready", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(job["status"], "ready", job)
        self.assertEqual(job["mode"], "manycopies")
        status, body = self.request("GET", f"/api/jobs/{job_id}")
        self.assertTrue(job["filename"].endswith(".epub"))

    def test_job_requires_confirmation(self):
        self.request("GET", "/api/live/manycopies/search?q=test&group=books&offset=0")
        status, body = self.request("POST", "/api/jobs", {"mode": "manycopies", "kind": "book", "key": BOOK, "confirm": False})
        self.assertEqual(status, 412)
        self.assertEqual(body["error"]["code"], "confirm_required")

    def test_admin_flags_are_loopback_only(self):
        status, body = self.request("GET", "/api/admin/manycopies", headers={"X-Swarmholler-Admin": "1"})
        self.assertEqual(status, 200)
        self.assertIn("flags", body)
        status, body = self.request("GET", "/api/admin/manycopies")
        self.assertEqual(status, 403)
        status, body = self.request("GET", "/api/admin/manycopies", headers={"X-Swarmholler-Admin": "1", "X-Forwarded-For": "203.0.113.1"})
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
