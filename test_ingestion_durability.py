import gzip
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import aa_sync
import fsutil
import native_aa as aa


class FsutilTests(unittest.TestCase):
    def test_fsync_path_flushes_open_file_descriptor(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ready.bin"
            path.write_bytes(b"ready")
            with patch.object(fsutil.os, "fsync") as sync:
                fsutil.fsync_path(path)
            sync.assert_called_once()
            self.assertIsInstance(sync.call_args.args[0], int)

    def test_replace_with_retry_retries_transient_error(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source"
            target = Path(folder) / "target"
            source.write_bytes(b"x")
            with (
                patch.object(
                    fsutil.os,
                    "replace",
                    side_effect=[PermissionError("busy"), None],
                ) as replace,
                patch.object(fsutil.time, "sleep") as sleep,
            ):
                result = fsutil.replace_with_retry(source, target)
            self.assertEqual(result, target)
            self.assertEqual(replace.call_count, 2)
            sleep.assert_called_once()

    def test_cleanup_stale_temp_respects_prefix_and_age(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = root / ".swarmholler-build-old"
            old.mkdir()
            (old / "partial").write_bytes(b"x")
            fresh = root / ".swarmholler-build-fresh"
            fresh.mkdir()
            unrelated = root / "tmp-old"
            unrelated.mkdir()
            ancient = 1_000_000
            os.utime(old, (ancient, ancient))
            os.utime(unrelated, (ancient, ancient))
            self.assertEqual(fsutil.cleanup_stale_temp(root), 1)
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists())
            self.assertTrue(unrelated.exists())

    def test_manifest_lock_rejects_second_holder_and_releases(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mirror.lock"
            with fsutil.manifest_lock(path):
                with self.assertRaises(fsutil.ManifestLocked):
                    with fsutil.manifest_lock(path):
                        pass
            with fsutil.manifest_lock(path):
                pass

    def test_aa_sync_windows_lock_fallback_excludes_second_handle(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sync.lock"
            with path.open("a+") as first, path.open("a+") as second:
                aa_sync.lock_exclusive(first)
                with self.assertRaises(OSError):
                    aa_sync.lock_exclusive(second)


class NativeDurabilityTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(aa, "DB", self.folder / "test.db"))

    def _write_shard(self, index):
        record = {
            "_id": "md5:" + f"{index:032x}"[-32:],
            "_source": {
                "file_unified_data": {"title_best": f"Work {index}", "author_best": "A"}
            },
        }
        path = self.folder / f"aarecords__{index}.json.gz"
        path.write_bytes(gzip.compress((json.dumps(record) + "\n").encode()))
        return path

    def test_strict_database_glob_and_stale_build_cleanup(self):
        self.assertEqual(aa.import_shard(self._write_shard(0)), 1)
        backup = self.folder / "test.db.backup.db"
        backup.write_bytes(b"not a shard")
        (self.folder / ".swarmholler-build-old").mkdir()
        fresh = self.folder / ".swarmholler-build-fresh"
        fresh.mkdir()
        old = self.folder / ".swarmholler-build-old"
        os.utime(old, (1_000_000, 1_000_000))
        self.assertEqual(aa.import_shard(self._write_shard(1)), 1)
        names = [p.name for p in aa.databases()]
        self.assertNotIn(backup.name, names)
        self.assertEqual(
            names,
            ["test.db", "test.db.aarecords__1.json.gz.db"],
        )
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())

    def test_import_shard_fsyncs_before_publish(self):
        events = []
        real_fsync = fsutil.fsync_path
        real_publish = fsutil.publish

        def fsync(path):
            events.append(("fsync", Path(path).name))
            return real_fsync(path)

        def publish(source, target):
            events.append(("publish", Path(target).name))
            return real_publish(source, target)

        with (
            patch.object(fsutil, "fsync_path", side_effect=fsync),
            patch.object(fsutil, "publish", side_effect=publish),
        ):
            self.assertEqual(aa.import_shard(self._write_shard(2)), 1)
        self.assertEqual([kind for kind, _ in events], ["fsync", "publish"])


class AASyncTransferTests(unittest.TestCase):
    def _listing(self, path):
        return {1: (path.name, path.stat().st_size)}

    def test_full_size_file_without_ok_marker_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "shard.json.gz"
            path.write_bytes(gzip.compress(b"{}"))
            listing = self._listing(path)
            with (
                patch.object(
                    aa_sync.subprocess,
                    "Popen",
                    side_effect=RuntimeError("aria2c started"),
                ),
                patch.object(aa_sync.shutil, "disk_usage") as usage,
            ):
                usage.return_value.free = 10**15
                with self.assertRaisesRegex(RuntimeError, "aria2c started"):
                    aa_sync._transfer(root, [1], listing, 0)
            marker = path.with_name(path.name + ".ok")
            marker.write_text("ok\n", encoding="ascii")
            self.assertEqual(aa_sync._transfer(root, [1], listing, 0), [path])

    def test_truncated_gzip_is_renamed_aside(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "shard.json.gz"
            path.write_bytes(b"not-a-gzip-stream")
            listing = self._listing(path)

            class Finished:
                args = ["aria2c"]

                def poll(self):
                    return 0

            with (
                patch.object(aa_sync.subprocess, "Popen", return_value=Finished()),
                patch.object(aa_sync.shutil, "disk_usage") as usage,
            ):
                usage.return_value.free = 10**15
                with self.assertRaisesRegex(ValueError, "Unreadable gzip shard"):
                    aa_sync._transfer(root, [1], listing, 0)
            bad = path.with_name(path.name + ".bad")
            self.assertTrue(bad.is_file())
            self.assertEqual(bad.read_bytes(), b"not-a-gzip-stream")
            self.assertFalse(path.exists())
            self.assertFalse(path.with_name(path.name + ".ok").exists())


class AASyncPendingTests(unittest.TestCase):
    def test_pending_import_exception_is_reported_when_next_transfer_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            listing = {
                136: ("aarecords_journals__0.json.gz", 1),
                142: ("aarecords_journals__1.json.gz", 1),
            }
            failed = SimpleNamespace()
            error = sqlite3.OperationalError("import broke")
            failed.result = lambda: (_ for _ in ()).throw(error)
            failed.done = lambda: True
            worker = SimpleNamespace(submit=lambda fn, path: failed)
            transfers = iter([(Path("first.gz"),), OSError("download broke")])

            def transfer(*args):
                value = next(transfers)
                if isinstance(value, BaseException):
                    raise value
                return value

            stderr = io.StringIO()
            with (
                patch.object(aa_sync, "DATA", data),
                patch.object(aa_sync, "bootstrap", return_value=listing),
                patch.object(aa_sync, "imported", return_value={}),
                patch.object(aa_sync, "transfer", side_effect=transfer),
                patch.object(aa_sync.shutil, "disk_usage") as usage,
                redirect_stderr(stderr),
            ):
                usage.return_value.free = 10**15
                with self.assertRaisesRegex(OSError, "download broke"):
                    aa_sync.process("journals", 2, worker)
            self.assertIn("Pending import failed: import broke", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
