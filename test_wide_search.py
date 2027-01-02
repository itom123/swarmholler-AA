from __future__ import annotations

import threading
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import wide_search as wide

PLACES = {"a" * 40: 12, "b" * 40: 2, "c" * 40: 0}


def row(title, author="", year="2001", md5=None, **more):
    return {"title": title, "author": author, "year": year, "lang": "en", "format": "pdf", "filesize": 9_000_000, "content_type": "book_nonfiction", "md5": md5 or wide.functools.reduce(lambda whole, sign: (whole * 131 + ord(sign)) % 16**32, title + author + year + str(more), 7).__format__("032x"), **more}


class Catalogues(unittest.TestCase):
    def setUp(self):
        self.rows, self.copies, self.place, self.size, self.asked = [], None, "a" * 40, 9_000_000, []
        self.seen_at = datetime.now(timezone.utc)
        native = types.SimpleNamespace(search=self.search, search_digests=lambda _digests: {})
        for target, name, value in (
                (wide.fed, "installed", lambda: {"native": None}), (wide, "import_module", lambda _name: native), (wide.fed, "sources", self.sources),
                (wide.archive_map, "release_meta", self.release), (wide, "manifest_here", lambda _way: "a list of files"), (wide.retrieval, "select", lambda _path, way: ("0", self.size_of(way), 1))):
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch.dict("sys.modules", {"native_aa": native}))
        wide._clear_sizes.clear()

    def search(self, words, title, author, offset, limit):
        self.asked.append((words, title, author))
        wanted = wide.words_in(" ".join((words, title, author)))
        return [one for one in self.rows if all(word.rstrip("*") in wide.plain(f"{one['title']} {one['author']}") for word in wanted)]

    def sources(self, _search, md5, native_cache=None):
        return [{"source_id": f"md5:{md5}", "md5": md5, "btih": self.place, "name": "a-made-up-name.pdf", "size": self.size}] if self.place else []

    def release(self, place):
        return {"seeders": PLACES[place], "stats_scraped_at": self.seen_at.replace(tzinfo=None).isoformat(timespec="seconds")} if place in PLACES else None

    def size_of(self, _way):
        if self.size is None:
            raise ValueError("no unique name")
        return self.size

    def wide(self, *words, **more):
        return wide.wide(self.search, (lambda _words: self.copies) if self.copies is not None else None, wide.asked_from({"words": list(words), **more}))

    def titles(self, *words, **more):
        return [work["title"] for work in self.wide(*words, **more)["works"]]


class Works(Catalogues):
    def test_copies_of_one_work_are_one_and_volumes_stay_apart(self):
        self.rows = [
            row("The Lantern Coast: A History", "Ada Verrell"), row("The Lantern Coast", "Verrell, Ada", "2004"), row("The Lantern Coast (2nd edition)", "Ada Verrell", "2010"), row("The Lantern Coast", "Tom Pike"),
            row("The Lantern Coast, vol. 2", "Ada Verrell"), row("The Lantern Coast. Volume I", "Ada Verrell")]
        works = self.wide("lantern coast")["works"]
        self.assertEqual(sorted((work["author"], work["copies"]) for work in works), [("Ada Verrell", 1), ("Ada Verrell", 1), ("Ada Verrell", 3), ("Tom Pike", 1)])

    def test_a_translation_is_another_work(self):
        self.rows = [row("Lantern Coast", "Ada Verrell"), row("Lantern Coast", "Ada Verrell", "2009", lang="de")]
        self.assertEqual(len(self.titles("lantern coast")), 2)

    def test_a_copy_that_begins_with_the_author_joins_the_others(self):
        self.rows = [row("The Lantern Coast", "Ada Verrell"), row("The Lantern Coast", "Ada Verrell", "2005"), row("Ada Verrell - The Lantern Coast", "Ada Verrell", "2011"), row("Ada Verrell The Lantern Coast 2012", "Ada Verrell", "2012")]
        [work] = self.wide("lantern coast")["works"]
        self.assertEqual((work["title"], work["copies"]), ("The Lantern Coast", 4))

    def test_a_companion_is_a_work_of_its_own(self):
        self.rows = [
            row("The Lantern Coast", "Ada Verrell"), row("The Lantern Coast", "Ada Verrell", "2005"), row("The Lantern Coast : a documentary collection", "Ada Verrell"),
            row("The Lantern Coast: Student's Workbook", "Ada Verrell"), row("The Lantern Coast. Study Guide", "Ada Verrell")]
        self.assertEqual(sorted(work["copies"] for work in self.wide("lantern coast")["works"]), [1, 1, 1, 2])

    def test_a_catalogue_that_names_the_author_twice_is_read_once(self):
        self.rows = [row("The Lantern Coast", "Verrell, Ada Verrell")]
        self.assertEqual(self.wide("lantern coast")["works"][0]["author"], "Ada Verrell")
        self.assertEqual([wide.said_once(name) for name in ("Verrell, Ada", "Verrell, Ada; Pike, Tom", "Ada Verrell", "Verrell, Verrell", "")], ["Verrell, Ada", "Verrell, Ada; Pike, Tom", "Ada Verrell", "Verrell, Verrell", ""])

    def test_a_work_that_fits_several_wordings_comes_first_and_companions_last(self):
        self.rows = [row("Solutions manual for lantern coast engineering", "A"), row("Lantern making for everybody", "B"), row("Lantern coast engineering and harbour light", "C"), row("Harbour light", "D")]
        found = self.wide("lantern coast", "harbour light")["works"]
        self.assertEqual((found[0]["author"], found[-1]["author"]), ("C", "A"))
        self.assertEqual(found[0]["found_by"], ["lantern coast", "harbour light"])

    def test_language_and_years_that_were_asked_for_come_first(self):
        self.rows = [row("Lantern art", "One", "1950"), row("Lantern art", "Two", "1985"), row("Lantern art", "Three", "1950", lang="ko")]
        self.assertEqual([work["author"] for work in self.wide("lantern art", from_year=1980)["works"]][0], "Two")
        self.assertEqual([work["author"] for work in self.wide("lantern art", languages=["Korean"])["works"]][0], "Three")

    def test_korean_words_without_a_space_are_cut(self):
        self.rows = [row("한국 미술 이야기", "김하나", lang="ko")]
        self.assertEqual(self.titles("한국미술"), ["한국 미술 이야기"])

    def test_an_article_is_shown_only_to_who_asks_for_articles(self):
        self.rows = [row("Lantern art", "One", content_type="journal_article", doi="10.5555/lantern"), row("Lantern art of the coast", "Two")]
        self.assertEqual([work["author"] for work in self.wide("lantern art")["works"]], ["Two"])
        self.assertEqual(self.wide("lantern art", kind="article")["works"][0]["author"], "One")

    def test_rows_of_another_index_join_the_works(self):
        self.rows = [row("Lantern art", "One")]
        more = [{"title": "Lantern art of the North", "author": "Two", "md5": "9" * 32, "format": "epub", "secret": "x"}, {"title": "No sign"}, "text"]
        found = self.wide("lantern art", more=more)["works"]
        self.assertEqual([work["author"] for work in found], ["One", "Two"])
        self.assertNotIn("secret", str(found))

    def test_a_request_needs_words(self):
        for said in ({}, {"words": []}, {"words": ["  ", "!!"]}, {"words": "text"}):
            self.assertRaises(ValueError, wide.asked_from, said)
        asked = wide.asked_from({"words": [f"word {number}" for number in range(20)], "limit": 999, "from_year": "1980", "languages": ["EN-gb", "Korean", None]})
        self.assertEqual((len(asked.wordings), asked.limit, asked.from_year, asked.languages), (wide.MOST_WORDINGS, wide.MOST_WORKS, 0, ("en", "ko")))


class Silence(Catalogues):
    def test_a_broken_or_slow_catalogue_does_not_stop_the_others(self):
        self.rows, slow = [row("Lantern art", "One")], threading.Event()
        self.addCleanup(slow.set)
        for copies in (lambda _words: 1 / 0, lambda _words: slow.wait(20)):
            with patch.object(wide, "SEARCH_SECONDS", 0.2):
                found = wide.wide(self.search, copies, wide.asked_from({"words": ["lantern art"]}))
            self.assertEqual((found["silent"], [work["author"] for work in found["works"]]), (["copies"], ["One"]))

    def test_only_some_search_at_once(self):
        with patch.object(wide, "_places", threading.BoundedSemaphore(1)), patch.object(wide, "WAIT_SECONDS", 0.05):
            wide._places.acquire()
            self.assertRaises(wide.Busy, self.wide, "lantern")
            wide._places.release()
            self.wide("lantern")
            self.wide("lantern")


class States(Catalogues):
    def setUp(self):
        super().setUp()
        self.rows = [row("Lantern art", "One", md5="1" * 32)]

    def state(self, **more):
        wide._clear_sizes.clear()
        [work] = self.wide("lantern art", **more)["works"]
        return work["state"], work["reason"]

    def test_a_clear_file_with_enough_seeds_is_ready(self):
        self.assertEqual(self.state(), ("ready", ""))
        [edition] = self.wide("lantern art")["works"][0]["editions"]
        self.assertEqual(edition["way"], {"mode": "file", "md5": "1" * 32, "id": f"md5:{'1' * 32}", "name": "a-made-up-name.pdf"})

    def test_few_seeds_are_uncertain_and_none_is_not_available(self):
        self.place = "b" * 40
        self.assertEqual(self.state(), ("uncertain", "few_seeds"))
        self.place = "c" * 40
        self.assertEqual(self.state(), ("not_available", "no_seeds"))
        self.place = None
        self.assertEqual(self.state(), ("not_available", "no_way"))

    def test_old_counts_of_seeds_count_less(self):
        self.seen_at = datetime.now(timezone.utc) - timedelta(days=30)
        self.assertEqual(self.state(), ("ready", ""))
        with patch.dict(PLACES, {"a" * 40: 7}):
            self.assertEqual(self.state(), ("uncertain", "few_seeds"))

    def test_a_small_book_in_a_large_package_is_uncertain(self):
        self.size = 639 * 1024 ** 2
        self.assertEqual(self.state(), ("uncertain", "package"))

    def test_a_file_that_is_not_clear_is_not_available(self):
        self.size = None
        self.assertEqual(self.state(), ("not_available", "not_clear"))

    def test_a_kind_of_file_that_the_reader_cannot_open_is_not_available(self):
        self.rows = [row("Lantern art", "One", format="zip")]
        self.assertEqual(self.state(), ("not_available", "format"))

    def test_a_paper_with_a_doi_can_be_asked_for_at_its_publisher(self):
        self.place, self.rows = None, [row("Lantern art", "One", doi="10.5555/lantern", content_type="journal_article")]
        self.assertEqual(self.state(kind="article"), ("uncertain", "open_paper"))

    def test_what_copies_has_is_ready(self):
        self.place, self.copies = None, [{"source": "manycopies", "kind": "book", "key": "libgenrs:nonfiction:7", "title": "Lantern art", "author": "One", "year": "1999", "lang": "en", "format": "epub", "bytes": 400_000}]
        self.assertEqual(self.state(), ("ready", ""))
        [work] = self.wide("lantern art")["works"]
        self.assertEqual((work["editions"][0]["way"], len(work["editions"])), ({"mode": "manycopies", "kind": "book", "key": "libgenrs:nonfiction:7"}, 2))

    def test_a_ready_copy_comes_before_a_better_one_that_is_uncertain(self):
        self.rows = [row("Lantern art", "One", "2020", "1" * 32), row("Lantern art", "One", "1999", "2" * 32, format="epub")]
        places = {"1" * 32: "b" * 40, "2" * 32: "a" * 40}
        with patch.object(wide.fed, "sources", lambda _search, md5, native_cache=None: [{"source_id": f"md5:{md5}", "md5": md5, "btih": places[md5], "name": "a.pdf", "size": 9_000_000}]):
            [work] = self.wide("lantern art")["works"]
        self.assertEqual([(edition["year"], edition["state"]) for edition in work["editions"]], [(1999, "ready"), (2020, "uncertain")])

    def test_the_language_that_was_asked_for_decides_which_copy_is_first(self):
        self.rows = [row("Lantern art = Laternenkunst", "One", "2001", lang="en, de"), row("Lantern art", "One", "2003", lang="en")]
        [work] = self.wide("lantern art", languages=["de"])["works"]
        self.assertEqual(work["editions"][0]["language"], "de,en")

    def test_a_copy_without_a_year_goes_after_the_others(self):
        self.rows = [row("Lantern art", "One", "", "1" * 32), row("Lantern art", "One", "1962", "2" * 32), row("Lantern art", "One", "2001", "3" * 32, format="epub")]
        [work] = self.wide("lantern art")["works"]
        self.assertEqual([edition["year"] for edition in work["editions"]], [2001, 1962, None])

    def test_the_answers_keep_the_order_of_the_questions(self):
        gates = [threading.Event() for _ in range(4)]
        with wide.ThreadPoolExecutor(4) as pool:
            jobs = {pool.submit(lambda number=number: gates[number].wait(5) and number): str(number) for number in range(4)}
            for gate in reversed(gates):
                gate.set()
            self.assertEqual(wide.finished(jobs, 5)[0], [(str(number), number) for number in range(4)])


if __name__ == "__main__":
    unittest.main()
