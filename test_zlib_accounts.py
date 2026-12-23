from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import zlib_accounts
import zlib_live

BOOK_ID = "97781234:abcdef1234567890"
CLIENT = "babel-test-client"

FAKE_CLI = r'''
import base64, json, os, sys
from pathlib import Path

scenario_path = Path(os.environ["FAKE_ZLIB_SCENARIO"])
scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
alias = Path(os.environ["ZLIB_DATA_DIR"]).name
spec = scenario.get("accounts", {}).get(alias, {})
argv = sys.argv[1:]
command = argv[0] if argv else ""
log_path = Path(os.environ["FAKE_ZLIB_LOG"])
with log_path.open("a", encoding="utf-8") as log:
    log.write(alias + " " + " ".join(argv) + "\n")

def emit(payload):
    sys.stdout.write(payload)
    sys.stdout.flush()

if command == "version":
    emit("zlib version v0.0.18\n")
    raise SystemExit(0)
if command == "doctor":
    emit(json.dumps([{"status": "working", "domain": "fixture.invalid"}]))
    raise SystemExit(0)
if command == "login":
    if spec.get("login_error"):
        sys.stderr.write("Error: " + spec["login_error"] + "\n")
        raise SystemExit(1)
    data_dir = Path(os.environ["ZLIB_DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "session.json").write_text(json.dumps({"cookies": {"remix_userkey": "fake-" + alias}, "domain": "fixture.invalid"}), encoding="utf-8")
    emit(json.dumps({"ok": True, "account": alias}))
    raise SystemExit(0)
if command == "profile":
    profile = dict(spec.get("profile", {}))
    if profile.get("_code"):
        code = int(profile.pop("_code"))
        sys.stderr.write(profile.get("_stderr", "Error: profile failed") + "\n")
        raise SystemExit(code)
    if "daily_allowed" in profile and "daily_amount" in profile and "daily_remaining" not in profile:
        profile["daily_remaining"] = max(0, int(profile["daily_allowed"]) - int(profile["daily_amount"]))
    profile.setdefault("quota_known", True)
    profile.setdefault("email", "private-" + alias + "@example.invalid")
    profile.setdefault("name", "Private " + alias)
    emit(json.dumps(profile))
    raise SystemExit(0)
if command == "download":
    mode = spec.get("download", "ok")
    if mode == "limit":
        sys.stderr.write("Error: failed to fetch book: zlibrary: EAPI book failed: Daily download limit reached\n")
        raise SystemExit(1)
    if mode == "limit_alt":
        sys.stderr.write("Error: failed to fetch book: zlibrary: EAPI file request failed: You have reached your daily download limit. Try again tomorrow.\n")
        raise SystemExit(1)
    if mode == "signed_out":
        sys.stderr.write("Error: not logged in. Run `zlib login` first.\n")
        raise SystemExit(3)
    if mode == "network":
        sys.stderr.write("Error: network request timed out\n")
        raise SystemExit(4)
    if mode == "generic_fail":
        sys.stderr.write("Error: zlibrary: download failed: HTTP 500\n")
        raise SystemExit(1)
    if mode == "bad_json":
        emit("not json")
        raise SystemExit(0)
    args = argv[1:]
    try:
        directory = Path(args[args.index("--dir") + 1])
    except (ValueError, IndexError):
        directory = Path.cwd()
    directory.mkdir(parents=True, exist_ok=True)
    data = base64.b64decode(spec.get("file_base64", "UEsDBA=="))
    name = spec.get("file_name", "Rotated Book.epub")
    path = directory / name
    path.write_bytes(data)
    emit(json.dumps({"id": args[0] if args else "", "name": name.rsplit(".", 1)[0], "path": str(path), "size": len(data)}))
    raise SystemExit(0)
sys.stderr.write("unknown command\n")
raise SystemExit(2)
'''


class FakeAccountsCLI:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.script = self.root / "fake_zlib_accounts.py"
        self.wrapper = self.root / "fake_zlib_accounts.cmd"
        self.scenario_path = self.root / "scenario.json"
        self.log_path = self.root / "calls.log"
        self.script.write_text(FAKE_CLI, encoding="utf-8")
        python = str(Path(sys.executable))
        self.wrapper.write_text(
            "@echo off\r\n"
            f'set "FAKE_ZLIB_SCENARIO={self.scenario_path}"\r\n'
            f'set "FAKE_ZLIB_LOG={self.log_path}"\r\n'
            f'"{python}" "{self.script}" %*\r\n',
            encoding="utf-8",
        )
        self.set({})

    def set(self, accounts):
        self.scenario_path.write_text(json.dumps({"accounts": accounts}), encoding="utf-8")

    def calls(self):
        if not self.log_path.exists():
            return []
        return self.log_path.read_text(encoding="utf-8").splitlines()


class PausingProbeStop(threading.Event):
    def __init__(self):
        super().__init__()
        self.paused = threading.Event()
        self.pauses = []

    def wait(self, timeout=None):
        self.pauses.append(timeout)
        self.paused.set()
        return super().wait()


class AccountPoolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeAccountsCLI(self.root / "fake")
        self.clock = [datetime(2026, 12, 21, 23, 0, 0).timestamp()]
        self.pool = self.make_pool()

    def make_pool(self, **kwargs):
        options = {
            "binary": self.fake.wrapper,
            "min_block_seconds": 1,
            "reset_hour": 0,
            "reset_minute": 0,
            "now_fn": lambda: self.clock[0],
        }
        options.update(kwargs)
        return zlib_accounts.AccountPool(self.root / "pool", **options)

    def add(self, alias, **profile):
        self.fake.set(self._scenario_with(alias, profile=profile))
        return self.pool.add(alias, email=f"{alias}@example.invalid", password="test-password")

    def _scenario_with(self, alias, **spec):
        try:
            data = json.loads(self.fake.scenario_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {"accounts": {}}
        data.setdefault("accounts", {})[alias] = spec
        return data["accounts"]

    def set_account(self, alias, **spec):
        self.fake.set(self._scenario_with(alias, **spec))

    def account_calls(self, alias, command):
        return [line for line in self.fake.calls() if line.startswith(alias + " " + command)]

    def test_add_creates_isolated_session_and_reads_quota(self):
        self.fake.set({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 5}},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}},
        })
        one = self.pool.add("acct01", email="one@example.invalid", password="secret-one")
        two = self.pool.add("acct02", email="two@example.invalid", password="secret-two")
        self.assertEqual((one.daily_used, one.daily_limit, one.daily_remaining), (5, 10, 5))
        self.assertEqual((two.daily_used, two.daily_limit, two.daily_remaining), (0, 10, 10))
        self.assertNotEqual(one.data_dir, two.data_dir)
        self.assertTrue((Path(one.data_dir) / "session.json").is_file())
        self.assertTrue((Path(two.data_dir) / "session.json").is_file())
        self.assertEqual(len(self.account_calls("acct01", "login")), 1)
        self.assertEqual(len(self.account_calls("acct02", "login")), 1)
        self.assertEqual(self.pool.get_credentials("acct01")["email"], "one@example.invalid")
        self.assertEqual(self.pool.get_credentials("acct01")["password"], "secret-one")
        self.assertEqual(self.pool.get_credentials("acct02")["password"], "secret-two")
        snap = self.pool.admin_snapshot()
        self.assertEqual(snap["accounts"][0]["email"], "one@example.invalid")
        self.assertTrue(snap["accounts"][0]["has_password"])
        self.assertNotIn("secret-one", json.dumps(snap))
        self.assertNotIn('"password":', json.dumps(snap["accounts"][0]))

    def test_alias_is_path_safe_and_duplicate_is_rejected(self):
        with self.assertRaises(ValueError):
            self.pool.add("../escape", email="x@example.invalid", password="x")
        self.add("acct01", daily_allowed=10, daily_amount=0)
        with self.assertRaises(zlib_accounts.AccountExists):
            self.add("acct01", daily_allowed=10, daily_amount=0)
        self.assertEqual([a.alias for a in self.pool.list()], ["acct01"])

    def test_failed_login_leaves_no_account_or_session(self):
        self.set_account("broken", login_error="Invalid credentials")
        with self.assertRaises(zlib_accounts.AccountPoolError):
            self.pool.add("broken", email="broken@example.invalid", password="wrong")
        self.assertEqual(self.pool.list(), [])
        self.assertFalse((self.root / "pool" / "accounts" / "broken").exists())

    def test_profile_zero_blocks_until_reset(self):
        acct = self.add("acct01", daily_allowed=10, daily_amount=10)
        self.assertEqual(acct.state(self.clock[0]), "blocked")
        self.assertEqual(acct.block_reason, "quota_zero")
        expected = datetime(2026, 12, 22, 0, 0, 0).timestamp()
        self.assertAlmostEqual(acct.blocked_until, expected, places=3)

    def test_quota_error_patterns(self):
        positives = [
            "Error: failed to fetch book: zlibrary: EAPI book failed: Daily download limit reached",
            "Error: zlibrary: EAPI file request failed: You have reached your daily download limit.",
            "Error: Download limit exceeded",
            "Error: limit of books you can download is reached",
            "Error: No more downloads left today",
            "Error: too many downloads",
            "Error: daily downloads exhausted",
        ]
        for text in positives:
            self.assertTrue(zlib_accounts.is_quota_error(text, 1), text)
        negatives = [
            "Error: network request timed out",
            "Error: zlibrary: download failed: HTTP 500",
            "Error: not logged in. Run `zlib login` first.",
            "Error: Invalid credentials",
            "Error: rate limit exceeded, slow down",
            "Error: the saved session expired or was revoked",
        ]
        for text in negatives:
            self.assertFalse(zlib_accounts.is_quota_error(text, 1), text)
        self.assertFalse(zlib_accounts.is_quota_error(positives[0], 4))
        self.assertFalse(zlib_accounts.is_quota_error(positives[0], None))

    def test_server_limit_at_five_of_ten_blocks_even_though_profile_looks_healthy(self):
        self.fake.set({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 5}}})
        acct = self.pool.add("acct01", email="one@example.invalid", password="x")
        self.assertEqual(acct.state(self.clock[0]), "available")
        hit = self.pool.mark_quota_hit("acct01", "Error: Daily download limit reached")
        self.assertEqual(hit.state(self.clock[0]), "blocked")
        self.assertEqual(hit.block_reason, "server_limit")
        self.assertEqual((hit.daily_used, hit.daily_limit, hit.daily_remaining), (5, 10, 5))
        self.assertFalse(self.pool.has_available())
        self.assertEqual(self.pool.summary()["remaining"], 0)

    def test_block_expiry_reprobes_and_unblocks(self):
        acct = self.add("acct01", daily_allowed=10, daily_amount=5)
        self.pool.mark_quota_hit("acct01", "Daily download limit reached")
        self.clock[0] = datetime(2026, 12, 22, 0, 0, 1).timestamp()
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 0})
        refreshed = self.pool.refresh("acct01")
        self.assertEqual(refreshed.state(self.clock[0]), "available")
        self.assertEqual(refreshed.daily_remaining, 10)
        self.assertEqual(refreshed.block_reason, None)

    def test_observed_counter_drop_unblocks_before_estimated_reset(self):
        self.clock[0] = datetime(2026, 12, 21, 10, 0, 0).timestamp()
        self.add("acct01", daily_allowed=10, daily_amount=5)
        self.pool.mark_quota_hit("acct01", "Daily download limit reached")
        self.assertFalse(self.pool.has_available())
        self.clock[0] += 3600
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 0})
        refreshed = self.pool.refresh("acct01")
        self.assertEqual(refreshed.state(self.clock[0]), "available")
        self.assertEqual(refreshed.daily_remaining, 10)

    def test_unblocked_same_day_counter_drop_is_a_rollover(self):
        self.clock[0] = datetime(2026, 12, 22, 20, 0, 0).timestamp()
        self.add("acct01", daily_allowed=10, daily_amount=9)
        self.clock[0] += 3600
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 0})
        refreshed = self.pool.refresh("acct01")
        self.assertEqual((refreshed.daily_used, refreshed.daily_remaining, refreshed.reported_used), (0, 10, 0))
        self.assertEqual(refreshed.state(self.clock[0]), "available")
        self.assertIsNone(refreshed.block_reason)

    def test_lagging_profile_does_not_inflate_cached_quota_after_success(self):
        self.add("acct01", daily_allowed=10, daily_amount=9)
        after = self.pool.mark_success("acct01")
        self.assertEqual((after.daily_used, after.daily_remaining, after.reported_used), (10, 0, 9))
        self.clock[0] += 60
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 9})
        lagging = self.pool.refresh("acct01")
        self.assertEqual((lagging.daily_used, lagging.daily_remaining, lagging.reported_used), (10, 0, 9))
        self.assertEqual(lagging.state(self.clock[0]), "blocked")
        self.clock[0] += 60
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 10})
        caught_up = self.pool.refresh("acct01")
        self.assertEqual((caught_up.daily_used, caught_up.daily_remaining, caught_up.reported_used), (10, 0, 10))
        self.assertEqual(caught_up.state(self.clock[0]), "blocked")
        self.clock[0] += 60
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 0})
        rolled = self.pool.refresh("acct01")
        self.assertEqual((rolled.daily_used, rolled.daily_remaining, rolled.reported_used), (0, 10, 0))
        self.assertEqual(rolled.state(self.clock[0]), "available")
        self.assertIsNone(rolled.block_reason)

    def test_existing_pool_adds_and_backfills_reported_used(self):
        self.add("acct01", daily_allowed=10, daily_amount=5)
        with sqlite3.connect(self.pool.db_path) as db:
            db.execute("ALTER TABLE accounts DROP COLUMN reported_used")
        migrated = self.make_pool()
        account = migrated.get("acct01")
        self.assertEqual(account.reported_used, 5)

    def test_auto_probe_refreshes_inside_reset_window_and_stops(self):
        self.clock[0] = datetime(2026, 12, 22, 20, 59, 58).timestamp()
        auto = self.make_pool(
            reset_hour=21,
            reset_minute=0,
            auto_probe_delay=1,
            auto_probe_window=5,
            auto_probe_interval=0.05,
        )
        self.addCleanup(auto.stop_auto_probe)
        self.fake.set({"acct01": {"profile": {"daily_allowed": 10, "daily_amount": 9}}})
        added = auto.add("acct01", email="acct01@example.invalid", password="test-password")
        self.assertEqual((added.daily_used, added.daily_remaining, added.reported_used), (9, 1, 9))
        self.clock[0] = datetime(2026, 12, 22, 21, 0, 1).timestamp()
        self.set_account("acct01", profile={"daily_allowed": 10, "daily_amount": 0})
        probe_stop = auto._auto_probe_stop = PausingProbeStop()
        self.assertTrue(auto.start_auto_probe())
        self.assertFalse(auto.start_auto_probe())
        self.assertTrue(probe_stop.paused.wait(60))
        self.assertEqual(probe_stop.pauses, [auto.auto_probe_interval])
        account = auto.get("acct01")
        self.assertEqual((account.daily_used, account.daily_remaining, account.reported_used), (0, 10, 0))
        status = auto.admin_snapshot()["auto_probe"]
        self.assertTrue(status["running"])
        self.assertIsNotNone(status["last_probe_at"])
        self.assertIsNone(status["last_error"])
        auto.stop_auto_probe()
        self.assertFalse(auto.auto_probe_status()["running"])

    def test_auto_probe_waits_for_configured_window_and_can_be_disabled(self):
        self.clock[0] = datetime(2026, 12, 22, 22, 0, 0).timestamp()
        auto = self.make_pool(reset_hour=21, reset_minute=0, auto_probe_delay=5, auto_probe_window=60)
        status = auto.auto_probe_status()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["window_start"], zlib_accounts._iso(datetime(2026, 12, 23, 21, 0, 5).timestamp()))
        self.assertEqual(status["window_end"], zlib_accounts._iso(datetime(2026, 12, 23, 21, 1, 5).timestamp()))
        disabled = self.make_pool(auto_probe=False)
        self.assertFalse(disabled.auto_probe_status()["enabled"])
        self.assertFalse(disabled.start_auto_probe())

    def test_pick_round_robins_least_recently_used(self):
        self.fake.set({alias: {"profile": {"daily_allowed": 10, "daily_amount": 0}} for alias in ("acct01", "acct02", "acct03")})
        for alias in ("acct01", "acct02", "acct03"):
            self.pool.add(alias, email=f"{alias}@example.invalid", password="x")
        picked = []
        for _ in range(4):
            self.clock[0] += 10
            picked.append(self.pool.pick().alias)
        self.assertEqual(picked, ["acct01", "acct02", "acct03", "acct01"])

    def test_mark_success_decrements_cached_quota_and_blocks_at_zero(self):
        self.add("acct01", daily_allowed=10, daily_amount=9)
        after = self.pool.mark_success("acct01")
        self.assertEqual((after.daily_used, after.daily_remaining), (10, 0))
        self.assertEqual(after.state(self.clock[0]), "blocked")

    def test_shared_domain_is_discovered_from_session_and_passed_to_add_and_relogin(self):
        session = self.root / "default-session.json"
        session.write_text(json.dumps({"cookies": {"remix_userkey": "x"}, "domain": "https://z-lib.gd"}), encoding="utf-8")
        self.fake.set({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}},
        })
        self.pool.import_session("acct01", session)
        self.assertEqual(self.pool.get_setting("domain"), "https://z-lib.gd")
        self.assertEqual(self.pool.resolve_domain(), "https://z-lib.gd")

        self.pool.add("acct02", email="two@example.invalid", password="pw2")
        login_line = [line for line in self.account_calls("acct02", "login")][-1]
        self.assertIn("--domain https://z-lib.gd", login_line)
        self.assertEqual(self.pool.get_setting("domain"), "https://z-lib.gd")

        self.pool.relogin("acct02", "two@example.invalid", "pw2")
        login_line = [line for line in self.account_calls("acct02", "login")][-1]
        self.assertIn("--domain https://z-lib.gd", login_line)

        with mock.patch.dict(os.environ, {"SWARMHOLLER_ZLIB_DOMAIN": "https://mirror.example"}, clear=False):
            self.assertEqual(self.pool.resolve_domain(), "https://mirror.example")
        self.assertEqual(self.pool.resolve_domain("https://explicit.example/"), "https://explicit.example")


class ZlibLivePoolTests(unittest.TestCase):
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
        self.flags = self.root / "flags.json"
        self.cache_path = self.root / "live.db"
        self.stage = self.root / "downloads" / ".zlive-staging"
        self.flags.write_text(json.dumps({"search_enabled": True, "downloads_enabled": True, "auto_fallback": False, "per_client_daily_downloads": 50}), encoding="utf-8")
        self.config = zlib_live.Config(
            root=self.root / "project",
            flags_path=self.flags,
            cache_path=self.cache_path,
            stage_path=self.stage,
            binary=self.fake.wrapper,
            profile_ttl=0,
            accounts_root=self.pool.root,
        )
        self.live = zlib_live.ZlibLive(self.config, runner=zlib_live.Runner(self.fake.wrapper), cache=zlib_live.LiveCache(self.cache_path), accounts=self.pool)
        self.seed_book(self.live)

    def set_accounts(self, accounts):
        self.fake.set(accounts)

    def add(self, alias, **spec):
        data = json.loads(self.fake.scenario_path.read_text(encoding="utf-8"))
        data.setdefault("accounts", {})[alias] = spec
        self.fake.set(data["accounts"])
        return self.pool.add(alias, email=f"{alias}@example.invalid", password="x")

    def seed_book(self, live, book_id=BOOK_ID):
        book = zlib_live.normalize_book({"id": book_id, "name": "Rotated Book", "authors": ["A. Author"], "extension": "epub", "size": "4 B"}, now=time.time())
        live.cache.put_search(live.cache.key("rotated", 1, live._filters()), "rotated", live._filters(), 1, 1, [book], fetched_at=time.time(), duration_ms=1, version="0.0.18")

    def calls(self, alias, command):
        return [line for line in self.fake.calls() if line.startswith(alias + " " + command)]

    def test_server_limit_rotates_within_one_download_and_never_touches_third(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 5}, "download": "limit"},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
            "acct03": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        self.pool.add("acct03", email="c@example.invalid", password="x")
        self.live._profile = None
        self.live._profile_last_checked_at = 0.0

        admission = self.live.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        self.assertFalse(admission["reused"])
        result = self.live.download(BOOK_ID, self.stage)
        self.assertTrue(Path(result["path"]).is_file())
        self.assertEqual(result["size"], 4)
        self.assertEqual(result["id"], BOOK_ID)
        self.assertEqual(len(self.calls("acct01", "download")), 1)
        self.assertEqual(len(self.calls("acct02", "download")), 1)
        self.assertEqual(len(self.calls("acct03", "download")), 0)

        one = self.pool.get("acct01")
        two = self.pool.get("acct02")
        self.assertEqual(one.state(self.clock[0]), "blocked")
        self.assertEqual(one.block_reason, "server_limit")
        self.assertEqual(one.daily_used, 5)
        self.assertEqual(one.daily_remaining, 5)
        self.assertEqual((two.daily_used, two.daily_remaining), (1, 9))
        summary = self.pool.summary()
        self.assertEqual(summary["remaining"], 19)
        self.assertEqual(summary["blocked"], 1)
        self.assertEqual(summary["available"], 2)

        admin = self.live.admin_check()
        self.assertIn("accounts", admin)
        self.assertTrue(admin["signed_in"])
        self.assertEqual(admin["quota"]["remaining"], 19)

    def test_profile_zero_account_is_skipped_before_any_download_call(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 10}, "download": "ok"},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        self.live.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        result = self.live.download(BOOK_ID, self.stage)
        self.assertEqual(Path(result["path"]).name, "Rotated Book.epub")
        self.assertEqual(len(self.calls("acct01", "download")), 0)
        self.assertEqual(len(self.calls("acct02", "download")), 1)

    def test_generic_failure_is_not_rotated(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "generic_fail"},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        self.live.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        with self.assertRaises(zlib_live.LiveError) as caught:
            self.live.download(BOOK_ID, self.stage)
        self.assertEqual(caught.exception.code, "upstream")
        self.assertEqual(len(self.calls("acct01", "download")), 1)
        self.assertEqual(len(self.calls("acct02", "download")), 0)
        self.assertEqual(self.pool.get("acct01").state(self.clock[0]), "available")

    def test_signed_out_rotates_and_is_recorded(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "signed_out"},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        self.live.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        result = self.live.download(BOOK_ID, self.stage)
        self.assertEqual(result["size"], 4)
        self.assertEqual(len(self.calls("acct01", "download")), 1)
        self.assertEqual(len(self.calls("acct02", "download")), 1)
        one = self.pool.get("acct01")
        self.assertEqual(one.last_error_code, "signed_out")
        self.assertEqual(one.state(self.clock[0]), "available")

    def test_network_error_is_not_rotated(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "network"},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        self.live.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        with self.assertRaises(zlib_live.LiveError) as caught:
            self.live.download(BOOK_ID, self.stage)
        self.assertEqual(caught.exception.code, "network")
        self.assertEqual(len(self.calls("acct01", "download")), 1)
        self.assertEqual(len(self.calls("acct02", "download")), 0)

    def test_all_accounts_blocked_raises_quota_exhausted(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 10}},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 10}},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        with self.assertRaises(zlib_live.LiveError) as caught:
            self.live.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        self.assertEqual(caught.exception.code, "quota_exhausted")
        self.assertEqual(self.calls("acct01", "download"), [])
        self.assertFalse(self.live.download_active)

    def test_pool_created_after_service_start_is_hot_loaded(self):
        standalone = zlib_live.ZlibLive(
            self.config,
            runner=zlib_live.Runner(self.fake.wrapper),
            cache=zlib_live.LiveCache(self.cache_path),
            accounts=None,
        )
        self.assertIsNone(standalone.accounts)
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        admission = standalone.check_download_admission(BOOK_ID, CLIENT, confirm=True)
        self.assertFalse(admission["reused"])
        self.assertIsNotNone(standalone.accounts)
        self.assertEqual(standalone.accounts.count(), 1)
        result = standalone.download(BOOK_ID, self.stage)
        self.assertEqual(Path(result["path"]).name, "Rotated Book.epub")
        self.assertEqual(self.pool.get("acct01").daily_used, 1)

    def test_member_allowance_reports_personal_cap_and_pooled_supply(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 0}},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        now = time.time()
        self.live._client_downloads["member-a"].extend([now - 100, now - 50])
        allowance = self.live.member_allowance("member-a")
        self.assertAlmostEqual(allowance.pop("reset_at"), now - 100 + 86400, places=2)
        self.assertEqual(allowance, {
            "remaining": 20, "limit": 50, "own_remaining": 48, "used": 2,
            "pool_remaining": 20, "pool_limit": 20, "pool_known": True, "pool_limited": True,
            "unlimited": False,
        })
        self.live.config.save_flags({"per_client_daily_downloads": 5})
        allowance = self.live.member_allowance("member-a")
        allowance.pop("reset_at")
        self.assertEqual(allowance, {
            "remaining": 3, "limit": 5, "own_remaining": 3, "used": 2,
            "pool_remaining": 20, "pool_limit": 20, "pool_known": True, "pool_limited": False,
            "unlimited": False,
        })
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 9}},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 10}},
        })
        self.pool.refresh("acct01")
        self.pool.refresh("acct02")
        allowance = self.live.member_allowance("member-a")
        self.assertEqual((allowance["remaining"], allowance["own_remaining"]), (1, 3))
        self.assertEqual((allowance["pool_remaining"], allowance["pool_limit"]), (1, 20))
        self.assertTrue(allowance["pool_limited"])

    def test_cli_download_wrapper_rotates_and_prints_only_json(self):
        self.set_accounts({
            "acct01": {"profile": {"daily_allowed": 10, "daily_amount": 5}, "download": "limit_alt"},
            "acct02": {"profile": {"daily_allowed": 10, "daily_amount": 0}, "download": "ok"},
        })
        self.pool.add("acct01", email="a@example.invalid", password="x")
        self.pool.add("acct02", email="b@example.invalid", password="x")
        out, err = io.StringIO(), io.StringIO()
        target = self.root / "cli-downloads"
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = zlib_accounts.main(["--root", str(self.pool.root), "--binary", str(self.fake.wrapper), "download", BOOK_ID, "--dir", str(target), "--", "--send-to-kindle"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["id"], BOOK_ID)
        self.assertTrue(Path(payload["path"]).is_file())
        self.assertEqual(Path(payload["path"]).parent.resolve(), target.resolve())
        self.assertIn("acct01 hit the server limit; switching account", err.getvalue())
        self.assertEqual(self.pool.get("acct01").state(time.time()), "blocked")
        self.assertEqual(self.pool.get("acct02").state(time.time()), "available")
        self.assertEqual(len(self.calls("acct01", "download")), 1)
        self.assertEqual(len(self.calls("acct02", "download")), 1)
        self.assertIn("--send-to-kindle", self.calls("acct02", "download")[-1])


if __name__ == "__main__":
    unittest.main()
