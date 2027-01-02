import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import archive_map
import seed_counts
import sg_tunnel

NOW = datetime(2027, 1, 2, 6, 0, tzinfo=timezone.utc)
NAMES = [f"{number:040x}" for number in range(1, 5)]


class SeedCounts(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.path = folder / "map.db"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(archive_map.STATS_SCHEMA)
            db.executemany(
                "insert into release_stats(btih,display_name,seeders,embargo,stats_scraped_at) values(?,?,?,1,'2026-12-09T20:26:52')",
                [(name, f"release {at}", at) for at, name in enumerate(NAMES)],
            )

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {row[0]: row[1:] for row in db.execute(
                "select btih,seeders,completed,leechers,stats_scraped_at,display_name,embargo from release_stats")}

    def refresh(self, counts):
        def fetch(names, path, _timeout):
            self.asked = names
            path.write_text(json.dumps(counts))
        return seed_counts.refresh(self.path, fetch, NOW)

    def test_new_counts_replace_the_old_and_nothing_else(self):
        self.assertEqual(self.refresh({name: [9, 8, 7] for name in NAMES}), 4)
        self.assertEqual(self.asked, NAMES)
        self.assertEqual(self.rows()[NAMES[2]], (9, 8, 7, "2027-01-02T06:00:00", "release 2", 1))

    def test_a_tracker_that_lost_its_memory_changes_nothing(self):
        before = self.rows()
        for counts in ({}, {name: [0, 0, 0] for name in NAMES}):
            with self.subTest(counts), self.assertRaises(ValueError):
                self.refresh(counts)
        self.assertEqual(self.rows(), before)

    def test_strange_rows_are_left_out(self):
        counts = {NAMES[1]: [3, 0, 0], NAMES[2]: [-1, 0, 0], NAMES[3]: ["4", 0, 0], "f" * 40: [5, 5, 5]}
        self.assertEqual(self.refresh(counts), 1)
        self.assertEqual([self.rows()[name][0] for name in NAMES], [0, 3, 2, 3])

    def test_counts_are_due_after_a_week(self):
        self.assertTrue(seed_counts.is_due(self.path, NOW))
        self.refresh({name: [1, 1, 1] for name in NAMES})
        self.assertFalse(seed_counts.is_due(self.path, NOW + timedelta(days=6)))
        self.assertTrue(seed_counts.is_due(self.path, NOW + timedelta(days=7)))

    def test_without_an_index_nothing_is_due(self):
        self.assertFalse(seed_counts.is_due(self.path.with_name("none.db"), NOW))
        empty = self.path.with_name("empty.db")
        with closing(sqlite3.connect(empty)) as db, db:
            db.executescript(archive_map.STATS_SCHEMA)
        self.assertFalse(seed_counts.is_due(empty, NOW))

    def test_a_failure_waits_for_the_next_time(self):
        stop = threading.Event()
        calls = []

        def refresh():
            calls.append(1)
            if len(calls) == 2:
                stop.set()
            raise sg_tunnel.WorkerError("worker", "Unknown tunnel mode")

        with patch.object(seed_counts, "refresh", refresh), patch.object(seed_counts, "is_due", lambda: True), \
                patch.object(sg_tunnel, "enabled", lambda: True), self.assertLogs("swarmholler.seeds", "WARNING"):
            seed_counts.keep_fresh(stop, 0, 0)
        self.assertEqual(len(calls), 2)

    def test_the_names_travel_as_bytes(self):
        with patch.object(sg_tunnel, "_run_request") as run:
            sg_tunnel.fetch_seeds(NAMES, "out", 60, host="somewhere")
        header, blob = run.call_args.args[:2]
        self.assertEqual((header["mode"], header["count"]), ("seeds", 4))
        self.assertEqual(blob, b"".join(bytes.fromhex(name) for name in NAMES))


if __name__ == "__main__":
    unittest.main()
