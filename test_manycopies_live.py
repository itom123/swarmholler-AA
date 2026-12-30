import hashlib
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

    def test_the_sum_of_the_index_decides_about_the_file(self):
        live = self.service()
        live.search("test")
        right, wrong = hashlib.md5(self.api.stream.body).hexdigest(), "0" * 32
        for known, is_right in ((right, True), (None, True), (wrong, False)):
            with self.subTest(known=known), patch.object(mc.library_files, "md5_of", lambda found: known):
                self.assertEqual(live.search("test")["rows"][0]["md5"], known)
                if is_right:
                    self.assertEqual(live.download("book", BOOK, self.stage)["md5"], right)
                else:
                    with self.assertRaises(mc.ManyCopiesError) as caught:
                        live.download("book", BOOK, self.stage)
                    self.assertEqual(caught.exception.code, "verification_failed")

    def test_a_check_tells_if_the_source_answers(self):
        live = self.service()
        self.assertEqual(live.admin_status()["health"], {"checked_at": None, "error": None})
        self.assertIsNone(live.admin_check()["health"]["error"])
        self.api.fail = mc.ManyCopiesError("network", "away")
        told = live.admin_check()
        self.assertEqual((told["health"]["error"], [event["op"] for event in told["events"]]), ("network", ["check", "check"]))
        self.api.fail = None
        self.assertIsNone(live.admin_check()["health"]["error"])

    def test_a_download_that_crawls_ends(self):
        live = self.service()
        live.search("test")
        with patch.object(mc, "SLOW_SECONDS", 0.0), self.assertRaises(mc.ManyCopiesError) as caught:
            live.download("book", BOOK, self.stage)
        self.assertEqual(caught.exception.code, "timeout")
        self.assertTrue(live._acquire_slot(wait=0))

    def test_a_key_without_an_index_has_no_sum(self):
        with patch.dict(os.environ, {"SWARMHOLLER_DATA_ROOT": str(self.root)}):
            for found in (f"manycopies:book:{BOOK}", "manycopies:article:PMC1", "zlive:1:abcd", None):
                self.assertIsNone(mc.library_files.md5_of(found))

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
        self.assertEqual(first["next_offset"], 20)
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

    def test_a_row_that_is_skipped_does_not_shift_the_next_page(self):
        live = self.service()
        self.api.page = {"rows": [*self.api.page["rows"], {"kind": "film", "key": "x"}], "more": True}
        page = live.search("test", "books", 20)
        self.assertEqual((len(page["rows"]), page["next_offset"]), (2, 40))

    def test_refresh_over_the_limit_shows_the_saved_page_and_asks_nobody(self):
        live = self.service(per_client_searches_per_minute=1)
        live.search("test", "books", 0, client="member")
        page = live.search("test", "books", 0, client="member", refresh=True)
        self.assertEqual((page["state"], page["notice"], len(self.api.search_calls)), ("stale", "rate_limited", 1))
        with self.assertRaises(mc.ManyCopiesError) as caught:
            live.search("other", "books", 0, client="member")
        self.assertEqual(caught.exception.code, "rate_limited")

    def test_a_line_that_breaks_has_its_own_error(self):
        import http.client
        import manycopies_api

        class Response:
            status, headers = 200, {}

            def __init__(self, error):
                self.error = error

            def geturl(self):
                return "https://made.up/download/1"

            def read(self, size):
                raise self.error

        for error, code in ((TimeoutError(), "timeout"), (ConnectionResetError(), "network"), (http.client.IncompleteRead(b""), "network")):
            with self.subTest(code=code), self.assertRaises(mc.ManyCopiesError) as caught:
                manycopies_api.DownloadStream(Response(error), "https://made.up").read()
            self.assertEqual(caught.exception.code, code)

    def test_an_fb2_file_is_known_by_its_first_element(self):
        for body, known in ((b'<?xml version="1.0"?><FictionBook>', True), (b"<html>", False)):
            path = self.root / "book.fb2"
            path.write_bytes(body)
            self.assertEqual(mc.valid_magic(path, "fb2"), known)

    def test_progress_counts_bytes(self):
        live = self.service()
        live.search("test", "books", 0)
        seen = []
        result = live.download("book", BOOK, self.stage, progress_cb=lambda *counts: seen.append(counts))
        self.assertEqual(seen, [(24, 24)])
        self.assertEqual(Path(result["path"]).name, "A Test Book - A Writer.epub")

    def test_the_source_is_on_until_it_is_switched_off(self):
        config = mc.Config(root=self.root, flags_path=self.flags, cache_path=self.cache_path, stage_path=self.stage)
        self.assertEqual((config.flags["search_enabled"], config.flags["downloads_enabled"]), (True, True))
        self.write_flags(search_enabled=False, downloads_enabled=False)
        config = mc.Config(root=self.root, flags_path=self.flags, cache_path=self.cache_path, stage_path=self.stage)
        self.assertEqual((config.flags["search_enabled"], config.flags["downloads_enabled"]), (False, False))
        self.flags.write_text("damaged", encoding="utf-8")
        config = mc.Config(root=self.root, flags_path=self.flags, cache_path=self.cache_path, stage_path=self.stage)
        self.assertEqual((config.flags["search_enabled"], config.flags["downloads_enabled"]), (False, False))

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
        self.assertEqual(job["filename"], "A Test Book - A Writer.epub")
        self.assertEqual(sorted(path.name for path in (self.root / "downloads").iterdir() if path.is_file()), ["A Test Book - A Writer.epub"])
        self.assertEqual(list((self.root / "downloads" / ".manycopies-staging").iterdir()), [])

    def end_of(self, key):
        status, body = self.request("POST", "/api/jobs", {"mode": "manycopies", "kind": "book", "key": key, "confirm": True})
        self.assertEqual(status, 202, body)
        deadline = time.time() + 10
        while time.time() < deadline:
            job = self.request("GET", f"/api/jobs/{body['job']['id']}")[1]["job"]
            if job["status"] in ("ready", "failed"):
                return job
            time.sleep(0.05)
        self.fail("The job did not end")

    def test_two_editions_with_one_title_keep_two_files(self):
        other = BOOK + "1"
        self.api.page["rows"].append({**self.api.page["rows"][0], "key": other})
        self.request("GET", "/api/live/manycopies/search?q=test&group=books&offset=0")
        self.assertEqual([self.end_of(key)["filename"] for key in (BOOK, other)], ["A Test Book - A Writer.epub", "A Test Book - A Writer (2).epub"])

    def test_a_failed_download_leaves_no_folder(self):
        self.api.stream = FakeStream(b"not a book", total=24)
        self.request("GET", "/api/live/manycopies/search?q=test&group=books&offset=0")
        self.assertEqual(self.end_of(BOOK)["status"], "failed")
        self.assertEqual(list((self.root / "downloads" / ".manycopies-staging").iterdir()), [])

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
