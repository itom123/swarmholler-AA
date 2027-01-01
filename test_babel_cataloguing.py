from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-cataloguing-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_CONGRESS_URL"] = "http://127.0.0.1:9"
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import catalogue  # noqa: E402
import details  # noqa: E402
import imprint  # noqa: E402
import ocr_engine  # noqa: E402
import ocr_queue  # noqa: E402
import page_range  # noqa: E402
import scholarly_lookup  # noqa: E402
import server  # noqa: E402

server.init_db()
os.environ["BABEL_LLM_API_KEY"] = ""
import worker  # noqa: E402

os.environ["BABEL_LLM_API_KEY"] = ""

IMPRINT = "First published 1968 by Invented Press Ltd\n© Ada Writer 1968\nAll rights reserved\nISBN 978-0-306-40615-7\nPrinted in Great Britain"


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, {"BABEL_BOX_SETS": "0"}))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def answer(**changes):
    fields = {
        "schema_version": "1.0", "detected_kind": "book", "title": "The Made-Up Garden", "subtitle": None, "authors": ["Ada Writer"], "language": "en",
        "year": 1968, "publisher": "Invented Press", "isbn": "9780306406157", "journal_name": None, "issn": None, "volume": None, "issue": None,
        "pages": None, "doi": None, "abstract": None, "description": None, "keywords": [], "subjects": [], "warnings": [],
        "confidence": {"kind": 0.95, "title": 0.95, "authors": 0.9, "language": 0.9, "year": 0.9, "identifiers": 0.9, "subjects": 0.8},
    }
    return {**fields, **changes}


def edition(year=1968, publisher="Invented Press", isbn="9780306406157", title="The Made-Up Garden", authors=("Ada Writer",), source="open library"):
    return catalogue.record(source, title, None, authors, year, publisher, isbn)


class ImprintTests(unittest.TestCase):
    def test_the_imprint_is_found_at_the_front_or_at_the_back(self):
        story = "It was a quiet morning in the garden. " * 40
        self.assertEqual(imprint.imprint(["The Made-Up Garden", IMPRINT, story]), IMPRINT)
        self.assertEqual(imprint.imprint(["The Made-Up Garden", story, story, IMPRINT]), IMPRINT)
        self.assertEqual(imprint.imprint(["The Made-Up Garden", story]), "")

    def test_a_chinese_imprint_is_found(self):
        page = "图书在版编目（CIP）数据\n虚构的花园\n虚构出版社出版发行\n1998年第1版\n定价：20元"
        self.assertEqual(imprint.imprint(["虚构的花园", page]), page)

    def test_the_back_pages_are_read_only_when_the_front_has_no_imprint(self):
        engine = ocr_engine.Engine(Path(_TMP) / "none")
        for front, wanted in ((IMPRINT, 2), ("Only a title", 4)):
            seen = []

            def render(command, **options):
                for number in (1, 2, 299, 300):
                    (Path(command[5]) / f"page-{number:06d}.png").write_bytes(str(number).encode())

            def page(image):
                seen.append(image)
                return front if image == b"2" else "words"

            with mock.patch.object(engine, "start"), mock.patch.object(ocr_engine.subprocess, "run", render), mock.patch.object(engine, "read_page", page):
                text = engine.read(Path("book.pdf"))
            self.assertEqual((len(seen), text.count("\f")), (wanted, wanted - 1))


class AuthorityTests(unittest.TestCase):
    def check(self, payload, text=IMPRINT, own=IMPRINT):
        return catalogue.check_against_book(payload, text, own)

    def test_printed_details_stay(self):
        fixed = self.check(answer())
        self.assertEqual((fixed["year"], fixed["isbn"]), (1968, "9780306406157"))

    def test_a_year_that_is_not_in_the_book_is_removed(self):
        self.assertIsNone(self.check(answer(year=1975))["year"])
        self.assertEqual(self.check(answer(year=1968), "Copyright MCMLXVIII")["year"], 1968)

    def test_the_end_of_a_period_is_no_year_of_publication(self):
        weak = {**answer()["confidence"], "year": 0.6}
        for text, confidence, wanted in (
            ("Complete Works 1929–1934", weak, None), ("Complete Works 1929-34, first published 1934", weak, 1934), ("Copyright © 2010–1934 A. Writer", weak, 1934), ("Complete Works 1929–1934", answer()["confidence"], 1934),
        ):
            with self.subTest(text=text, sure=confidence["year"]):
                self.assertEqual(catalogue.check_against_book(answer(year=1934, confidence=confidence), text, "")["year"], wanted)

    def test_a_misread_isbn_is_replaced_by_the_printed_one(self):
        self.assertEqual(self.check(answer(isbn="9780306406158"))["isbn"], "9780306406157")

    def test_other_numbers_are_no_isbn(self):
        for text, wanted in (
            ("Phone & Fax: 7 18-963-2603 www.example.org", []), ("Max Bill 90 1936-1937 Plan", []), ("III. Title. 2002017387 CIP", []), ("in China, 1951-1965 46 2.10 The", []), ("P99.B287B 1985 410 84-16821", []),
            ("http://apps.example.int/bitstream/10665/ 70914/1/9780306406157_eng.pdf", []), ("Information on this title: www.example.org/9780306406157", ["9780306406157"]), ("0-306-40615-2 Jacket", ["0306406152"]),
            ("SBN 306-40615-2 ISBN 0306406152", ["0306406152"]), ("ISBN-10: 0306406152", ["0306406152"]), ("International Standard Book Number-13: 978-0-306-40615-7", ["9780306406157"]), ("0 306 40615 2 £14.95", ["0306406152"]),
        ):
            with self.subTest(text):
                self.assertEqual(catalogue.printed_isbns(text), wanted)

    def test_the_imprint_decides_between_two_printed_numbers(self):
        text = f"9781861978769-text1.qxd\n{IMPRINT}"
        self.assertEqual(catalogue.check_against_book(answer(isbn="9781861978769"), text, IMPRINT)["isbn"], "9780306406157")

    def test_an_isbn_from_an_advertisement_is_not_used(self):
        advertisement = "Also available: One ISBN 0-306-40615-2. Two ISBN 0-8044-2957-X."
        self.assertIsNone(self.check(answer(isbn=None), advertisement, "")["isbn"])


class CompletionTests(unittest.TestCase):
    def complete(self, payload, by_isbn=(), by_title=()):
        with mock.patch.object(catalogue, "by_isbn", return_value=list(by_isbn)) as one, mock.patch.object(catalogue, "by_title", return_value=list(by_title)) as two:
            fixed, sources = catalogue.complete(payload)
        return fixed, sources, (one.called, two.called)

    def named(self, payload, filename, by_isbn=(), by_title=()):
        with mock.patch.object(catalogue, "by_isbn", return_value=list(by_isbn)), mock.patch.object(catalogue, "by_title", return_value=list(by_title)):
            return catalogue.complete(payload, filename=filename)

    def test_the_isbn_of_the_printed_edition_is_found(self):
        editions = [edition(1999, "Reprint House", "9780306406164"), edition(1988, "Invented Press", "0306406152"), edition(1988, "Invented Press Ltd", "9780306406157")]
        fixed, sources = self.named(answer(year=1988, isbn=None), "", by_title=editions)
        self.assertEqual((fixed["isbn"], sources), ("9780306406157", {"isbn": "open library"}))
        self.assertIsNone(self.named(answer(year=1977, isbn=None), "", by_title=editions)[0]["isbn"])
        self.assertIsNone(self.named(answer(year=1950, isbn=None), "", by_title=[edition(1950)])[0]["isbn"])

    def test_the_year_in_a_file_name_chooses_the_edition(self):
        editions = [edition(1988, "Invented Press"), edition(1999, "Reprint House", "9780306406164")]
        blank = answer(year=None, publisher=None, isbn=None)
        fixed, _ = self.named(blank, "Writer - Garden -- 1999 -- Reprint House.pdf", by_title=editions)
        self.assertEqual((fixed["year"], fixed["publisher"], fixed["isbn"]), (1999, "Reprint House", "9780306406164"))
        for name in ("Writer - Garden (2003) Reprint House.pdf", "Writer - Garden -- 1999 -- Heraklion.pdf"):
            self.assertIsNone(self.named(blank, name, by_title=editions)[0]["publisher"])
        self.assertEqual(self.named(answer(year=None, isbn=None), "Garden 1988.pdf", by_title=editions)[0]["year"], 1988)
        self.assertEqual(self.named(answer(isbn=None), "Garden 1999.pdf", by_title=editions)[0]["year"], 1968)

    def test_an_isbn_in_a_file_name_counts_only_for_the_same_work(self):
        blank = answer(year=None, publisher=None, isbn=None)
        fixed, sources = self.named(blank, "Garden -- 9780306406157 -- x.pdf", by_isbn=[edition(1988)])
        self.assertEqual((fixed["isbn"], fixed["year"], sources["isbn"]), ("9780306406157", 1988, "file name"))
        self.assertIsNone(self.named(blank, "Garden -- 9780306406157.pdf", by_isbn=[edition(title="Unrelated Handbook of Plumbing")])[0]["isbn"])

    def test_the_author_of_another_book_with_the_same_title_is_not_used(self):
        catalogue_of_a_show = answer(authors=[], year=2024, publisher="Raven House")
        self.assertEqual(self.named(catalogue_of_a_show, "", by_title=[edition(1959, "Invented Press")])[0]["authors"], [])
        self.assertEqual(self.named(catalogue_of_a_show, "", by_title=[edition(2024, "Raven House")])[0]["authors"], ["Ada Writer"])

    def test_a_complete_book_is_not_looked_up(self):
        fixed, sources, called = self.complete(answer())
        self.assertEqual((fixed, sources, called), (answer(), {}, (False, False)))

    def test_the_isbn_finds_what_the_book_does_not_say(self):
        fixed, sources, _ = self.complete(answer(year=None, publisher=None), by_isbn=[edition()])
        self.assertEqual((fixed["year"], fixed["publisher"], sources), (1968, "Invented Press", {"year": "open library", "publisher": "open library"}))

    def test_the_internet_never_replaces_the_book(self):
        fixed, _, _ = self.complete(answer(publisher=None), by_isbn=[edition(authors=("Someone Else",))])
        self.assertEqual((fixed["year"], fixed["authors"], fixed["publisher"]), (1968, ["Ada Writer"], "Invented Press"))

    def test_a_book_from_before_the_isbn_does_not_take_the_number_of_a_book_that_it_cites(self):
        old = answer(year=1889)
        for records, wanted in (([edition(title="Another Thing Entirely")], None), ([], None), ([edition(year=1999)], "9780306406157")):
            with self.subTest(wanted=wanted, records=len(records)), mock.patch.object(catalogue, "by_isbn", return_value=records), mock.patch.object(catalogue, "by_title", return_value=[]):
                self.assertEqual(catalogue.complete(old)[0]["isbn"], wanted)
        with mock.patch.object(catalogue, "by_isbn", side_effect=catalogue.Unreachable("x")):
            self.assertEqual(catalogue.complete(old)[0]["isbn"], "9780306406157")

    def test_an_isbn_that_belongs_to_another_book_is_ignored(self):
        fixed, sources, _ = self.complete(answer(year=None), by_isbn=[edition(title="Unrelated Handbook of Plumbing")])
        self.assertEqual((fixed["year"], sources), (None, {}))

    def test_only_the_same_edition_supplies_edition_details(self):
        editions = [edition(1968, "Invented Press"), edition(1968, "Invented Press", source="crossref"), edition(1999, "Reprint House")]
        fixed, _, _ = self.complete(answer(year=None, isbn=None), by_title=editions)
        self.assertEqual(fixed["year"], 1968)

    def test_without_an_isbn_two_catalogues_must_agree(self):
        fixed, sources, _ = self.complete(answer(year=None, isbn=None), by_title=[edition(), edition()])
        self.assertEqual((fixed["year"], sources), (None, {}))

    def test_an_isbn_record_that_contradicts_the_book_is_ignored(self):
        fixed, sources, _ = self.complete(answer(publisher=None), by_isbn=[edition(year=1999, publisher="Reprint House")])
        self.assertEqual((fixed["publisher"], sources), (None, {}))

    def test_catalogues_that_disagree_about_an_isbn_leave_the_gap(self):
        fixed, sources, _ = self.complete(answer(publisher=None), by_isbn=[edition(), edition(publisher="Reprint House", source="crossref")])
        self.assertEqual((fixed["publisher"], sources), (None, {}))

    def test_editions_that_disagree_leave_the_gap(self):
        fixed, sources, _ = self.complete(answer(year=None, publisher=None, isbn=None), by_title=[edition(1968), edition(1999, "Reprint House")])
        self.assertEqual((fixed["year"], fixed["publisher"], fixed["isbn"], sources), (None, None, None, {}))

    def test_a_namesake_by_another_author_is_not_used(self):
        fixed, _, _ = self.complete(answer(year=None, isbn=None), by_title=[edition(authors=("Bob Other",))])
        self.assertIsNone(fixed["year"])

    CONGRESS = """<r xmlns:m="http://www.loc.gov/mods/v3">%s</r>"""
    BOOK = """<m:mods><m:titleInfo><m:nonSort>The </m:nonSort><m:title>made-up garden</m:title></m:titleInfo><m:name><m:namePart>Writer, Ada.</m:namePart><m:role>author</m:role></m:name>
        <m:originInfo><m:publisher>Invented Press</m:publisher><m:dateIssued>c%s</m:dateIssued></m:originInfo><m:identifier type="isbn">0306406152 (alk. paper)</m:identifier></m:mods>"""

    def test_the_library_of_congress_gives_the_isbn_that_others_lack(self):
        said = mock.Mock(status_code=200, content=(self.CONGRESS % (self.BOOK % 1988)).encode())
        with mock.patch.object(catalogue.httpx, "get", return_value=said) as get:
            found, = catalogue.congress("The Made-Up Garden: A Story", ["Ada Writer"])
            self.assertEqual((found["title"], found["authors"], found["year"], found["publisher"], found["isbn"]), ("The made-up garden", ["Writer, Ada."], 1988, "Invented Press", "0306406152"))
            self.assertIn('dc.creator="writer"', get.call_args.kwargs["params"]["query"])
            fixed, sources = self.named(answer(year=1988, isbn=None), "")
            self.assertEqual((fixed["isbn"], sources), ("0306406152", {"isbn": "library of congress"}))
            self.assertIsNone(self.named(answer(year=1995, isbn=None), "")[0]["isbn"])
        for broken in (mock.Mock(status_code=500), mock.Mock(status_code=200, content=b"<no")):
            with mock.patch.object(catalogue.httpx, "get", return_value=broken):
                self.assertEqual(catalogue.congress("The Made-Up Garden", []), [])

    def test_a_record_with_a_later_year_is_a_later_edition(self):
        dates = "<m:dateIssued>c1969</m:dateIssued><m:dateIssued>1988</m:dateIssued>"
        said = mock.Mock(status_code=200, content=(self.CONGRESS % (self.BOOK % 1969).replace("<m:dateIssued>c1969</m:dateIssued>", dates)).encode())
        with mock.patch.object(catalogue.httpx, "get", return_value=said):
            self.assertEqual([entry["year"] for entry in catalogue.congress("The Made-Up Garden", ["Ada Writer"])], [1988])

    def test_a_volume_is_read_from_a_title(self):
        for title, wanted in (
            ("Selected Works, Volume II", {2}), ("The Garden, Part Two: 1894-1900", {2}), ("The Garden III: Autumn", {3}), ("Gardens 2: The Time of Trees", {2}), ("The Garden, Volumes II and III", {2}),
            ("The Garden", set()), ("Gardens, 1909-1953", set()), ("Part of the Garden", set()), ("Volume and Void", set()),
        ):
            with self.subTest(title):
                self.assertEqual(catalogue.volumes(title), wanted)

    def test_a_record_of_all_volumes_gives_no_isbn_for_one(self):
        entry = catalogue.record("library of congress", "The Made-Up Garden", None, ["Ada Writer"], 1988, "Invented Press", "0306406152")
        one = {"title": "The Made-Up Garden", "subtitle": "Volume II", "year": 1988, "publisher": "Invented Press"}
        self.assertIsNone(catalogue.isbn_of_edition(one, [entry]))
        self.assertEqual(catalogue.isbn_of_edition(one, [{**entry, "subtitle": "Volume Two"}]), ("0306406152", "library of congress"))
        self.assertEqual(catalogue.isbn_of_edition({**one, "subtitle": None}, [entry]), ("0306406152", "library of congress"))

    def test_a_volume_takes_its_own_isbn_and_not_the_number_of_the_set(self):
        for text in ("ISBN 0-306-40615-2 (Set)\nISBN 0-8044-2957-X (Volume IV)", "ISBN Collected Works: 0 306 40615 2\nISBN Volume 4: 0 8044 2957 X"):
            for title, wanted in (("The Garden, Volume IV", "080442957X"), ("The Garden, Volume V", "0306406152"), ("The Garden", "0306406152")):
                with self.subTest(title=title, text=text):
                    self.assertEqual(catalogue.check_against_book({"title": title, "isbn": "0306406152"}, text, text)["isbn"], wanted)

    def test_no_connection_changes_nothing(self):
        with mock.patch.object(catalogue, "PAUSES", (0, 0)), mock.patch.object(catalogue.httpx, "get", side_effect=catalogue.httpx.ConnectError("offline")) as get:
            with self.assertRaises(catalogue.Unreachable):
                catalogue.complete(answer(year=None), last_try=False)
            self.assertEqual(get.call_count, 2)
            fixed, sources = catalogue.complete(answer(year=None))
        self.assertEqual((fixed["title"], fixed["year"], sources), ("The Made-Up Garden", None, {}))

    def test_open_library_and_crossref_answers_are_understood(self):
        def reply(url, **params):
            if "openlibrary" in url:
                return {"ISBN:9780306406157": {"title": "The Made-Up Garden", "authors": [{"name": "Ada Writer"}], "publishers": [{"name": "Invented Press"}], "publish_date": "April 2, 1968"}}
            return {"message": {"items": [{"type": "book", "title": ["The Made-Up Garden"], "author": [{"given": "Ada", "family": "Writer"}], "publisher": "Invented Press", "issued": {"date-parts": [[1968, 4]]}},
                                          {"type": "journal-article", "title": ["The Made-Up Garden"]}]}}

        with mock.patch.object(catalogue, "ask", reply):
            records = catalogue.by_isbn("9780306406157")
        self.assertEqual([(entry["source"], entry["year"], entry["publisher"], entry["authors"]) for entry in records],
                         [("open library", 1968, "Invented Press", ["Ada Writer"]), ("crossref", 1968, "Invented Press", ["Ada Writer"])])

    def article(self, printed, registered="Journal of Invention: Conference Series", **changes):
        record = {"type": "journal-article", "title": ["Made-Up Findings"], "container-title": [registered], "issued": {"date-parts": [[2002]]}, "volume": "4", "issue": "9", "page": "10-20", "DOI": "10.1/x"}
        payload = answer(detected_kind="journal", title="Made-Up Findings", year=2002, journal_name=printed, publisher=None, isbn=None, **changes)
        with mock.patch.object(catalogue, "ask", return_value={"message": {"items": [record]}}):
            return scholarly_lookup.enrich_with_crossref(payload, "journal")

    def test_a_journal_name_keeps_the_part_after_the_colon(self):
        import chicago_style
        self.assertEqual(chicago_style.apply({"title": "x", "journal_name": "Journal of Invention: Conference Series"})["journal_name"], "Journal of Invention: Conference Series")

    def test_a_short_journal_name_becomes_the_registered_one(self):
        for printed in ("Journal of Invention", "J. Invention", "JICS", None):
            self.assertEqual(self.article(printed)["journal_name"], "Journal of Invention: Conference Series", printed)
        self.assertEqual(self.article("Annals of Gardens")["journal_name"], "Annals of Gardens")
        self.assertEqual(self.article(None, "Gardens &amp; Sheds")["journal_name"], "Gardens & Sheds")

    def test_missing_issue_pages_and_doi_are_looked_up_although_the_journal_is_known(self):
        fixed = self.article("Journal of Invention: Conference Series", issn="1234-5678")
        self.assertEqual((fixed["volume"], fixed["issue"], fixed["pages"], fixed["doi"]), ("4", "9", "10-20", "10.1/x"))

    def test_numbers_are_tidied_and_half_a_page_range_is_completed(self):
        fixed = self.article("Annals of Gardens", "Annals of Gardens", volume="04", issue="09", pages="10-")
        self.assertEqual((fixed["volume"], fixed["issue"], fixed["pages"]), ("4", "9", "10-20"))

    def test_an_article_of_another_year_is_not_used(self):
        self.assertIsNone(self.article(None, **{"doi": None})["issn"])
        record = {"type": "journal-article", "title": ["Made-Up Findings"], "container-title": ["Other"], "issued": {"date-parts": [[1980]]}}
        with mock.patch.object(catalogue, "ask", return_value={"message": {"items": [record]}}):
            fixed = scholarly_lookup.enrich_with_crossref(answer(detected_kind="journal", title="Made-Up Findings", year=2002), "journal")
        self.assertIsNone(fixed["journal_name"])

    def test_a_printed_doi_is_looked_up_directly(self):
        article = {"type": "journal-article", "title": ["Made-Up Findings"], "container-title": ["Invented Journal"], "issued": {"date-parts": [[2002]]}}
        with mock.patch.object(scholarly_lookup, "_registered_article", return_value=article):
            fixed = scholarly_lookup.enrich_with_crossref(answer(detected_kind="journal", title="Made-Up Findings", doi="10.1/x", year=None), "journal")
        self.assertEqual((fixed["journal_name"], fixed["year"]), ("Invented Journal", 2002))


class ChapterTests(unittest.TestCase):
    def chapter(self, **changes):
        return {"type": "book-chapter", "title": ["Made-Up Archive"], "container-title": ["A Series", "The Invented Reader"], "issued": {"date-parts": [[2008]]}, "author": [{"given": "Ada", "family": "Writer"}], "page": "11-27", "DOI": "10.1234/c", **changes}

    def file(self, pages, last):
        return {"page_count": pages, "last_pages": [page_range.edge(f"{number} INVENTED READER " + "words " * 80) for number in range(last - 2, last + 1)]}

    def found(self, *records, pages=17, last=27, **changes):
        payload = answer(detected_kind="journal", title="Made-Up Archive", publisher=None, isbn=None, **{"year": None, **changes})
        with mock.patch.object(catalogue, "ask", return_value={"message": {"items": list(records)}}):
            fixed = scholarly_lookup.enrich_with_crossref(payload, "journal", self.file(pages, last))
        return fixed["journal_name"], fixed["year"]

    def test_a_chapter_is_found_only_with_its_own_number_of_pages(self):
        self.assertEqual(self.found(self.chapter()), ("The Invented Reader", 2008))
        self.assertEqual(self.found(self.chapter(), pages=30), (None, None))
        self.assertEqual(self.found(self.chapter(), last=245), (None, None))
        self.assertEqual(self.found(self.chapter(author=[{"family": "Other"}])), (None, None))

    def test_the_printing_with_the_pages_of_the_file_wins(self):
        article = self.chapter(**{"type": "journal-article", "container-title": ["Invented Journal"], "issued": {"date-parts": [[1981]]}, "page": "1-31"})
        self.assertEqual(self.found(article, self.chapter()), ("The Invented Reader", 2008))
        self.assertEqual(self.found(self.chapter(), article, pages=31, last=31), ("Invented Journal", 1981))

    def test_a_review_with_the_title_of_the_book_is_not_the_text(self):
        review = self.chapter(**{"type": "journal-article", "container-title": ["Invented Quarterly"], "page": "262"})
        self.assertEqual(self.found(review, journal_name="Made-Up Archive and After: Collected Writings"), ("Made-Up Archive and After: Collected Writings", None))
        self.assertEqual(self.found(review), (None, None))
        self.assertEqual(self.found({**review, "page": "19-49"}, last=245), (None, None))
        self.assertEqual(self.found({**review, "page": "19-49"}, last=17), ("Invented Quarterly", 2008))
        self.assertEqual(self.found({**review, "page": "31-47", "author": []}, last=17), (None, None))

    def test_the_numbers_at_the_end_say_that_a_file_is_a_part(self):
        for pages, last, wanted in ((10, 98, 89), (10, 10, 1)):
            self.assertEqual(page_range.first_number(**{key: value for key, value in self.file(pages, last).items()}), wanted)
        self.assertEqual(page_range.first_number(10, [{"numbers": [105, 106], "full": True}, {"numbers": [107, 108], "full": True}]), 89)
        self.assertIsNone(page_range.first_number(10, [{"numbers": [1994], "full": True}, {"numbers": [1994], "full": True}]))
        for title, last, wanted in (("Made-Up Archive", 98, "journal"), ("Made-Up Archive", 10, "book"), ("Made-Up Report, Volume 10: Conclusions", 98, "book")):
            item = {"kind": "book", "title": title, "subtitle": None, "extra": "{}"}
            with self.subTest(title=title, last=last):
                self.assertEqual(details.right_kind(item, "pdf", answer(title=title, isbn=None), self.file(10, last)), wanted)

    def test_an_essay_that_is_stored_as_a_book_is_found_by_its_pages(self):
        article = self.chapter(**{"type": "journal-article", "container-title": ["Invented Journal"], "page": "369-418"})
        payload = answer(title="Made-Up Archive", year=None, publisher=None)
        for record, pages, wanted in ((article, 50, "Invented Journal"), (article, 44, None), ({**article, "page": "e12"}, 50, None), ({**article, "author": []}, 50, None)):
            with self.subTest(pages=pages, page=record["page"]), mock.patch.object(catalogue, "ask", return_value={"message": {"items": [record]}}):
                self.assertEqual((scholarly_lookup.article_with_the_pages(payload, self.file(pages, 418)) or {}).get("journal_name"), wanted)

    def test_a_registry_that_does_not_answer_is_noticed(self):
        with mock.patch.object(catalogue, "ask", side_effect=catalogue.Unreachable("away")):
            self.assertIn(scholarly_lookup.AWAY, scholarly_lookup.enrich_with_crossref(answer(detected_kind="journal"), "journal")["warnings"])


class PageRangeTests(unittest.TestCase):
    def test_a_range_that_ends_where_the_reading_stopped_is_noticed(self):
        self.assertTrue(page_range.is_cut_short("693-707", 20, "ON RECONSTRUCTION 693"))
        self.assertFalse(page_range.is_cut_short("693-712", 20, "ON RECONSTRUCTION 693"))
        self.assertFalse(page_range.is_cut_short("693-707", 20, "Vol. 23, pp. 693–707"))
        self.assertFalse(page_range.is_cut_short("693-707", None, ""))
        self.assertFalse(page_range.is_cut_short("e12", 40, ""))
        self.assertEqual(page_range.ends("1093-112"), (1093, 1112))

    def test_the_last_printed_number_gives_the_end(self):
        body = "invented words " * 60
        edges = [page_range.edge(f"{head} {body}") for head in ("710 A. WRITER", "INVENTED TITLE 711", "712 A. WRITER")]
        unreadable, notice = page_range.edge(f"INVENTED T1TLE {body} 1968"), page_range.edge("Downloaded from an archive in 2015")
        self.assertEqual(page_range.from_last_page(693, 20, edges), "693-712")
        self.assertEqual(page_range.from_last_page(693, 21, [*edges[1:], notice]), "693-712")
        self.assertEqual(page_range.from_last_page(693, 21, [edges[1], unreadable, notice]), "693-712")
        self.assertIsNone(page_range.from_last_page(693, 20, [notice, notice, unreadable]))

    def test_the_isbn_of_an_e_book_reseller_is_not_used(self):
        self.assertEqual(catalogue.best_isbn(["9781306918374", "9780306406157"]), "9780306406157")
        self.assertIsNone(catalogue.best_isbn(["9780585041476"]))


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        self.conn.execute("INSERT OR IGNORE INTO users(id,username,email,display_name,password_hash) VALUES(1,'member','m@example.invalid','Member','x')")
        self.conn.commit()

    def upload(self, filename="x7k2q.pdf", kind="book", title=None, model=None, extracted=None, call=None):
        item, now, extension = str(uuid.uuid4()), server.now_iso(), filename.rsplit(".", 1)[-1]
        key = f"uploads/{item}/original.{extension}"
        (server.VAULT / key).parent.mkdir(parents=True)
        (server.VAULT / key).write_bytes(b"made up")
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,metadata_state,created_at,updated_at) VALUES(?,1,?,?,'queued',?,?)", (item, kind, title or server.title_from_filename(filename), now, now))
        self.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,'application/octet-stream',7,?)", (str(uuid.uuid4()), item, key, filename, extension, hashlib.sha256(item.encode()).hexdigest()))
        self.conn.execute("INSERT INTO enrichment_jobs(item_id,available_at,created_at) VALUES(?,'2000-01-01T00:00:00.000Z',?)", (item, now))
        self.conn.commit()
        self.finish(extracted, model, call)
        return item

    def finish(self, extracted=None, model=None, call=None):
        found = extracted if isinstance(extracted, Exception) else {"title": None, "authors": [], "page_count": 9, "imprint": IMPRINT, "text": "The Made-Up Garden by Ada Writer. " * 40, "language": None, "year": None, **(extracted or {})}
        with mock.patch.object(worker, "extract_isolated", side_effect=[found]), mock.patch.object(worker, "llm_enabled", return_value=True), \
                mock.patch.object(worker, "call_model", side_effect=call or (lambda *args: model or answer())), mock.patch.object(catalogue, "ask", return_value=None):
            worker.process_job(self.conn, worker.claim_job(self.conn))

    def row(self, item):
        return self.conn.execute("SELECT i.*, f.original_filename, s.accepted_at FROM items i JOIN item_files f ON f.item_id=i.id JOIN enrichment_suggestions s ON s.item_id=i.id WHERE i.id=?", (item,)).fetchone()

    def test_a_randomly_named_file_becomes_a_finished_entry_without_a_click(self):
        row = self.row(self.upload())
        self.assertEqual((row["title"], json.loads(row["authors"]), row["year"], row["publisher"], row["isbn"]), ("The Made-Up Garden", ["Ada Writer"], 1968, "Invented Press", "9780306406157"))
        self.assertEqual((row["metadata_state"], row["visibility"], row["original_filename"]), ("ready", "private", "Ada Writer - The Made-Up Garden.pdf"))
        self.assertIsNotNone(row["accepted_at"])
        self.assertEqual(json.loads(row["extra"])["original_filename"], "x7k2q.pdf")

    def test_a_meaningful_file_name_stays(self):
        self.assertEqual(self.row(self.upload("writer-garden-1968.pdf"))["original_filename"], "writer-garden-1968.pdf")

    def test_what_a_person_wrote_is_kept(self):
        row = self.row(self.upload(title="My own title"))
        self.assertEqual((row["title"], row["year"]), ("My own title", 1968))

    def test_an_article_added_as_a_book_moves_to_the_journals(self):
        model = answer(detected_kind="journal", journal_name="Invented Journal", publisher=None, isbn=None, year=2002, warnings=["kind_conflict"])
        row = self.row(self.upload(model=model))
        self.assertEqual((row["kind"], row["journal_name"], row["metadata_state"]), ("journal", "Invented Journal", "ready"))

    def test_an_author_from_a_catalogue_must_stand_in_the_file(self):
        for author, wanted in (("Ada Writer", ["Ada Writer"]), ("Ben Stranger", [])):
            found = answer(authors=[author])
            with self.subTest(author=author), mock.patch.object(catalogue, "complete", return_value=(found, {"authors": "open library"})):
                row = self.row(self.upload(model=answer(authors=[])))
                self.assertEqual((json.loads(row["authors"] or "[]"), "authors" in json.loads(row["extra"]).get("details_from", {})), (wanted, bool(wanted)))
        self.assertTrue(catalogue.are_named(["王沪宁"], "美国反对美国 王沪宁著"))

    def test_a_gap_waits_while_the_catalogues_do_not_answer(self):
        with mock.patch.object(catalogue, "complete", side_effect=catalogue.Unreachable("offline")):
            item = self.upload(model=answer(year=None))
        job = self.conn.execute("SELECT status,available_at FROM enrichment_jobs WHERE item_id=?", (item,)).fetchone()
        self.assertEqual(job["status"], "queued")
        self.assertGreater(job["available_at"], server.now_iso())
        self.conn.execute("DELETE FROM items WHERE id=?", (item,))
        self.conn.commit()

    def test_a_doubtful_answer_is_left_for_a_person(self):
        doubtful = answer(warnings=["multiple_candidates"])
        row = self.row(self.upload(model=doubtful))
        self.assertEqual((row["title"], row["metadata_state"], row["accepted_at"]), ("X7k2q", "review", None))

    def refused(self, record, text, own=IMPRINT):
        found = {"title": None, "authors": [], "page_count": 9, "imprint": own, "text": text, "language": None, "year": None}
        reply = mock.Mock(status_code=200)
        reply.json.return_value = {"choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]}
        real = worker.call_model
        settings = {"BABEL_LLM_BASE_URL": "http://model.invalid", "BABEL_LLM_API_KEY": "made-up"}
        with mock.patch.dict(os.environ, settings), mock.patch.object(worker.httpx.Client, "post", return_value=reply), mock.patch.object(catalogue, "by_isbn", return_value=[record] if record.get("source") else []), \
                mock.patch.object(scholarly_lookup, "_registered_article", return_value=None if record.get("source") else record):
            return self.row(self.upload(extracted=found, call=real))

    def test_a_book_that_the_model_refuses_is_found_by_its_printed_isbn(self):
        row = self.refused(edition(), "THE MADE-UP GARDEN\nAda Writer\n" + "A refused subject. " * 60)
        self.assertEqual((row["title"], json.loads(row["authors"]), row["year"], row["publisher"], row["isbn"], row["metadata_state"]), ("The Made-Up Garden", ["Ada Writer"], 1968, "Invented Press", "9780306406157", "ready"))
        self.assertEqual(json.loads(row["extra"])["details_from"]["title"], "open library")

    def test_an_article_that_the_model_refuses_is_found_by_its_printed_doi(self):
        record = {"type": "journal-article", "title": ["Made-Up Findings"], "container-title": ["Invented Journal"], "issued": {"date-parts": [[2002]]}, "author": [{"given": "Ada", "family": "Writer"}], "volume": "4", "issue": "2", "page": "1-9", "DOI": "10.1234/x"}
        row = self.refused(record, "Made-Up Findings\nAda Writer\nhttps://doi.org/10.1234/x\n" + "A refused subject. " * 60, "")
        self.assertEqual((row["kind"], row["title"], row["journal_name"], row["pages"], row["metadata_state"]), ("journal", "Made-Up Findings", "Invented Journal", "1-9", "ready"))

    def test_a_refused_book_with_an_isbn_of_another_work_waits_for_a_person(self):
        row = self.refused(edition(title="Unrelated Handbook of Plumbing"), "THE MADE-UP GARDEN\n" + "A refused subject. " * 60)
        self.assertEqual((row["metadata_state"], row["accepted_at"]), ("review", None))

    def test_a_pdf_that_the_first_reader_cannot_open_goes_to_the_scan_reader(self):
        with mock.patch.object(worker, "OCR", True):
            item = self.upload(extracted=ValueError("extract_empty"))
            self.assertEqual(self.conn.execute("SELECT status FROM ocr_jobs WHERE item_id=?", (item,)).fetchone()[0], "queued")
            for text, state in (("The Made-Up Garden by Ada Writer. " * 40, "ready"),):
                ocr_queue.settle(self.conn, item, "done", text=text)
                self.conn.execute("UPDATE enrichment_jobs SET available_at='2000-01-01T00:00:00.000Z' WHERE item_id=?", (item,))
                self.conn.commit()
                self.finish(ValueError("extract_empty"))
                self.assertEqual(self.row(item)["metadata_state"], state)
            lost = self.upload(extracted=ValueError("extract_empty"))
            ocr_queue.settle(self.conn, lost, "failed")
            self.conn.execute("UPDATE enrichment_jobs SET available_at='2000-01-01T00:00:00.000Z' WHERE item_id=?", (lost,))
            self.conn.commit()
            self.finish(ValueError("extract_empty"))
        self.assertEqual(self.conn.execute("SELECT metadata_state FROM items WHERE id=?", (lost,)).fetchone()[0], "failed")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM ocr_jobs WHERE item_id=?", (lost,)).fetchone())

    def test_a_refused_book_is_asked_about_with_its_first_pages(self):
        lengths = []

        def call(conn, kind, filename, extracted):
            lengths.append(len(extracted["text"]))
            if lengths[-1] > worker.FIRST_WORDS_CHARS:
                raise RuntimeError("content_filtered")
            return answer()

        row = self.row(self.upload(extracted={"text": "The Made-Up Garden by Ada Writer. " * 400}, call=call))
        self.assertEqual((row["metadata_state"], row["title"], lengths[1:]), ("ready", "The Made-Up Garden", [worker.FIRST_WORDS_CHARS]))

    def test_the_words_of_the_service_for_a_refusal_are_known(self):
        for said, code in (("Content Exists Risk (request_id: 1)", "content_filtered"), ("Invalid request", "llm_unavailable")):
            reply = mock.MagicMock(status_code=400, text=json.dumps({"error": {"message": said}}))
            client = mock.MagicMock()
            client.return_value.__enter__.return_value.post.return_value = reply
            with self.subTest(said), mock.patch.dict(os.environ, {"BABEL_LLM_BASE_URL": "https://made.example", "BABEL_LLM_API_KEY": "x"}), mock.patch.object(worker.httpx, "Client", client), self.assertRaisesRegex(RuntimeError, code):
                worker.call_model(self.conn, "book", "x.pdf", {"text": "The Made-Up Garden. " * 20})

    def test_a_reading_that_breaks_off_is_tried_again(self):
        item = self.upload("x7k2q.epub", extracted=ValueError(worker.INTERRUPTED))
        states = [self.conn.execute("SELECT metadata_state FROM items WHERE id=?", (item,)).fetchone()[0]]
        self.conn.execute("UPDATE enrichment_jobs SET available_at='2000-01-01T00:00:00.000Z' WHERE item_id=?", (item,))
        self.conn.commit()
        self.finish()
        self.assertEqual([*states, self.row(item)["metadata_state"]], ["queued", "ready"])

    def test_a_reading_that_always_breaks_off_ends(self):
        item = self.upload("x7k2q.epub", extracted=ValueError(worker.INTERRUPTED))
        while self.conn.execute("SELECT status FROM enrichment_jobs WHERE item_id=?", (item,)).fetchone()[0] == "queued":
            self.conn.execute("UPDATE enrichment_jobs SET available_at='2000-01-01T00:00:00.000Z' WHERE item_id=?", (item,))
            self.conn.commit()
            self.finish(ValueError(worker.INTERRUPTED))
        self.assertEqual(tuple(self.conn.execute("SELECT status, last_error_code FROM enrichment_jobs WHERE item_id=?", (item,)).fetchone()), ("failed", "extract_empty"))

    def test_a_reader_without_memory_says_that_it_broke_off(self):
        said = io.BytesIO()
        with mock.patch.object(worker, "local_extract", side_effect=MemoryError), mock.patch.object(worker.sys, "stdout", mock.Mock(buffer=said)):
            worker._extract_child("made-up.epub", "epub")
        self.assertEqual(json.loads(said.getvalue()), {"error": worker.INTERRUPTED})

    def test_unreadable_letters_count_as_a_scan(self):
        broken = {"page_count": 3, "text": "(cid:12)(cid:7)~#0193 " * 200}
        self.assertTrue(ocr_queue.needs_reading("pdf", broken, 30))
        self.assertFalse(ocr_queue.needs_reading("pdf", {"page_count": 3, "text": "虚构的花园。" * 200}, 30))

    def test_kindle_and_djvu_files_are_converted_first(self):
        import ebook_convert
        with mock.patch.object(ebook_convert, "converter_path", return_value="convert"), mock.patch.object(worker.subprocess, "run") as run, mock.patch.object(worker, "extract_epub", return_value={"text": "words"}):
            for extension in ("mobi", "azw3", "djvu"):
                self.assertEqual(worker.local_extract(Path(f"book.{extension}"), extension), {"text": "words"})
        self.assertEqual(run.call_count, 3)
        with mock.patch.object(ebook_convert, "converter_path", return_value=None), self.assertRaises(ValueError):
            worker.local_extract(Path("book.mobi"), "mobi")


if __name__ == "__main__":
    unittest.main()
