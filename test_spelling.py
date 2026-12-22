from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from symspellpy import SymSpell

import spelling

FREQ = {
    "jan": 103571, "jane": 69789, "van": 277961, "jean": 191458, "man": 108141, "yan": 95509, "jun": 88474,
    "han": 86779, "jin": 85091, "juan": 79504, "austen": 7695, "auster": 2727, "austin": 100000,
    "juste": 1735, "paul": 90000, "tolkein": 60, "tolkien": 9000, "harry": 50000, "poter": 30, "potter": 40000,
    "peter": 150000, "porter": 30000, "poster": 9000, "virginia": 28046, "wolf": 64860, "woolf": 5633,
    "wolfe": 15007, "karl": 60000, "marks": 9000, "mark": 200000, "marx": 30000, "machine": 80000,
    "learning": 120000, "war": 300000, "peace": 40000, "agatha": 32961, "christy": 6233,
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
        path = Path(cls.tmp.name) / "dictionary.txt"
        path.write_text("".join(f"{t} {c}\n" for t, c in sorted(FREQ.items(), key=lambda x: -x[1]) if c >= spelling.MIN_COUNT), encoding="utf-8")
        cls.symspell = spelling.load(path)

    @classmethod
    def tearDownClass(cls):
        spelling._state["symspell"] = None
        cls.tmp.cleanup()

    def text(self, q, title="", author=""):
        result = spelling.suggest(q, title, author, counter, self.symspell)
        return result["text"] if result else None

    def test_dictionary_is_loaded_by_symspellpy(self):
        self.assertIsInstance(self.symspell, SymSpell)
        self.assertEqual(self.symspell.words["jane"], 69789)

    def test_typos_are_fixed_with_the_users_casing(self):
        self.assertEqual(self.text("Tolkein"), "Tolkien")
        self.assertEqual(self.text("harry poter"), "harry potter")
        self.assertEqual(self.text("machine lerning"), "machine learning")

    def test_a_real_word_rides_along_with_a_typo_fix(self):
        self.assertEqual(self.text("Jan Auste"), "Jane Austen")

    def test_real_word_errors_by_association(self):
        self.assertEqual(self.text("virginia wolf"), "virginia woolf")
        self.assertEqual(self.text("agatha christy"), "agatha christie")

    def test_correct_searches_are_left_alone(self):
        for q in ("Jane Austen", "Paul Auster", "war and peace"):
            with self.subTest(q=q):
                self.assertIsNone(self.text(q))

    def test_plural_is_never_offered_but_the_intended_name_is(self):
        self.assertEqual(self.text("karl marks"), "karl marx")

    def test_acronyms_and_prefix_searches_are_left_alone(self):
        self.assertIsNone(self.text("FDE"))
        self.assertIsNone(self.text("Tolkein*"))

    def test_fields_keep_their_place(self):
        result = spelling.suggest("", "machine lerning", "", counter, self.symspell)
        self.assertEqual((result["q"], result["title"], result["author"]), ("", "machine learning", ""))

    def test_helpers(self):
        self.assertTrue(spelling._plural_pair("marks", "mark"))
        self.assertEqual(spelling.normalize("Brontë"), "bronte")


if __name__ == "__main__":
    unittest.main()
