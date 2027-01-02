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
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

import book_pages  # noqa: E402
from book_pages import Search  # noqa: E402

FILLER = "The keeper of the quiet road counted the stones of the bridge and wrote nothing down that winter. " * 4
LINE = "The lantern of the harbour is not a thing that waits; it is what we already carry, the lantern we trim together every evening."
HARBOUR = [FILLER, f"{FILLER} {LINE} {FILLER}", FILLER]
QUARRY = [f"{FILLER} A lan-\ntern burned in the quarry. {FILLER}", f"The caf\u00e9 at the harbour closed. {FILLER}"]
CHINESE = ["\u6e2f\u53e3\u7684\u706f\u7b3c\u5e76\u4e0d\u662f\u7b49\u5f85\u6211\u4eec\u7684 \u4e1c\u897f\uff1b\u5b83\u5c31\u662f\u6211\u4eec\u6bcf\u5929\u665a\u4e0a\u4e00\u8d77\n\u4fee\u526a\u7684\u706f\u7b3c\u3002" * 12]


class Made(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="book-pages-test-")))
        book_pages.create(self.data)
        self.conn = self.enterContext(contextlib.closing(book_pages.connect(self.data)))

    def add(self, **books):
        for name, pages in books.items():
            book_pages.add(self.conn, name, pages, 1.0)

    def found(self, query, allowed=None, without=()):
        return [(one.sha256, one.number, one.line["hit"]) for one in Search(self.conn, allowed, without).find(query)]


class ThePages(Made):
    def test_a_word_that_a_line_end_broke_is_whole_again(self):
        self.assertEqual(book_pages.tidy("har-\n bour har\ufffebour har\u00ad\nbour well-known"), "harbour harbour harbour well-known")
        self.assertEqual(book_pages.tidy("\u6e2f\u53e3 \u7684\n\u706f\u7b3c"), "\u6e2f\u53e3\u7684\u706f\u7b3c")

    def test_a_long_chapter_becomes_parts_that_keep_its_number(self):
        parts = book_pages.parts_of(["short page", FILLER * 20])
        self.assertEqual({number for number, _ in parts}, {1, 2})
        self.assertTrue(all(len(text) <= book_pages.LONGEST_PART + book_pages.TAIL + 1 for _, text in parts))
        self.assertTrue(parts[1][1].endswith(parts[2][1][:book_pages.TAIL].strip()))

    def test_a_book_without_words_is_remembered(self):
        self.assertFalse(book_pages.add(self.conn, "scan", ["", "12"], 1.0))
        self.assertEqual(tuple(self.conn.execute("SELECT state, parts FROM books").fetchone()), ("silent", 0))

    def test_a_book_that_goes_leaves_nothing(self):
        self.add(a=HARBOUR, b=QUARRY)
        book_pages.forget(self.conn, "a")
        self.assertEqual([name for name, _, _ in self.found("lantern")], ["b"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM pages").fetchone()[0], 2)
        self.add(b=HARBOUR)
        self.assertEqual(self.found("quarry"), [])

    def test_an_index_of_another_version_is_made_again(self):
        self.add(a=HARBOUR)
        self.conn.execute("PRAGMA user_version=77")
        self.conn.close()
        book_pages.create(self.data)
        with contextlib.closing(book_pages.connect(self.data)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM books").fetchone()[0], 0)


class TheSearch(Made):
    def setUp(self):
        super().setUp()
        self.add(a=HARBOUR, b=QUARRY, c=CHINESE)

    def test_a_word_finds_its_pages_in_each_script(self):
        self.assertEqual(sorted(self.found("lantern")), [("a", 2, "lantern"), ("b", 1, "lantern")])
        self.assertEqual(self.found("cafe"), [("b", 2, "caf\u00e9")])
        self.assertEqual(self.found("quar"), [("b", 1, "quarry")])
        self.assertEqual(self.found("\u706f\u7b3c"), [("c", 1, "\u706f\u7b3c")])
        self.assertEqual(self.found("\u7b3c\u706f"), [])
        self.assertEqual(self.found("\u706f\u7b3c\u6e2f\u53e3")[0][0], "c")

    def test_a_star_stands_for_each_ending(self):
        self.assertEqual([name for name, _, _ in self.found("lant* harb*")], [name for name, _, _ in self.found("lantern harbour")])
        self.assertEqual(self.found("lant harb"), [])
        self.assertEqual(sorted(self.found("lant*")), sorted(self.found("lantern")))

    def test_the_closest_pages_if_none_has_all_words(self):
        search = Search(self.conn, None)
        self.assertEqual(search.find("lantern trim zeppelin"), [])
        self.assertEqual([one.sha256 for one in search.nearly("lantern trim zeppelin")][0], "a")
        self.assertEqual(search.nearly("zeppelin"), [])

    def test_words_that_stand_together_come_first(self):
        self.assertEqual(self.found("the trim of a lantern")[0], ("a", 2, "lantern we trim"))
        self.assertEqual(self.found("harbour closed"), [("b", 2, "harbour closed")])

    def test_the_line_shows_its_words_and_where_to_open(self):
        line = Search(self.conn, None).find("trim lantern")[0].line
        self.assertEqual([line["hit"][first:last] for first, last in line["marks"]], ["lantern", "trim"])
        self.assertTrue(line["before"].startswith("\u2026") and line["after"].startswith(" together every evening."))
        self.assertTrue(line["seek"].startswith("lantern we trim together every evening"))
        self.assertLessEqual(sum(len(line[part]) for part in ("before", "hit", "after")), book_pages.SHOWN + 2)
        self.assertNotIn("\u2026", line["seek"])
        chinese = Search(self.conn, None).find("\u706f\u7b3c")[0].line
        self.assertEqual(chinese["marks"], [(0, 2)])

    def test_words_side_by_side_are_one_mark(self):
        line = Search(self.conn, None).find("harbour closed")[0].line
        self.assertEqual(line["marks"], [(0, len("harbour closed"))])

    def test_the_words_as_they_were_typed_come_first(self):
        self.add(d=[f"A message on the medium, and the message of each medium. {FILLER}"], e=[f"{FILLER} The medium is the message. {FILLER} {FILLER}"])
        self.assertEqual([name for name, _, _ in self.found("the medium is the message")], ["e", "d"])

    def test_a_list_of_page_numbers_comes_last(self):
        listed = "; ".join(f"pelican, {at}, {at + 3}" for at in range(40, 90))
        self.add(d=[listed], e=[f"{FILLER} A pelican slept. {FILLER}", listed], f=[listed, listed])
        self.assertEqual(self.found("pelican")[0], ("e", 1, "pelican"))

    def test_a_line_begins_and_ends_with_its_sentence_if_there_is_room(self):
        text = "Nobody came. On p. 12 the lantern burns (see below). It rained all night. " + "And then nothing else was written down for many a long year " * 5
        line = book_pages.around(text, text.index("lantern"), text.index(" burns"))
        self.assertEqual(line["before"] + line["hit"] + line["after"], "On p. 12 the lantern burns (see below). It rained all night.")
        chinese = "\u6ca1\u4eba\u6765\u3002\u90a3\u76cf\u706f\u7b3c\u4eae\u7740\u3002" + "\u540e\u6765\u4ec0\u4e48\u4e5f\u6ca1\u6709" * 20
        line = book_pages.around(chinese, 6, 8)
        self.assertEqual((line["before"], line["hit"], line["after"][:3]), ("\u90a3\u76cf", "\u706f\u7b3c", "\u4eae\u7740\u3002"))

    def test_a_word_at_the_head_of_a_page_belongs_to_that_page(self):
        self.add(d=[FILLER, f"A pelican slept on the roof. {FILLER} {FILLER}", FILLER])
        found = Search(self.conn, None).find("pelican")[0]
        self.assertEqual((found.number, found.line["before"], found.line["marks"]), (2, "A ", [(0, 7)]))
        self.assertEqual(self.found("pelican slept on the roof")[0][:2], ("d", 2))
        self.assertEqual(self.found('"a pelican slept"')[0][:2], ("d", 2))

    def test_a_long_line_keeps_a_little_room_around_it(self):
        line = book_pages.shown("before " * 40, "word " * 80, "after " * 40)
        self.assertLessEqual(len(line["before"]), book_pages.LEAST_ROOM + 1)
        self.assertLessEqual(len(line["after"]), book_pages.LEAST_ROOM + 1)
        self.assertEqual(book_pages.shown("", "all", "")["before"], "")

    def test_only_small_words_ask_nothing(self):
        for query in ("the", "of the", "  ", "?!", ""):
            self.assertEqual(self.found(query), [], query)

    def test_words_in_quotation_marks_stand_as_they_are(self):
        self.assertEqual(self.found("\u201cthing that waits; it is\u201d"), [("a", 2, "thing that waits; it is")])
        self.assertEqual(self.found('"waits thing that"'), [])

    def test_a_line_is_found_even_if_a_word_is_wrong(self):
        self.assertEqual(self.found(LINE)[0][:2], ("a", 2))
        wrong = LINE.replace("harbour", "garden")
        self.assertEqual(self.found(wrong)[0][:2], ("a", 2))
        self.assertEqual(self.found("Nobody ever asked the cartographer about seventeen forgotten estuaries"), [])

    def test_a_line_without_spaces(self):
        self.assertEqual(self.found("\u5b83\u5c31\u662f\u6211\u4eec\u6bcf\u5929\u665a\u4e0a\u4e00\u8d77\u4fee\u526a\u7684\u706f\u7b3c")[0][0], "c")

    def test_only_the_books_that_may_be_seen(self):
        self.assertEqual([name for name, _, _ in self.found("lantern", ["b"])], ["b"])
        self.assertEqual([name for name, _, _ in self.found("lantern", None, ["b"])], ["a"])
        self.assertEqual(self.found("lantern", []), [])

    def test_signs_of_the_search_language_are_only_words(self):
        for query in ('lantern" OR "x', "lantern AND NOT harbour", "body:lantern", "lantern*", "NEAR(lantern)"):
            with self.subTest(query=query):
                self.found(query)


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-book-pages-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp}))
        spec = importlib.util.spec_from_file_location("babel_server_book_pages_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3", timeout=10)
        cls.conn.row_factory = sqlite3.Row
        for uid, role in ((1, "member"), (2, "member"), (3, "admin")):
            cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,?,?,'active')", (uid, f"user_{uid}", f"{uid}@example.invalid", str(uid), "x", role))
        cls.tokens = {uid: cls.mod.make_session(cls.conn, uid) for uid in (1, 2, 3)}
        for name, visibility, title, gone in (("public", "public", "The Harbour", None), ("private", "private", "Letters", None), ("copy", "public", "The Harbour", None), ("gone", "public", "Old", "2026-01-01T00:00:00Z")):
            cls.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,deleted_at) VALUES(?,1,'book',?,'[\"Aiko Tanabe\"]',?,?)", (name, title, visibility, gone))
            cls.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'a.txt','txt','text/plain',10,?)", (f"file-{name}", name, f"uploads/{name}", name.ljust(64, "0")))
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        for path in Path(self.tmp).glob(book_pages.DATABASE + "*"):
            path.unlink()

    def ask(self, member, **query):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        conn.request("GET", "/api/v2/book-pages?" + urllib.parse.urlencode(query), headers={"Cookie": f"babel_session={self.tokens.get(member, 'nobody')}"})
        answer = conn.getresponse()
        said = json.loads(answer.read())
        conn.close()
        return answer.status, sorted(one["item"] for one in said["finds"]) if answer.status == 200 else None

    def lane(self, read):
        import book_pages_lane
        with patch.object(book_pages_lane, "server", self.mod):
            lane = book_pages_lane.Lane(Path(self.tmp), read)
            book_pages.create(lane.data)
            with contextlib.closing(self.mod.db()) as conn, contextlib.closing(book_pages.connect(lane.data)) as index:
                return lane.round(conn, index), {row["sha256"].rstrip("0"): (row["state"], row["tries"]) for row in index.execute("SELECT * FROM books")}

    def test_each_member_finds_only_what_they_may_read(self):
        self.assertEqual(self.ask(1, q="lantern"), (200, []))
        count, states = self.lane(lambda stored, data: HARBOUR)
        self.assertEqual((count, set(states)), (4, {"public", "private", "copy", "gone"}))
        self.assertEqual(self.ask(1, q="lantern"), (200, ["copy", "private", "public"]))
        for member in (2, 3):
            self.assertEqual(self.ask(member, q="lantern"), (200, ["copy", "public"]))
        self.assertEqual(self.ask(1, q="lantern", but="public"), (200, ["private"]))
        self.assertEqual(self.ask(None, q="lantern")[0], 401)
        self.assertEqual(self.lane(None)[0], 0)
        self.conn.execute("DELETE FROM item_files WHERE item_id='gone'")
        self.conn.commit()
        self.assertEqual(set(self.lane(None)[1]), {"public", "private", "copy"})

    def test_better_words_of_a_page_go_with_the_last_file(self):
        import page_texts
        here, gone = "public".ljust(64, "0"), "f" * 64
        for name in (here, gone):
            page_texts.keep(Path(self.tmp), name, {1: "better"})
        self.lane(lambda stored, data: page_texts.put_in(data, stored.sha256, HARBOUR))
        self.assertEqual(page_texts.put_in(Path(self.tmp), here, ["a", "b", "c"]), ["a", "better", "c"])
        self.assertEqual(page_texts.put_in(Path(self.tmp), gone, ["a", "b", "c"]), ["a", "b", "c"])
        self.assertEqual(self.ask(1, q="lantern"), (200, ["copy", "private"]))

    def test_a_file_that_cannot_be_read_waits(self):
        def read(stored, data):
            raise OSError("no")

        count, states = self.lane(read)
        self.assertEqual(set(states.values()), {("failed", 1)})
        self.assertEqual(self.lane(lambda stored, data: HARBOUR)[0], 0)
        with contextlib.closing(book_pages.connect(Path(self.tmp))) as index:
            index.execute("UPDATE books SET read_at=1")
        self.assertEqual(self.lane(lambda stored, data: HARBOUR)[0], count)


if __name__ == "__main__":
    unittest.main()
