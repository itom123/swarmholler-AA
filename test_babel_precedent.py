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
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / "babel"))
import beyond
import book_pages
import deep_index
import precedent
import precedent_shelf
import scry_lines
import xray
from precedent import Name, Witness
from test_babel_xray import ABOUT, FILE, Case, Reader
from translator import Book

BOOK, PAPER = (f"{number:08d}-0000-4000-8000-000000000000" for number in (1, 2))
CAST = [
    Name("Meridew", "梅里杜", "person", 40), Name("Ivana", "伊万娜", "person", 12), Name("Quillon", "奎隆", "person", 9), Name("Harrow", "哈罗", "place", 8), Name("Tamsin", "塔姆辛", "person", 7),
    Name("Bexley", "贝克斯利", "place", 6), Name("the Lantern Guild", "提灯会", "group", 5), Name("Old Bexley House", "老贝克斯利宅", "place", 2)]
FORMS = {"Meridew": ["梅瑞杜", "麦里杜"], "Ivana": ["伊凡娜"], "Bexley": ["贝克斯里"], "Harrow": ["哈罗", "山丘"]}
COUNTS = {"梅里杜": 0, "麦里杜": 38, "梅瑞杜": 1, "伊万娜": 11, "伊凡娜": 2, "奎隆": 8, "哈罗": 9, "山丘": 90, "塔姆辛": 7, "贝克斯里": 6, "贝克斯利": 0, "提灯会": 5}


class Judging(unittest.TestCase):
    def test_a_name_follows_the_published_form_only_when_it_is_clearly_the_usual_one(self):
        changes = precedent.judged(CAST, FORMS, COUNTS)
        self.assertEqual(changes, {"Meridew": "麦里杜", "Bexley": "贝克斯里", "Old Bexley House": "老贝克斯里宅"})
        self.assertEqual(precedent.agreed(CAST, COUNTS, changes), 5)

    def test_a_form_that_is_everywhere_is_another_word(self):
        name = Name("Harrow", "哈罗", "person", 8)
        self.assertIsNone(precedent.verdict(name, ["哈山"], {"哈山": 90}, 1.0))
        self.assertEqual(precedent.verdict(name, ["哈山"], {"哈山": 9}, 1.0), "哈山")

    def test_a_form_without_a_common_sign_is_another_name(self):
        self.assertIsNone(precedent.verdict(Name("Harrow", "哈罗", "person", 8), ["山丘"], {"山丘": 8}, 1.0))
        self.assertIsNone(precedent.verdict(Name("Harrow", "Harrow", "person", 8), ["Dorset"], {"Dorset": 8}, 1.0))
        self.assertEqual(precedent.verdict(Name("Ivana", "Ivana", "person", 8), ["Iwana"], {"Iwana": 8}, 1.0), "Iwana")

    def test_a_longer_form_with_the_own_form_inside_changes_nothing(self):
        self.assertIsNone(precedent.verdict(Name("Ada", "艾达", "person", 8), ["艾达·维尔"], {"艾达": 0, "艾达·维尔": 9}, 1.0))

    def test_a_term_keeps_its_last_sign(self):
        term = Name("censors", "检阅课", "term", 9)
        self.assertEqual(precedent.verdict(term, ["检阅科"], {"检阅科": 9}, 1.0), None)
        self.assertEqual(precedent.verdict(term, ["查阅课"], {"查阅课": 9}, 1.0), "查阅课")

    def test_a_name_with_another_word_beside_it_is_no_correction(self):
        names = [Name("Bexley", "贝克斯利", "person", 9), Name("Bexley's realism", "贝克斯利实在论", "person", 9), Name("old Bexley", "老贝克斯利伯伯", "person", 9)]
        counts = {"贝克斯利": 9, "贝克斯利主义": 9, "老贝克斯利伯": 9}
        self.assertEqual(precedent.judged(names, {"Bexley's realism": ["贝克斯利主义"], "old Bexley": ["老贝克斯利伯"]}, counts), {"old Bexley": "老贝克斯利伯"})
        names = [Name("Verrell", "Verrell", "person", 9), Name("Mrs. Verrell", "Mme Verrell", "person", 9)]
        self.assertEqual(precedent.judged(names, {"Mrs. Verrell": ["Madame Verrell"]}, {"Verrell": 9, "Madame Verrell": 9}), {})

    def test_two_answers_about_the_forms_are_put_together(self):
        self.assertEqual(precedent.joined_forms([{"a": ["x", "y"]}, {"a": ["y", "z"], "b": ["v"]}]), {"a": ["x", "y", "z"], "b": ["v"]})

    def test_the_marks_of_a_title_stay(self):
        self.assertEqual(precedent.verdict(Name("The Lamp", "《灯》", "work", 3), ["灯火"], {"灯火": 0}, 1.0), None)
        self.assertEqual(precedent.verdict(Name("The Old Lamp", "《旧灯》", "work", 3), ["老灯"], {"老灯": 3}, 1.0), "《老灯》")

    def test_words_are_changed_whole_and_other_names_are_safe(self):
        self.assertEqual(precedent.swapped("伊万和伊万诺夫", {"伊万": "伊凡"}, ["伊万诺夫"]), "伊凡和伊万诺夫")
        self.assertEqual(precedent.swapped("甲乙", {"甲": "乙", "乙": "甲"}), "乙甲")

    def test_few_forms_are_no_witness(self):
        poor, good = Witness({"title": "A"}, dict.fromkeys("abcd", 3)), Witness({"title": "B"}, dict.fromkeys("abcdef", 1))
        self.assertIsNone(precedent.best_witness([poor]))
        self.assertEqual(precedent.best_witness([poor, good]), good)
        self.assertIsNone(precedent.best_witness([]))

    def test_an_answer_out_of_shape_is_nothing(self):
        for said in (None, [], {"titles": "x"}, {"titles": [1, ""]}):
            self.assertEqual(precedent.read_titles(said), ([], ""))
        self.assertEqual(precedent.read_titles({"titles": [" 灯  塔 ", "灯 塔"], "author": "某人"}), (["灯 塔"], "某人"))
        self.assertEqual(precedent.read_forms({"forms": [[1, ["《灯》", 4]], [9, ["x"]], "x", [2, "x"]]}, CAST[:2]), {"Meridew": ["灯"]})


class Stored(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))

    def book(self, to):
        book = Book(self.home / FILE, to)
        book.settle([("Meridew", "梅里杜", "person", "f"), ("Ivan", "伊万", "person", "m"), ("Ivanov", "伊万诺夫", "person", "m")])
        book.keep({"one": ["梅里杜来了。", "伊万和伊万诺夫走了。"], "two": ["没有人。"]}, 2)
        return book

    def test_the_pages_in_chinese_change_in_place(self):
        book = self.book("zh-Hans")
        book.correct({"Meridew": "麦里杜", "Ivan": "伊凡"}, {"梅里杜": "麦里杜", "伊万": "伊凡"})
        book.keep({"three": ["梅里杜又来了。"]}, 2)
        for one in (book, Book(self.home / FILE, "zh-Hans")):
            self.assertEqual(one.texts, {"one": ["麦里杜来了。", "伊凡和伊万诺夫走了。"], "two": ["没有人。"], "three": ["麦里杜又来了。"]})
            self.assertEqual((one.terms["Meridew"]["target"], one.terms["Ivanov"]["target"], one.levels["one"]), ("麦里杜", "伊万诺夫", 2))

    def test_the_pages_in_other_languages_are_asked_again(self):
        book = Book(self.home / FILE, "fr")
        book.keep({"one": ["Ivana est venue."], "two": ["Personne."]}, 2)
        book.correct({"Ivana": "Iwana"}, {"Ivana": "Iwana"})
        self.assertEqual((book.texts["one"], book.levels), (["Ivana est venue."], {"one": 0, "two": 2}))
        self.assertEqual(Book(self.home / FILE, "fr").levels, {"one": 0, "two": 2})


PRINTED = {"Ada Verrell": "Ada Werell", "Ada": "Ada", "Tom Pike": "Tom Pyke", "Harbour House": "Harbour House KO", "the Lamplighters": "the Lamplighters KO", "Miss Pike": "Miss Pike KO", "Mrs. Verrell": "Mrs. Verrell KO"}


class Following(Case):
    CARD = {"item": "twin", "title": "A made-up book, translated", "author": "Nobody", "year": 1980}

    def setUp(self):
        super().setUp()
        self.counts = {form: 5 for form in PRINTED.values()}

    def titled(self, **changed):
        return self.made(Reader(titles=lambda user: {"titles": ["A made-up book, translated"], "author": "Nobody"}, forms=lambda user: {"forms": [[row[0], [PRINTED[row[1]]]] for row in user["rows: id, name, kind, what it is, form"] if row[1] in PRINTED]}, **changed))

    def near(self, xrays):
        xrays.library = lambda titles, authors, own: [(self.CARD, lambda forms: {form: self.counts.get(form, 0) for form in forms})]

    def test_a_translation_in_the_library_corrects_the_names_by_itself(self):
        xrays = self.titled()
        self.near(xrays)
        xrays.make(self.job("ko"))
        said = xrays.standing(self.job("ko"))
        self.assertEqual((said["state"], said["card"], said["isFar"]), ("known", self.CARD, False))
        self.assertIn(["Ada Verrell", "Ada Verrell KO", "Ada Werell"], [change[:3] for change in said["changes"]])
        self.assertGreaterEqual(said["agree"], 3)
        self.assertEqual(self.index(xrays, "ko")["Ada Verrell"]["said"]["name"], "Ada Werell")
        self.assertEqual(self.crew.book(FILE, "ko").terms["Ada Verrell"]["target"], "Ada Werell")
        self.assertIsNone(xrays.warm(self.job("ko")))
        again = self.made()
        self.near(again)
        self.assertEqual(again.standing(self.job("ko")), said)

    def test_without_a_translation_near_the_question_stays_open(self):
        xrays = self.titled()
        self.assertEqual(xrays.standing(self.job("ko")), {"state": "reading"})
        xrays.make(self.job("ko"))
        self.assertEqual(xrays.standing(self.job("ko")), {"state": "open"})
        self.assertEqual(self.reader.tasks("forms"), [])

    def test_a_book_without_a_translation_asks_nothing(self):
        xrays = self.made()
        xrays.make(self.job("ko"))
        self.assertEqual((xrays.standing(self.job("ko")), xrays.follow(self.job("ko"), self.fail)), ({"state": "none"}, {"state": "none"}))

    def test_a_press_looks_far_and_is_kept(self):
        xrays, asked = self.titled(), []
        xrays.make(self.job("ko"))

        def count(titles, authors, forms):
            asked.append((titles, authors))
            return [Witness({"title": "Far", "md5": "x"}, {form: self.counts.get(form, 0) for form in forms})]

        said = xrays.follow(self.job("ko"), count)
        self.assertEqual((said["state"], said["isFar"], said["card"]["title"], asked), ("known", True, "Far", [(["A made-up book, translated"], ["Nobody", "Nobody"])]))
        self.assertEqual(xrays.follow(self.job("ko"), self.fail), said)

    def test_a_far_search_without_a_find_is_not_repeated(self):
        xrays = self.titled()
        xrays.make(self.job("ko"))
        self.assertEqual(xrays.follow(self.job("ko"), lambda *_: []), {"state": "none"})
        self.assertEqual(xrays.follow(self.job("ko"), self.fail), {"state": "none"})

    def test_an_edition_that_does_not_fit_is_tried_once(self):
        xrays = self.titled()
        self.counts = {}
        self.near(xrays)
        xrays.make(self.job("ko"))
        before = len(self.reader.asked)
        self.assertEqual(xrays.standing(self.job("ko")), {"state": "open"})
        self.assertIsNone(xrays.warm(self.job("ko")))
        self.assertEqual(len(self.reader.asked), before)

    def test_a_name_that_two_people_share_stays_on_the_pages(self):
        xrays = self.titled()
        self.near(xrays)
        core = xrays.core(FILE)
        core.items = [{"id": "a", "name": "Jon", "also": [], "kind": "person", "count": 5}, {"id": "b", "name": "John", "also": [], "kind": "person", "count": 5}]
        core.direction("zh-Hans")["names"] = {"a": {"name": "约翰", "also": {}, "is": ""}, "b": {"name": "约翰", "also": {}, "is": ""}}
        book = self.crew.book(FILE, "zh-Hans")
        book.keep({"one": ["约翰来了。"]}, 2)
        xrays._correct(core, "zh-Hans", core.spoken("zh-Hans"), {"Jon": "约恩"}, book)
        self.assertEqual((book.texts["one"], core.direction("zh-Hans")["names"]["a"]["name"]), (["约翰来了。"], "约恩"))


class Shelves(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        book_pages.create(self.home)
        with contextlib.closing(sqlite3.connect(self.home / "user-library.sqlite3")) as conn:
            conn.execute("CREATE TABLE items(id, title, authors, year, visibility, deleted_at)")
            conn.execute("CREATE TABLE item_files(item_id, sha256)")
            for number, (name, title, visibility, length) in enumerate((("own", "灯塔", "public", 4000), ("short", "灯塔", "public", 10), ("secret", "灯塔", "private", 4000), ("good", "灯塔", "public", 4000), ("other", "海港", "public", 4000))):
                conn.execute("INSERT INTO items VALUES(?,?,?,?,?,NULL)", (name, title, '["某人"]', 1980, visibility))
                conn.execute("INSERT INTO item_files VALUES(?,?)", (name, str(number) * 64))
                with contextlib.closing(book_pages.connect(self.home)) as index:
                    book_pages.add(index, str(number) * 64, [f"麦里杜来到第{number}座灯塔。" * length], 1.0)
            conn.commit()

    def test_only_a_whole_public_translation_is_a_witness(self):
        found = precedent_shelf.near(self.home, ["灯塔"], ["某人"], "0" * 64)
        self.assertEqual([card["item"] for card, _ in found], ["good"])
        counts = found[0][1](["麦里杜", "梅里杜"])
        self.assertGreaterEqual(counts["麦里杜"], 4000)
        self.assertEqual(counts["梅里杜"], 0)

    def test_another_author_or_no_title_is_nothing(self):
        self.assertEqual(precedent_shelf.near(self.home, ["灯塔"], ["别人家"], "0" * 64), [])
        self.assertEqual(precedent_shelf.near(self.home, [], ["某人"], "0" * 64), [])


class TheIndex(unittest.TestCase):
    def test_the_forms_are_counted_in_each_edition(self):
        asked = []

        class Purse:
            spent = 5

            def ask(self, sql, most=None):
                asked.append((sql, most))
                return [["md5:" + "a" * 32]] if len(asked) == 1 else [["md5:x", 300, [4, 0]], ["md5:y", 1, [0, 0]]]

        card = {"md5": "md5:x", "title": "灯塔", "author": "某人"}
        with patch.object(scry_lines, "Purse", Purse), patch.object(scry_lines, "record", lambda row, _: card), patch.object(scry_lines, "chosen", lambda rows, titles: list(rows)):
            self.assertEqual(scry_lines.precedent(["灯塔"], ["某人"], ["麦里杜", "it's"]), ([{**card, "parts": 300, "counts": [4, 0]}], 5))
        self.assertIn("countIf(position(text,'麦里杜')>0)", asked[1][0])
        self.assertNotIn("'it's'", asked[1][0])
        self.assertEqual(asked[1][1], scry_lines.OF_EDITIONS)

    def test_a_request_out_of_shape_is_refused(self):
        self.assertEqual(scry_lines.wanted_precedent({"titles": ["灯塔", 4], "authors": [" 某人 "], "forms": ["a  b", "a b", "x" * 61]}), (["灯塔"], ["某人"], ["a b"]))
        for said in ({}, {"titles": "x", "authors": ["x"], "forms": ["x"]}, {"titles": ["x"], "authors": [], "forms": ["x"]}):
            self.assertIsNone(scry_lines.wanted_precedent(said))


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-precedent-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp, "BABEL_LLM_API_KEY": "made-up", "BABEL_LLM_BASE_URL": "http://127.0.0.1:9"}))
        spec = importlib.util.spec_from_file_location("babel_server_precedent_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3", timeout=10)
        cls.conn.row_factory = sqlite3.Row
        cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'user_1','1@example.invalid','1','x','member','active')")
        cls.session = cls.mod.make_session(cls.conn, 1)
        for number, (name, visibility) in enumerate(((BOOK, "public"), (PAPER, "private"))):
            cls.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES(?,1,'book','A made-up book','[\"Nobody\"]',?)", (name, visibility))
            cls.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,page_count) VALUES(?,?,?,'a.pdf','pdf','application/pdf',10,?,22)", (f"file-{name}", name, f"uploads/{name}", str(number) * 64))
        cls.conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=? WHERE id=1", (deep_index.NANO,))
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.asked, self.standing = [], {"state": "open"}
        self.enterContext(patch.object(beyond, "ask_index", self.answer))
        self.enterContext(patch.object(self.mod.XRAYS, "standing", lambda job: self.standing))
        self.enterContext(patch.object(self.mod.XRAYS, "follow", lambda job, count: {"state": "known", "counts": [one.counts for one in count(["灯塔"], ["某人"], ["麦里杜", "伊凡"])]}))
        for name in (BOOK, PAPER):
            self.post("/translation/direction", name)

    def answer(self, _context, _user, part, asked):
        self.asked.append((part, asked))
        return 200, [{"title": "灯塔", "author": "某人", "counts": [3, 0]}, {"title": "broken", "counts": [3]}], "4000000"

    def post(self, path, book, **said):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        token = "synthetic-csrf-token-1234567890"
        conn.request("POST", f"/api/v2{path}", json.dumps({"book": book, "to": "zh-Hans"} | said), {
            "Cookie": f"babel_session={self.session}; babel_csrf={token}", "X-CSRF-Token": token, "Content-Type": "application/json", "X-Library-Account": "1"})
        answer = conn.getresponse()
        found = json.loads(answer.read())
        conn.close()
        return answer.status, found

    def test_nothing_leaves_before_a_press(self):
        self.assertEqual(self.post("/translation/precedent", BOOK), (200, {"state": "open"}))
        self.assertEqual(self.asked, [])

    def test_a_press_sends_titles_author_and_forms_and_no_more(self):
        self.assertEqual(self.post("/translation/precedent", BOOK, far=True), (200, {"state": "known", "counts": [{"麦里杜": 3, "伊凡": 0}]}))
        self.assertEqual(self.asked, [("precedent", {"titles": ["灯塔"], "authors": ["某人"], "forms": ["麦里杜", "伊凡"]})])

    def test_a_private_paper_stays_here(self):
        self.assertEqual(self.post("/translation/precedent", PAPER), (200, {"state": "none"}))
        status, said = self.post("/translation/precedent", PAPER, far=True)
        self.assertEqual((status, said["error"]["code"], self.asked), (403, "private_paper", []))

    def test_what_is_known_is_shown_for_a_private_paper_too(self):
        self.standing = {"state": "known", "changes": []}
        self.assertEqual(self.post("/translation/precedent", PAPER), (200, self.standing))


if __name__ == "__main__":
    unittest.main()
