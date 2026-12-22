"""Tests for "Did you mean …?" (spelling.py) on a small synthetic dictionary and result counts.

Frequencies are the real catalogue values observed on 22 Dec 2026 for the words involved; result
counts stand in for the FTS indexes. No catalogue database is touched.
"""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import spelling

FREQ = {
    "jan": 103571, "jane": 69789, "van": 277961, "jean": 191458, "man": 108141, "yan": 95509, "jun": 88474,
    "han": 86779, "jin": 85091, "juan": 79504, "auste": 10, "austen": 7695, "auster": 2727, "austin": 100000,
    "juste": 1735, "paul": 90000, "tolkein": 60, "tolkien": 9000, "harry": 50000, "poter": 30, "potter": 40000,
    "peter": 150000, "porter": 30000, "poster": 9000, "virginia": 28046, "wolf": 64860, "woolf": 5633,
    "wolfe": 15007, "karl": 60000, "marks": 9000, "mark": 200000, "marx": 30000, "machine": 80000,
    "learning": 120000, "lerning": 12, "war": 300000, "peace": 40000, "agatha": 32961, "christy": 6233,
    "christie": 38654, "christ": 11156, "fde": 40, "fae": 900,
}

HITS = {
    "jan auste": 1, "jan austen": 40, "jane austen": 5924, "van austen": 17, "jean austen": 18, "jan auster": 2,
    "paul auster": 800, "paul austen": 30, "paul austin": 600,
    "tolkein": 9, "tolkien": 8924,
    "harry poter": 9, "harry potter": 7778, "harry peter": 900, "harry porter": 120, "harry poster": 20,
    "virginia wolf": 109, "virginia woolf": 3684, "virginia wolfe": 60,
    "karl marks": 92, "karl mark": 736, "karl marx": 9000,
    "machine lerning": 1, "machine learning": 10000,
    "war and peace": 5000, "agatha christy": 1, "agatha christie": 10000, "agatha christ": 3,
    "fde": 50, "fae": 300,
}


def counter(q, title, author, cap):
    key = " ".join(x for x in (q, title, author) if x).lower()
    return min(HITS.get(key, 0), cap)


class SpellingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        path = Path(cls.tmp.name) / "suggest.db"
        db = sqlite3.connect(path)
        db.executescript("CREATE TABLE terms(term TEXT PRIMARY KEY, freq INTEGER NOT NULL) WITHOUT ROWID; CREATE TABLE deletes(del TEXT NOT NULL, term TEXT NOT NULL); CREATE INDEX deletes_del ON deletes(del);")
        db.executemany("INSERT INTO terms VALUES(?,?)", FREQ.items())
        db.executemany("INSERT INTO deletes VALUES(?,?)", [(d, t) for t, f in FREQ.items() if f >= spelling.SUGGESTABLE for d in spelling._deletes(t)])
        db.commit(); db.close()
        cls.saved = spelling.SUGGEST_DB
        spelling.SUGGEST_DB = path
        spelling._local.conn = None

    @classmethod
    def tearDownClass(cls):
        conn = getattr(spelling._local, "conn", None)
        if conn is not None:
            conn.close()
        spelling._local.conn = None
        spelling.SUGGEST_DB = cls.saved
        cls.tmp.cleanup()

    def text(self, q, title="", author=""):
        result = spelling.suggest(q, title, author, counter)
        return result["text"] if result else None

    def test_typos_are_fixed_with_the_users_casing(self):
        self.assertEqual(self.text("Tolkein"), "Tolkien")
        self.assertEqual(self.text("harry poter"), "harry potter")  # missed double letter beats "peter"
        self.assertEqual(self.text("machine lerning"), "machine learning")

    def test_a_real_word_rides_along_with_a_typo_fix(self):
        self.assertEqual(self.text("Jan Auste"), "Jane Austen")  # 40 -> 5924 results justifies Jan -> Jane

    def test_real_word_errors_by_association(self):
        self.assertEqual(self.text("virginia wolf"), "virginia woolf")
        self.assertEqual(self.text("agatha christy"), "agatha christie")

    def test_correct_searches_are_left_alone(self):
        for q in ("Jane Austen", "Paul Auster", "war and peace", "karl marks"):
            with self.subTest(q=q):
                self.assertIsNone(self.text(q))

    def test_acronyms_and_prefix_searches_are_left_alone(self):
        self.assertIsNone(self.text("FDE"))
        self.assertIsNone(self.text("Tolkein*"))

    def test_fields_keep_their_place(self):
        result = spelling.suggest("", "machine lerning", "", counter)
        self.assertEqual((result["q"], result["title"], result["author"]), ("", "machine learning", ""))

    def test_typo_costs(self):
        self.assertEqual(spelling.typo_cost("poter", "potter"), 0.5)
        self.assertEqual(spelling.typo_cost("jan", "jane"), 0.75)
        self.assertEqual(spelling.typo_cost("jan", "van"), 1.5)
        self.assertEqual(spelling.distance("intellectaul", "intellectual"), 1)
        self.assertTrue(spelling._plural_pair("marks", "mark"))
        self.assertEqual(spelling.normalize("Brontë"), "bronte")


if __name__ == "__main__":
    unittest.main()
