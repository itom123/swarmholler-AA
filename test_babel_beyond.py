from __future__ import annotations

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

from test_babel_deep_index import FakeIndex

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

import beyond  # noqa: E402
import deep_index  # noqa: E402
import translator  # noqa: E402

LINE = "The lantern of the harbour is not a thing that waits; it is what we already carry."
PLAN = {
    "original": {"language": "ja", "titles": ["\u6e2f\u306e\u706f"], "author": "\u7530\u8fba\u611b\u5b50", "passage": "\u6e2f\u306e\u706f\u306f\u5f85\u3064\u3082\u306e\u3067\u306f\u306a\u3044"},
    "translation": {"titles": ["La Lanterne du port"], "author": "Aiko Tanabe", "passage": "La lanterne du port n'est pas une chose qui attend."}}


class Line(FakeIndex):
    asked: list[dict] = []
    answer = (200, [{"title": "Glass Towns.pdf", "author": "Ines Varga", "line": {"before": "", "hit": LINE, "after": "", "share": 1.0}}], "5000000")


class Plan(unittest.TestCase):
    def setUp(self):
        beyond._plans.clear()

    def test_the_translation_and_the_original(self):
        asked = []
        made = beyond.plan("The Harbour Book", ["Aiko Tanabe"], "en", LINE, "fr", lambda said, warmth: asked.append(said) or json.dumps(PLAN))
        self.assertEqual([(one["language"], one["titles"], one["authors"]) for one in made], [("fr", ["La Lanterne du port"], ["Aiko Tanabe"]), ("ja", ["\u6e2f\u306e\u706f"], ["\u7530\u8fba\u611b\u5b50", "Aiko Tanabe"])])
        self.assertEqual(json.loads(asked[0][1]["content"])["second language"], "French")
        self.assertEqual(beyond.plan("The Harbour Book", ["Aiko Tanabe"], "en", LINE, "fr", None), made)

    def test_an_answer_that_says_nothing_useful(self):
        for answer in ("", "[]", '{"original": null, "translation": null}', '{"translation": {"titles": [], "author": "A", "passage": "B"}}', '{"translation": {"titles": "La", "author": "A", "passage": "B"}}'):
            with self.subTest(answer=answer):
                self.assertEqual(beyond.read_plan(answer, "en", "fr", "A"), [])

    def test_the_language_of_the_book_is_no_original(self):
        for code in ("en", "en-GB", "fr", "French", 7):
            said = {"original": {**PLAN["original"], "language": code}}
            self.assertEqual(beyond.read_plan(json.dumps(said), "en", "fr", "A"), [], code)


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-beyond-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp, "BABEL_LLM_API_KEY": "made-up", "BABEL_LLM_BASE_URL": "http://127.0.0.1:9"}))
        spec = importlib.util.spec_from_file_location("babel_server_beyond_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.servers = []
        for handler in (Line, cls.mod.Handler):
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.servers.append(server)
        cls.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{cls.servers[0].server_address[1]}"
        cls.conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3", timeout=10)
        cls.conn.row_factory = sqlite3.Row
        for uid, name in ((1, "member_a"), (2, "member_b")):
            cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,?,'member','active')", (uid, name, name + "@example.invalid", name, "x"))
        cls.tokens = {uid: cls.mod.make_session(cls.conn, uid) for uid in (1, 2)}
        for number, (name, visibility, isbn) in enumerate((("book-public", "public", None), ("book-private", "private", "9780000000002"), ("book-paper", "private", None)), 1):
            cls.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,language,visibility,isbn) VALUES(?,1,'book','The Harbour Book','[\"Aiko Tanabe\"]','en',?,?)", (name, visibility, isbn))
            cls.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'harbour.epub','epub','application/epub+zip',10,?)", (f"file-{number}", name, f"uploads/{number}", str(number) * 64))
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        for server in cls.servers:
            server.shutdown()
            server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        Line.asked.clear()
        beyond._plans.clear()
        self.conn.execute("DELETE FROM deep_searches")
        self.conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=1000000000")
        self.conn.commit()

    def ask(self, member=1, **body):
        conn = http.client.HTTPConnection("127.0.0.1", self.servers[1].server_address[1], timeout=15)
        csrf = "synthetic-csrf-token-1234567890"
        headers = {"Content-Type": "application/json", "Cookie": f"babel_session={self.tokens[member]}; babel_csrf={csrf}", "X-CSRF-Token": csrf, "X-Library-Account": str(member)}
        conn.request("POST", "/api/v2/beyond", json.dumps({"part": "quotes", "book": "book-public", "text": LINE, **body}), headers)
        answer = conn.getresponse()
        said = json.loads(answer.read())
        conn.close()
        return answer.status, said

    def spent(self):
        return [tuple(row) for row in self.conn.execute("SELECT user_id, nanodollars, results, outcome FROM deep_searches ORDER BY id")]

    def test_a_line_is_paid_from_the_budget_of_the_member(self):
        status, said = self.ask()
        self.assertEqual((status, said["finds"][0]["title"], said["finds"][0]["line"]["hit"]), (200, "Glass Towns", LINE))
        self.assertEqual(Line.asked[0]["path"], "/archive/quotes")
        self.assertEqual(Line.asked[0]["body"], {"text": LINE, "title": "The Harbour Book", "author": "Aiko Tanabe"})
        self.assertEqual(self.spent(), [(1, 5_000_000, 1, "ok")])

    def test_an_edition_needs_a_plan_first(self):
        with patch.object(translator, "ask_model", return_value=json.dumps(PLAN)):
            self.assertEqual(self.ask(part="editions", to="fr")[0], 200)
        self.assertEqual([one["language"] for one in Line.asked[0]["body"]["wanted"]], ["fr", "ja"])
        with patch.object(translator, "ask_model", return_value="{}"):
            self.assertEqual(self.ask(part="editions", to="de"), (200, {"finds": []}))
        self.assertEqual(len(self.spent()), 1)

    def test_the_words_of_a_private_paper_stay_here(self):
        with patch.object(translator, "ask_model") as model:
            for part in beyond.PARTS:
                self.assertEqual(self.ask(book="book-paper", part=part, to="fr")[1]["error"]["code"], "private_paper")
        model.assert_not_called()
        self.assertEqual((Line.asked, self.spent()), ([], []))
        self.assertEqual(self.ask(book="book-private")[0], 200)

    def test_a_book_of_somebody_else(self):
        self.assertEqual(self.ask(member=2, book="book-private")[0], 404)
        self.assertEqual(self.ask(member=2)[0], 200)

    def test_the_budget_and_the_switch_hold(self):
        for rule, code in (("search_enabled=0", "deep_off"), ("daily_nanodollars=0", "deep_budget")):
            self.conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=1000000000")
            self.conn.execute(f"UPDATE deep_rules SET {rule}")
            self.conn.commit()
            self.assertEqual(self.ask()[1]["error"]["code"], code)
            with patch.object(translator, "ask_model") as model:
                self.assertEqual(self.ask(part="editions", to="fr"), (200, {"finds": []}))
            model.assert_not_called()
        self.assertEqual(Line.asked, [])

    def test_a_refusal_is_told_and_paid(self):
        with patch.object(Line, "answer", (400, {"error": "Select a longer line."}, "12000000")):
            status, said = self.ask()
        self.assertEqual((status, said["error"]["message"]), (400, "Select a longer line."))
        self.assertEqual(self.spent(), [(1, 12_000_000, None, "refused")])

    def test_what_is_no_question(self):
        for body in ({"part": "all"}, {"text": ""}, {"text": "x" * 1300}, {"to": "xx"}, {"book": 7}):
            with self.subTest(body=body):
                self.assertEqual(self.ask(**body)[1]["error"]["code"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
