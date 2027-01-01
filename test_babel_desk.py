from __future__ import annotations

import contextlib
import gzip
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
        self.enterContext(patch.object(desk, "GATE", desk_keys.Gate()))
        for table in ("agent_keys", "answers", "deep_searches", "reading_shelf"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.commit()
        desk._rows.clear()
        self.key = self.connect()["key"]

    def answer(self, _context, _user, part, asked):
        self.asked.append((part, asked))
        return 200, [{"title": "On Maps", "author": "Marek Dvorsky", "year": "1991", "lang": "en", "md5": "a" * 32, "format": "epub", "line": {"before": "He wrote: ", "hit": asked.get("text", ""), "after": " And slept.", "share": 1.0}}, {"title": "No line", "author": "X", "md5": "b" * 32}], "8000000"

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
        self.assertNotIn("note", found)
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
