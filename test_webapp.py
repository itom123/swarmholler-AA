import hashlib
import http.client
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import download_jobs
import ebook_convert
import instance_lock
import job_progress
import retrieval
import scry_lookup
import webapp

CLIENT = "testclient0123456789"


class _FakeClock:
    def __init__(self):
        self.value = 0.0

    def monotonic(self):
        return self.value

    def time(self):
        return 1_800_000_000.0 + self.value


class WebAppTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, {"SWARMHOLLER_ZLIB_CACHE": str(self.root / "zlib_live.db")}))
        self.downloads = self.root / "downloads"
        self.sources = []

        def search(q="", title="", author="", offset=0, limit=40):
            return list(self.sources) if q in {row["md5"] for row in self.sources} else []

        self.search = search
        self.server = webapp.build_server(
            search,
            host="127.0.0.1",
            port=0,
            downloads_dir=self.downloads,
            jobs_db=self.root / "jobs.db",
            timeout=10,
            workers=2,
        )
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.enterContext(
            patch(
                "download_jobs.federation.sources",
                side_effect=lambda _search, digest: [
                    row for row in self.sources if row["md5"] == digest
                ],
            )
        )

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.app.shutdown()
        self.thread.join(2)

    def request(self, method, path, body=None, headers=None, host=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        request_headers = {"Host": host or f"127.0.0.1:{self.port}"}
        data = None
        if body is not None:
            if isinstance(body, bytes):
                data = body
            else:
                data = json.dumps(body).encode()
                request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        try:
            connection.request(method, path, body=data, headers=request_headers)
            response = connection.getresponse()
            raw = response.read()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, raw
        finally:
            connection.close()

    def test_health_names_the_release_and_counts_open_requests(self):
        webapp.ACTIVITY._change(1)
        try:
            with patch.dict(os.environ, {"SWARMHOLLER_RELEASE": "abc"}):
                health = json.loads(self.request("GET", "/api/health")[2])
        finally:
            webapp.ACTIVITY._change(-1)
        self.assertEqual((health["ok"], health["release"]), (True, "abc"))
        self.assertGreaterEqual(health["active"], 1)

    def test_the_remote_index_is_offered_only_with_a_key(self):
        for key, offered in (("made-up", True), ("", False)):
            with patch.object(scry_lookup, "scry_key", return_value=key):
                self.assertEqual("archive" in json.loads(self.request("GET", "/catalogs")[2]), offered)

    def deep(self, **asked):
        status, headers, raw = self.request("POST", "/archive", asked, {"X-Swarmholler-Client": "member"})
        return status, headers.get(webapp.DEEP_COST.lower()), json.loads(raw)

    def test_the_same_deep_search_is_paid_once(self):
        rows = [{"title": "Glass Towns"}]
        with patch.object(webapp.fed, "deeper", return_value=(rows, 7_000_000)) as asked:
            self.assertEqual(self.deep(q="Glass  Towns"), (200, "7000000", rows))
            self.assertEqual(self.deep(q="glass towns"), (200, "0", rows))
            self.assertEqual(self.deep(q="other"), (429, None, {"error": "Too many searches of the Deep Index. Wait a moment."}))
        self.assertEqual(asked.call_args.args[1:], ("Glass Towns", "", ""))

    def test_a_refused_deep_search_tells_its_cost(self):
        refused = scry_lookup.ScryError("query_exposure_exhausted", 21_000_000)
        with patch.object(webapp.fed, "deeper", side_effect=refused):
            status, cost, told = self.deep(q="the")
        self.assertEqual((status, cost), (400, "21000000"))
        self.assertIn("too wide", told["error"])

    def test_a_line_is_looked_for_once_and_not_too_often(self):
        line = "The lantern of the harbour is what we already carry"
        rows = [{"title": "Glass Towns", "line": {"before": "", "hit": line, "after": "", "share": 1.0}}]

        def ask(path, **body):
            status, headers, raw = self.request("POST", path, body, {"X-Swarmholler-Client": "member"})
            return status, headers.get(webapp.DEEP_COST.lower()), json.loads(raw)

        with patch.object(webapp.scry_lines, "quotes", return_value=(rows, 5_000)) as quotes, patch.object(webapp.scry_lines, "editions", return_value=(rows, 3_000)), patch.object(webapp.fed, "enrich") as enrich:
            self.assertEqual(ask("/archive/quotes", text=line, title="The Harbour Book"), (200, "5000", rows))
            self.assertEqual(ask("/archive/quotes", text=line, title="The Harbour Book"), (200, "0", rows))
            self.assertEqual(ask("/archive/quotes", text=line + " home")[0], 429)
            wanted = [{"language": "fr", "titles": ["La Lanterne"], "authors": ["Aiko Tanabe"], "said": "La lanterne du port"}]
            self.assertEqual(ask("/archive/editions", wanted=wanted), (200, "3000", rows))
            self.assertEqual(ask("/archive/editions", wanted="all"), (400, None, {"error": "Name the editions."}))
            forms = {"titles": ["La Lanterne"], "authors": ["Aiko Tanabe"], "forms": ["Meridew"]}
            with patch.object(webapp.scry_lines, "precedent", return_value=(rows, 2_000)) as counted:
                self.assertEqual(ask("/archive/precedent", **forms), (200, "2000", rows))
                self.assertEqual(ask("/archive/precedent", **forms), (200, "0", rows))
                self.assertEqual(ask("/archive/precedent", titles=[])[0], 400)
            counted.assert_called_once_with(["La Lanterne"], ["Aiko Tanabe"], ["Meridew"])
        self.assertEqual((quotes.call_args.args[:3], quotes.call_args.args[4]), ((line, "The Harbour Book", ""), True))
        self.assertEqual(enrich.call_count, 2)

    def test_the_wide_search_answers_the_library_server_only(self):
        found = {"works": [{"title": "Glass Towns", "reason": ""}], "count": 1, "asked": ["local index"], "silent": [], "seconds": 0.1}

        def ask(headers=None, **said):
            status, _, raw = self.request("POST", "/wide", said, headers)
            return status, json.loads(raw)

        with patch.object(webapp.wide_search, "wide", return_value=found) as asked:
            self.assertEqual(ask({"X-Forwarded-For": "203.0.113.7"}, words=["glass towns"])[0], 404)
            self.assertEqual(ask(words=[])[0], 400)
            self.assertFalse(asked.called)
            self.assertEqual(ask(words=["glass towns"]), (200, found))
            self.assertEqual(ask(words=["glass  towns"]), (200, found))
            self.assertEqual(asked.call_count, 1)
            self.assertEqual(asked.call_args.args[2].wordings, ("glass towns",))
            self.enterContext(patch.dict(self.server.app.manycopies.config.flags, {"search_enabled": True}))
            ask(words=["glass towns"], is_local=True)
            self.assertIsNone(asked.call_args.args[1])
            self.assertEqual(asked.call_count, 2)
            ask(words=["glass doors"])
            self.assertIsNotNone(asked.call_args.args[1])
        with patch.object(webapp.wide_search, "wide", side_effect=webapp.wide_search.Busy):
            self.assertEqual(ask(words=["other"])[0], 429)

    def test_a_web_page_is_loaded_for_the_library_server_only(self):
        def ask(headers=None):
            status, _, raw = self.request("POST", "/page", {"address": "https://museum.example/lamps"}, headers)
            return status, json.loads(raw)

        with patch.object(webapp.web_page, "fetch", return_value=("https://museum.example/lamps", b"<p>lamp</p>")) as asked:
            self.assertEqual(ask({"X-Forwarded-For": "203.0.113.7"})[0], 404)
            self.assertFalse(asked.called)
            self.assertEqual(ask(), (200, {"address": "https://museum.example/lamps", "data": "PHA+bGFtcDwvcD4="}))
        with patch.object(webapp.web_page, "fetch", side_effect=webapp.web_page.Refused("robots")):
            self.assertEqual(ask(), (200, {"refused": "robots"}))

    def test_an_answer_with_a_silent_source_is_not_kept(self):
        for number, more in enumerate(({"silent": ["copies"], "works": []}, {"silent": [], "works": [{"reason": "not_checked"}]})):
            with patch.object(webapp.wide_search, "wide", return_value={"count": 0, "asked": [], "seconds": 0.1} | more) as asked:
                for _ in range(2):
                    self.assertEqual(self.request("POST", "/wide", {"words": [f"glass {number}"]})[0], 200)
                self.assertEqual(asked.call_count, 2)

    def test_copies_is_asked_if_it_is_on(self):
        copies = self.server.app.manycopies
        with patch.object(copies, "search", return_value={"rows": ["a row"]}) as search, patch.dict(copies.config._flags, {"search_enabled": True}), patch.object(
                webapp.wide_search, "wide", side_effect=lambda _search, ask, asked, _least: {"works": [], "count": 0, "asked": [], "silent": [], "seconds": 0, "rows": ask(asked.wordings[0])}):
            status, _, raw = self.request("POST", "/wide", {"words": ["glass"], "kind": "article"}, {"X-Swarmholler-Client": "member"})
        self.assertEqual((status, json.loads(raw)["rows"]), (200, ["a row"]))
        search.assert_called_once_with("glass", "articles", 0, "member")
        with patch.dict(copies.config._flags, {"search_enabled": False}), patch.object(webapp.wide_search, "wide", return_value={"works": [], "count": 0, "asked": [], "silent": [], "seconds": 0}) as asked:
            self.request("POST", "/wide", {"words": ["glass towns"]})
        self.assertIsNone(asked.call_args.args[1])

    def test_a_short_line_says_so(self):
        status, _, raw = self.request("POST", "/archive/quotes", {"text": "The lantern"})
        self.assertEqual((status, json.loads(raw)), (400, {"error": "Select a whole line."}))

    def test_the_credit_is_for_the_librarian_only(self):
        with patch.object(scry_lookup, "scry_key", return_value="made-up"), patch.object(scry_lookup, "scry_credit", return_value=4_000_000_000):
            self.assertEqual(self.request("GET", "/api/admin/deep-index")[0], 403)
            answer = self.request("GET", "/api/admin/deep-index", headers={"X-Swarmholler-Admin": "1"})
        self.assertEqual((answer[0], json.loads(answer[2])["credit"]), (200, 4_000_000_000))

    def test_the_remote_index_says_why_it_refuses(self):
        for number, (failure, status, words) in enumerate((
            (scry_lookup.ScryError("insufficient_credits"), 402, "no credit"),
            (ValueError("Use two or more characters."), 400, "two or more"),
            (KeyError("title"), 502, "did not answer"),
        )):
            with patch.object(webapp.fed, "remote", side_effect=failure), patch.object(self.server.app, "allow_lookup", return_value=True):
                answer = self.request("POST", "/archive", {"q": "glass"})
            self.assertEqual(answer[0], status, number)
            self.assertIn(words, json.loads(answer[2])["error"])

    def test_safari_icon_addresses_answer_with_images(self):
        for path, kind in (("/favicon.ico", "image/x-icon"), ("/favicon.svg", "image/svg+xml"), ("/apple-touch-icon.png?v=2", "image/png")):
            status, headers, raw = self.request("GET", path)
            self.assertEqual((status, headers["content-type"]), (200, kind), path)
            self.assertTrue(raw, path)

    def get_job(self, job_id):
        status, _, raw = self.request("GET", f"/api/jobs/{job_id}")
        self.assertEqual(status, 200)
        return json.loads(raw)["job"]

    def wait_job(self, job_id, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.get_job(job_id)
            if job["status"] in ("ready", "failed"):
                return job
            time.sleep(0.04)
        self.fail(f"Job {job_id} did not finish")

    def test_existing_file_ready_range_head_and_missing(self):
        payload = (b"EPUB-ONE-" * 5000) + b"THE-END"
        digest = hashlib.md5(payload).hexdigest()
        target = self.downloads / f"{digest}.epub"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        self.sources = [
            {
                "md5": digest,
                "btih": "1" * 40,
                "source_id": "test:1",
                "format": "epub",
                "name": "test.torrent",
            }
        ]
        with patch(
            "download_jobs.retrieval.download",
            side_effect=AssertionError("must reuse the existing local file"),
        ):
            status, _, raw = self.request(
                "POST",
                "/api/jobs",
                {
                    "mode": "file",
                    "md5": digest,
                    "id": "test:1",
                    "title": "Existing Book",
                    "client": CLIENT,
                },
            )
            self.assertEqual(status, 202)
            job = json.loads(raw)["job"]
            job = self.wait_job(job["id"])
        self.assertEqual(job["status"], "ready")
        self.assertEqual(job["progress"], 100.0)
        self.assertTrue(job["available"])
        self.assertEqual(job["filename"], f"{digest}.epub")
        self.assertEqual(job["file_url"], f"/api/jobs/{job['id']}/file")

        status, headers, raw = self.request("GET", job["file_url"])
        self.assertEqual(status, 200)
        self.assertEqual(raw, payload)
        self.assertEqual(headers["accept-ranges"], "bytes")
        self.assertIn("attachment", headers["content-disposition"])
        self.assertEqual(int(headers["content-length"]), len(payload))

        status, headers, raw = self.request(
            "GET", job["file_url"], headers={"Range": "bytes=10-29"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(raw, payload[10:30])
        self.assertEqual(
            headers["content-range"], f"bytes 10-29/{len(payload)}"
        )

        status, headers, raw = self.request(
            "HEAD", job["file_url"], headers={"Range": "bytes=-4"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(raw, b"")
        self.assertEqual(int(headers["content-length"]), 4)
        self.assertEqual(
            headers["content-range"], f"bytes {len(payload) - 4}-{len(payload) - 1}/{len(payload)}"
        )

        status, _, _ = self.request(
            "GET", job["file_url"], headers={"Range": "bytes=999999-"}
        )
        self.assertEqual(status, 416)

        status, _, raw = self.request(
            "POST",
            "/api/jobs",
            {"mode": "file", "md5": digest, "id": "test:1", "client": "another-client-123"},
        )
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(raw)["job"]["id"], job["id"])

        target.unlink()
        status, _, raw = self.request("GET", f"/api/jobs/{job['id']}")
        self.assertEqual(status, 200)
        missing = json.loads(raw)["job"]
        self.assertFalse(missing["available"])
        self.assertIsNone(missing["file_url"])
        status, _, _ = self.request("GET", job["file_url"])
        self.assertEqual(status, 410)

    def test_live_progress_then_delivery(self):
        payload = b"%PDF-1.4\n" + (b"fresh bytes " * 300) + b"\n%%EOF\n"
        digest = hashlib.md5(payload).hexdigest()
        target = self.downloads / f"{digest}.pdf"
        self.sources = [
            {
                "md5": digest,
                "btih": "2" * 40,
                "source_id": "test:2",
                "format": "pdf",
                "name": "fresh.torrent",
            }
        ]

        def fake_download(manifest, hit, folder, timeout):
            self.assertEqual(str(manifest), "fake.torrent")
            self.assertEqual(timeout, 10)
            job_progress.emit("prepared", 0, 1000, "Torrent selected")
            job_progress.emit("downloading", 200, 0, "Downloading from available peers")
            time.sleep(0.32)
            job_progress.emit("downloading", 650, 0, "Downloading from available peers")
            time.sleep(0.32)
            destination = retrieval.destination(hit, folder)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            job_progress.emit("verifying", 1000, 1000, "Checking size and catalog hash")
            job_progress.emit("finalizing", 1000, 1000, "Transfer verified")
            return destination

        with (
            patch.object(
                download_jobs, "cached_manifest", return_value=Path("fake.torrent")
            ),
            patch.object(download_jobs.retrieval, "download", side_effect=fake_download),
        ):
            status, _, raw = self.request(
                "POST",
                "/api/jobs",
                {
                    "mode": "file",
                    "md5": digest,
                    "id": "test:2",
                    "title": "Fresh Book",
                    "client": CLIENT,
                },
            )
            self.assertEqual(status, 202)
            job_id = json.loads(raw)["job"]["id"]
            seen = []
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                job = self.get_job(job_id)
                if job["progress"] is not None:
                    seen.append((job["status"], job["progress"]))
                if job["status"] in ("ready", "failed"):
                    break
                time.sleep(0.03)
            else:
                self.fail("Fresh download did not finish")

        self.assertEqual(job["status"], "ready", job.get("error"))
        self.assertTrue(
            any(status == "downloading" and 0 < progress < 100 for status, progress in seen),
            seen,
        )
        self.assertEqual(job["bytes_total"], len(payload))
        self.assertEqual(job["bytes_downloaded"], len(payload))
        self.assertEqual(target.read_bytes(), payload)
        status, headers, raw = self.request("GET", job["file_url"])
        self.assertEqual(status, 200)
        self.assertEqual(raw, payload)
        self.assertEqual(headers["content-type"], "application/pdf")

    def test_only_two_conversions_run_at_the_same_time(self):
        at_work, most, gate = [], [], threading.Lock()

        def convert(raw, **_more):
            with gate:
                at_work.append(raw)
                most.append(len(at_work))
            time.sleep(0.05)
            with gate:
                at_work.remove(raw)
            return raw

        names = [self.root / f"{count}.lit" for count in range(4)]
        for name in names:
            name.write_bytes(b"ITOLITLS")
        deliver = self.server.app.jobs._prepare_delivery
        with patch.object(ebook_convert, "convert_for_reading", side_effect=convert):
            threads = [threading.Thread(target=deliver, args=(name, "", {"mode": "zlive"})) for name in names]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(5)
        self.assertEqual((len(most), max(most)), (4, 2))

    def test_lit_is_converted_before_delivery(self):
        raw_bytes = b"ITOLITLS" + (b"synthetic lit payload" * 200)
        digest = hashlib.md5(raw_bytes).hexdigest()
        raw = self.downloads / f"{digest}.lit"
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(raw_bytes)
        converted = self.downloads / f"{digest}.epub"
        epub_bytes = b"PK\x03\x04converted-epub-for-iphone" * 50
        self.sources = [
            {
                "md5": digest,
                "btih": "3" * 40,
                "source_id": "libgenrs:fiction:1354",
                "format": "lit",
                "name": "f_1000.torrent",
            }
        ]

        def fake_convert(source, *, title="", authors="", timeout=180):
            self.assertEqual(Path(source), raw)
            self.assertEqual(title, "A Girls Diary")
            self.assertEqual(authors, "Freud, Sigmund")
            self.assertEqual(timeout, 10)
            job_progress.emit(
                "converting", 0, 0, "Converting LIT to EPUB"
            )
            time.sleep(0.3)
            converted.write_bytes(epub_bytes)
            return converted

        with (
            patch(
                "download_jobs.retrieval.download",
                side_effect=AssertionError("raw LIT already exists"),
            ),
            patch.object(
                ebook_convert, "convert_for_reading", side_effect=fake_convert
            ) as converter,
        ):
            status, _, raw_response = self.request(
                "POST",
                "/api/jobs",
                {
                    "mode": "file",
                    "md5": digest,
                    "id": "libgenrs:fiction:1354",
                    "title": "A Girls Diary",
                    "authors": "Freud, Sigmund",
                    "client": CLIENT,
                },
            )
            self.assertEqual(status, 202)
            job_id = json.loads(raw_response)["job"]["id"]
            seen = []
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                job = self.get_job(job_id)
                seen.append(job["status"])
                if job["status"] in ("ready", "failed"):
                    break
                time.sleep(0.03)
            else:
                self.fail("LIT conversion job did not finish")

        converter.assert_called_once()
        self.assertEqual(job["status"], "ready", job.get("error"))
        self.assertIn("converting", seen)
        self.assertEqual(job["filename"], f"{digest}.epub")
        self.assertIn("EPUB", job["message"])
        self.assertEqual(raw.read_bytes(), raw_bytes)
        status, headers, delivered = self.request("GET", job["file_url"])
        self.assertEqual(status, 200)
        self.assertEqual(delivered, epub_bytes)
        self.assertEqual(headers["content-type"], "application/epub+zip")
        self.assertIn(f'filename="{digest}.epub"', headers["content-disposition"])
        self.assertEqual(headers["x-made-from"], f"{hashlib.sha256(raw_bytes).hexdigest()} {digest}")

    def test_legacy_ready_lit_job_is_retired_for_epub(self):
        db_path = self.root / "legacy-jobs.db"
        first = download_jobs.JobManager(
            self.search, self.downloads, db_path, timeout=10
        )
        first.shutdown()
        legacy_id = "a" * 32
        now = time.time()
        db = sqlite3.connect(db_path)
        try:
            db.execute(
                """
                INSERT INTO jobs (
                    id, dedupe_key, client_id, mode, params, title, status,
                    progress, bytes_downloaded, bytes_total, speed_bps,
                    eta_seconds, message, local_path, filename, created_at,
                    updated_at
                ) VALUES (?, 'file:legacy', '', 'file', '{}', 'Old LIT', 'ready',
                          100, 10, 10, 0, 0, 'Ready on this PC', ?, ?, ?, ?)
                """,
                (
                    legacy_id,
                    str(self.downloads / "legacy.lit"),
                    "legacy.lit",
                    now,
                    now,
                ),
            )
            db.commit()
        finally:
            db.close()
        restarted = download_jobs.JobManager(
            self.search, self.downloads, db_path, timeout=10
        )
        self.addCleanup(restarted.shutdown)
        job = restarted.get_job(legacy_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("EPUB", job["error"])
        self.assertIsNone(job["file_url"])

    def _insert_test_job(self, manager, job_id):
        now = time.time()
        with manager._lock, manager._db() as db:
            db.execute(
                """
                INSERT INTO jobs (
                    id, dedupe_key, client_id, mode, params, title, status,
                    progress, bytes_downloaded, bytes_total, speed_bps,
                    eta_seconds, message, created_at, updated_at
                ) VALUES (?, ?, '', 'file', '{}', 'Stalled Book', 'queued',
                          0, 0, 0, 0, NULL, '', ?, ?)
                """,
                (job_id, f"test:{job_id}", now, now),
            )
            db.commit()

    def test_stalled_progress_with_tiny_speed_stays_sqlite_bindable(self):
        manager = self.server.app.jobs
        job_id = "c" * 32
        self._insert_test_job(manager, job_id)
        total = 7_526_932
        state = {
            "stage": None,
            "total": 0,
            "speed": 0.0,
            "last_time": 0.0,
            "last_bytes": 0,
            "last_write": 0.0,
            "written_status": None,
            "written_message": None,
            "bytes_done": 0,
        }
        clock = _FakeClock()
        with patch.object(download_jobs.time, "monotonic", clock.monotonic):
            manager._on_progress(job_id, state, "prepared", 0, total, "Torrent selected")
            clock.value = 1.0
            manager._on_progress(job_id, state, "downloading", 400000, 0, "Downloading")
            clock.value = 1.25
            manager._on_progress(job_id, state, "downloading", 500000, 0, "Downloading")
            for _ in range(120):
                clock.value += 0.25
                manager._on_progress(job_id, state, "downloading", 500000, 0, "Downloading")
        row = manager._row(job_id)
        self.assertEqual(row["status"], "downloading")
        self.assertEqual(row["bytes_downloaded"], 500000)
        self.assertEqual(row["bytes_total"], total)
        self.assertIsNone(row["eta_seconds"])
        self.assertEqual(row["speed_bps"], 0.0)
        self.assertGreater(row["progress"], 0.0)

    def _progress_state(self):
        state = {
            "stage": None,
            "total": 0,
            "speed": 0.0,
            "last_time": 0.0,
            "last_bytes": 0,
            "last_write": 0.0,
            "written_status": None,
            "written_message": None,
            "bytes_done": 0,
        }
        download_jobs._clear_transfer_speed(state)
        return state

    def test_eta_waits_for_warmup_then_reports_minutes_not_one_second(self):
        manager = self.server.app.jobs
        job_id = "e" * 32
        self._insert_test_job(manager, job_id)
        total = 60_000_000
        state = self._progress_state()
        clock = _FakeClock()
        with patch.object(download_jobs.time, "monotonic", clock.monotonic):
            manager._on_progress(job_id, state, "prepared", 0, total, "Torrent selected")
            for tick in range(1, 15):
                clock.value = tick * 0.25
                manager._on_progress(
                    job_id,
                    state,
                    "downloading",
                    tick * 50_000,
                    0,
                    "Downloading from available peers",
                )
                if tick == 4:
                    early = manager._row(job_id)
                    self.assertEqual(early["speed_bps"], 200_000.0)
                    self.assertIsNone(early["eta_seconds"])
            row = manager._row(job_id)
        self.assertGreater(row["speed_bps"], 0)
        self.assertGreaterEqual(row["eta_seconds"], 280)
        self.assertLessEqual(row["eta_seconds"], 305)
        self.assertNotEqual(row["eta_seconds"], 1)

    def test_stall_clears_eta_and_resume_waits_for_a_fresh_average(self):
        manager = self.server.app.jobs
        job_id = "f" * 32
        self._insert_test_job(manager, job_id)
        total = 60_000_000
        state = self._progress_state()
        clock = _FakeClock()
        with patch.object(download_jobs.time, "monotonic", clock.monotonic):
            manager._on_progress(job_id, state, "prepared", 0, total, "Torrent selected")
            done = 0
            for _ in range(20):
                clock.value += 0.25
                done += 50_000
                manager._on_progress(job_id, state, "downloading", done, 0, "Downloading")
            self.assertIsNotNone(manager._row(job_id)["eta_seconds"])
            for _ in range(24):
                clock.value += 0.25
                manager._on_progress(job_id, state, "downloading", done, 0, "Downloading")
            stalled = manager._row(job_id)
            self.assertEqual(stalled["speed_bps"], 0.0)
            self.assertIsNone(stalled["eta_seconds"])
            for tick in range(1, 15):
                clock.value += 0.25
                done += 50_000
                manager._on_progress(job_id, state, "downloading", done, 0, "Downloading")
                if tick == 8:
                    self.assertIsNone(manager._row(job_id)["eta_seconds"])
            resumed = manager._row(job_id)
        self.assertGreater(resumed["speed_bps"], 0)
        self.assertIsNotNone(resumed["eta_seconds"])
        self.assertGreater(resumed["eta_seconds"], 100)

    def test_positive_subsecond_remainder_rounds_up_to_one_second(self):
        manager = self.server.app.jobs
        job_id = "1" * 32
        self._insert_test_job(manager, job_id)
        total = 100_000
        state = self._progress_state()
        clock = _FakeClock()
        with patch.object(download_jobs.time, "monotonic", clock.monotonic):
            manager._on_progress(job_id, state, "prepared", 0, total, "Torrent selected")
            clock.value = 0.25
            manager._on_progress(job_id, state, "downloading", 0, 0, "Downloading")
            clock.value = 0.5
            manager._on_progress(job_id, state, "downloading", 95_000, 0, "Downloading")
            clock.value = 3.25
            manager._on_progress(job_id, state, "downloading", 95_000, 0, "Downloading")
            row = manager._row(job_id)
        self.assertEqual(row["eta_seconds"], 1)

    def test_job_update_normalizes_oversized_and_non_finite_values(self):
        manager = self.server.app.jobs
        job_id = "d" * 32
        self._insert_test_job(manager, job_id)
        manager._update(
            job_id,
            bytes_downloaded=10**100,
            bytes_total=2**63 + 10,
            eta_seconds=10**30,
            speed_bps=float("inf"),
            progress=float("nan"),
        )
        row = manager._row(job_id)
        self.assertEqual(row["bytes_downloaded"], download_jobs.SQLITE_INT_MAX)
        self.assertEqual(row["bytes_total"], download_jobs.SQLITE_INT_MAX)
        self.assertIsNone(row["eta_seconds"])
        self.assertEqual(row["speed_bps"], 0.0)
        self.assertIsNone(row["progress"])

        manager._update(
            job_id,
            bytes_downloaded=-5,
            eta_seconds=download_jobs.MAX_ETA_SECONDS,
            speed_bps=float("-inf"),
            progress=float("inf"),
        )
        row = manager._row(job_id)
        self.assertEqual(row["bytes_downloaded"], 0)
        self.assertEqual(row["eta_seconds"], download_jobs.MAX_ETA_SECONDS)
        self.assertEqual(row["speed_bps"], 0.0)
        self.assertIsNone(row["progress"])

        manager._update(job_id, eta_seconds=download_jobs.MAX_ETA_SECONDS + 1)
        self.assertIsNone(manager._row(job_id)["eta_seconds"])

    def test_emit_clamps_progress_counters(self):
        seen = []
        with job_progress.reporting(lambda *args: seen.append(args)):
            job_progress.emit("downloading", 2**80, float("inf"), "Downloading")
            job_progress.emit("downloading", float("nan"), -7, "Downloading")
        self.assertEqual(
            seen,
            [
                ("downloading", download_jobs.SQLITE_INT_MAX, 0, "Downloading"),
                ("downloading", 0, 0, "Downloading"),
            ],
        )

    def test_worker_survives_stalled_transfer_until_ready(self):
        payload = b"%PDF-1.4\n" + (b"stall regression bytes " * 200) + b"\n%%EOF\n"
        digest = hashlib.md5(payload).hexdigest()
        total = 7_526_932
        self.sources = [
            {
                "md5": digest,
                "btih": "4" * 40,
                "source_id": "test:stall",
                "format": "pdf",
                "name": "stall.torrent",
            }
        ]
        clock = _FakeClock()
        manager = download_jobs.JobManager(
            self.search, self.downloads, self.root / "stall-jobs.db", timeout=10, workers=1
        )
        self.addCleanup(manager.shutdown)

        def fake_download(manifest, hit, folder, timeout):
            job_progress.emit("prepared", 0, total, "Torrent selected")
            clock.value = 1.0
            job_progress.emit("downloading", 400000, 0, "Downloading from available peers")
            clock.value = 1.25
            job_progress.emit("downloading", 500000, 0, "Downloading from available peers")
            for _ in range(120):
                clock.value += 0.25
                job_progress.emit(
                    "downloading", 500000, 0, "Downloading from available peers"
                )
            destination = retrieval.destination(hit, folder)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            job_progress.emit("verifying", total, total, "Checking size and catalog hash")
            job_progress.emit("finalizing", total, total, "Transfer verified")
            return destination

        with (
            patch.object(download_jobs, "time", clock),
            patch.object(
                download_jobs.federation, "sources", side_effect=lambda _s, _d: list(self.sources)
            ),
            patch.object(download_jobs, "cached_manifest", return_value=Path("stall.torrent")),
            patch.object(download_jobs.retrieval, "download", side_effect=fake_download),
        ):
            job = manager.submit(
                {"mode": "file", "md5": digest, "id": "test:stall", "title": "Stalled Book"},
                CLIENT,
            )
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                done = manager.get_job(job["id"])
                if done["status"] in ("ready", "failed"):
                    break
                time.sleep(0.02)
            else:
                self.fail("Stalled transfer job did not finish")
        self.assertEqual(done["status"], "ready", done.get("error"))
        self.assertEqual(done["filename"], f"{digest}.pdf")
        self.assertEqual(done["bytes_total"], len(payload))
        self.assertEqual(done["bytes_downloaded"], len(payload))
        self.assertEqual((self.downloads / f"{digest}.pdf").read_bytes(), payload)

    def test_alternate_extracts_pdf_on_pc_and_deletes_archive_immediately(self):
        paper = b"%PDF-1.4\nmatched alternate paper\n%%EOF\n"
        digest = hashlib.md5(paper).hexdigest()
        archive_bytes = b"PK\x03\x04" + b"source archive payload " * 200_000
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "alternate.db",
            timeout=10,
            workers=1,
            retention_seconds=0,
            cleanup_interval=3600,
        )
        self.addCleanup(manager.shutdown)
        seen_stages = []

        def fake_scimag(doi, folder, timeout):
            stage = Path(tempfile.mkdtemp(dir=folder, prefix=".swarmholler-"))
            archive = stage / "book"
            archive.write_bytes(archive_bytes)
            seen_stages.append((archive, stage))
            job_progress.register_intermediate(archive, len(archive_bytes))
            job_progress.emit("downloading", len(archive_bytes), len(archive_bytes), "Downloading source")
            job_progress.emit("verifying", len(archive_bytes), len(archive_bytes), "Extracting PDF")
            target = folder / (digest + ".pdf")
            target.write_bytes(paper)
            return target

        with (
            patch.object(
                download_jobs.scimag,
                "lookup",
                return_value=[{"md5": digest, "name": "sm.torrent", "zip_name": "bundle.zip"}],
            ),
            patch.object(download_jobs.scimag_fetch, "download", side_effect=fake_scimag),
        ):
            job = manager.submit(
                {"mode": "scimag", "doi": "10.1234/alternate", "md5": digest, "title": "Alternate Paper"},
                CLIENT,
            )
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                done = manager.get_job(job["id"])
                if done["status"] in ("ready", "failed"):
                    break
                time.sleep(0.02)
            else:
                self.fail("Alternate job did not finish")

        self.assertEqual(done["status"], "ready", done.get("error"))
        self.assertEqual(done["filename"], f"{digest}.pdf")
        self.assertEqual(done["bytes_total"], len(paper))
        self.assertEqual(done["bytes_downloaded"], len(paper))
        self.assertEqual(done["intermediate_bytes"], len(archive_bytes))
        self.assertTrue(done["intermediate_cleared"])
        self.assertIsNotNone(done["intermediate_cleaned_at"])
        self.assertIsNone(done["expires_at"])
        archive, stage = seen_stages[0]
        self.assertFalse(archive.exists())
        self.assertFalse(stage.exists())
        self.assertTrue((self.downloads / f"{digest}.pdf").exists())
        leased, leased_path = manager.acquire_file(done["id"])
        self.assertIsNotNone(leased)
        self.assertEqual(leased["filename"], f"{digest}.pdf")
        self.assertEqual(leased_path.read_bytes(), paper)
        manager.release_file(done["id"], completed=False)

    def test_alternate_failure_still_removes_staging_archive(self):
        digest = "a" * 32
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "alternate-fail.db",
            timeout=10,
            workers=1,
            retention_seconds=24 * 3600,
            cleanup_interval=3600,
        )
        self.addCleanup(manager.shutdown)
        archived = []

        def broken_scimag(doi, folder, timeout):
            stage = Path(tempfile.mkdtemp(dir=folder, prefix=".swarmholler-"))
            archive = stage / "book"
            archive.write_bytes(b"PK\x03\x04partial huge archive")
            job_progress.register_intermediate(archive, archive.stat().st_size)
            archived.append((archive, stage))
            raise ValueError("No PDF matched this scimag MD5")

        with (
            patch.object(
                download_jobs.scimag,
                "lookup",
                return_value=[{"md5": digest, "name": "sm.torrent", "zip_name": "bundle.zip"}],
            ),
            patch.object(download_jobs.scimag_fetch, "download", side_effect=broken_scimag),
        ):
            job = manager.submit(
                {"mode": "scimag", "doi": "10.1234/broken", "md5": digest, "title": "Broken Alternate"},
                CLIENT,
            )
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                failed = manager.get_job(job["id"])
                if failed["status"] == "failed" and failed["intermediate_cleared"]:
                    break
                time.sleep(0.02)
            else:
                self.fail("Failed alternate job did not clear its staging archive")
        archive, stage = archived[0]
        self.assertFalse(archive.exists())
        self.assertFalse(stage.exists())
        self.assertEqual(failed["intermediate_bytes"], len(b"PK\x03\x04partial huge archive"))
        self.assertIsNone(failed["file_url"])
        self.assertIn("No PDF", failed["error"])

    def test_alternate_never_serves_or_reuses_zip_as_ready_pdf(self):
        manager = self.server.app.jobs
        job_id = "ab" * 16
        self._insert_test_job(manager, job_id)
        archive = self.downloads / (job_id + ".zip")
        archive.write_bytes(b"PK\x03\x04" + b"huge archive" * 1000)
        now = time.time()
        with manager._lock, manager._db() as db:
            db.execute(
                "UPDATE jobs SET mode='scimag', status='ready', local_path=?, filename=?, "
                "bytes_downloaded=?, bytes_total=?, finished_at=?, expires_at=? WHERE id=?",
                (str(archive), archive.name, archive.stat().st_size, archive.stat().st_size, now, now + 86400, job_id),
            )
            db.commit()
        public = manager.get_job(job_id)
        self.assertFalse(public["available"])
        self.assertIsNone(public["file_url"])
        job, path = manager.acquire_file(job_id)
        self.assertIsNone(job)
        self.assertIsNone(path)
        self.assertTrue(archive.exists())

    def test_startup_removes_orphaned_staging_directories(self):
        orphan = self.downloads / ".swarmholler-orphaned"
        orphan.mkdir(parents=True, exist_ok=True)
        (orphan / "book").write_bytes(b"partial")
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "startup-staging.db",
            timeout=10,
            workers=1,
            retention_seconds=3600,
            cleanup_interval=3600,
        )
        self.addCleanup(manager.shutdown)
        self.assertFalse(orphan.exists())

    def test_completed_device_download_extends_retention(self):
        payload = b"%PDF-1.4\n" + (b"retention tracking " * 200) + b"\n%%EOF\n"
        digest = hashlib.md5(payload).hexdigest()
        target = self.downloads / f"{digest}.pdf"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        self.sources = [
            {
                "md5": digest,
                "btih": "5" * 40,
                "source_id": "test:retention-http",
                "format": "pdf",
                "name": "retention.torrent",
            }
        ]
        status, _, raw = self.request(
            "POST",
            "/api/jobs",
            {
                "mode": "file",
                "md5": digest,
                "id": "test:retention-http",
                "title": "Retention HTTP",
                "client": CLIENT,
            },
        )
        self.assertEqual(status, 202)
        job = self.wait_job(json.loads(raw)["job"]["id"])
        self.assertEqual(job["status"], "ready", job.get("error"))
        self.assertEqual(job["delivery_count"], 0)
        self.assertIsNone(job["last_downloaded_at"])
        first_expiry = job["expires_at"]
        self.assertAlmostEqual(first_expiry - job["finished_at"], 86400.0, places=3)
        self.assertAlmostEqual(json.loads(
            self.request("GET", "/api/info")[2]
        )["keep_hours"], 24.0)

        status, _, raw = self.request("GET", job["file_url"])
        self.assertEqual(status, 200)
        self.assertEqual(raw, payload)
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            delivered = self.get_job(job["id"])
            if delivered["delivery_count"] == 1:
                break
            time.sleep(0.01)
        self.assertEqual(delivered["delivery_count"], 1)
        self.assertIsNotNone(delivered["last_downloaded_at"])
        self.assertGreaterEqual(delivered["expires_at"], first_expiry)
        self.assertAlmostEqual(
            delivered["expires_at"] - delivered["last_downloaded_at"], 86400.0, places=3
        )

        status, _, raw = self.request("HEAD", job["file_url"])
        self.assertEqual(status, 200)
        status, _, raw = self.request("GET", job["file_url"], headers={"Range": "bytes=0-9"})
        self.assertEqual(status, 206)
        ranged = self.get_job(job["id"])
        self.assertEqual(ranged["delivery_count"], 1)
        status, _, _ = self.request("GET", job["file_url"], headers={"Range": "bytes=999999999-"})
        self.assertEqual(status, 416)
        self.assertEqual(self.get_job(job["id"])["delivery_count"], 1)

    def test_expiry_removes_delivered_and_source_files_and_marks_expired(self):
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "expiry.db",
            timeout=10,
            workers=1,
            retention_seconds=3600,
            cleanup_interval=3600,
        )
        self.addCleanup(manager.shutdown)
        job_id = "e" * 32
        self._insert_test_job(manager, job_id)
        delivered = self.downloads / (job_id + ".epub")
        source = self.downloads / (job_id + ".lit")
        delivered.parent.mkdir(parents=True, exist_ok=True)
        delivered.write_bytes(b"PK\x03\x04epub")
        source.write_bytes(b"ITOLITLSraw")
        now = time.time()
        manager._update(
            job_id,
            status="ready",
            progress=100.0,
            message="Ready on this PC",
            local_path=str(delivered),
            source_path=str(source),
            filename=delivered.name,
            finished_at=now,
            expires_at=now + 3600,
        )
        self.assertEqual(manager._sweep_expired(now=now + 3599), 0)
        self.assertTrue(delivered.exists() and source.exists())

        self.assertEqual(manager._sweep_expired(now=now + 3601), 1)
        self.assertFalse(delivered.exists())
        self.assertFalse(source.exists())
        expired = manager.get_job(job_id)
        self.assertEqual(expired["status"], "expired")
        self.assertFalse(expired["available"])
        self.assertIsNone(expired["file_url"])
        self.assertIsNone(expired["filename"])
        self.assertIsNone(expired["error"])
        self.assertEqual(expired["message"], "Removed from this PC after 1 hour")
        self.assertEqual(expired["delivery_count"], 0)
        self.assertEqual(manager._sweep_expired(now=now + 7200), 0)

    def test_expiry_waits_for_active_lease_and_completed_delivery_resets_it(self):
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "lease.db",
            timeout=10,
            workers=1,
            retention_seconds=3600,
            cleanup_interval=3600,
        )
        self.addCleanup(manager.shutdown)
        job_id = "f" * 32
        self._insert_test_job(manager, job_id)
        path = self.downloads / (job_id + ".pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4 lease test")
        old_now = time.time() - 7200
        manager._update(
            job_id,
            status="ready",
            progress=100.0,
            message="Ready on this PC",
            local_path=str(path),
            filename=path.name,
            finished_at=old_now,
            expires_at=old_now + 3600,
        )
        job, leased = manager.acquire_file(job_id)
        self.assertIsNotNone(job)
        self.assertEqual(leased, path.resolve())
        self.assertEqual(manager._sweep_expired(now=time.time()), 0)
        self.assertTrue(path.exists())

        manager.release_file(job_id, completed=True)
        after = manager.get_job(job_id)
        self.assertEqual(after["status"], "ready")
        self.assertEqual(after["delivery_count"], 1)
        self.assertIsNotNone(after["last_downloaded_at"])
        self.assertGreater(after["expires_at"], time.time() + 3500)
        self.assertGreater(after["expires_at"], old_now + 3600)
        self.assertEqual(manager._sweep_expired(now=time.time()), 0)
        self.assertTrue(path.exists())
        self.assertEqual(manager._sweep_expired(now=after["expires_at"] + 1), 1)
        self.assertFalse(path.exists())
        self.assertEqual(manager.get_job(job_id)["status"], "expired")

    def test_background_cleaner_expires_files_and_zero_retention_disables_it(self):
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "background.db",
            timeout=10,
            workers=1,
            retention_seconds=0.5,
            cleanup_interval=0.02,
        )
        self.addCleanup(manager.shutdown)
        job_id = "a1" * 16
        self._insert_test_job(manager, job_id)
        path = self.downloads / (job_id + ".pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4 background")
        manager._update(
            job_id,
            status="ready",
            progress=100.0,
            local_path=str(path),
            filename=path.name,
            expires_at=time.time() + 0.15,
        )
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if manager.get_job(job_id)["status"] == "expired":
                break
            time.sleep(0.02)
        else:
            self.fail("background cleaner did not expire the file")
        self.assertFalse(path.exists())

        disabled = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "disabled.db",
            timeout=10,
            workers=1,
            retention_seconds=0,
            cleanup_interval=0.02,
        )
        self.addCleanup(disabled.shutdown)
        keep_id = "b2" * 16
        self._insert_test_job(disabled, keep_id)
        kept = self.downloads / (keep_id + ".pdf")
        kept.write_bytes(b"%PDF-1.4 keep")
        disabled._update(
            keep_id,
            status="ready",
            progress=100.0,
            local_path=str(kept),
            filename=kept.name,
            expires_at=time.time() - 1,
        )
        time.sleep(0.1)
        self.assertEqual(disabled.get_job(keep_id)["status"], "ready")
        self.assertTrue(kept.exists())
        self.assertEqual(disabled._sweep_expired(now=time.time() + 1), 0)

    @unittest.skipUnless(sys.platform == "win32", "exclusive bind check is Windows-specific")
    def test_second_windows_listener_cannot_share_the_port(self):
        with self.assertRaises(OSError):
            webapp.build_server(
                self.search,
                host="127.0.0.1",
                port=self.port,
                downloads_dir=self.downloads,
                jobs_db=self.root / "second.db",
                timeout=10,
            )

    def test_lan_hosts_origin_checks_validation_and_isolation(self):
        status, _, raw = self.request(
            "GET", "/api/info", host=f"192.0.2.10:{self.port}"
        )
        self.assertEqual(status, 200)
        info = json.loads(raw)
        self.assertEqual(info["name"], "Swarmholler")
        self.assertEqual(info["port"], self.port)

        status, _, _ = self.request(
            "GET", "/api/info", host=f"evil.example:{self.port}"
        )
        self.assertEqual(status, 403)

        status, _, _ = self.request(
            "POST",
            "/api/jobs",
            {"mode": "file", "md5": "a" * 32, "id": ""},
            headers={"Origin": "http://evil.example"},
            host=f"192.0.2.10:{self.port}",
        )
        self.assertEqual(status, 403)

        status, _, raw = self.request(
            "POST",
            "/api/jobs",
            {"mode": "file", "md5": "a" * 32, "id": ""},
            headers={
                "Content-Type": "application/json",
                "Origin": f"http://192.0.2.10:{self.port}",
            },
            host=f"192.0.2.10:{self.port}",
        )
        self.assertEqual(status, 400)
        self.assertIn("source", json.loads(raw)["error"].lower())

        status, _, _ = self.request(
            "POST",
            "/api/jobs",
            b"{}",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)

        status, _, raw = self.request("POST", "/api/jobs", {"mode": "other"})
        self.assertEqual(status, 400)
        self.assertIn("unknown retrieval method", json.loads(raw)["error"].lower())

        status, _, raw = self.request(
            "GET", f"/api/jobs?client={CLIENT}&limit=5"
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["jobs"], [])

        books = self.root / "books.db"
        books.write_bytes(b"fixture")
        with patch.dict(webapp.fed.DATABASES, {"books": books}):
            status, _, raw = self.request(
                "GET", "/search?catalog=books&q=12345678901234567890123456789012"
            )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw), [])

        status, headers, raw = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Swarmholler", raw)
        self.assertIn("connect-src 'self'", headers["content-security-policy"])

    def test_instance_lock_blocks_second_manager_before_reconciliation(self):
        job_id = "a" * 32
        staging = self.downloads / ".swarmholler-live"
        staging.mkdir(parents=True, exist_ok=True)
        (staging / "book").write_bytes(b"partial")
        now = time.time()
        with closing(sqlite3.connect(self.root / "jobs.db")) as db:
            db.execute(
                """INSERT INTO jobs (id,dedupe_key,client_id,mode,params,title,status,
                   created_at,updated_at,started_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (job_id, "live-key", CLIENT, "file", "{}", "live", "downloading",
                now, now, now),
            )
            db.commit()
        with self.assertRaises(instance_lock.InstanceRunning):
            download_jobs.JobManager(
                self.search,
                self.downloads,
                self.root / "jobs.db",
                workers=1,
                retention_seconds=0,
            )
        with closing(sqlite3.connect(self.root / "jobs.db")) as db:
            self.assertEqual(
                db.execute("select status from jobs where id=?", (job_id,)).fetchone()[0],
                "downloading",
            )
        self.assertTrue((staging / "book").exists())
        with self.assertRaises(OSError):
            webapp.build_server(
                self.search,
                host="127.0.0.1",
                port=self.port,
                downloads_dir=self.downloads,
                jobs_db=self.root / "unused-second.db",
                timeout=10,
            )
        with closing(sqlite3.connect(self.root / "jobs.db")) as db:
            self.assertEqual(
                db.execute("select status from jobs where id=?", (job_id,)).fetchone()[0],
                "downloading",
            )
        self.assertTrue((staging / "book").exists())

    def test_job_list_requires_client_and_obsolete_save_route_is_gone(self):
        status, _, _ = self.request("GET", "/api/jobs")
        self.assertEqual(status, 400)
        status, _, _ = self.request("GET", "/api/jobs?client=")
        self.assertEqual(status, 400)
        status, _, raw = self.request("GET", f"/api/jobs?client={CLIENT}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["jobs"], [])
        status, _, _ = self.request("POST", "/save", {"mode": "file"})
        self.assertEqual(status, 404)

    def test_cancel_active_job_raises_from_progress_and_keeps_worker_alive(self):
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "cancel.db",
            timeout=30,
            workers=1,
            retention_seconds=0,
        )
        self.addCleanup(manager.shutdown)
        entered = threading.Event()

        def slow_obtain(_params, _target):
            entered.set()
            while True:
                job_progress.emit("downloading", 1, 100, "Working")
                time.sleep(0.02)

        with patch.object(manager, "_obtain", side_effect=slow_obtain):
            job = manager.submit(
                {"mode": "file", "md5": "c" * 32, "id": "source-1"}, CLIENT
            )
            self.assertTrue(entered.wait(3))
            manager.cancel(job["id"], CLIENT)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                row = manager.get_job(job["id"])
                if row["status"] == "failed":
                    break
                time.sleep(0.03)
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error"], "Cancelled")
        self.assertTrue(manager._workers[0].is_alive())

    def test_open_timeout_uses_configured_value_and_status_is_single_flight_cached(self):
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "open-timeout.db",
            timeout=123,
            workers=1,
            retention_seconds=0,
        )
        self.addCleanup(manager.shutdown)
        seen = {}

        def fake_open(doi, folder, timeout):
            seen["timeout"] = timeout
            raise ValueError("stop after recording timeout")

        with patch("download_jobs.open_papers.download", side_effect=fake_open):
            job = manager.submit({"mode": "open", "doi": "10.1234/example"}, CLIENT)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                row = manager.get_job(job["id"])
                if row["status"] == "failed":
                    break
                time.sleep(0.03)
        self.assertEqual(row["status"], "failed")
        self.assertEqual(seen["timeout"], 123)
        calls = []

        def fake_report():
            calls.append(1)
            return {"ok": True}

        with patch("inventory.report", side_effect=fake_report):
            first = self.server.app.status_report()
            second = self.server.app.status_report()
        self.assertEqual(len(calls), 1)
        self.assertTrue(first["ok"])
        self.assertFalse(second["refreshing"])
        self.assertGreaterEqual(second["cache_age_seconds"], 0.0)

    def test_client_address_allowlist_rejects_non_allowed_peer(self):
        self.assertTrue(self.server.app.client_allowed("127.0.0.1"))
        self.assertFalse(self.server.app.client_allowed("203.0.113.5"))
        with patch.object(self.server.app, "client_allowed", return_value=False):
            status, _, _ = self.request("GET", "/api/info")
        self.assertEqual(status, 403)

    def test_shared_dedupe_subscriptions_survive_first_client_clear(self):
        manager = download_jobs.JobManager(
            self.search,
            self.downloads,
            self.root / "shared.db",
            timeout=30,
            workers=1,
            retention_seconds=3600,
        )
        self.addCleanup(manager.shutdown)
        other = "secondclient012345"
        with patch.object(manager, "_run", return_value=None):
            first = manager.submit(
                {"mode": "file", "md5": "e" * 32, "id": "source-1"}, CLIENT
            )
            second = manager.submit(
                {"mode": "file", "md5": "e" * 32, "id": "source-1"}, other
            )
        self.assertEqual(first["id"], second["id"])
        target = self.downloads / ("e" * 32 + ".pdf")
        target.write_bytes(b"delivered")
        manager._update(
            first["id"],
            status="ready",
            local_path=str(target),
            filename=target.name,
            finished_at=time.time(),
            expires_at=time.time() + 3600,
        )
        self.assertEqual([j["id"] for j in manager.list_jobs(CLIENT)], [first["id"]])
        self.assertEqual([j["id"] for j in manager.list_jobs(other)], [first["id"]])
        first_clear = manager.clear_jobs(CLIENT)
        self.assertEqual(first_clear["cleared"], 1)
        self.assertEqual(first_clear["files_removed"], 0)
        self.assertTrue(target.exists())
        self.assertEqual(len(manager.list_jobs(other)), 1)
        second_clear = manager.clear_jobs(other)
        self.assertEqual(second_clear["cleared"], 1)
        self.assertEqual(second_clear["files_removed"], 1)
        self.assertFalse(target.exists())
        self.assertIsNone(manager.get_job(first["id"]))

    def test_startup_requeues_unstarted_jobs_and_fails_only_interrupted_ones(self):
        db_path = self.root / "requeue.db"
        initial = download_jobs.JobManager(
            self.search, self.downloads, db_path, workers=1, retention_seconds=0
        )
        initial.shutdown()
        now = time.time()
        queued_id, active_id = "1" * 32, "2" * 32
        params = json.dumps({"mode": "file", "md5": "f" * 32, "id": "source-1"})
        with closing(sqlite3.connect(db_path)) as db:
            db.executemany(
                """INSERT INTO jobs (id,dedupe_key,client_id,mode,params,title,status,
                   created_at,updated_at,started_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                [
                    (queued_id, "q", CLIENT, "file", params, "queued", "queued",
                     now, now, None),
                    (active_id, "a", CLIENT, "file", params, "active", "downloading",
                     now, now, now),
                ],
            )
            db.commit()
        with patch.object(
            download_jobs.JobManager, "_obtain", side_effect=ValueError("attempted")
        ):
            manager = download_jobs.JobManager(
                self.search, self.downloads, db_path, workers=1, retention_seconds=0
            )
            self.addCleanup(manager.shutdown)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                queued = manager.get_job(queued_id)
                if queued["status"] == "failed":
                    break
                time.sleep(0.02)
        self.assertIn("attempted", queued["error"])
        self.assertNotIn("restarted", queued["error"].lower())
        active = manager.get_job(active_id)
        self.assertEqual(active["status"], "failed")
        self.assertIn("restarted", active["error"].lower())

    def test_orphan_sweep_only_removes_unreferenced_program_shaped_files(self):
        downloads = self.root / "orphans"
        downloads.mkdir()
        init = download_jobs.JobManager(
            self.search, downloads, self.root / "orphans.db", workers=1, retention_seconds=0
        )
        init.shutdown()
        job_id = "a" * 32
        now = time.time()
        with closing(sqlite3.connect(self.root / "orphans.db")) as db:
            db.execute(
                """INSERT INTO jobs (id,dedupe_key,client_id,mode,params,title,status,
                   local_path,filename,created_at,updated_at,finished_at,expires_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job_id, "key", CLIENT, "file", "{}", "ref", "ready",
                 str(downloads / (job_id + ".pdf")), job_id + ".pdf",
                 now, now, now, now + 3600),
            )
            db.execute(
                "INSERT INTO job_clients(job_id,client_id,added_at) VALUES (?,?,?)",
                (job_id, CLIENT, now),
            )
            db.commit()
        referenced = downloads / ("a" * 32 + ".pdf")
        orphan = downloads / ("b" * 32 + ".pdf")
        owner = downloads / "owner-notes.txt"
        for path in (referenced, orphan, owner):
            path.write_bytes(b"x")
        old = time.time() - 7200
        for path in (referenced, orphan, owner):
            os.utime(path, (old, old))
        swept = download_jobs.JobManager(
            self.search, downloads, self.root / "orphans.db", workers=1, retention_seconds=3600
        )
        self.addCleanup(swept.shutdown)
        self.assertFalse(orphan.exists())
        self.assertTrue(referenced.exists())
        self.assertTrue(owner.exists())
        swept.shutdown()

    def test_gzip_etag_page_and_incremental_job_cursor(self):
        status, headers, raw = self.request(
            "GET", "/", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-encoding"], "gzip")
        import gzip
        self.assertIn(b"Swarmholler", gzip.decompress(raw))
        status, _, raw = self.request(
            "GET",
            "/",
            headers={"Accept-Encoding": "gzip", "If-None-Match": headers["etag"]},
        )
        self.assertEqual(status, 304)
        self.assertEqual(raw, b"")
        status, _, raw = self.request(
            "GET",
            "/",
            headers={"Accept-Encoding": "gzip", "If-None-Match": "W/" + headers["etag"]},
        )
        self.assertEqual((status, raw), (304, b""))
        with patch.object(self.server.app.jobs, "_run", return_value=None):
            job = self.server.app.jobs.submit(
                {"mode": "file", "md5": "c" * 32, "id": "source-1"}, CLIENT
            )
        self.wait_job(job["id"])
        status, _, raw = self.request("GET", f"/api/jobs?client={CLIENT}&limit=10")
        first = json.loads(raw)
        self.assertEqual(first["jobs"][0]["id"], job["id"])
        cursor = first["cursor"]
        status, _, raw = self.request(
            "GET", f"/api/jobs?client={CLIENT}&limit=10&since={cursor}"
        )
        self.assertEqual(json.loads(raw)["jobs"], [])
        time.sleep(0.01)
        self.server.app.jobs._update(job["id"], message="changed")
        status, _, raw = self.request(
            "GET", f"/api/jobs?client={CLIENT}&limit=10&since={cursor}"
        )
        self.assertEqual([row["id"] for row in json.loads(raw)["jobs"]], [job["id"]])


if __name__ == "__main__":
    unittest.main()
