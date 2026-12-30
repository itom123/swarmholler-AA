import base64
import contextlib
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
from pathlib import Path
from unittest.mock import patch

import download_jobs
import library_files
import webapp
import zlib_live


BOOK_ID = "24119345:04a13c"
CLIENT = "testclient0123456789"


FAKE_CLI = r'''
import base64
import json
import os
import sys
import time
from pathlib import Path

BOOK_ID = "24119345:04a13c"


def read_json(path, fallback):
    try:
        with open(path, "r", encoding="utf-8") as stream:
            return json.load(stream)
    except Exception:
        return fallback


def operation_spec(scenario, operation, call_number):
    value = scenario.get(operation, scenario.get("default", {}))
    if isinstance(value, list):
        if not value:
            return {}
        value = value[min(call_number - 1, len(value) - 1)]
    return value if isinstance(value, dict) else {}


def operation_call_number(counter_path, operation):
    try:
        lines = Path(counter_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    number = sum(line == operation for line in lines) + 1
    with open(counter_path, "a", encoding="utf-8") as stream:
        stream.write(operation + "\n")
        stream.flush()
    return number


def main():
    operation = sys.argv[1] if len(sys.argv) > 1 else ""
    scenario_path = os.environ["ZLIB_FAKE_SCENARIO"]
    counter_path = os.environ["ZLIB_FAKE_COUNTER"]
    scenario = read_json(scenario_path, {})
    call_number = operation_call_number(counter_path, operation)
    spec = operation_spec(scenario, operation, call_number)
    sleep_for = float(spec.get("sleep", 0) or 0)

    raw_stderr = spec.get("stderr")
    if operation == "download" and spec.get("progress"):
        for line in spec["progress"]:
            sys.stderr.write(str(line) + "\r")
            sys.stderr.flush()
    elif raw_stderr is not None:
        sys.stderr.write(str(raw_stderr))
        sys.stderr.flush()

    if sleep_for:
        time.sleep(sleep_for)

    stdout_raw = spec.get("stdout_raw")
    if stdout_raw is not None:
        sys.stdout.write(str(stdout_raw))
        sys.stdout.flush()
    else:
        payload = spec.get("stdout")
        if payload is None:
            if operation == "search":
                payload = {
                    "books": [{
                        "id": BOOK_ID,
                        "hash": "04a13c",
                        "url": "https://private.example/books/24119345",
                        "cover": "https://private.example/cover.jpg",
                        "download_url": "https://private.example/download",
                        "name": "The Contract Book",
                        "authors": ["A. Author"],
                        "publisher": "Test Press",
                        "year": "2010",
                        "language": "English",
                        "extension": "epub",
                        "size": "398 KB",
                        "rating": "5.0",
                        "quality": "good",
                    }],
                    "page": 1,
                    "total_pages": 1,
                }
            elif operation == "profile":
                payload = {
                    "daily_allowed": 10,
                    "daily_amount": 0,
                    "daily_remaining": 10,
                    "quota_known": True,
                    "id": "private-profile-id",
                    "name": "Private Profile Name",
                    "email": "private-profile@example.invalid",
                    "premium": True,
                    "confirmed": True,
                }
            elif operation == "doctor":
                payload = [{
                    "domain": "private-domain.example",
                    "status": "working",
                    "http_status": 200,
                    "final_url": "https://private-domain.example/final",
                }]
            elif operation == "version":
                payload = "zlib v0.0.17"
            else:
                payload = {}

        if operation == "download" and spec.get("write", True):
            args = sys.argv[2:]
            try:
                directory = Path(args[args.index("--dir") + 1])
            except (ValueError, IndexError):
                directory = Path.cwd()
            directory.mkdir(parents=True, exist_ok=True)
            data = base64.b64decode(spec.get("file_base64", "UEsDBA=="))
            file_name = spec.get("file_name", "The Contract Book.epub")
            if spec.get("outside_path"):
                path = Path(spec["outside_path"])
            else:
                path = directory / file_name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            book_id = args[0] if args else BOOK_ID
            payload = {
                "id": spec.get("id", book_id),
                "name": spec.get("name", "The Contract Book"),
                "path": str(path),
                "size": spec.get("reported_size", len(data)),
            }

        sys.stdout.write(json.dumps(payload))
        sys.stdout.flush()

    raise SystemExit(int(spec.get("code", 0)))


if __name__ == "__main__":
    main()
'''


class FakeZlib:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.script = self.root / "fake_zlib.py"
        self.wrapper = self.root / "fake_zlib.cmd"
        self.scenario_path = self.root / "scenario.json"
        self.counter_path = self.root / "calls.log"
        self.script.write_text(FAKE_CLI, encoding="utf-8")
        python = str(Path(sys.executable))
        self.wrapper.write_text(
            f'@echo off\n"{python}" "{self.script}" %*\n', encoding="utf-8"
        )
        self.set_scenario({})

    def set_scenario(self, scenario):
        self.scenario_path.write_text(
            json.dumps(scenario), encoding="utf-8"
        )

    def calls(self, operation=None):
        try:
            lines = self.counter_path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        return sum(line == operation for line in lines) if operation else lines

    def runner(self):
        return zlib_live.Runner(
            str(self.wrapper),
            env={
                "ZLIB_FAKE_SCENARIO": str(self.scenario_path),
                "ZLIB_FAKE_COUNTER": str(self.counter_path),
            },
        )


class ZlibLiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeZlib(self.root / "fake")
        self.flags = self.root / "flags.json"
        self.cache_path = self.root / "live.db"
        self.stage = self.root / "downloads" / ".zlive-staging"

    def write_flags(self, **overrides):
        values = dict(zlib_live.Config.DEFAULTS)
        values.update(overrides)
        self.flags.write_text(json.dumps(values), encoding="utf-8")

    def live(self, *, search=True, downloads=True, **kwargs):
        self.write_flags(search_enabled=search, downloads_enabled=downloads)
        config = zlib_live.Config(
            root=self.root,
            flags_path=self.flags,
            cache_path=self.cache_path,
            stage_path=self.stage,
            binary=self.fake.wrapper,
            **kwargs,
        )
        return zlib_live.ZlibLive(
            config,
            runner=self.fake.runner(),
            cache=zlib_live.LiveCache(self.cache_path),
        )

    def seed_book(self, live, book_id=BOOK_ID):
        book = zlib_live.normalize_book(
            {
                "id": book_id,
                "name": "The Contract Book",
                "authors": ["A. Author"],
                "extension": "epub",
                "size": "398 KB",
            },
            now=time.time(),
        )
        live.cache.put_search(
            live.cache.key("contract", 1, live._filters()),
            "contract",
            live._filters(),
            1,
            1,
            [book],
            fetched_at=time.time(),
            duration_ms=1,
            version="0.0.17",
        )
        return book

    def test_exit_code_taxonomy_includes_all_bound_codes(self):
        expected = {
            0: "ok", 1: "upstream", 2: "usage", 3: "signed_out",
            4: "network", 130: "cancelled",
        }
        for code, label in expected.items():
            self.assertEqual(zlib_live.classify_exit(code), label)
        self.assertEqual(zlib_live.classify_exit(None), "timeout")
        self.assertEqual(zlib_live.classify_exit(0, bad_output=True), "bad_output")

        live = self.live()
        for code, label in ((1, "upstream"), (2, "usage"), (3, "signed_out"),
                            (4, "network"), (130, "cancelled")):
            self.fake.set_scenario({"profile": {"code": code, "stdout": {}}})
            with self.assertRaises(zlib_live.LiveError) as caught:
                live._run_json("profile", ["profile", "--json"], 2)
            self.assertEqual(caught.exception.code, label)

    def test_malformed_json_is_bad_output(self):
        self.fake.set_scenario({"profile": {"stdout_raw": "{not-json"}})
        live = self.live()
        with self.assertRaises(zlib_live.LiveError) as caught:
            live._run_json("profile", ["profile", "--json"], 2)
        self.assertEqual(caught.exception.code, "bad_output")

    def test_load_more_accepts_valid_rows_when_cli_returns_zero_total_pages(self):
        book = {
            "id": BOOK_ID, "hash": "04a13c", "name": "The Contract Book", "authors": ["A. Author"],
            "extension": "epub", "size": "398 KB", "page": 2, "total_pages": 0,
        }
        raw_book = {key: value for key, value in book.items() if key not in ("page", "total_pages")}
        rows, page, total_pages = zlib_live.normalize_search({"books": [raw_book], "page": 2, "total_pages": 0}, requested_page=2, page_size=20)
        self.assertEqual((len(rows), page, total_pages), (1, 2, 2))
        rows, page, total_pages = zlib_live.normalize_search({"books": [raw_book], "page": 2, "total_pages": 0}, requested_page=2, page_size=1)
        self.assertEqual((len(rows), page, total_pages), (1, 2, 3))
        rows, page, total_pages = zlib_live.normalize_search({"books": [], "page": 2, "total_pages": 0}, requested_page=2, page_size=20)
        self.assertEqual((len(rows), page, total_pages), (0, 2, 2))
        self.assertEqual(zlib_live.normalize_search({"books": [], "page": 2, "total_pages": 25})[2], 25)

        live = self.live()
        self.fake.set_scenario({"search": {"stdout": {"books": [raw_book], "page": 2, "total_pages": 0}}})
        first = live.search("contract", page=1, client=CLIENT)
        more = live.search("contract", page=2, client="another-client", refresh=True)
        self.assertEqual((len(more["rows"]), more["page"], more["total_pages"]), (1, 2, 2))
        self.assertEqual(more["state"], "fresh")
        self.assertIsNotNone(first)

    def test_timeout_kills_fake_process(self):
        self.fake.set_scenario({"profile": {"sleep": 10, "stdout": {}}})
        live = self.live()
        started = time.monotonic()
        result = live.runner.run(["profile", "--json"], 0.2)
        elapsed = time.monotonic() - started
        self.assertTrue(result.timed_out)
        self.assertLess(elapsed, 4)
        self.assertEqual(self.fake.calls("profile"), 1)

    def test_a_title_is_plain_text_also_if_the_source_writes_it_for_a_web_page(self):
        book = zlib_live.normalize_book({"id": BOOK_ID, "name": "Tide &amp; Time&#10;&lt;i&gt;", "authors": ["Ren&eacute; Marsh", "&nbsp;"], "publisher": "Quay &amp; Sons", "extension": "epub"})
        self.assertEqual((book.title, book.authors, book.publisher), ("Tide & Time <i>", ["René Marsh"], "Quay & Sons"))

    def test_normalizer_and_profile_never_leak_private_fields_or_urls(self):
        live = self.live()
        result = live.search("contract", client=CLIENT)
        row_text = json.dumps(result)
        for key in ("url", "cover", "download_url"):
            self.assertNotIn(key, row_text)
        self.assertNotIn("04a13c", row_text.split("id", 1)[0])

        live.profile(refresh=True)
        member = live.status(admin=False)
        admin = live.admin_check()
        events = live.cache.stats()["events"]
        combined = json.dumps({"member": member, "admin": admin, "events": events})
        for private in (
            "private-profile-id", "Private Profile Name",
            "private-profile@example.invalid", "private-domain.example",
        ):
            self.assertNotIn(private, combined)
        self.assertNotIn("url", combined)

    def test_search_fresh_cached_stale_and_failed_refresh_keeps_rows(self):
        live = self.live(search_ttl=3600)
        first = live.search("contract", client=CLIENT)
        self.assertEqual(first["state"], "fresh")
        self.assertEqual(self.fake.calls("search"), 1)

        cached = live.search("contract", client=CLIENT)
        self.assertEqual(cached["state"], "cached")
        self.assertEqual(self.fake.calls("search"), 1)

        self.fake.set_scenario({"search": {"code": 4}})
        stale = live.search("contract", client=CLIENT, refresh=True)
        self.assertEqual(stale["state"], "stale")
        self.assertEqual(stale["notice"], "network")
        self.assertEqual(stale["rows"][0]["title"], "The Contract Book")
        self.assertEqual(self.fake.calls("search"), 2)

    def test_identical_concurrent_searches_are_single_flight(self):
        self.fake.set_scenario({"search": {"sleep": 0.35}})
        live = self.live(search_timeout=3)
        barrier = threading.Barrier(2)
        results = []
        errors = []

        def worker():
            try:
                barrier.wait()
                results.append(live.search("same query", client=CLIENT))
            except Exception as exc:  # pragma: no cover - assertion below reports it
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(self.fake.calls("search"), 1)
        self.assertEqual([result["rows"][0]["id"] for result in results], [BOOK_ID, BOOK_ID])

    def test_per_client_rate_limit_returns_retry_after(self):
        live = self.live()
        for index in range(6):
            result = live.search(f"query {index}", client=CLIENT)
            self.assertEqual(result["state"], "fresh")
        with self.assertRaises(zlib_live.LiveError) as caught:
            live.search("query seven", client=CLIENT)
        self.assertEqual(caught.exception.code, "rate_limited")
        self.assertIsInstance(caught.exception.retry_after, int)
        self.assertGreater(caught.exception.retry_after, 0)

    def test_circuit_opens_after_three_network_failures_and_serves_cache(self):
        live = self.live()
        live.search("circuit", client=CLIENT)
        self.fake.set_scenario({"search": {"code": 4}})
        for _ in range(3):
            result = live.search("circuit", client=CLIENT, refresh=True)
            self.assertEqual(result["state"], "stale")
            self.assertEqual(result["notice"], "network")
        result = live.search("circuit", client=CLIENT, refresh=True)
        self.assertEqual(result["state"], "stale")
        self.assertEqual(result["notice"], "circuit_open")
        self.assertEqual(self.fake.calls("search"), 4)

    def test_flags_default_off_and_book_id_validation(self):
        config = zlib_live.Config(
            root=self.root,
            flags_path=self.root / "missing-flags.json",
            cache_path=self.cache_path,
            stage_path=self.stage,
            binary=self.fake.wrapper,
        )
        live = zlib_live.ZlibLive(config, runner=self.fake.runner())
        with self.assertRaises(zlib_live.LiveDisabled):
            live.search("contract", client=CLIENT)
        for invalid in ("1;rm", "../x", "--json", ""):
            with self.assertRaises(ValueError, msg=invalid):
                zlib_live.validate_book_id(invalid)
        self.assertEqual(zlib_live.validate_book_id(BOOK_ID), BOOK_ID)

    def test_another_file_in_the_place_of_a_fetched_one_is_not_that_book(self):
        path = self.root / "taken.epub"
        path.write_bytes(b"the book")
        fetched = {"path": str(path), "size_bytes": 8}
        self.assertTrue(zlib_live.is_the_fetched_file(fetched))
        self.assertTrue(zlib_live.is_the_fetched_file({"path": str(path), "size_bytes": None}))
        path.write_bytes(b"another book")
        self.assertFalse(zlib_live.is_the_fetched_file(fetched))
        path.unlink()
        self.assertFalse(zlib_live.is_the_fetched_file(fetched))

    def test_a_book_as_fb2_is_a_book(self):
        path = self.root / "a.fb2"
        for data, is_book in ((b'<?xml version="1.0"?><FictionBook>', True), (b"<html>", False)):
            path.write_bytes(data)
            self.assertIs(zlib_live.valid_magic(path, "fb2"), is_book)

    def test_reconciliation_none_then_previous_verified_fetch(self):
        live = self.live()
        book = self.seed_book(live)
        self.assertEqual(live.reconcile(book)["state"], "none")
        fetched = self.root / "downloads" / "verified.epub"
        fetched.parent.mkdir(parents=True, exist_ok=True)
        fetched.write_bytes(b"verified")
        live.cache.remember_fetch(
            BOOK_ID, path=str(fetched), verified=1, sha256="abc", md5="def"
        )
        reconciled = live.reconcile(book)
        self.assertEqual(reconciled["state"], "verified")
        self.assertEqual(reconciled["md5"], "def")

    def test_member_status_has_only_coarse_quota_and_no_paths_or_version(self):
        live = self.live()
        status = live.status(admin=False)
        self.assertEqual(
            set(status),
            {"search_enabled", "downloads_enabled", "available", "quota", "admin", "download_active"},
        )
        text = json.dumps(status)
        self.assertNotIn("daily_remaining", text)
        self.assertNotIn("version", text)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn("profile", text)

    def test_http_live_flags_disabled_and_admin_gate_is_loopback_only(self):
        live = self.live(search=False, downloads=False)
        server = webapp.build_server(
            lambda *args, **kwargs: [],
            host="127.0.0.1",
            port=0,
            downloads_dir=self.root / "http-downloads",
            jobs_db=self.root / "http.db",
            workers=1,
            retention_seconds=0,
            live=live,
        )
        self.addCleanup(server.app.shutdown)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), thread.join(2)))
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            connection.request("GET", "/api/live/search?q=contract", headers={"Host": f"127.0.0.1:{server.server_port}"})
            response = connection.getresponse()
            body = response.read()
        finally:
            connection.close()
        self.assertEqual(response.status, 403)
        self.assertEqual(json.loads(body)["error"]["code"], "disabled")

        def get(path, loopback, extra=None):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                with patch.object(webapp.Handler, "_is_loopback_client", return_value=loopback):
                    headers = {"Host": f"127.0.0.1:{server.server_port}"}
                    headers.update(extra or {})
                    connection.request("GET", path, headers=headers)
                    result = connection.getresponse()
                    return result.status, json.loads(result.read())
            finally:
                connection.close()

        admin_header = {"X-Swarmholler-Admin": "1"}

        def get_status(loopback):
            return get("/api/live/status", loopback, admin_header)

        status, member = get_status(False)
        self.assertEqual(status, 200)
        self.assertFalse(member["admin"])
        self.assertNotIn("daily_remaining", json.dumps(member))
        self.assertNotIn("version", json.dumps(member))
        status, loopback = get_status(True)
        self.assertEqual(status, 200)
        self.assertTrue(loopback["admin"])
        self.assertNotIn("daily_remaining", json.dumps(loopback))
        self.assertNotIn("version", json.dumps(loopback))

        status, forwarded = get("/api/live/status", True)
        self.assertFalse(forwarded["admin"])
        self.assertEqual(get("/api/admin/live", True)[0], 403)
        self.assertEqual(get("/api/admin/live", True, {**admin_header, "X-Forwarded-For": "192.0.2.10"})[0], 403)
        self.assertEqual(get("/api/admin/live", True, {**admin_header, "Via": "1.1 proxy"})[0], 403)
        self.assertEqual(get("/api/admin/live", False, admin_header)[0], 403)
        self.assertEqual(get("/api/admin/live", True, admin_header)[0], 200)

        handler = webapp.Handler.__new__(webapp.Handler)
        handler.client_address = ("192.0.2.10", 12345)
        self.assertFalse(handler._is_loopback_client())
        handler.client_address = ("127.0.0.1", 12345)
        self.assertTrue(handler._is_loopback_client())

    def test_status_lazy_profile_tracks_unknown_signed_in_and_signed_out(self):
        live = self.live()
        self.fake.set_scenario({"profile": {"stdout": {
            "daily_allowed": 10, "daily_amount": 0, "daily_remaining": 10,
            "quota_known": True,
        }}})
        first = live.status()
        self.assertEqual(first["available"], "ready")
        self.assertEqual(first["quota"], "available")
        self.assertEqual(self.fake.calls("profile"), 1)
        self.assertEqual(live.status()["available"], "ready")
        self.assertEqual(self.fake.calls("profile"), 1)

        self.fake.set_scenario({"profile": {"code": 3}})
        live._profile_last_checked_at = 0
        self.assertEqual(live.status()["available"], "signed_out")
        self.assertEqual(self.fake.calls("profile"), 2)

        self.fake.set_scenario({"profile": {"stdout": {
            "daily_allowed": 10, "daily_amount": 0, "daily_remaining": 10,
            "quota_known": True,
        }}})
        live._profile_last_checked_at = 0
        self.assertEqual(live.status()["available"], "ready")
        self.assertEqual(self.fake.calls("profile"), 3)

    def test_member_allowance_counts_rolling_day_and_never_exceeds_pool(self):
        live = self.live()
        cap = int(zlib_live.Config.DEFAULTS["per_client_daily_downloads"])
        self.assertEqual(cap, 10)
        now = time.time()
        live._client_downloads["member-a"].extend([now - 90000, now - 600, now - 30])
        own = live.member_allowance("member-a")
        self.assertAlmostEqual(own.pop("reset_at"), now - 600 + 86400, places=2)
        self.assertEqual(own, {
            "remaining": cap - 2, "limit": cap, "own_remaining": cap - 2, "used": 2,
            "pool_remaining": None, "pool_limit": None, "pool_known": False, "pool_limited": False,
            "unlimited": False,
        })
        self.assertEqual(live.member_allowance("member-b")["remaining"], cap)
        self.assertNotIn("member-b", live._client_downloads)
        live._profile = zlib_live.Profile(True, 1, 10, 9, now)
        self.assertEqual(live.member_allowance("member-b"), {
            "remaining": 1, "limit": cap, "own_remaining": cap, "used": 0,
            "pool_remaining": 1, "pool_limit": 10, "pool_known": True, "pool_limited": True,
            "unlimited": False, "reset_at": None,
        })
        status = live.status(admin=False, client="member-a")
        self.assertEqual(set(status["allowance"]), {"remaining", "limit", "own_remaining", "used", "pool_remaining", "pool_limit", "pool_known", "pool_limited", "unlimited", "reset_at"})
        self.assertNotIn("daily_remaining", json.dumps(status))

    def test_per_member_limit_override_controls_allowance_and_cap(self):
        live = self.live()
        self.assertEqual(live.member_allowance("member-c")["limit"], 10)
        self.assertEqual(live.member_allowance("member-c")["own_remaining"], 10)
        allowance = live.member_allowance("member-c", client_limit=2)
        self.assertEqual((allowance["limit"], allowance["own_remaining"], allowance["remaining"]), (2, 2, 2))
        now = time.time()
        live._client_downloads["member-c"].extend([now - 60, now - 30])
        self.assertEqual(live.member_allowance("member-c", client_limit=2)["remaining"], 0)
        self.seed_book(live)
        with self.assertRaises(zlib_live.LiveError) as caught:
            live.check_download_admission(BOOK_ID, "member-c", confirm=True, reserve_slot=False, client_limit=2)
        self.assertEqual(caught.exception.code, "client_cap")
        self.assertEqual(live.member_allowance("member-c", client_limit=0)["limit"], 0)

    def test_admin_unlimited_sentinel_bypasses_cap_and_reports_infinity(self):
        live = self.live()
        now = time.time()
        live._client_downloads["admin-x"].extend([now - 100 - i for i in range(25)])
        allowance = live.member_allowance("admin-x", client_limit=-1)
        self.assertTrue(allowance["unlimited"])
        self.assertEqual((allowance["limit"], allowance["own_remaining"], allowance["used"]), (-1, -1, 25))
        self.assertEqual(allowance["remaining"], -1)
        self.assertAlmostEqual(allowance["reset_at"], now - 124 + 86400, places=2)
        usage = live.client_usage()["admin-x"]
        self.assertEqual(usage["used"], 25)
        self.assertAlmostEqual(usage["reset_at"], now - 124 + 86400, places=2)
        live._profile = zlib_live.Profile(True, 7, 20, 13, now)
        allowance = live.member_allowance("admin-x", client_limit=-1)
        self.assertEqual((allowance["remaining"], allowance["pool_remaining"], allowance["pool_limited"]), (7, 7, True))
        self.seed_book(live)
        admission = live.check_download_admission(BOOK_ID, "admin-x", confirm=True, reserve_slot=False, client_limit=-1)
        self.assertFalse(admission["reused"])

    def test_http_live_status_sets_admin_only_for_loopback_without_private_fields(self):
        live = self.live(search=False, downloads=False)
        payload = live.status(admin=False)
        payload["admin"] = True
        text = json.dumps(payload)
        self.assertNotIn("daily_remaining", text)
        self.assertNotIn("version", text)
        self.assertNotIn(str(self.root), text)


class ZlibJobTests(unittest.TestCase):
    EPUB_BYTES = b"PK\x03\x04" + b"synthetic epub bytes" * 20

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeZlib(self.root / "fake")
        self.flags = self.root / "flags.json"
        self.cache = self.root / "live.db"
        self.downloads = self.root / "downloads"
        self.stage = self.downloads / ".zlive-staging"
        self.flags.write_text(json.dumps({
            "search_enabled": True,
            "downloads_enabled": True,
            "auto_fallback": False,
            "per_client_daily_downloads": 5,
        }), encoding="utf-8")

    def make_library(self, data=EPUB_BYTES, extension="epub", found=f"zlive:{BOOK_ID}", md5=None, **item):
        home = self.root / "library"
        path = home / "vault" / "uploads" / "one" / f"original.{extension}"
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        sha256 = hashlib.sha256(data).hexdigest()
        with contextlib.closing(sqlite3.connect(home / "user-library.sqlite3")) as db:
            db.executescript((Path(__file__).resolve().parent / "babel" / "schema.sql").read_text(encoding="utf-8"))
            db.execute("INSERT INTO users(id,username,email,display_name,password_hash) VALUES(1,'a','a@example.invalid','A','x')")
            values = {"id": "one", "owner_id": 1, "kind": "book", "title": "What the owner calls it", **item}
            db.execute(f"INSERT INTO items({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
            db.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES('f','one',?,'secret name','" + extension + "','x',?,?)", (f"uploads/one/original.{extension}", len(data), sha256))
            if found:
                db.execute("INSERT INTO arrivals(id,user_id,found,result,details,state,item_id,created_at) VALUES('r',1,?,'{}','{\"kind\":\"book\"}','ready','one','2026-12-26')", (found,))
            if md5:
                db.execute("INSERT INTO file_sums(sha256,md5) VALUES(?,?)", (sha256, md5))
            db.commit()
        self.held_path = path
        return library_files.Library(home, self.root / "room")

    def make_live(self, library=None, **kwargs):
        config = zlib_live.Config(
            root=self.root,
            flags_path=self.flags,
            cache_path=self.cache,
            stage_path=self.stage,
            binary=self.fake.wrapper,
            **kwargs,
        )
        live = zlib_live.ZlibLive(
            config,
            runner=self.fake.runner(),
            cache=zlib_live.LiveCache(self.cache),
            library=library,
        )
        book = zlib_live.normalize_book({
            "id": BOOK_ID,
            "name": "The Contract Book",
            "authors": ["A. Author"],
            "extension": "epub",
            "size": "398 KB",
        })
        key = live.cache.key("contract", 1, live._filters())
        live.cache.put_search(
            key, "contract", live._filters(), 1, 1, [book],
            fetched_at=time.time(), duration_ms=1, version="0.0.17",
        )
        return live

    def make_manager(self, live, **kwargs):
        manager = download_jobs.JobManager(
            lambda *args, **kw: [],
            self.downloads,
            self.root / "jobs.db",
            workers=1,
            timeout=5,
            retention_seconds=0,
            live=live,
            **kwargs,
        )
        self.addCleanup(manager.shutdown)
        return manager

    def wait_terminal(self, manager, job_id, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = manager.get_job(job_id)
            if row and row["status"] in ("ready", "failed", "expired"):
                return row
            time.sleep(0.03)
        self.fail("zlive job did not finish")

    def submit(self, manager, **args):
        request = {"mode": "zlive", "id": BOOK_ID, "confirm": True}
        request.update(args)
        return manager.submit(request, CLIENT)

    def valid_scenario(self, **overrides):
        scenario = {
            "download": {
                "write": True,
                "file_name": "The Contract Book.epub",
                "file_base64": base64.b64encode(self.EPUB_BYTES).decode(),
            }
        }
        scenario["download"].update(overrides)
        self.fake.set_scenario(scenario)

    def test_happy_path_publishes_file_and_records_sha256(self):
        live = self.make_live()
        self.valid_scenario()
        manager = self.make_manager(live)
        job = self.submit(manager)
        done = self.wait_terminal(manager, job["id"])
        self.assertEqual(done["status"], "ready", done.get("error"))
        self.assertTrue(done["available"])
        cached = live.cache.get_book(BOOK_ID)
        if cached:
            self.assertTrue(done["title"].startswith(cached["title"]))
            self.assertNotEqual(done["title"], BOOK_ID)
        final_path = self.downloads / done["filename"]
        self.assertTrue(final_path.is_file())
        self.assertNotIn(".zlive-staging", str(final_path))
        self.assertEqual(final_path.read_bytes(), self.EPUB_BYTES)
        fetched = live.cache.get_fetch(BOOK_ID)
        self.assertEqual(fetched["verified"], 1)
        self.assertEqual(
            fetched["sha256"], hashlib.sha256(self.EPUB_BYTES).hexdigest()
        )
        self.assertEqual(fetched["path"], str(final_path.resolve()))

    def test_fetch_is_recorded_before_the_job_is_ready(self):
        live = self.make_live()
        self.valid_scenario()
        manager = self.make_manager(live)
        ready, recorded = manager._ready, []

        def observe(*args, **kwargs):
            recorded.append(live.cache.get_fetch(BOOK_ID))
            return ready(*args, **kwargs)

        with patch.object(manager, "_ready", observe):
            job = self.submit(manager)
            done = self.wait_terminal(manager, job["id"])
        self.assertEqual(done["status"], "ready", done.get("error"))
        self.assertEqual((recorded[0] or {}).get("verified"), 1)

    def test_wrong_magic_path_outside_stage_and_oversize_fail(self):
        cases = (
            {"file_name": "bad.pdf", "file_base64": base64.b64encode(b"not a pdf").decode()},
            {"outside_path": str(self.root / "outside.epub")},
            {"file_name": "large.epub", "file_base64": base64.b64encode(self.EPUB_BYTES).decode()},
        )
        for index, override in enumerate(cases):
            with self.subTest(index=index):
                live = self.make_live(max_download_size=4 if index == 2 else 2 * 1024 * 1024 * 1024)
                if index == 1:
                    outside = Path(override["outside_path"])
                    override = dict(override)
                    override["file_base64"] = base64.b64encode(self.EPUB_BYTES).decode()
                self.valid_scenario(**override)
                manager = self.make_manager(live)
                job = self.submit(manager)
                failed = self.wait_terminal(manager, job["id"])
                self.assertEqual(failed["status"], "failed")
                self.assertFalse(failed["available"])
                self.assertIsNone(failed["file_url"])
                if index == 1:
                    self.assertTrue(outside.is_file())
                manager.shutdown()

    def test_timeout_is_uncertain_and_never_retries_download(self):
        live = self.make_live(download_timeout=0.2)
        self.valid_scenario(sleep=10)
        manager = self.make_manager(live)
        job = self.submit(manager)
        failed = self.wait_terminal(manager, job["id"], timeout=5)
        self.assertEqual(failed["status"], "failed")
        self.assertIn("Outcome uncertain", failed["error"])
        self.assertIn("not retried automatically", failed["error"])
        self.assertEqual(self.fake.calls("download"), 1)

    def test_second_job_for_verified_id_reuses_without_download(self):
        live = self.make_live()
        self.valid_scenario()
        manager = self.make_manager(live)
        first = self.submit(manager)
        ready = self.wait_terminal(manager, first["id"])
        self.assertEqual(ready["status"], "ready")
        second = self.submit(manager, title="Same title again")
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(self.fake.calls("download"), 1)

    def test_a_book_of_the_library_uses_no_allowance_and_no_live_source(self):
        live = self.make_live(self.make_library(visibility="private"))
        self.flags.write_text(json.dumps({"search_enabled": True, "downloads_enabled": False, "per_client_daily_downloads": 0}), encoding="utf-8")
        live.config.reload_flags()
        self.assertEqual(live.book(BOOK_ID)["local"], {"state": "verified", "md5": None, "source_id": None, "job_id": None})
        self.assertTrue(live.check_download_admission(BOOK_ID, CLIENT, confirm=True, reserve_slot=False, pending=9)["reused"])
        manager = self.make_manager(live)
        ready = self.wait_terminal(manager, self.submit(manager)["id"])
        self.assertEqual((ready["status"], ready["filename"], self.fake.calls("download"), live.client_usage()), ("ready", "The Contract Book — A. Author.epub", 0, {}))
        delivered = self.downloads / ready["filename"]
        self.assertEqual(delivered.read_bytes(), self.EPUB_BYTES)
        self.assertFalse(delivered.samefile(self.held_path))
        self.assertEqual([path.name for path in self.downloads.iterdir()], [ready["filename"]])

    def test_a_book_that_was_fetched_once_is_known_by_its_checksum(self):
        live = self.make_live(self.make_library(found=None))
        self.assertEqual(live.book(BOOK_ID)["local"]["state"], "none")
        live.cache.remember_fetch(BOOK_ID, path=str(self.root / "gone.epub"), verified=1, sha256=hashlib.sha256(self.EPUB_BYTES).hexdigest(), md5="0" * 32)
        self.assertEqual(live.book(BOOK_ID)["local"]["state"], "verified")
        manager = self.make_manager(live)
        self.assertEqual(self.wait_terminal(manager, self.submit(manager)["id"])["status"], "ready")
        self.assertEqual((live.cache.get_fetch(BOOK_ID)["md5"], self.fake.calls("download")), ("0" * 32, 0))

    def test_a_damaged_book_of_the_library_is_downloaded_within_the_allowance(self):
        live = self.make_live(self.make_library())
        self.held_path.write_bytes(self.EPUB_BYTES[:-1] + b"?")
        self.valid_scenario()
        manager = self.make_manager(live)
        ready = self.wait_terminal(manager, self.submit(manager)["id"])
        self.assertEqual((ready["status"], self.fake.calls("download"), live.client_usage()[CLIENT]["used"]), ("ready", 1, 1))
        self.assertEqual((self.downloads / ready["filename"]).read_bytes(), self.EPUB_BYTES)

    def test_a_book_of_the_library_does_not_wait_for_a_live_download(self):
        live = self.make_live(self.make_library())
        self.add_second_book(live)
        self.valid_scenario(sleep=1.5)
        manager = self.make_manager(live)
        slow = self.submit(manager, id=self.SECOND_ID)
        quick = self.wait_terminal(manager, self.submit(manager)["id"], timeout=1.2)
        self.assertEqual((quick["status"], manager.get_job(slow["id"])["status"] in ("ready", "failed")), ("ready", False))
        self.wait_terminal(manager, slow["id"])

    def test_a_catalogue_file_and_an_open_paper_come_from_the_library_too(self):
        md5 = "ab" * 16
        library = self.make_library(b"%PDF-1.4 made-up", "pdf", found="doi:10.1000/made-up", md5=md5)
        manager = self.make_manager(None, library=library)
        for asked in ({"mode": "file", "md5": md5, "id": "made-up:1", "title": 'A / "Title"'}, {"mode": "open", "doi": "10.1000/made-up", "title": "A paper"}):
            ready = self.wait_terminal(manager, manager.submit(asked, CLIENT)["id"])
            self.assertEqual((ready["status"], ready["error"]), ("ready", None))
            self.assertEqual((self.downloads / ready["filename"]).read_bytes(), b"%PDF-1.4 made-up")
        self.assertEqual({path.name for path in self.downloads.iterdir()}, {"A _ _Title_.pdf", "A paper.pdf"})

    def test_what_is_thrown_away_or_taken_down_or_not_there_is_not_offered(self):
        for number, item in enumerate(({"deleted_at": "2026-12-26"}, {"moderated_at": "2026-12-26"})):
            with self.subTest(item=item):
                self.assertIsNone(self.make_library(**item).find(found=f"zlive:{BOOK_ID}"))
                (self.root / "library").rename(self.root / f"library-{number}")
        library = self.make_library(moderated_at="2026-12-26", visibility="public")
        self.assertIsNotNone(library.find(found=f"zlive:{BOOK_ID}"))
        self.held_path.unlink()
        self.assertIsNone(library.find(found=f"zlive:{BOOK_ID}"))
        self.assertIsNone(library_files.Library(self.root / "nowhere", self.root).find(found=f"zlive:{BOOK_ID}"))
        self.assertFalse((self.root / "nowhere").exists())

    SECOND_ID = "24119346:05b24d"

    def add_second_book(self, live):
        book = zlib_live.normalize_book({
            "id": self.SECOND_ID, "name": "The Second Book",
            "authors": ["B. Author"], "extension": "epub", "size": "398 KB",
        })
        key = live.cache.key("second", 1, live._filters())
        live.cache.put_search(
            key, "second", live._filters(), 1, 1, [book],
            fetched_at=time.time(), duration_ms=1, version="0.0.17",
        )

    def two_download_scenario(self, sleep=0.6):
        spec = {
            "write": True, "sleep": sleep,
            "file_base64": base64.b64encode(self.EPUB_BYTES).decode(),
        }
        self.fake.set_scenario({"download": [
            dict(spec, file_name="First Book.epub"),
            dict(spec, file_name="Second Book.epub"),
        ]})

    def test_download_in_progress_does_not_refuse_a_new_request(self):
        live = self.make_live()
        self.valid_scenario(sleep=0.8)
        manager = self.make_manager(live)
        first = self.submit(manager)
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and not live.download_active:
            time.sleep(0.02)
        self.assertTrue(live.download_active)
        admitted = live.check_download_admission(BOOK_ID, CLIENT, confirm=True, reserve_slot=False)
        self.assertFalse(admitted["reused"])
        status = live.status(admin=False, client=CLIENT)
        self.assertEqual(status["available"], "ready")
        self.assertTrue(status["download_active"])
        self.wait_terminal(manager, first["id"])

    def test_concurrent_live_jobs_queue_and_both_finish(self):
        live = self.make_live()
        self.add_second_book(live)
        self.two_download_scenario()
        manager = download_jobs.JobManager(
            lambda *args, **kw: [], self.downloads, self.root / "jobs.db",
            workers=2, timeout=5, retention_seconds=0, live=live,
        )
        self.addCleanup(manager.shutdown)
        first = self.submit(manager)
        second = manager.submit({"mode": "zlive", "id": self.SECOND_ID, "confirm": True}, "otherclient0123456789")
        self.assertEqual(second["status"], "queued")
        done_first = self.wait_terminal(manager, first["id"])
        done_second = self.wait_terminal(manager, second["id"])
        self.assertEqual(done_first["status"], "ready", done_first.get("error"))
        self.assertEqual(done_second["status"], "ready", done_second.get("error"))
        self.assertEqual(self.fake.calls("download"), 2)
        started = sorted([manager.get_job(first["id"]), manager.get_job(second["id"])], key=lambda job: job["id"])
        self.assertFalse(live.download_active)
        self.assertTrue(all(job["status"] == "ready" for job in started))

    def test_live_jobs_never_overlap_on_the_upstream(self):
        live = self.make_live()
        self.add_second_book(live)
        self.two_download_scenario(sleep=0.5)
        overlap = []
        original = live.download

        def guarded(*args, **kwargs):
            if getattr(guarded, "running", False):
                overlap.append(True)
            guarded.running = True
            try:
                return original(*args, **kwargs)
            finally:
                guarded.running = False

        live.download = guarded
        manager = download_jobs.JobManager(
            lambda *args, **kw: [], self.downloads, self.root / "jobs.db",
            workers=2, timeout=5, retention_seconds=0, live=live,
        )
        self.addCleanup(manager.shutdown)
        first = self.submit(manager)
        second = manager.submit({"mode": "zlive", "id": self.SECOND_ID, "confirm": True}, CLIENT)
        self.wait_terminal(manager, first["id"])
        self.wait_terminal(manager, second["id"])
        self.assertEqual(overlap, [])

    def test_slot_release_is_owner_scoped(self):
        live = self.make_live()
        self.assertTrue(live.acquire_download_slot("job-a"))
        self.assertFalse(live.acquire_download_slot("job-b"))
        live.release_download_slot("job-b")
        self.assertTrue(live.download_active, "another job must not free job-a's slot")
        live.release_download_slot("job-a")
        self.assertFalse(live.download_active)
        self.assertTrue(live.acquire_download_slot("job-b"))
        live.release_download_slot("job-b")

    def test_waiting_for_the_slot_succeeds_when_it_frees(self):
        live = self.make_live()
        self.assertTrue(live.acquire_download_slot("job-a"))
        threading.Timer(0.2, live.release_download_slot, args=("job-a",)).start()
        self.assertTrue(live.acquire_download_slot("job-b", wait=3))
        live.release_download_slot("job-b")

    def test_waiting_for_the_slot_stops_when_cancelled(self):
        live = self.make_live()
        self.assertTrue(live.acquire_download_slot("job-a"))
        started = time.monotonic()
        self.assertFalse(live.acquire_download_slot("job-b", wait=10, should_stop=lambda: True))
        self.assertLess(time.monotonic() - started, 2)
        live.release_download_slot("job-a")

    def test_stale_slot_is_reclaimed(self):
        live = self.make_live()
        live._slot_stale_after = lambda: 0.05
        self.assertTrue(live.acquire_download_slot("leaked-job"))
        time.sleep(0.1)
        self.assertFalse(live.download_active)
        self.assertTrue(live.acquire_download_slot("next-job"))
        live.release_download_slot("next-job")

    def test_cancelled_running_live_job_frees_the_slot(self):
        live = self.make_live()
        self.valid_scenario(sleep=0.6)
        manager = self.make_manager(live)
        job = self.submit(manager)
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and not live.download_active:
            time.sleep(0.02)
        manager.cancel(job["id"], CLIENT)
        self.wait_terminal(manager, job["id"])
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and live.download_active:
            time.sleep(0.02)
        self.assertFalse(live.download_active)

    def test_queued_live_jobs_count_against_the_member_cap(self):
        live = self.make_live()
        with self.assertRaises(zlib_live.LiveError) as capped:
            live.check_download_admission(BOOK_ID, CLIENT, confirm=True, reserve_slot=False, pending=5)
        self.assertEqual(capped.exception.code, "client_cap")
        self.assertFalse(live.check_download_admission(BOOK_ID, CLIENT, confirm=True, reserve_slot=False, pending=4)["reused"])

    def test_confirm_quota_and_unknown_quota_admission(self):
        live = self.make_live()
        self.seed_profile_scenario(daily_remaining=0, quota_known=True)
        with self.assertRaises(zlib_live.LiveError) as missing:
            live.check_download_admission(BOOK_ID, CLIENT, confirm=False, reserve_slot=False)
        self.assertEqual(missing.exception.code, "confirm_required")
        with self.assertRaises(zlib_live.LiveError) as exhausted:
            live.check_download_admission(BOOK_ID, CLIENT, confirm=True, reserve_slot=False)
        self.assertEqual(exhausted.exception.code, "quota_exhausted")

        self.seed_profile_scenario(daily_remaining=0, quota_known=False)
        self.assertFalse(
            live.check_download_admission(
                BOOK_ID, CLIENT, confirm=True, reserve_slot=False
            )["reused"]
        )

    def seed_profile_scenario(self, **values):
        payload = {
            "daily_allowed": 10,
            "daily_amount": 10,
            "daily_remaining": 0,
            "quota_known": True,
            "id": "private-profile-id",
            "name": "Private Profile Name",
            "email": "private-profile@example.invalid",
            "premium": True,
            "confirmed": True,
        }
        payload.update(values)
        self.fake.set_scenario({"profile": {"stdout": payload}})

    def test_startup_marks_running_zlive_job_uncertain_without_retry(self):
        live = self.make_live()
        self.valid_scenario()
        manager = download_jobs.JobManager(
            lambda *args, **kw: [],
            self.downloads,
            self.root / "jobs.db",
            workers=1,
            retention_seconds=0,
            live=live,
        )
        manager.shutdown()
        job_id = "a" * 32
        now = time.time()
        params = json.dumps({"mode": "zlive", "id": BOOK_ID, "confirm": True, "client": CLIENT})
        with sqlite3.connect(self.root / "jobs.db") as db:
            db.execute(
                """INSERT INTO jobs
                   (id, dedupe_key, client_id, mode, params, title, status,
                    created_at, updated_at, started_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'downloading', ?, ?, ?)""",
                (job_id, "zlive:" + BOOK_ID, CLIENT, "zlive", params,
                 "The Contract Book", now, now, now),
            )
            db.commit()
        restarted = download_jobs.JobManager(
            lambda *args, **kw: [],
            self.downloads,
            self.root / "jobs.db",
            workers=1,
            retention_seconds=0,
            live=live,
        )
        failed = restarted.get_job(job_id)
        self.assertEqual(failed["status"], "failed")
        self.assertIn("Outcome uncertain", failed["error"])
        self.assertIn("not retried automatically", failed["error"])
        self.assertEqual(self.fake.calls("download"), 0)
        restarted.shutdown()
        with restarted._connections_lock:
            restarted._connections.clear()
        if hasattr(restarted._local, "db"):
            del restarted._local.db
        time.sleep(0.1)


if __name__ == "__main__":
    unittest.main()
