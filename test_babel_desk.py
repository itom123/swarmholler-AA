from __future__ import annotations

import base64
import contextlib
import gzip
import hashlib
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
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / "babel"))
import beyond
import book_pages
import catalogues
import deep_index
import desk
import desk_books
import desk_keys
import recognise

HARBOUR, PAPER, OTHERS, CHAPTERS, BARE = (f"{number:08d}-0000-4000-8000-000000000000" for number in range(1, 6))
LANTERN = "The keeper counted the lanterns along the breakwater before the snow could silence them."
QUARRY = "An old surveyor had folded the unfinished map beneath the cracked observatory dome."
FILLER = "Nobody in the town remembered who had built the first of the walls or why they were so low. "
PAGES = ["A made-up title page with enough words to stand in the index of the library.", FILLER * 3 + LANTERN, FILLER * 60 + QUARRY]
ITEMS = [{"id": "a1", "name": "Ada Verrell", "also": ["Ada"], "kind": "person", "gender": "f", "is": "The keeper.", "count": 9, "first": 0.01, "facts": [{"at": 0.1, "quote": "Ada came", "text": "She comes."}, {"at": 0.9, "quote": "Ada left", "text": "She leaves."}], "with": []},
         {"id": "b2", "name": "Tom Pike", "also": [], "kind": "person", "gender": "m", "is": "A late guest.", "count": 3, "first": 0.8, "facts": [], "with": []}]


def stroke(words, top, tool="yellow", left=0.2, colour=(1, 2, 3)):
    return {"tool": tool, "c": list(colour), "w": 0.03, "pts": [left, top, left + 0.4, top], **({"t": words} if words else {})}


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-desk-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp}))
        spec = importlib.util.spec_from_file_location("babel_server_desk_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.mod.TRANSLATOR.start(Path(cls.tmp) / "translations")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3", timeout=10)
        cls.conn.row_factory = sqlite3.Row
        for uid in (1, 2):
            cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'x','member','active')", (uid, f"user_{uid}", f"{uid}@example.invalid", str(uid)))
        cls.sessions = {uid: cls.mod.make_session(cls.conn, uid) for uid in (1, 2)}
        book_pages.create(Path(cls.tmp))
        for number, (name, owner, visibility, publisher, extension, title, pages) in enumerate((
                (HARBOUR, 1, "private", "Harbour Press", "pdf", "The Winter Harbour", PAGES), (PAPER, 1, "private", None, "pdf", "My own letter", [page.replace("lanterns", "candles") for page in PAGES]),
                (OTHERS, 2, "private", "Harbour Press", "pdf", "A Book of Somebody Else", [page.replace("lanterns", "torches") for page in PAGES]), (CHAPTERS, 2, "public", None, "epub", "Evenings on the Quay", [page.replace("lanterns", "lamps") for page in PAGES]),
                (BARE, 2, "public", None, "pdf", "Pictures", []))):
            cls.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,publisher,year) VALUES(?,?,'book',?,?,?,?,1987)", (name, owner, title, json.dumps(["Aiko Tanabe"]), visibility, publisher))
            cls.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,page_count) VALUES(?,?,?,?,?,'application/pdf',10,?,3)", (f"file-{number}", name, f"uploads/{name}", f"a.{extension}", extension, str(number) * 64))
            with contextlib.closing(book_pages.connect(Path(cls.tmp))) as index:
                book_pages.add(index, str(number) * 64, pages, 1.0)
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
        self.enterContext(patch.object(beyond, "ask_index", self.answer))
        self.enterContext(patch.object(beyond, "ask_service", self.catalogues))
        self.works, self.silent = [], []
        self.enterContext(patch.object(desk, "GATE", desk_keys.Gate()))
        self.enterContext(patch.object(desk.orders, "has_room", lambda *_: True))
        for table in ("agent_keys", "answers", "deep_searches", "reading_shelf", "found_works", "arrivals", "orders", "file_sums"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.commit()
        desk._rows.clear()
        self.key = self.connect()["key"]

    def answer(self, _context, _user, part, asked):
        self.asked.append((part, asked))
        return 200, [{"title": "On Maps", "author": "Marek Dvorsky", "year": "1991", "lang": "en", "md5": "a" * 32, "format": "epub", "line": {"before": "He wrote: ", "hit": asked.get("text", ""), "after": " And slept.", "share": 1.0}}, {"title": "No line", "author": "X", "md5": "b" * 32}], "8000000"

    def catalogues(self, _context, _user, path, asked):
        self.asked.append((path, asked))
        return 200, {"works": self.works, "count": 40, "asked": ["local index"], "silent": self.silent, "seconds": 0.5}, None

    def send(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        conn.request(method, f"/api/v2{path}", None if body is None else json.dumps(body), {"Content-Type": "application/json", **(headers or {})})
        answer = conn.getresponse()
        raw = answer.read()
        conn.close()
        return answer.status, json.loads(raw) if raw else None, answer.headers

    def page(self, method, path, body=None, member=1, account=None):
        token = "synthetic-csrf-token-1234567890"
        return self.send(method, f"/desk{path}", body, {"Cookie": f"babel_session={self.sessions[member]}; babel_csrf={token}", "X-CSRF-Token": token, "X-Library-Account": str(account or member)})[:2]

    def connect(self, member=1, **more):
        status, said = self.page("POST", "/agents", {"name": "Claude", **more}, member)
        self.assertEqual(status, 201, said)
        return said

    def rpc(self, method, params=None, key=None, name=1, **headers):
        return self.send("POST", "/mcp", {"jsonrpc": "2.0", "method": method, "params": params or {}, **({} if name is None else {"id": name})}, {"Authorization": f"Bearer {key or self.key}", **headers})

    def call(self, tool, key=None, **said):
        status, answer, _ = self.rpc("tools/call", {"name": tool, "arguments": said}, key)
        self.assertEqual(status, 200, answer)
        result = answer["result"]
        self.assertFalse(result.get("isError"), result)
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result["structuredContent"]

    def refused(self, tool, key=None, **said):
        result = self.rpc("tools/call", {"name": tool, "arguments": said}, key)[1]["result"]
        self.assertTrue(result.get("isError"), result)
        return result["content"][0]["text"]


class Talking(Members):
    def test_an_agent_says_hello_and_is_known_by_its_name(self):
        status, said, _ = self.rpc("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude-code", "version": "1"}})
        self.assertEqual((status, said["id"], said["result"]["protocolVersion"], said["result"]["serverInfo"]["name"]), (200, 1, "2025-06-18", "library"))
        self.assertEqual(self.rpc("initialize", {"protocolVersion": "1999-01-01"})[1]["result"]["protocolVersion"], desk.VERSIONS[0])
        self.assertEqual(self.rpc("notifications/initialized", name=None)[:2], (202, None))
        self.assertEqual(self.rpc("ping")[1]["result"], {})
        [agent] = self.page("GET", "/agents")[1]["agents"]
        self.assertEqual((agent["name"], agent["client"], agent["mayLookBeyond"], bool(agent["lastUsedAt"])), ("Claude", "claude-code", False, True))

    def test_only_a_known_key_opens_the_desk(self):
        for key in ("x", "ba_" + "a" * 43):
            status, _, headers = self.rpc("ping", key=key)
            self.assertEqual((status, headers["WWW-Authenticate"]), (401, 'Bearer realm="library"'))
        self.assertEqual(self.send("GET", "/mcp", headers={"Authorization": f"Bearer {self.key}"})[0], 405)
        self.assertEqual(self.rpc("ping", Origin="https://elsewhere.example")[0], 403)
        self.assertEqual(self.send("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Cookie": f"babel_session={self.sessions[1]}"})[0], 401)

    def test_a_key_opens_nothing_else(self):
        for path in ("/me", "/desk/agents", "/client-state", "/tablet/catalogue"):
            said = self.send("GET", path, headers={"Authorization": f"Bearer {self.key}", "X-Library-Account": "1"})
            self.assertTrue(said[0] in (401, 403) or said[1].get("viewer") is None, path)

    def test_a_request_out_of_shape_is_refused(self):
        send = lambda body: self.send("POST", "/mcp", body, {"Authorization": f"Bearer {self.key}"})[:2]
        self.assertEqual(send({"id": 1, "method": "ping"})[0], 400)
        self.assertEqual(self.rpc("resources/list")[1]["error"]["code"], desk.NO_METHOD)
        self.assertEqual(self.rpc("tools/call", {"name": "delete_books"})[1]["error"]["code"], desk.BAD_PARAMS)
        self.assertIn("whole number", self.refused("read_pages", book=HARBOUR, page="first"))

    def test_broken_signs_and_endless_numbers_are_refused_at_the_door(self):
        for said in ({"book": "\ud800", "page": 1}, {"book": HARBOUR, "page": float("inf")}, {"book": HARBOUR, "page": float("nan")}):
            self.assertEqual(self.rpc("tools/call", {"name": "read_pages", "arguments": said})[0], 400, said)
        self.assertEqual(self.rpc("initialize", {"clientInfo": {"name": "\ud800"}})[0], 400)
        self.assertEqual(self.rpc("ping", name="\ud800")[0], 400)

    def test_the_tools_say_what_they_do(self):
        tools = {tool["name"]: tool for tool in self.rpc("tools/list")[1]["result"]["tools"]}
        self.assertNotIn("look_beyond", tools)
        self.assertEqual([name for name, tool in tools.items() if not tool["annotations"]["readOnlyHint"]], ["lay_on_the_shelf"])
        self.assertIn("look_beyond", {tool["name"] for tool in self.rpc("tools/list", key=self.connect(mayLookBeyond=True)["key"])[1]["result"]["tools"]})

    def test_too_many_questions_wait(self):
        with patch.object(desk_keys, "CALLS_A_MINUTE", 2):
            self.assertEqual([self.rpc("ping")[0] for _ in range(3)], [200, 200, 429])


class Keys(Members):
    def test_the_key_is_shown_once_and_kept_as_a_hash(self):
        self.assertRegex(self.key, desk_keys.KEY)
        self.assertNotIn(self.key, json.dumps(self.page("GET", "/agents")[1]))
        row = self.conn.execute("SELECT * FROM agent_keys").fetchone()
        self.assertNotIn(self.key, [str(value) for value in tuple(row)])

    def test_a_removed_agent_is_out_at_once(self):
        [agent] = self.page("GET", "/agents")[1]["agents"]
        self.assertEqual(self.page("DELETE", f"/agents/{agent['id']}", member=2)[0], 404)
        self.assertEqual(self.page("DELETE", f"/agents/{agent['id']}")[0], 200)
        self.assertEqual((self.rpc("ping")[0], self.page("GET", "/agents")[1]), (401, {"agents": []}))

    def test_a_suspended_member_has_no_agents(self):
        self.conn.execute("UPDATE users SET status='suspended' WHERE id=1")
        self.conn.commit()
        try:
            self.assertEqual(self.rpc("ping")[0], 401)
        finally:
            self.conn.execute("UPDATE users SET status='active' WHERE id=1")
            self.conn.commit()

    def test_names_and_numbers_have_limits(self):
        self.assertEqual(self.page("POST", "/agents", {"name": " "})[0], 400)
        self.assertEqual(self.page("POST", "/agents", {"name": "x", "mayLookBeyond": "yes"})[0], 400)
        for _ in range(desk_keys.MOST_KEYS - 1):
            self.connect()
        self.assertEqual(self.page("POST", "/agents", {"name": "one more"})[0], 409)
        self.assertEqual(self.page("GET", "/agents", account=2)[0], 403)


class Books(Members):
    def test_an_agent_sees_the_published_books_of_its_member_only(self):
        found = self.call("find_books")
        self.assertEqual({book["title"] for book in found["books"]}, {"The Winter Harbour", "Evenings on the Quay", "Pictures"})
        self.assertEqual([book["book"] for book in self.call("find_books", words="harbour", author="tanabe")["books"]], [HARBOUR])
        self.assertEqual([book["book"] for book in self.call("find_books", words="harb*", author="tana*")["books"]], [HARBOUR])
        for name in (PAPER, OTHERS, "nothing"):
            self.assertIn("no book with this id", self.refused("read_pages", book=name, page=1))

    def test_a_private_thesis_stays_here_although_it_names_its_university(self):
        for field, said in (("extra", '{"thesis_file": "x"}'), ("subtitle", "A doctoral dissertation")):
            with self.subTest(field=field):
                self.conn.execute(f"UPDATE items SET {field}=? WHERE id=?", (said, HARBOUR))
                self.conn.commit()
                try:
                    self.assertNotIn(HARBOUR, [book["book"] for book in self.call("find_books")["books"]])
                    self.assertIn("no book with this id", self.refused("read_pages", book=HARBOUR, page=1))
                    row = self.conn.execute("SELECT * FROM items WHERE id=?", (HARBOUR,)).fetchone()
                    self.assertFalse(beyond.is_published(row) or recognise.may_leave(row))
                finally:
                    self.conn.execute(f"UPDATE items SET {field}=? WHERE id=?", ("{}" if field == "extra" else None, HARBOUR))
                    self.conn.commit()

    def test_a_line_comes_with_its_book_its_page_and_its_address(self):
        lines = {line["book"]: line for line in self.call("find_lines", words="keeper breakwater snow")["lines"]}
        self.assertEqual(set(lines), {HARBOUR, CHAPTERS})
        self.assertEqual((lines[HARBOUR]["page"], lines[CHAPTERS]["chapter"]), (2, 2))
        self.assertIn("The keeper counted the lanterns", lines[HARBOUR]["line"])
        self.assertRegex(lines[HARBOUR]["address"], rf"^http://127\.0\.0\.1:\d+/read/{HARBOUR}\?page=2&line=")
        self.assertEqual([line["book"] for line in self.call("find_lines", words="keeper breakwater", book=CHAPTERS)["lines"]], [CHAPTERS])
        self.assertEqual(self.call("find_lines", words="zeppelin")["lines"], [])

    def test_wordings_are_searched_together_and_a_star_stands_for_the_ending(self):
        found = self.call("find_lines", words=["zeppelin", "keep* breakwat*"])
        self.assertEqual({line["found_by"] for line in found["lines"]}, {"keep* breakwat*"})
        self.assertNotIn("No page", found["note"])
        self.assertEqual(self.call("find_lines", words=["keep*"])["lines"][0]["line"], self.call("find_lines", words="keeper")["lines"][0]["line"])
        self.assertIn("star", self.call("find_lines", words=["zeppelin"])["note"])
        self.assertIn("at least one word", self.refused("find_lines", words=["", "  "]))

    def test_a_page_has_the_number_that_is_printed_on_it(self):
        leaves = [*(["A title page with enough words on it to stand in the index."] * 4), *(f"{number} THE WINTER HARBOUR {FILLER} {'The pilot kept nine brass keys.' if number == 12 else ''}" if number % 2 else f"{FILLER} {'The pilot kept nine brass keys.' if number == 12 else ''} {number}" for number in range(1, 31))]
        with contextlib.closing(book_pages.connect(Path(self.tmp))) as index:
            book_pages.add(index, "0" * 64, leaves, 1.0)
        try:
            [line] = self.call("find_lines", words="pilot brass keys")["lines"]
            self.assertEqual((line["page"], line["printed_page"]), (16, 12))
            self.assertEqual([(page["page"], page["printed_page"]) for page in self.call("read_pages", book=HARBOUR, page=16, count=2)["pages"]], [(16, 12), (17, 13)])
            self.call("lay_on_the_shelf", question="Which keys?", finds=[{"book": HARBOUR, "line": "The pilot kept nine brass keys.", "reason": "It counts them."}])
            self.assertEqual(self.page("GET", "/answers")[1]["answers"][0]["finds"][0]["printed_page"], 12)
            self.assertEqual(self.call("read_pages", book=HARBOUR, page=2)["pages"], [{"page": 2, "text": leaves[1]}])
        finally:
            with contextlib.closing(book_pages.connect(Path(self.tmp))) as index:
                book_pages.add(index, "0" * 64, PAGES, 1.0)

    def test_the_closest_pages_are_told_if_none_has_all_the_words(self):
        found = self.call("find_lines", words="candles breakwater")
        self.assertTrue(found["lines"])
        self.assertIn("No page has all", found["note"])

    def test_a_name_has_no_near_misses(self):
        found = self.call("find_lines", words=["Ayoung Breakwater", "Marek Breakwater Lanterns"])
        self.assertEqual(found["lines"], [])
        self.assertIn("No page has these words", found["note"])
        self.assertTrue(self.call("find_lines", words=["Ayoung Breakwater", "candles breakwater"])["lines"])

    def test_the_library_says_how_deep_a_topic_is(self):
        page = "The glass towns of the north were drawn by many hands before the flood came over them and ruined every roof that the old masons had left beside the slow river. "
        with contextlib.closing(book_pages.connect(Path(self.tmp))) as index:
            for number in (0, 2, 3, 4):
                book_pages.add(index, str(number) * 64, [page + str(leaf) for leaf in range(12)], 1.0)
        try:
            found = self.call("find_lines", words=["glass towns", "flood", "lanterns"])
            self.assertEqual((found["depth"], found["thin"]), ({"glass towns": 3, "flood": 3, "lanterns": 0}, True))
            self.assertIn("search_catalogues", found["note"])
            with patch.object(desk_books, "DEEP", 3):
                found = self.call("find_lines", words=["glass towns"])
                self.assertEqual((found["depth"], "thin" in found, "note" in found), ({"glass towns": 3}, False, False))
                self.assertTrue(self.call("find_lines", words=["glass ruined"])["thin"])
                self.assertNotIn("thin", self.call("find_lines", words=["glass hands flood"]))
                self.assertNotIn("depth", self.call("find_lines", words="glass towns", book=HARBOUR))
            with patch.object(desk_books, "DEPTH_SECONDS", -1), patch.object(book_pages, "STEPS", 1):
                self.assertNotIn("thin", self.call("find_lines", words="glass towns"))
        finally:
            with contextlib.closing(book_pages.connect(Path(self.tmp))) as index:
                for number, change in ((0, "lanterns"), (2, "torches"), (3, "lamps")):
                    book_pages.add(index, str(number) * 64, [text.replace("lanterns", change) for text in PAGES], 1.0)
                book_pages.add(index, "4" * 64, [], 1.0)

    def test_pages_come_whole_and_in_parts(self):
        found = self.call("read_pages", book=HARBOUR, page=1, count=2)
        self.assertEqual([(page["page"], page["text"]) for page in found["pages"]], [(1, PAGES[0]), (2, PAGES[1])])
        text, after = "", 0
        with patch.object(desk_books, "MOST_LETTERS", 2000):
            while True:
                [page] = self.call("read_pages", book=HARBOUR, page=3, after=after)["pages"]
                text = f"{text} {page['text']}".strip()
                after = page.get("more")
                if not after:
                    break
        self.assertEqual(text, PAGES[2])

    def test_a_day_has_an_end(self):
        with patch.object(desk_keys, "LETTERS_A_DAY", 50):
            self.assertEqual(len(self.call("read_pages", book=HARBOUR, page=1)["pages"][0]["text"]) <= 50, True)
            self.call("read_pages", book=HARBOUR, page=1)
            self.assertIn("limit", self.refused("read_pages", book=HARBOUR, page=1))

    def test_a_book_of_pictures_says_so(self):
        self.assertIn("pictures without words", self.refused("read_pages", book=BARE, page=1))

    def read(self, sha256, **book):
        self.conn.execute("INSERT OR IGNORE INTO reading_names(user_id,sha256,book_id) VALUES(1,?,?)", (sha256, HARBOUR))
        marks = book.pop("marks", None)
        self.conn.execute("INSERT INTO reading_shelf(user_id,sha256,book,marks,marks_tag,updated_at) VALUES(1,?,?,?,?,'2027-01-01')", (sha256, json.dumps(book), marks and gzip.compress(json.dumps(marks).encode()), "x" if marks else None))
        self.conn.commit()

    def test_names_tell_nothing_that_comes_later(self):
        core = self.mod.XRAYS.core("0" * 64)
        self.addCleanup(setattr, core, "items", [])
        self.assertIn("no X-ray", self.refused("names", book=HARBOUR))
        core.items = ITEMS
        self.read("0" * 64, pages=100, spread=20)
        found = self.call("names", book=HARBOUR, name="ada")
        self.assertEqual((found["read"], [(one["name"], [fact["says"] for fact in one["facts"]]) for one in found["names"]]), (0.41, [("Ada Verrell", ["She comes."])]))
        self.assertEqual([one["name"] for one in self.call("names", book=HARBOUR)["names"]], ["Ada Verrell"])
        self.assertEqual([one["name"] for one in self.call("names", book=HARBOUR, whole=True)["names"]], ["Ada Verrell", "Tom Pike"])

    def test_marked_lines_are_joined_and_handwriting_stays(self):
        self.read("0" * 64, pages=100, aspect=0.7, marks=[[7, [stroke("the lanterns along the break-", 0.3), stroke("water before the snow", 0.325), stroke("another line", 0.8), stroke("a secret note", 0.5, "pencil"), stroke(None, 0.9)]]])
        found = self.call("marks")["marks"]
        self.assertEqual([(one["book"], one["page"], one["line"]) for one in found], [(HARBOUR, 7, "the lanterns along the breakwater before the snow"), (HARBOUR, 7, "another line")])
        self.assertEqual([len(self.call("marks", words=words)["marks"]) for words in ("lantern", "lant*")], [1, 1])
        self.assertEqual(self.call("marks", book=CHAPTERS)["marks"], [])


class Shelf(Members):
    FIND = {"book": HARBOUR, "line": "counted the lanterns along the breakwater", "reason": "It counts them."}

    def test_an_answer_stands_on_the_shelf_with_its_proof(self):
        made = self.call("lay_on_the_shelf", question="  Who counts the lanterns? ", finds=[self.FIND, {"book": CHAPTERS, "line": QUARRY, "reason": "The map."}])
        [answer] = self.page("GET", "/answers")[1]["answers"]
        self.assertEqual((answer["id"], answer["question"], answer["agent"], answer["isNew"]), (made["shelf"], "Who counts the lanterns?", "Claude", True))
        first, second = answer["finds"]
        self.assertEqual((first["item"], first["page"], first["line"]["hit"], first["reason"]), (HARBOUR, 2, self.FIND["line"], "It counts them."))
        self.assertEqual((second["item"], second["chapter"]), (CHAPTERS, 3))
        self.assertEqual(self.page("GET", "/answers", member=2)[1], {"answers": [], "isHeard": False})
        self.page("POST", "/answers")
        self.assertFalse(self.page("GET", "/answers")[1]["answers"][0]["isNew"])
        self.assertEqual(self.page("DELETE", f"/answers/{made['shelf']}", member=2)[0], 404)
        self.assertEqual(self.page("DELETE", f"/answers/{made['shelf']}")[0], 200)
        self.assertEqual(self.page("GET", "/answers")[1], {"answers": [], "isHeard": True})

    def test_a_line_that_does_not_stand_in_the_book_is_refused(self):
        for line, why in (("The keeper sold all the lanterns to a stranger from the north.", "does not stand in"), ("the", "too short"), ("", "too short")):
            self.assertIn(why, self.refused("lay_on_the_shelf", question="Who?", finds=[self.FIND, {**self.FIND, "line": line}]))
        self.assertIn("no reason", self.refused("lay_on_the_shelf", question="Who?", finds=[{**self.FIND, "reason": " "}]))
        self.assertIn("no book", self.refused("lay_on_the_shelf", question="Who?", finds=[{**self.FIND, "book": PAPER}]))
        self.assertIn("1 to 12", self.refused("lay_on_the_shelf", question="Who?", finds=[]))
        self.assertEqual(self.page("GET", "/answers")[1], {"answers": [], "isHeard": True})

    def test_the_oldest_answers_go(self):
        with patch.object(desk.desk_answers, "MOST_ANSWERS", 2):
            for number in range(3):
                self.call("lay_on_the_shelf", question=f"Question {number}", finds=[self.FIND])
        self.assertEqual(len(self.page("GET", "/answers")[1]["answers"]), 2)


def work(title, author, state="ready", reason="", way=None, **more):
    edition = {"title": title, "year": 1987, "format": "pdf", "size": 41_000_000, "language": "en", "md5": hashlib.md5(title.encode()).hexdigest(), "state": state, "reason": reason, "place": "a" * 40, "seeds": 9}
    edition["way"] = way or {"mode": "file", "md5": edition["md5"], "id": f"md5:{edition['md5']}", "name": "made-up.pdf"}
    return {"name": title.lower(), "title": title, "author": author, "year": 1987, "language": "en", "kind": "book", "found_by": ["lantern"], "points": 2.0, "copies": 3, "state": state, "reason": reason, "at_source_z": False, "editions": [edition | more]}


class Catalogues(Members):
    def states(self, **said):
        return {one["title"]: one["state"] for one in self.call("search_catalogues", **{"words": ["lantern"], **said})["works"]}

    def test_each_work_says_what_can_be_done_with_it(self):
        self.works = [
            work("The Winter Harbour", "Tanabe, Aiko"), work("Lantern Making", "Tom Pike"), work("Lantern Songs", "Ada Verrell", "uncertain", "few_seeds"),
            work("Lantern Law", "Iva Brandt", "not_available", "no_seeds", doi="10.5555/lantern"), work("Lantern Light", "Ada Verrell", way={"mode": "manycopies", "kind": "book", "key": "libgenrs:nonfiction:7"})]
        found = self.call("search_catalogues", words=["lantern", "lantern "], author="", languages=["en"], from_year=1980, limit=5)
        self.assertEqual(self.asked, [("wide", {"words": ["lantern"], "author": "", "kind": "book", "languages": ["en"], "from_year": 1980, "to_year": 0, "limit": 20, "least": 5})])
        self.assertEqual([(one["state"], one.get("time"), one.get("reason")) for one in found["works"]], [
            ("here", None, None), ("ready", "a few minutes", None), ("uncertain", "can take hours", None), ("not_available", None, "No source has it now."), ("ready", "a few seconds", None)])
        here, ready, *_ = found["works"]
        self.assertEqual((here["book"], here["address"].endswith(f"/read/{HARBOUR}"), "work" in here), (HARBOUR, True, False))
        self.assertEqual((ready["size_mb"], found["works"][3]["link"]), (41.0, "https://doi.org/10.5555/lantern"))
        self.assertEqual(self.call("search_catalogues", words=["lantern"])["works"][1]["work"], ready["work"])

    def test_no_sum_no_place_and_no_way_is_told(self):
        self.works = [work("Lantern Making", "Tom Pike"), work("Lantern Law", "Iva Brandt", "not_available", "no_way")]
        said = json.dumps(self.call("search_catalogues", words=["lantern"]))
        for secret in ("md5", "a" * 40, "made-up.pdf", "seeds", "way"):
            self.assertNotIn(secret, said.replace("no_way", ""))

    def test_a_book_is_known_by_its_file_its_number_or_its_name(self):
        self.conn.execute("UPDATE items SET isbn='0-306-40615-2' WHERE id=?", (HARBOUR,))
        self.conn.execute("INSERT INTO file_sums(sha256,md5) VALUES(?,?)", ("3" * 64, "3" * 32))
        self.conn.commit()
        self.addCleanup(lambda: (self.conn.execute("UPDATE items SET isbn=NULL"), self.conn.commit()))
        self.works = [
            work("Another Name of It", "Nobody", isbns=["9780306406157"]), work("Quay Nights", "Nobody", md5="3" * 32), work("Evenings on the Quay: A Novel", "Aiko Tanabe"), work("Evenings on the Quay, vol. 2", "Aiko Tanabe"), work("Evenings on the Quay", "Tom Pike")]
        self.assertEqual(list(self.states().values()), ["here", "here", "here", "ready", "ready"])
        self.works = [{**work("Evenings on the Quay", "Aiko Tanabe"), "language": "de"}]
        self.conn.execute("UPDATE items SET language='en' WHERE id=?", (CHAPTERS,))
        self.conn.commit()
        self.assertEqual(self.states(), {"Evenings on the Quay": "ready"})

    def test_private_books_of_others_and_private_papers_are_never_named(self):
        self.works = [work("A Book of Somebody Else", "Aiko Tanabe"), work("My own letter", "Aiko Tanabe")]
        self.assertEqual(self.states(), {"A Book of Somebody Else": "ready", "My own letter": "ready"})

    def test_what_is_on_its_way_says_so(self):
        self.works = [work("Lantern Making", "Tom Pike")]
        found = f"md5:{self.works[0]['editions'][0]['md5']}"
        self.conn.execute("INSERT INTO arrivals(id,user_id,found,result,details,state,created_at) VALUES('x',1,?,'{}','{\"kind\":\"book\"}','coming','2027-01-01')", (found,))
        self.conn.commit()
        self.assertEqual(self.states(), {"Lantern Making": "on_the_way"})
        self.assertEqual(self.call("search_catalogues", self.connect(2)["key"], words=["lantern"])["works"][0]["state"], "ready")

    def test_a_file_that_is_too_large_is_not_offered(self):
        self.works = [work("Lantern Making", "Tom Pike", size=3 * 1024 ** 3)]
        [one] = self.call("search_catalogues", words=["lantern"])["works"]
        self.assertEqual((one["state"], one["reason"]), ("not_available", "The file is too large for the vault."))

    def test_the_works_are_kept_for_their_member_for_two_weeks(self):
        self.works = [work("Lantern Making", "Tom Pike"), work("The Winter Harbour", "Aiko Tanabe")]
        name = self.call("search_catalogues", words=["lantern"])["works"][0]["work"]
        self.assertEqual(catalogues.work_named(self.conn, 1, name)["title"], "Lantern Making")
        self.assertIsNone(catalogues.work_named(self.conn, 2, name))
        self.assertIsNone(catalogues.work_named(self.conn, 1, "w_x' OR 1=1"))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM found_works").fetchone()[0], 1)
        catalogues.keep(self.conn, 1, [], datetime.now(timezone.utc) + timedelta(days=15))
        self.assertIsNone(catalogues.work_named(self.conn, 1, name))

    def test_the_deep_index_is_asked_once_if_little_is_found_and_the_member_allows_it(self):
        self.works = [work("Lantern Making", "Tom Pike")]
        self.call("search_catalogues", words=["lantern", "lamp"])
        self.assertEqual([path for path, _ in self.asked], ["wide"])
        self.asked.clear()
        found = self.call("search_catalogues", self.connect(mayLookBeyond=True)["key"], words=["lantern", "lamp"])
        self.assertEqual([path for path, _ in self.asked], ["wide", "", "wide"])
        self.assertEqual(self.asked[1][1], {"q": "lantern", "author": ""})
        self.assertEqual(self.asked[2][1]["more"][0], {"title": "On Maps", "author": "Marek Dvorsky", "year": "1991", "lang": "en", "format": "epub", "md5": "a" * 32})
        self.assertEqual(found["asked"], ["local index", "deep index"])
        self.works = [work(f"Lantern {number}", "Tom Pike") for number in range(5)]
        self.asked.clear()
        self.call("search_catalogues", self.connect(mayLookBeyond=True)["key"], words=["lantern"])
        self.assertEqual([path for path, _ in self.asked], ["wide"])

    def test_silence_and_nothing_are_said(self):
        self.silent = ["copies"]
        found = self.call("search_catalogues", words=["lantern"])
        self.assertIn("No catalogue has these words", found["note"])
        self.assertIn("copies", found["note"])

    def test_odd_requests_are_refused_in_words(self):
        for said in ({}, {"words": []}, {"words": [3]}, {"words": ["x"], "limit": "many"}, {"words": ["x"], "from_year": 1.5}, {"author": ["x"]}):
            self.refused("search_catalogues", **said)
        self.assertEqual(self.asked, [])

    def test_a_service_that_does_not_answer_is_told(self):
        for answer in (lambda *_: (_ for _ in ()).throw(OSError()), lambda *_: (429, {"error": "The library is searching for others."}, None), lambda *_: (200, ["no works"], None)):
            with patch.object(beyond, "ask_service", answer):
                self.assertRegex(self.refused("search_catalogues", words=["lantern"]), "did not answer|for others")


class Ordering(Members):
    FIND = {"book": HARBOUR, "line": "counted the lanterns along the breakwater", "reason": "It counts them."}

    def setUp(self):
        super().setUp()
        self.works = [work("Lantern Making", "Tom Pike"), work("Lantern Songs", "Ada Verrell", "uncertain", "few_seeds"), work("The Winter Harbour", "Aiko Tanabe"), work("Lantern Law", "Iva Brandt", "not_available", "no_seeds")]
        self.may = self.connect(mayOrder=True)
        self.making, self.songs, *_ = (one.get("work") for one in self.call("search_catalogues", words=["lantern"])["works"])

    def shelf(self):
        return {find["row"]["title"]: find for answer in self.page("GET", "/answers")[1]["answers"] for find in answer["finds"] if "work" in find}

    def lay(self, *names):
        return self.call("lay_on_the_shelf", question="Who sings?", finds=[*([self.FIND] if not names else []), *({"work": name, "reason": "It can come."} for name in names or (self.making, self.songs))])

    def told(self, state, **more):
        self.conn.execute(f"UPDATE orders SET state=?{''.join(f', {name}=?' for name in more)}", (state, *more.values()))
        self.conn.commit()

    def test_only_an_agent_with_leave_sees_the_tools_that_add(self):
        names = {key: {tool["name"] for tool in self.rpc("tools/list", key=key)[1]["result"]["tools"]} for key in (self.key, self.may["key"])}
        self.assertEqual(names[self.may["key"]] - names[self.key], {"send_to_vault", "on_the_way", "keep_page"})
        hello = [self.rpc("initialize", {"protocolVersion": desk.VERSIONS[0]}, key)[1]["result"]["instructions"] for key in (self.key, self.may["key"])]
        self.assertEqual(["send_to_vault" in one for one in hello], [False, True])
        self.assertIn("Add to vault", self.refused("send_to_vault", works=[self.making]))
        self.assertIn("Add to vault", self.refused("keep_page", address="https://museum.example/lamps"))

    def test_the_member_gives_and_takes_the_leave(self):
        name = self.page("GET", "/agents")[1]["agents"][0]["id"]
        for body, status in (({"mayOrder": True}, 200), ({"mayOrder": "yes"}, 400), ({"role": True}, 400), ({}, 400)):
            self.assertEqual(self.page("PATCH", f"/agents/{name}", body)[0], status, body)
        self.assertEqual(self.page("PATCH", f"/agents/{name}", {"mayOrder": False}, member=2)[0], 404)
        self.assertEqual({(one["mayOrder"], one["mayLookBeyond"]) for one in self.page("GET", "/agents")[1]["agents"]}, {(True, False)})

    def test_an_agent_orders_and_hears_what_became_of_it(self):
        sent = self.call("send_to_vault", self.may["key"], works=[self.making, self.making, "w_000000000000"], question="Who sings?")
        self.assertEqual([(one["work"], one["state"]) for one in sent["works"]], [(self.making, "on_the_way"), ("w_000000000000", "refused")])
        self.assertEqual(sent["left_today"], desk.orders.A_DAY - 1)
        row = self.conn.execute("SELECT question, agent_id FROM orders").fetchone()
        self.assertEqual(tuple(row), ("Who sings?", self.may["id"]))
        for state, more, told in (("coming", {}, {"state": "on_the_way"}), ("failed", {"reason": "silent"}, {"state": "did_not_come", "reason": "No source sent it."}), ("ready", {"item_id": HARBOUR}, {"state": "here", "book": HARBOUR, "is_readable": True})):
            self.told(state, **more)
            [one] = self.call("on_the_way", self.may["key"])["works"]
            self.assertEqual({name: one.get(name) for name in told}, told)
        self.assertEqual(self.call("on_the_way", self.connect(2, mayOrder=True)["key"])["works"], [])

    def test_odd_orders_are_refused_in_words(self):
        for works in (None, [], "w_1", [3], [self.making] * 11):
            self.assertIn("1 to 10", self.refused("send_to_vault", self.may["key"], works=works))

    def test_works_stand_on_the_shelf_after_the_books_and_say_their_state(self):
        self.lay()
        first, *works = self.page("GET", "/answers")[1]["answers"][0]["finds"]
        self.assertEqual(first["item"], HARBOUR)
        self.assertEqual(works, [
            {"work": self.making, "reason": "It can come.", "row": {"title": "Lantern Making", "author": "Tom Pike", "year": "1987", "lang": "en"}, "state": "ready"},
            {"work": self.songs, "reason": "It can come.", "row": {"title": "Lantern Songs", "author": "Ada Verrell", "year": "1987", "lang": "en"}, "state": "ready", "isSlow": True}])
        self.assertIn("cannot come", self.refused("lay_on_the_shelf", question="Who?", finds=[{"work": catalogues.name_of(self.works[3]), "reason": "No."}]))
        self.assertIn("not known", self.refused("lay_on_the_shelf", question="Who?", finds=[{"work": "w_000000000000", "reason": "No."}]))

    def test_the_member_adds_a_work_from_the_shelf_and_stops_it(self):
        self.lay()
        self.conn.execute("DELETE FROM found_works")
        self.conn.commit()
        self.assertEqual(self.page("POST", f"/orders/{self.making}")[0], 200)
        self.assertEqual(self.shelf()["Lantern Making"]["state"], "waits")
        self.assertEqual(self.page("GET", "/orders")[1], {"orders": {self.making: {"state": "waits"}}})
        self.assertEqual(self.page("GET", "/orders", member=2)[1], {"orders": {}})
        self.assertEqual(self.page("DELETE", f"/orders/{self.making}", member=2)[0], 404)
        self.assertEqual(self.page("DELETE", f"/orders/{self.making}")[0], 200)
        self.assertEqual(self.page("GET", "/orders")[1], {"orders": {self.making: {}}})
        self.assertEqual(self.shelf()["Lantern Making"]["state"], "ready")
        self.assertEqual(self.page("DELETE", f"/orders/{self.making}")[0], 404)
        for name in ("w_1", "x", HARBOUR):
            self.assertEqual(self.page("POST", f"/orders/{name}")[0], 404)
        self.assertEqual(self.page("POST", "/orders/w_000000000000"), (409, {"error": {"code": "refused", "message": desk.orders.NOT_KNOWN}}))

    def test_a_work_on_the_shelf_becomes_the_book_or_says_why_it_did_not_come(self):
        self.lay()
        self.page("POST", f"/orders/{self.making}")
        self.told("failed", reason="silent")
        self.assertEqual({name: self.shelf()["Lantern Making"].get(name) for name in ("state", "why", "item")}, {"state": "failed", "why": "silent", "item": None})
        self.told("ready", item_id=HARBOUR)
        self.assertEqual({name: self.shelf()["Lantern Making"].get(name) for name in ("state", "why", "item")}, {"state": "here", "why": None, "item": HARBOUR})

    def test_a_work_that_came_by_another_way_is_here_too(self):
        self.works = [work("Evenings on the Lake", "Aiko Tanabe")]
        self.lay(self.call("search_catalogues", words=["evenings"])["works"][0]["work"])
        self.assertEqual(self.shelf()["Evenings on the Lake"]["state"], "ready")
        self.conn.execute("UPDATE items SET title='Evenings on the Lake' WHERE id=?", (CHAPTERS,))
        self.conn.commit()
        self.addCleanup(lambda: (self.conn.execute("UPDATE items SET title='Evenings on the Quay' WHERE id=?", (CHAPTERS,)), self.conn.commit()))
        self.assertEqual((self.shelf()["Evenings on the Lake"]["state"], self.shelf()["Evenings on the Lake"]["item"]), ("here", CHAPTERS))


class Pages(Members):
    ADDRESS = "https://museum.example/shows/lamps"
    LINE = "The painter builds her lamps from the plans of ferries that were never launched."

    def setUp(self):
        super().setUp()
        self.answer = {"address": self.ADDRESS, "data": base64.b64encode(f'<html lang="en"><head><title>Lamps</title><meta property="og:site_name" content="The Lamp Museum"></head><body><main><h1>Lamps</h1><p>{self.LINE}</p><p>{"Each lamp hangs in the order of its number, and no lamp is lit twice. " * 9}</p></main></body></html>'.encode()).decode()}
        self.enterContext(patch.object(self.mod.beyond, "ask_service", lambda *_: (200, self.answer, None)))
        self.may = self.connect(mayOrder=True)["key"]

    def test_an_agent_keeps_a_page_and_quotes_it_with_its_source(self):
        kept = self.call("keep_page", self.may, address=self.ADDRESS)
        self.assertEqual({name: kept[name] for name in ("kept", "title", "site", "source", "is_readable")}, {"kept": True, "title": "Lamps", "site": "The Lamp Museum", "source": self.ADDRESS, "is_readable": True})
        self.assertIn("already", self.call("keep_page", self.may, address=self.ADDRESS)["note"])
        [line] = self.call("find_lines", self.may, words="ferries never launched")["lines"]
        self.assertEqual(line["book"], kept["book"])
        self.call("lay_on_the_shelf", self.may, question="What are the lamps?", finds=[{"book": kept["book"], "line": self.LINE, "reason": "The museum says it."}])
        self.assertEqual(self.page("GET", "/answers")[1]["answers"][0]["finds"][0]["item"], kept["book"])
        other = self.connect(2, mayOrder=True)["key"]
        self.assertIn("no book with this id", self.refused("read_pages", other, book=kept["book"], page=1))

    def test_a_page_that_refuses_stands_on_the_shelf_as_a_link(self):
        self.answer = {"refused": "robots"}
        told = self.call("keep_page", self.may, address=self.ADDRESS, title="Lamps")
        self.assertEqual((told["kept"], told["reason"]), (False, self.mod.web_pages.REASONS["robots"]))
        self.call("lay_on_the_shelf", self.may, question="What are the lamps?", finds=[{"link": told["link"], "reason": "The museum shows them."}])
        self.assertEqual(self.page("GET", "/answers")[1]["answers"][0]["finds"], [{"link": self.ADDRESS, "title": "Lamps", "reason": "The museum shows them."}])
        for link in (self.ADDRESS, "0" * 12):
            self.assertIn("not known", self.refused("lay_on_the_shelf", self.may, question="What?", finds=[{"link": link, "reason": "No."}]))
        other = self.connect(2, mayOrder=True)["key"]
        self.assertIn("not known", self.refused("lay_on_the_shelf", other, question="What?", finds=[{"link": told["link"], "reason": "No."}]))

    def test_an_address_that_is_wrong_is_no_link(self):
        for reason in ("no_address", "not_found", "off", "busy"):
            self.answer = {"refused": reason}
            self.assertEqual(self.refused("keep_page", self.may, address=self.ADDRESS), self.mod.web_pages.REASONS[reason])


class Beyond(Members):
    def setUp(self):
        super().setUp()
        self.wide = self.connect(mayLookBeyond=True)["key"]

    def test_only_a_line_of_a_book_here_leaves_and_it_costs_the_budget(self):
        found = self.call("look_beyond", self.wide, book=HARBOUR, line=LANTERN)
        self.assertEqual(self.asked, [("quotes", {"text": LANTERN, "title": "The Winter Harbour", "author": "Aiko Tanabe"})])
        self.assertEqual((found["finds"][0]["title"], found["finds"][0]["line"], found["left_today"]), ("On Maps", f"He wrote: {LANTERN} And slept.", 0.992))
        self.assertIn("does not stand", self.refused("look_beyond", self.wide, book=HARBOUR, line="My mother never liked the harbour and said so every winter of her life."))
        self.assertIn("no book", self.refused("look_beyond", self.wide, book=PAPER, line=LANTERN))
        self.assertEqual(len(self.asked), 1)

    def test_an_agent_without_leave_cannot_look(self):
        self.assertIn("did not allow", self.refused("look_beyond", book=HARBOUR, line=LANTERN))
        agent = next(agent for agent in self.page("GET", "/agents")[1]["agents"] if not agent["mayLookBeyond"])
        self.assertEqual(self.page("PATCH", f"/agents/{agent['id']}", {"mayLookBeyond": True})[0], 200)
        self.call("look_beyond", book=HARBOUR, line=LANTERN)

    def test_an_empty_budget_is_told(self):
        with patch.object(deep_index, "spent_today", lambda *_: 2 * deep_index.NANO):
            self.assertIn("budget", self.refused("look_beyond", self.wide, book=HARBOUR, line=LANTERN))

    def test_a_find_from_outside_can_stand_on_the_shelf_with_its_line(self):
        finds = self.call("look_beyond", self.wide, book=HARBOUR, line=LANTERN)["finds"]
        self.call("lay_on_the_shelf", self.wide, question="Who quotes it?", finds=[{"find": finds[0]["find"], "reason": "It quotes the line."}])
        [answer] = self.page("GET", "/answers")[1]["answers"]
        self.assertEqual((answer["finds"][0]["row"]["title"], answer["finds"][0]["line"]["hit"]), ("On Maps", LANTERN))
        self.assertIn("has no line", self.refused("lay_on_the_shelf", self.wide, question="Who?", finds=[{"find": finds[1]["find"], "reason": "x"}]))
        self.assertIn("is not known", self.refused("lay_on_the_shelf", question="Who?", finds=[{"find": "0" * 12, "reason": "x"}]))


if __name__ == "__main__":
    unittest.main()
