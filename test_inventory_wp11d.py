import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import federation
import inventory


class InventoryCachingTests(unittest.TestCase):
    def setUp(self):
        inventory._COUNT_CACHE.clear()
        inventory._SHARD_CACHE.clear()

    def _quiet_report_patches(self):
        return (
            patch.object(inventory.mirror_manifests, "status", return_value=None),
            patch.object(inventory, "progress", return_value=[]),
            patch.object(inventory.scimag, "status", return_value={"count": 0}),
            patch.object(inventory.aa_dois, "status", return_value={}),
        )

    def test_catalog_count_is_memoised_until_file_stamp_changes(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "books.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("create table books(id integer)")
            db.executemany("insert into books values(?)", [(1,), (2,)])
            db.commit()
        original_connect = inventory.sqlite3.connect
        p1, p2, p3, p4 = self._quiet_report_patches()
        with (
            p1,
            p2,
            p3,
            p4,
            patch.object(inventory.federation, "installed", return_value=["books"]),
            patch.object(inventory.federation, "DATABASES", {"books": path}),
            patch.object(inventory.native_aa, "databases", return_value=[]),
            patch.object(
                inventory.sqlite3, "connect", side_effect=original_connect
            ) as connect,
        ):
            self.assertEqual(inventory.report()["catalogs"], {"books": 2})
            self.assertEqual(inventory.report()["catalogs"], {"books": 2})
            self.assertEqual(connect.call_count, 1)
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertEqual(inventory.report()["catalogs"], {"books": 2})
            self.assertEqual(connect.call_count, 2)

    def test_native_shard_counts_are_memoised(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "native_aa.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("create table shards(name text, records integer)")
            db.executemany(
                "insert into shards values(?,?)", [("a", 3), ("b", 4)]
            )
            db.commit()
        original_connect = inventory.sqlite3.connect
        p1, p2, p3, p4 = self._quiet_report_patches()
        with (
            p1,
            p2,
            p3,
            p4,
            patch.object(inventory.federation, "installed", return_value=[]),
            patch.object(inventory.native_aa, "databases", return_value=[path]),
            patch.object(
                inventory.sqlite3, "connect", side_effect=original_connect
            ) as connect,
        ):
            self.assertEqual(inventory.report()["catalogs"], {"native": 7})
            self.assertEqual(inventory.report()["catalogs"], {"native": 7})
            self.assertEqual(connect.call_count, 1)

    def test_progress_reads_aa_sync_log_from_repository_root(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "aa_sync.log").write_text(
            "aarecords_journals__3.json.gz 120000 new records pending commit\n",
            encoding="utf8",
        )
        with patch.object(inventory, "ROOT", folder):
            self.assertEqual(
                inventory.progress(),
                [("aarecords_journals__3.json.gz", "importing", 120000)],
            )

    def test_zero_byte_catalog_is_not_installed(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        good = folder / "good.db"
        good.write_bytes(b"x")
        zero = folder / "zero.db"
        zero.write_bytes(b"")
        with patch.object(
            federation, "DATABASES", {"books": good, "libgen": zero}
        ):
            self.assertEqual(federation.installed(), ["books"])


if __name__ == "__main__":
    unittest.main()
