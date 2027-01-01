from __future__ import annotations

import contextlib
import http.client
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from itertools import product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))
import book_pages
import catalogue
import deep_index
import recognise
from recognise import Front, Known, Source, Told

WHO = ("The ferryman", "An old surveyor", "Her youngest brother", "A travelling lensmaker")
DID = ("had folded the unfinished map", "was counting the lanterns along the breakwater", "repaired the bellows of the harmonium")
WHERE = ("beneath the cracked observatory dome", "behind the shuttered apothecary", "inside the customs house after midnight")
WHY = ("because nobody else remembered the melody", "until the tide had erased every footprint", "while the magistrate pretended not to notice")
SAID = [f"{who} {did} {where} {why}." for who, did, where, why in product(WHO, DID, WHERE, WHY)]
IMPRINT = "Copyright 1987 Ines Varga. First published by the Harbour Press, Ltd. ISBN 978-0-306-40615-7. Printed in Lantern Street."
PAGES = ["A Made-Up Book", IMPRINT] + [" ".join(SAID[at * 5:at * 5 + 5]) for at in range(20)]


def numbered(pages):
    return list(enumerate(pages, 1))


def source(title, author, share=1.0, copies=1):
    return Source(title, author, share, copies, {"title": title, "author": author})


def edition(**more):
    return catalogue.record("made up", "The Winter Garden", None, ["Aiko Tanabe"], 1987, "Harbour Press", "9780306406157") | more


class Lines(unittest.TestCase):
    def test_lines_are_whole_sentences_from_pages_far_apart(self):
        told = recognise.telling(numbered(PAGES), lambda word: 0)
        self.assertEqual(len(told), 3)
        self.assertTrue(all(one.text in SAID for one in told))
        first, second, _ = (one.number for one in told)
        self.assertGreaterEqual(second - first, 5)

    def test_damaged_lines_numbers_and_headings_are_left_out(self):
        good = SAID[0]
        bad = ["THE FERRYMAN " + good[13:], good.replace("map", "map (1911)"), good.replace("dome", "do\ufffeme"), good.lower(), good.replace("unfinished", "unfinIshed"), good[:-1] + " . .", "Too short a line.", good[:-7] + "ed."]
        self.assertTrue(recognise.weight(good, lambda word: 5))
        self.assertEqual([line for line in bad if recognise.weight(line, lambda word: 5)], [])

    def test_a_word_that_no_other_page_has_is_a_misreading(self):
        count = lambda word: 0 if word == "ferryman" else 9000 if word == "with" else 40
        self.assertEqual(recognise.weight(SAID[0], count), 0)
        self.assertNotIn("ferryman", " ".join(one.text for one in recognise.telling(numbered(PAGES), count)).lower())

    def test_lines_without_spaces_between_words(self):
        line = "\u5b88\u706f\u4eba\u5728\u51ac\u5929\u7684\u508d\u665a\u6cbf\u7740\u5824\u9053\u8d70\u56de\u6765\uff0c\u53ea\u4e3a\u6570\u4e00\u6570\u90a3\u4e9b\u6ca1\u6709\u4eba\u518d\u5199\u7684\u4fe1\u3002"
        self.assertGreater(recognise.weight(line, lambda word: 0), 1)
        told = recognise.telling(numbered([f"{line[:8]}\u3002{number}{line}{line[3:]}" for number in range(9)]), lambda word: 0)
        self.assertTrue(told)


class Agreement(unittest.TestCase):
    def test_both_pages_must_point_to_one_work(self):
        one = [source("Letters", "Ines Varga"), source("The Winter Garden: A Novel", "Tanabe, Aiko", copies=3)]
        other = [source("An Atlas", "Oskar Lindahl"), source("The Winter Garden (Sellers' favourite)", "by Aiko Tanabe; [with", copies=9)]
        found = recognise.agreed([one, other])
        self.assertEqual((found.title, found.subtitle, found.authors, found.places), ("The Winter Garden", "", ("Aiko Tanabe",), [0, 1]))
        self.assertIsNone(recognise.agreed([one, []]))
        self.assertIsNone(recognise.agreed([one, [source("An Atlas", "Oskar Lindahl")]]))

    def test_a_quotation_or_a_namesake_is_no_agreement(self):
        self.assertIsNone(recognise.agreed([[source("The Winter Garden", "Aiko Tanabe", 0.6)], [source("The Winter Garden", "Aiko Tanabe")]]))
        self.assertIsNone(recognise.agreed([[source("The Winter Garden", "Aiko Tanabe")], [source("The Winter Garden", "Priya Raman")]]))

    def test_the_third_page_decides(self):
        garden = source("The Winter Garden", "Aiko Tanabe")
        found = recognise.agreed([[garden], [], [garden]])
        self.assertEqual((found.title, found.places), ("The Winter Garden", [0, 2]))

    def test_two_authors_in_each_order_and_no_translator(self):
        one = [source("The Winter Garden: Notes", "Aiko Tanabe, Oskar B. Lindahl", copies=2), source("The Winter Garden", "Tanabe, Aiko; Ellery, Rowan")]
        other = [source("The Winter Garden : Notes", "Aiko Tanabe and Oskar B. Lindahl", copies=3)]
        found = recognise.agreed([one, other])
        self.assertEqual((found.title, found.subtitle, found.authors), ("The Winter Garden", "Notes", ("Aiko Tanabe", "Oskar B. Lindahl")))

    def test_names_come_out_of_untidy_credits(self):
        for written, names in {"Varga, Ines; Lindahl, Oskar": ["Ines Varga", "Oskar Lindahl"], "by Ines Varga; [with a": ["Ines Varga"], "\u7530\u8fb9\u7231\u5b50 Tanabe Aiko": ["\u7530\u8fb9\u7231\u5b50"], "Ines Varga & Oskar Lindahl": ["Ines Varga", "Oskar Lindahl"], "Varga, Ines, Lindahl, Oskar": ["Ines Varga", "Oskar Lindahl"], "van Loon, Piet": ["Piet van Loon"], "W. G. Varga, Piet Lindahl": ["W. G. Varga", "Piet Lindahl"], "Varga, W. G.": ["W. G. Varga"], "": []}.items():
            self.assertEqual(recognise.names_in(written), names)


class Editions(unittest.TestCase):
    def setUp(self):
        self.front = recognise.front_of(numbered(PAGES), 212)
        self.records = [
            edition(year=2003, publisher="Causeway Classics", isbn="9780142437193"), edition(year=1991, publisher="Belfry Books", isbn=None), edition(isbn="0306406152", pages=212), edition(source="other", publisher="The Harbour Press", isbn="9780306406157", language="en"),
            edition(title="Ledgers"), edition(authors=["Priya Raman"]), edition(year=None, publisher=None, isbn=None)]

    def found(self, known=Known()):
        with patch.object(recognise, "asked_catalogues", lambda *_: self.records):
            return recognise.editions("The Winter Garden", ["Aiko Tanabe"], self.front, known)

    def test_the_edition_that_the_file_prints_comes_first(self):
        found = self.found()
        self.assertEqual([(one["year"], one["isbn"], one["proof"]) for one in found], [(1987, "9780306406157", ["isbn", "publisher", "year"]), (2003, "9780142437193", []), (1991, None, [])])
        self.assertEqual((found[0]["pages"], found[0]["language"]), (212, "en"))

    def test_details_that_are_known_decide_between_equals(self):
        self.front = Front(frozenset(), "", " ", 0)
        self.assertEqual([one["year"] for one in self.found(Known("en", 1991, "Belfry Books"))][0], 1991)

    def test_a_house_is_proven_by_its_name_on_the_imprint_page_only(self):
        front = recognise.front_of(numbered(["Title", "Nothing", "Text", "Text", "Penguin Books are on the shelf.", "Text", "\u00a9 Editions du Quai"]), None)
        self.assertEqual([recognise.is_house_printed(house, front) for house in ("Penguin Books", "Editions du Quai", "Quai")], [False, True, True])

    def test_one_silent_catalogue_is_no_trouble(self):
        def fail(*_):
            raise catalogue.Unreachable("made up")

        with patch.object(catalogue, "by_title", fail), patch.object(catalogue, "by_isbn", fail), patch.object(catalogue, "congress", lambda *_: [edition()]):
            self.assertEqual(len(recognise.asked_catalogues("The Winter Garden", [], frozenset({"9780306406157"}))), 1)
        with patch.object(catalogue, "by_title", fail), patch.object(catalogue, "by_isbn", fail), patch.object(catalogue, "congress", fail):
            self.assertRaises(catalogue.Unreachable, recognise.asked_catalogues, "The Winter Garden", [], frozenset())

    def test_a_short_number_gets_its_long_form(self):
        self.assertEqual([recognise.long_isbn("0306406152"), recognise.long_isbn("9780306406157")], ["9780306406157"] * 2)


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-recognise-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp}))
        spec = importlib.util.spec_from_file_location("babel_server_recognise_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3", timeout=10)
        cls.conn.row_factory = sqlite3.Row
        for uid in (1, 2):
            cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'x','member','active')", (uid, f"user_{uid}", f"{uid}@example.invalid", str(uid)))
        cls.sessions = {uid: cls.mod.make_session(cls.conn, uid) for uid in (1, 2)}
        book_pages.create(Path(cls.tmp))
        for number, (name, kind, visibility, title, authors, pages) in enumerate((
                ("scan", "book", "private", "scan_0001", [], PAGES), ("twin", "book", "private", "The Winter Garden", ["Aiko Tanabe"], PAGES), ("note", "journal", "private", "My letter", [], [page.replace("lantern", "candle") for page in reversed(PAGES)]),
                ("empty", "book", "private", "Pictures", [], [""]), ("waiting", "book", "private", "New", [], None))):
            cls.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES(?,?,?,?,?,?)", (name, 2 if name == "twin" else 1, kind, title, json.dumps(authors), visibility))
            cls.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,page_count) VALUES(?,?,?,'a.pdf','pdf','application/pdf',10,?,22)", (f"file-{name}", name, f"uploads/{name}", str(number) * 64))
            if pages:
                with contextlib.closing(book_pages.connect(Path(cls.tmp))) as index:
                    book_pages.add(index, str(number) * 64, [page + " " * number for page in pages], 1.0)
        cls.conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=? WHERE id=1", (deep_index.NANO,))
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.asked = []
        self.rows = [{"title": "The Winter Garden", "author": "Aiko Tanabe", "copies": 4, "line": {"before": "", "hit": "x", "after": "", "share": 1.0}}]
        self.enterContext(patch.object(recognise.beyond, "ask_index", self.answer))
        self.conn.execute("DELETE FROM deep_searches")
        self.conn.commit()

    def answer(self, _context, _user, part, asked):
        self.asked.append((part, asked))
        return 200, self.rows, "4000000"

    def post(self, item="scan", member=1, account=None, **said):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        token = "synthetic-csrf-token-1234567890"
        conn.request("POST", "/api/v2/recognise", json.dumps({"item": item, "part": "words"} | said), {
            "Cookie": f"babel_session={self.sessions[member]}; babel_csrf={token}", "X-CSRF-Token": token, "Content-Type": "application/json", "X-Library-Account": str(account or member)})
        answer = conn.getresponse()
        found = json.loads(answer.read())
        conn.close()
        return answer.status, found

    def test_two_lines_name_the_book(self):
        status, found = self.post()
        self.assertEqual((status, found["state"], found["work"]["title"], found["work"]["authors"], found["work"]["isNear"]), (200, "known", "The Winter Garden", ["Aiko Tanabe"], False))
        self.assertEqual([(line["text"] in SAID, 2 < line["page"] < 23) for line in found["lines"]], [(True, True)] * 2)
        self.assertLess(found["lines"][0]["page"], found["lines"][1]["page"])
        self.assertEqual([(part, set(asked), asked["papers"]) for part, asked in self.asked], [("quotes", {"text", "papers"}, False)] * 2)
        self.assertEqual([row[0] for row in self.conn.execute("SELECT nanodollars FROM deep_searches WHERE user_id=1")], [4_000_000] * 2)

    def test_the_library_is_asked_first(self):
        self.conn.execute("UPDATE items SET visibility='public' WHERE id='twin'")
        self.conn.commit()
        self.addCleanup(self.conn.commit)
        self.addCleanup(self.conn.execute, "UPDATE items SET visibility='private' WHERE id='twin'")
        status, found = self.post()
        self.assertEqual((status, found["work"]["item"], found["work"]["isNear"], self.asked), (200, "twin", True, []))

    def test_pages_that_disagree_name_nothing(self):
        self.rows = []
        self.assertEqual(self.post(), (200, {"state": "unknown"}))
        self.assertEqual(len(self.asked), 2)

    def test_the_words_of_a_private_paper_stay_here(self):
        self.assertEqual(self.post("note")[0], 403)
        self.assertEqual(self.asked, [])

    def test_a_file_without_words(self):
        self.assertEqual([self.post(name)[1]["state"] for name in ("empty", "waiting")], ["silent", "unread"])

    def test_no_budget_no_question(self):
        self.conn.execute("UPDATE deep_rules SET daily_nanodollars=? WHERE id=1", (deep_index.RESERVED,))
        self.conn.commit()
        self.addCleanup(self.conn.commit)
        self.addCleanup(self.conn.execute, "UPDATE deep_rules SET daily_nanodollars=? WHERE id=1", (deep_index.NANO,))
        self.assertEqual((self.post()[0], self.asked), (402, []))
        self.assertEqual([row[0] for row in self.conn.execute("SELECT nanodollars FROM deep_searches")], [0])

    def test_editions_come_with_their_proof(self):
        with patch.object(recognise, "asked_catalogues", lambda *_: [edition(), edition(year=2003, publisher="Causeway", isbn=None)]):
            status, found = self.post(part="editions", title="The Winter Garden", authors=["Aiko Tanabe"])
        self.assertEqual((status, [one["proof"] for one in found["editions"]], self.asked), (200, [["isbn", "publisher", "year"], []], []))

    def test_requests_that_do_not_fit_are_refused(self):
        refused = [self.post(account=2)[0], self.post(part="all")[0], self.post(part="editions")[0], self.post(authors="A")[0], self.post("nobody")[0], self.post(member=2)[0]]
        self.assertEqual(refused, [403, 400, 400, 400, 404, 404])


if __name__ == "__main__":
    unittest.main()
