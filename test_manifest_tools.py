import hashlib
import io
import json
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import time
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import archive_map
import fsutil
import gather_manifests as gather
import import_bundle as bundle
import mirror_manifests as mirror
import tools.prefetch_manifests as prefetch
import tools.recover_manifests as recover
from test_archive_map import bencode


def make_torrent(folder, digest="abc0" * 8, h=None):
    raw = digest.encode()
    names = [b"notes", b"prefix_" + raw.upper() + b".PDF", raw]
    info = {
        b"name": b"items",
        b"piece length": 16384,
        b"pieces": hashlib.sha1(b"1234").digest(),
        b"files": [{b"length": 1, b"path": [name]} for name in names],
    }
    path = folder / "m_0.torrent"
    path.write_bytes(bencode({b"info": info}))
    btih = hashlib.sha1(bencode(info)).hexdigest()
    return path, btih, digest


class ArchiveMapHardeningTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("aria2c"), "needs aria2c")
    def test_wal_duplicate_insert_and_parse_before_transaction(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(archive_map, "DB", folder / "map.db"))
        path, btih, digest = make_torrent(folder)
        inventory = folder / "inventory.json"
        record = {
            "display_name": path.name,
            "group_name": "test",
            "btih": btih,
            "url": "https://example.org/test",
        }
        inventory.write_text(json.dumps([record]))
        self.assertEqual(archive_map.build(inventory, []), 0)
        ref = (btih, path.name, "test", record["url"])
        with closing(sqlite3.connect(archive_map.DB, timeout=30)) as db:
            self.assertEqual(
                db.execute("pragma journal_mode").fetchone()[0].lower(), "wal"
            )
            real_entries = archive_map.entries

            def entries_checked(p, expected):
                self.assertFalse(db.in_transaction)
                yield from real_entries(p, expected)

            with patch.object(archive_map, "entries", side_effect=entries_checked):
                self.assertEqual(archive_map.add(db, path, ref), 2)
                self.assertIsNone(archive_map.add(db, path, ref))
        self.assertEqual(len(archive_map.lookup(digest)), 2)

    def test_backoff_write_never_shortens_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            with closing(sqlite3.connect(Path(folder) / "b.db")) as db:
                db.execute("create table backoff(key text primary key, until real)")
                db.execute("insert into backoff values('*', 2000)")
                with db:
                    gather.write_backoff(db, "*", 1500)
                self.assertEqual(
                    db.execute("select until from backoff where key='*'").fetchone()[0],
                    2000,
                )
                with db:
                    gather.write_backoff(db, "*", 2500)
                self.assertEqual(
                    db.execute("select until from backoff where key='*'").fetchone()[0],
                    2500,
                )

    def test_retry_after_is_clamped_to_one_hour(self):
        self.assertEqual(gather.retry_seconds("999999999"), 3600)
        self.assertEqual(gather.retry_seconds("0"), 0)
        self.assertEqual(gather.retry_seconds("not a date"), 0)


class GatherTests(unittest.TestCase):
    def _args(self, inventory, groups="books"):
        return SimpleNamespace(
            inventory=inventory,
            groups=groups,
            limit=1,
            snapshot="20261210000000",
            interval=1.0,
        )

    def test_second_manifest_helper_exits_without_touching_database(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        inventory = folder / "inventory.json"
        inventory.write_text(
            json.dumps(
                [
                    {
                        "btih": "a" * 40,
                        "display_name": "a.torrent",
                        "group_name": "books",
                        "obsolete": False,
                        "is_metadata": False,
                        "torrent_size": 1,
                        "url": "https://annas-archive.gl/dyn/small_file/torrents/a.torrent",
                    }
                ]
            )
        )
        db = folder / "map.db"
        self.enterContext(patch.object(gather, "CACHE", cache))
        self.enterContext(patch.object(gather, "archive_map", archive_map))
        self.enterContext(patch.object(archive_map, "DB", db))
        cache.mkdir()
        with patch.object(gather.shutil, "which", return_value="aria2c"):
            with fsutil.manifest_lock(cache / "mirror.lock"):
                with self.assertRaisesRegex(SystemExit, "Another manifest tool is running"):
                    gather.run(self._args(inventory))
        self.assertFalse(db.exists())

    def test_server_retry_after_is_persisted_clamped(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        inventory = folder / "inventory.json"
        inventory.write_text(
            json.dumps(
                [
                    {
                        "btih": "b" * 40,
                        "display_name": "b.torrent",
                        "group_name": "books",
                        "obsolete": False,
                        "is_metadata": False,
                        "torrent_size": 1,
                        "url": "https://annas-archive.gl/dyn/small_file/torrents/b.torrent",
                    }
                ]
            )
        )
        db = folder / "map.db"
        self.enterContext(patch.object(gather, "CACHE", cache))
        self.enterContext(patch.object(archive_map, "DB", db))
        error = HTTPError(
            "https://example.invalid", 503, "busy", {"Retry-After": "999999999"}, None
        )
        with (
            patch.object(gather.shutil, "which", return_value="aria2c"),
            patch.object(gather, "fetch", side_effect=error),
        ):
            self.assertTrue(gather.run(self._args(inventory)))
        with closing(sqlite3.connect(db)) as conn:
            until = conn.execute("select until from backoff where key='*'").fetchone()[0]
        self.assertGreater(until - time.time(), 3500)
        self.assertLessEqual(until - time.time(), 3601)

    def test_fetch_fsyncs_then_links_from_prefixed_temp_dir(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        cache.mkdir()
        target = cache / ("c" * 40 + ".torrent")
        events = []
        real_link = gather.os.link
        real_fsync = fsutil.fsync_path

        class Response(io.BytesIO):
            status = 200

            def __init__(self):
                super().__init__(b"manifest-bytes")

        class Opener:
            def open(self, url, timeout=45):
                return Response()

        def fsync(path):
            events.append(("fsync", Path(path).parent.name))
            return real_fsync(path)

        def link(source, dest, *args, **kwargs):
            events.append(("link", Path(source).parent.name))
            return real_link(source, dest, *args, **kwargs)

        row = {
            "url": "https://annas-archive.gl/dyn/small_file/torrents/books/c.torrent"
        }
        with (
            patch.object(gather, "CACHE", cache),
            patch.object(gather, "build_opener", return_value=Opener()),
            patch.object(gather.archive_map, "entries", return_value=iter(())),
            patch.object(fsutil, "fsync_path", side_effect=fsync),
            patch.object(gather.os, "link", side_effect=link),
        ):
            gather.fetch(row, target, "20261210000000")
        self.assertEqual(target.read_bytes(), b"manifest-bytes")
        self.assertEqual([kind for kind, _ in events], ["fsync", "link"])
        self.assertTrue(events[0][1].startswith(".swarmholler-build-"))


class PrefetchTests(unittest.TestCase):
    def _env(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        cache.mkdir()
        db = folder / "map.db"
        inventory = folder / "inventory.json"
        inventory.write_text("[]")
        self.enterContext(patch.object(prefetch, "CACHE", cache))
        self.enterContext(patch.object(prefetch, "INVENTORY", inventory))
        self.enterContext(patch.object(archive_map, "DB", db))
        return folder, cache, db, inventory

    def test_own_backoff_skips_release_and_sleeps_after_attempt(self):
        folder, cache, db, _ = self._env()
        first, second = "a" * 40, "b" * 40
        rows = [("books", "one", first), ("books", "two", second)]
        inv = {
            first + ".torrent": (
                first,
                "one.torrent",
                "books",
                "https://annas-archive.gl/dyn/small_file/torrents/one.torrent",
            ),
            second + ".torrent": (
                second,
                "two.torrent",
                "books",
                "https://annas-archive.gl/dyn/small_file/torrents/two.torrent",
            ),
        }
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("create table backoff(key text primary key, until real)")
            conn.execute("insert into backoff values(?,?)", (first, time.time() + 1000))
            conn.commit()
        fetched = []

        def fake_fetch(row, target, snapshot):
            fetched.append(row["btih"])
            target.write_bytes(b"fresh")

        with (
            patch.object(prefetch, "mapped_releases", return_value=rows),
            patch.object(prefetch, "inventory", return_value=inv),
            patch.object(prefetch, "fetch", side_effect=fake_fetch),
            patch.object(archive_map, "add", return_value=1),
            patch.object(prefetch.shutil, "which", return_value="aria2c"),
            patch.object(prefetch.time, "sleep") as sleep,
        ):
            prefetch.run(None, 2.5)
        self.assertEqual(fetched, [second])
        sleep.assert_called_once_with(2.5)

    def test_failure_also_sleeps_between_attempts(self):
        _, _, _, _ = self._env()
        rows = [("books", "one", "a" * 40), ("books", "two", "b" * 40)]
        inv = {
            key + ".torrent": (
                key,
                name + ".torrent",
                "books",
                "https://annas-archive.gl/dyn/small_file/torrents/" + name + ".torrent",
            )
            for key, name in (("a" * 40, "one"), ("b" * 40, "two"))
        }
        with (
            patch.object(prefetch, "mapped_releases", return_value=rows),
            patch.object(prefetch, "inventory", return_value=inv),
            patch.object(prefetch, "fetch", side_effect=OSError("offline")) as fetch,
            patch.object(prefetch.shutil, "which", return_value="aria2c"),
            patch.object(prefetch.time, "sleep") as sleep,
        ):
            prefetch.run(None, 1.5)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(all(call.args == (1.5,) for call in sleep.call_args_list))


class RecoverTests(unittest.TestCase):
    def _record(self, h):
        return {
            "btih": h,
            "display_name": h + ".torrent",
            "group_name": "books",
            "obsolete": False,
            "is_metadata": False,
            "torrent_size": 10,
            "url": "https://annas-archive.gl/dyn/small_file/torrents/books/" + h + ".torrent",
        }

    def test_status_is_read_only(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = folder / "missing.db"
        cache = folder / "cache"
        records = {"a" * 40: self._record("a" * 40)}
        self.enterContext(patch.object(recover, "CACHE", cache))
        self.enterContext(patch.object(recover, "ROOT", folder))
        self.enterContext(patch.object(archive_map, "DB", db))
        out = io.StringIO()
        with (
            patch.object(recover.mirror, "releases", return_value=records),
            patch.object(recover.archive_map, "build", side_effect=AssertionError("write")),
            patch.object(sys, "argv", ["recover_manifests.py", "--status"]),
            redirect_stdout(out),
        ):
            recover.main()
        self.assertIn("'verified': 0", out.getvalue())
        self.assertIn("'missing': 1", out.getvalue())
        self.assertFalse(db.exists())
        self.assertFalse(cache.exists())

    def test_limit_counts_releases_and_sleeps_between_hosts(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        db = folder / "map.db"
        inventory = folder / "inventory.json"
        inventory.write_text("[]")
        records = {
            "a" * 40: self._record("a" * 40),
            "b" * 40: self._record("b" * 40),
        }
        seen = []

        def fake_fetch(row, target, snapshot):
            seen.append(row["display_name"])
            raise ValueError("unusable capture")

        self.enterContext(patch.object(recover, "CACHE", cache))
        self.enterContext(patch.object(recover, "ROOT", folder))
        self.enterContext(patch.object(archive_map, "DB", db))
        self.enterContext(patch.object(recover.mirror, "INVENTORY", inventory))
        self.enterContext(patch.object(recover.mirror, "RESERVE", 0))
        with (
            patch.object(recover.mirror, "releases", return_value=records),
            patch.object(recover.mirror, "prepare", return_value=set()),
            patch.object(recover.mirror, "fetch", side_effect=fake_fetch),
            patch.object(recover.shutil, "which", return_value="aria2c"),
            patch.object(recover.time, "sleep") as sleep,
            patch.object(
                sys,
                "argv",
                [
                    "recover_manifests.py",
                    "--limit",
                    "1",
                    "--interval",
                    "1.25",
                    "--hosts",
                    "annas-archive.pk,annas-archive.gd",
                ],
            ),
            redirect_stdout(io.StringIO()),
        ):
            recover.main()
        self.assertEqual(seen, ["a" * 40 + ".torrent", "a" * 40 + ".torrent"])
        self.assertEqual(sleep.call_args_list, [unittest.mock.call(1.25)] * 2)

    def test_global_backoff_stops_before_any_host_request(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        cache.mkdir()
        db = folder / "map.db"
        inventory = folder / "inventory.json"
        inventory.write_text("[]")
        self.enterContext(patch.object(recover, "CACHE", cache))
        self.enterContext(patch.object(recover, "ROOT", folder))
        self.enterContext(patch.object(archive_map, "DB", db))
        self.enterContext(patch.object(recover.mirror, "INVENTORY", inventory))
        self.enterContext(patch.object(recover.mirror, "RESERVE", 0))
        archive_map.build(inventory, [])
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("create table if not exists backoff(key text primary key, until real)")
            conn.execute("insert into backoff values('*', ?)", (time.time() + 1000,))
            conn.commit()
        records = {"a" * 40: self._record("a" * 40)}
        with (
            patch.object(recover.mirror, "prepare", return_value=set()),
            patch.object(recover.mirror, "fetch", side_effect=AssertionError("fetch")),
            patch.object(
                recover,
                "time",
                SimpleNamespace(time=time.time, sleep=lambda *_: None),
            ),
        ):
            recover._run_locked(
                records,
                ["annas-archive.pk"],
                SimpleNamespace(limit=None, reverse=False, interval=0),
            )

    def _state_env(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        inventory = folder / "inventory.json"
        inventory.write_text("[]")
        self.enterContext(patch.object(recover, "CACHE", folder / "cache"))
        self.enterContext(patch.object(recover, "ROOT", folder))
        self.enterContext(patch.object(archive_map, "DB", folder / "map.db"))
        self.enterContext(patch.object(recover.mirror, "INVENTORY", inventory))
        self.enterContext(patch.object(recover.mirror, "RESERVE", 0))
        return folder / "recovery_state.txt"

    def _run_with_failing_fetch(self, records, *flags):
        fetched = []

        def fake_fetch(row, target, snapshot):
            fetched.append(row["btih"])
            raise ValueError("unusable capture")

        argv = [
            "recover_manifests.py",
            "--interval",
            "0",
            "--hosts",
            "annas-archive.pk",
            *flags,
        ]
        with (
            patch.object(recover.mirror, "releases", return_value=records),
            patch.object(recover.mirror, "prepare", return_value=set()),
            patch.object(recover.mirror, "fetch", side_effect=fake_fetch),
            patch.object(recover.shutil, "which", return_value="aria2c"),
            patch.object(sys, "argv", argv),
            redirect_stdout(io.StringIO()),
        ):
            recover.main()
        return fetched

    def test_unrecovered_release_is_recorded_and_skipped_next_run(self):
        state = self._state_env()
        h = "a" * 40
        records = {h: self._record(h)}
        self.assertEqual(self._run_with_failing_fetch(records), [h])
        self.assertEqual(state.read_text().splitlines(), [h])
        self.assertEqual(self._run_with_failing_fetch(records), [])

    def test_ignore_state_fetches_recorded_release_again(self):
        state = self._state_env()
        h = "a" * 40
        state.write_text(h + "\n")
        records = {h: self._record(h)}
        self.assertEqual(self._run_with_failing_fetch(records, "--ignore-state"), [h])


class MirrorHardeningTests(unittest.TestCase):
    def _setup(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        cache.mkdir()
        h = "a" * 40
        inventory = folder / "inventory.json"
        record = {
            "btih": h,
            "display_name": h + ".torrent",
            "group_name": "books",
            "obsolete": False,
            "is_metadata": False,
            "torrent_size": 10,
            "url": "https://annas-archive.gl/dyn/small_file/torrents/books/"
            + h
            + ".torrent",
        }
        inventory.write_text(json.dumps([record]))
        self.enterContext(patch.object(mirror, "CACHE", cache))
        self.enterContext(patch.object(archive_map, "DB", folder / "map.db"))
        self.enterContext(patch.object(mirror, "RESERVE", 0))
        self.enterContext(patch.object(mirror, "WORKERS", 1))
        self.enterContext(patch.object(mirror, "INTERVAL", 0))
        return cache, inventory, h

    def test_bad_cached_manifest_is_evicted_and_refetched_once(self):
        cache, inventory, h = self._setup()
        target = cache / (h + ".torrent")
        target.write_bytes(b"zero-filled")
        gets = []

        def fake_get(row, target):
            if not target.exists():
                target.write_bytes(b"fresh")
                gets.append(target)
            return target

        with (
            patch.object(mirror.shutil, "which", return_value="aria2c"),
            patch.object(mirror, "get", side_effect=fake_get),
            patch.object(
                mirror.archive_map,
                "add",
                side_effect=[ValueError("bad torrent"), 1],
            ) as add,
            redirect_stdout(io.StringIO()),
        ):
            mirror.run(inventory)
        self.assertEqual(add.call_count, 2)
        self.assertEqual(gets, [target])
        self.assertEqual(target.read_bytes(), b"fresh")

    def test_persistent_verification_failure_requeues_only_once(self):
        cache, inventory, h = self._setup()
        target = cache / (h + ".torrent")
        target.write_bytes(b"zero-filled")

        def fake_get(row, target):
            if not target.exists():
                target.write_bytes(b"fresh")
            return target

        with (
            patch.object(mirror.shutil, "which", return_value="aria2c"),
            patch.object(mirror, "get", side_effect=fake_get),
            patch.object(
                mirror.archive_map, "add", side_effect=ValueError("bad torrent")
            ) as add,
            redirect_stdout(io.StringIO()),
        ):
            mirror.run(inventory)
        self.assertEqual(add.call_count, 2)

    def test_sqlite_error_defers_without_requeue_or_outage_count(self):
        cache, inventory, h = self._setup()

        def fake_get(row, target):
            if not target.exists():
                target.write_bytes(b"fresh")
            return target

        with (
            patch.object(mirror.shutil, "which", return_value="aria2c"),
            patch.object(mirror, "get", side_effect=fake_get),
            patch.object(
                mirror.archive_map,
                "add",
                side_effect=sqlite3.OperationalError("database is locked"),
            ) as add,
            redirect_stdout(io.StringIO()),
        ):
            mirror.run(inventory)
        self.assertEqual(add.call_count, 1)
        with closing(sqlite3.connect(archive_map.DB)) as conn:
            until = conn.execute(
                "select until from backoff where key=?", (h,)
            ).fetchone()[0]
        self.assertGreater(until, time.time() + 250)


class BundleCacheRepairTests(unittest.TestCase):
    def test_stream_replaces_bad_cache_entry_from_verified_bundle_bytes(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = folder / "cache"
        cache.mkdir()
        db_path = folder / "map.db"
        inventory = folder / "inventory.json"
        inventory.write_text("[]")
        self.enterContext(patch.object(bundle, "CACHE", cache))
        self.enterContext(patch.object(archive_map, "DB", db_path))
        archive_map.build(inventory, [])
        h = "a" * 40
        data = b"bundle-torrent-bytes"
        (cache / (h + ".torrent")).write_bytes(b"corrupt")
        archive = folder / "bundle.tar.xz"
        with tarfile.open(archive, "w:xz") as tar:
            entry = tarfile.TarInfo("entry.torrent")
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))

        class Torrent:
            def info_hashes(self):
                return SimpleNamespace(v1=h)

            def num_files(self):
                return 1

            def files(self):
                return self

            def file_name(self, index):
                return "0123456789abcdef0123456789abcdef.pdf"

            def file_size(self, index):
                return 3

        record = {"display_name": "a.torrent", "group_name": "books", "url": ""}
        with archive.open("rb") as source, closing(
            sqlite3.connect(db_path, timeout=30)
        ) as db:
            result = bundle.stream(source, db, {h: record}, lambda raw: Torrent())
        self.assertEqual(result, dict(checked=1, added=1, paths=1, outside=0, errors=0))
        self.assertEqual((cache / (h + ".torrent")).read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
