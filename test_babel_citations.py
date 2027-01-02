from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent / "babel"))
import citations


class Citations(unittest.TestCase):
    def found(self, text):
        return [(author, title, year) for author, title, year in citations.cited_on(text)]

    def test_the_usual_forms_of_a_bibliography_are_read(self):
        for text, work in (
                ("Raman, Priya. Lanterns of the Coast: A History. Translated by Tom Pike. New York: Harbour Press, 1987.", ("Raman, Priya", "Lanterns of the Coast: A History", 1987)),
                ("Raman, P. J. Night Lamps. London: Harbour Press, 1987.", ("Raman, P. J", "Night Lamps", 1987)),
                ("Raman, Priya J. Night Lamps. London: Harbour Press, 1987.", ("Raman, Priya J", "Night Lamps", 1987)),
                ("Raman, P. (1987) Lanterns of the Coast, London: Harbour Press.", ("Raman, P", "Lanterns of the Coast", 1987)),
                ("Raman, P. and Pike, T. (1987). Objects, Lamps, and Truth. New Haven, CT: Harbour Press.", ("Raman, P", "Objects, Lamps, and Truth", 1987)),
                ("12 See Priya Raman, Lanterns of the Coast, 2nd edn (London: Harbour Press, 1987), p. 15.", ("Priya Raman", "Lanterns of the Coast", 1987)),
                ("13 Priya de la Raman and Tom Pike, Lanterns (Harbour Press, 1987).", ("Priya de la Raman", "Lanterns", 1987)),
                ("김하늘 지음, 『등불의 역사』, 항구, 1987", ("김하늘", "등불의 역사", 1987)),
                ("陈光：《灯笼史》，港口出版社，1987年", ("陈光", "灯笼史", 1987))):
            with self.subTest(text=text):
                self.assertEqual(self.found(text), [work])

    def test_a_dash_stands_for_the_author_above(self):
        found = self.found("Raman, Priya. Lanterns of the Coast. London: Harbour Press, 1987. ———. The Night Ferry. London: Harbour Press, 1991.")
        self.assertEqual(found, [("Raman, Priya", "Lanterns of the Coast", 1987), ("Raman, Priya", "The Night Ferry", 1991)])

    def test_articles_and_notes_are_no_books(self):
        for text in (
                "Raman, Priya. “Lanterns at Sea.” Journal of Lamps 12 (1987): 3–20.", "14 Priya Raman, ‘Lanterns at Sea’, Lamps, 1987.", "Ibid., 15 (London: Harbour Press, 1987).", "The Harbour Report, Names and Posts, August 2007-September 2008.",
                "The fleet sailed in 1987, and in 1988 (Spring, 1988) it came back.", "Priya Raman, Lanterns (Autumn 12, 1987)"):
            with self.subTest(text=text):
                self.assertEqual(self.found(text), [])

    def test_a_work_is_told_once_with_the_pages_that_name_its_author(self):
        pages = ["Raman writes about lamps.", "Nobody is here.", "Here Raman returns.", "Raman, P. (1987) Lanterns, London: Harbour Press.", "1 Priya Raman, Lanterns: A History (London: Harbour Press, 1987)."]
        [one] = citations.cited(pages)
        self.assertEqual((one.author, one.title, one.year, one.pages), ("Priya Raman", "Lanterns: A History", 1987, 4))

    def test_odd_text_does_not_take_long(self):
        started = time.monotonic()
        for odd in ("Aa-", "Aa, ", "A. ", "— ", "Aa Bb, Cc (", "de la van ", "Aa, Bb. Cc ", "中文, ", "1999 "):
            citations.cited([(odd * 3600)[:3600] + " 1999"] * 3)
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
