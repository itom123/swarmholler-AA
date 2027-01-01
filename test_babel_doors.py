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
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))
import deep_index
import doors
from doors import Book, Known, Shelf, Work

SHELF = Shelf([
    Book("garden", "The Winter Garden: A Novel", ("Aiko Tanabe",)), Book("garden-zh", "\u51ac\u65e5\u82b1\u56ed", ("\uff08\u65e5\uff09\u7530\u8fb9\u7231\u5b50",)),
    Book("atlas", "An Atlas of the Tide, Volume Two", ("Lindahl, Oskar",)), Book("other", "The Winter Garden", ("Priya Raman",)), Book("open", "Reading the Orchard and Other Essays", ("Marek Dvorsky",)),
    Book("tide", "The Tide Papers", ("Oskar Lindahl", "Ines Varga")), Book("namesake", "Ledgers", ("Maria Lindahl",))])


def person(key, name, **more):
    return {"id": key, "kind": "person", "name": name, "also": [], "is": "A writer.", "facts": [], "with": []} | more


def work(key, name, **more):
    return {"id": key, "kind": "work", "name": name, "also": [], "is": "", "facts": [], "with": []} | more


ITEMS = [
    person("00000001", "Aiko Tanabe", also=["Tanabe"]), person("00000002", "Oskar Lindahl"), person("00000003", "Leila Haddad", **{"is": "A keeper."}),
    work("10000001", "The Winter Garden", **{"with": [["00000001", "author", 0.1]]}),
    work("10000002", "Atlas of the Tide", **{"is": "Lindahl's map of the coast."}),
    work("10000003", "The Ferryman", **{"with": [["00000002", "written by", 0.2]]}),
    work("10000004", "Reading the Orchard", **{"is": "The title essay of Dvorsky."}),
    work("10000005", "Cursor", **{"is": "A tool."}), work("10000006", "Chapter 15", **{"with": [["00000002", "author", 0.2]]}), work("10000007", "Collected Works", **{"with": [["00000002", "author", 0.2]]})]
NAMES = {"00000001": {"name": "\u7530\u8fb9\u7231\u5b50", "also": [["Tanabe", "\u7530\u8fb9"]], "is": ""}, "10000001": {"name": "\u51ac\u65e5\u82b1\u56ed", "also": [], "is": ""}}
OPEN = Book("open", "Reading the Orchard and Other Essays", ("Marek Dvorsky",))


def row(title, author, **more):
    return {"title": title, "author": author, "lang": "en", "format": "epub", "year": "1984", "seeders": 2} | more


class Matching(unittest.TestCase):
    def test_a_title_has_its_short_forms(self):
        for title in ("The Winter Garden: A Novel", "Winter Garden (Penguin)", "The Winter Garden, Volume 2", "WINTER GARDEN"):
            self.assertIn("winter garden", doors.names_of_title(title), title)
        self.assertIn("\u51ac\u65e5\u82b1\u56ed", doors.names_of_title("\u51ac\u65e5\u82b1\u56ed\uff08\u8bd1\u6587\u7ecf\u5178\uff09"))

    def test_an_author_is_known_in_each_order_and_script(self):
        for author in ("Tanabe, Aiko", "A. Tanabe", "Aiko Tanabe"):
            self.assertTrue(doors.is_same("Aiko Tanabe", author), author)
        for author in ("Ken Tanabe", "Tanabe", "Aiko Tanabata"):
            self.assertFalse(doors.is_same("Aiko Tanabe", author), author)
        self.assertEqual(doors.family_of("\u3010\u5965\u3011\u5f17\u6717\u8328\u00b7\u5361\u592b\u5361 \u8457"), "\u5361\u592b\u5361")
        self.assertTrue(doors.is_same("Plato", "Plato"))
        self.assertFalse(doors.is_same("Johnstone", "Johnstone"))

    def test_a_work_finds_its_book_only_with_its_author(self):
        found = doors.works_of(ITEMS, {}, "en", None)
        self.assertEqual(SHELF.work(found["10000001"][0]), ["garden"])
        self.assertEqual(SHELF.work(found["10000002"][0]), ["atlas"])
        self.assertEqual(SHELF.work(found["10000005"][0]), [])

    def test_a_long_title_may_have_a_few_more_words(self):
        shelf = Shelf([Book("notes", "Notes on the Northern Mole of 1911", ("Aiko Tanabe",)), Book("guide", "A Student's Short Reading Guide to Notes on the Northern Mole", ("Aiko Tanabe",)), Book("mole", "The Mole of 1911", ("Aiko Tanabe",)), Book("zh", "1911\u5e74\u5317\u65b9\u9632\u6ce2\u5824\u7b14\u8bb0", ("\u7530\u8fb9\u7231\u5b50",))])
        by = lambda title, author="Aiko Tanabe": shelf.work(Work((title,), (author,), "", "en"))
        self.assertEqual([by("Notes on the Northern Mole"), by("The Mole"), by("\u5317\u65b9\u9632\u6ce2\u5824\u7b14\u8bb0", "\u7530\u8fb9\u7231\u5b50")], [["notes"], [], ["zh"]])

    def test_the_author_who_is_named_first_is_asked_first(self):
        items = [person("00000001", "Aiko Tanabe"), person("00000002", "Oskar Lindahl"), work("10000001", "The Ferryman", **{"is": "Lindahl's portrait of Tanabe."})]
        self.assertEqual(doors.works_of(items, {}, "en", None)["10000001"][0].authors, ("Oskar Lindahl", "Aiko Tanabe"))

    def test_a_search_that_is_too_wide_finds_nothing(self):
        asked = []

        def refuse(address, timeout):
            asked.append(address)
            raise urllib.error.HTTPError(address, 400 if len(asked) < 3 else 500, "", {}, None)

        wanted = Work(("The Ferryman",), ("Oskar Lindahl", "Aiko Tanabe"), "", "en")
        with patch.object(doors.urllib.request, "urlopen", refuse):
            self.assertEqual(doors.ask_catalogues(wanted, "http://x/"), [])
            self.assertRaises(OSError, doors.ask_catalogues, wanted, "http://x/")
        self.assertEqual([address.rpartition("=")[2] for address in asked], ["lindahl", "tanabe", "lindahl"])

    def test_an_untidy_author_gets_the_name_from_the_book(self):
        wanted = Work(("The Ferryman",), ("Oskar Lindahl",), "", "en")
        written = ["Lindahl Oskar & Print] Lindahl Oskar 1804-1872 & Print [1804-1872", "Lindahl, Oskar", "Oskar Lindahl && books.com"]
        self.assertEqual([doors.best_of([row("The Ferryman", name)], wanted)[0]["author"] for name in written], ["Oskar Lindahl", "Lindahl, Oskar", "Oskar Lindahl"])

    def test_the_best_edition_comes_first(self):
        wanted = Work(("The Winter Garden",), ("Aiko Tanabe",), "", "en")
        rows = [row("The Winter Garden", "Priya Raman"), row("The Winter Garden", "Tanabe, Aiko", lang="german"), row("The Winter Garden", "Aiko Tanabe", format="pdf"), row("The Winter Garden", "Aiko Tanabe", format="lit"),
                row("The Winter Garden, vol. 3", "Aiko Tanabe"), row("The Winter Garden: A Novel", "Aiko Tanabe", year="1990"), row("Winter", "Aiko Tanabe"), row("The Winter Garden", "Aiko Tanabe", year="2001")]
        best = doors.best_of(rows, wanted)
        self.assertEqual([(one["title"], one["year"], one["format"], one["lang"]) for one in best][:3], [("The Winter Garden", "2001", "epub", "en"), ("The Winter Garden: A Novel", "1990", "epub", "en"), ("The Winter Garden", "1984", "pdf", "en")])


class Doors(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="doors-test-")))
        self.asked = []
        self.known = Known(self.ask)
        self.known.start(self.data)

    def ask(self, wanted):
        self.asked.append(wanted.titles[0])
        return [row(wanted.titles[0], wanted.authors[0])]

    def doors(self, to=None, only=None, without=frozenset({"open"})):
        return doors.doors(ITEMS, NAMES if to else {}, "en", to, SHELF, self.known, OPEN, set(without), only)

    def test_each_name_leads_to_the_library_first(self):
        found = self.doors()
        self.assertEqual(found, {
            "00000001": {"items": ["garden"]}, "00000002": {"items": ["atlas", "tide"]}, "10000001": {"items": ["garden"]}, "10000002": {"items": ["atlas"]}, "10000003": {"rows": None}})
        self.assertEqual(self.asked, [])

    def test_the_catalogues_are_asked_once(self):
        self.assertEqual(self.doors(only="10000003"), {"10000003": {"rows": [row("The Ferryman", "Oskar Lindahl")]}})
        self.assertEqual(self.doors()["10000003"]["rows"][0]["title"], "The Ferryman")
        self.assertEqual(self.asked, ["The Ferryman"])

    def test_nothing_found_is_remembered_for_a_month(self):
        self.ask = lambda wanted: []
        known = Known(lambda wanted: self.asked.append(1) or [])
        known.start(self.data)
        wanted = Work(("The Ferryman",), ("Oskar Lindahl",), "", "en")
        self.assertEqual((known.look(wanted), known.look(wanted), len(self.asked)), ([], [], 1))
        with contextlib.closing(known.connect()) as conn:
            conn.execute("UPDATE searches SET asked_at=asked_at-?", (doors.AGAIN_SECONDS + 1,))
        known.look(wanted)
        self.assertEqual(len(self.asked), 2)

    def test_a_translation_leads_to_its_own_edition_first(self):
        found = self.doors("zh-Hans")
        self.assertEqual(found["10000001"], {"items": ["garden-zh", "garden"]})
        self.assertEqual(found["00000001"], {"items": ["garden", "garden-zh"]})


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-doors-test-")
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": cls.tmp}))
        spec = importlib.util.spec_from_file_location("babel_server_doors_test", ROOT / "babel" / "server.py")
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
        for name, visibility, title, author in (("10000000-0000-4000-8000-000000000001", "public", OPEN.title, OPEN.authors[0]), ("10000000-0000-4000-8000-000000000002", "private", "The Winter Garden", "Aiko Tanabe")):
            cls.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,language) VALUES(?,1,'book',?,?,?,'en')", (name, title, json.dumps([author]), visibility))
            cls.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'a.epub','epub','application/epub+zip',10,?)", (f"file-{name}", name, f"uploads/{name}", name[-1] * 64))
        cls.conn.commit()
        cls.folder = Path(cls.tmp) / "translations" / "11" / ("1" * 64)
        cls.folder.mkdir(parents=True)
        (cls.folder / "xray.json").write_text(json.dumps({"made": 1, "cuts": [0, 10], "about": "", "made_of": 1, "items": ITEMS, "read": {}, "sifted": 1, "echoes": None}), encoding="utf-8")
        (cls.folder / "zh-Hans.xray.json").write_text(json.dumps({"manner": "", "names": NAMES}), encoding="utf-8")
        cls.mod.TRANSLATOR.start(Path(cls.tmp) / "translations")
        cls.mod.XRAYS.start(Path(cls.tmp))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        for path in Path(self.tmp).glob(doors.DATABASE + "*"):
            path.unlink()
        self.asked = []
        self.mod.DOORS = Known(lambda wanted: self.asked.append(wanted.titles[0]) or [row(wanted.titles[0], wanted.authors[0])])
        self.mod.DOORS.start(Path(self.tmp))

    def post(self, member, account=None, **said):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        token = "synthetic-csrf-token-1234567890"
        conn.request("POST", "/api/v2/doors", json.dumps({"book": "10000000-0000-4000-8000-000000000001", "to": None} | said), {
            "Cookie": f"babel_session={self.sessions[member]}; babel_csrf={token}", "X-CSRF-Token": token, "Content-Type": "application/json", "X-Library-Account": str(account or member)})
        answer = conn.getresponse()
        found = json.loads(answer.read())
        conn.close()
        return answer.status, found.get("doors")

    def test_a_private_book_is_a_door_for_its_owner_only(self):
        status, own = self.post(1)
        self.assertEqual((status, own["10000001"], own["00000001"]), (200, {"items": ["10000000-0000-4000-8000-000000000002"]}, {"items": ["10000000-0000-4000-8000-000000000002"]}))
        status, others = self.post(2)
        self.assertEqual((status, others["10000001"], "00000001" in others), (200, {"rows": None}, False))
        self.assertEqual(self.asked, [])

    def test_one_name_is_looked_up_when_its_card_opens(self):
        self.assertEqual(self.post(2, id="10000003")[1]["10000003"]["rows"][0]["author"], "Oskar Lindahl")
        self.assertEqual(self.asked, ["The Ferryman"])

    def test_a_press_asks_the_remote_index_within_the_budget(self):
        asked = []

        def answer(_context, _user, part, wanted):
            asked.append((part, wanted))
            return 200, [row("The Ferryman", "Ines Varga"), row("The Ferryman", "Oskar Lindahl")], "3000000"

        self.conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=? WHERE id=1", (deep_index.NANO,))
        self.conn.commit()
        with patch.object(doors.beyond, "ask_index", answer):
            status, found = self.post(1, id="10000003", far=True)
            self.assertEqual((status, [one["author"] for one in found["10000003"]["rows"]]), (200, ["Oskar Lindahl"]))
            self.assertEqual(asked, [("", {"title": "The Ferryman", "author": "lindahl"})])
            self.assertEqual(self.conn.execute("SELECT user_id, nanodollars FROM deep_searches").fetchall()[-1][:], (1, 3_000_000))
            self.assertEqual(self.post(1, id="10000005", far=True), (200, {"10000005": {"rows": []}}))
            self.assertEqual(self.post(1, far=True)[0], 400)
            self.conn.execute("UPDATE items SET visibility='private' WHERE title=?", (OPEN.title,))
            self.conn.commit()
            self.addCleanup(self.conn.commit)
            self.addCleanup(self.conn.execute, "UPDATE items SET visibility='public' WHERE title=?", (OPEN.title,))
            self.assertEqual(self.post(1, id="10000003", far=True)[0], 403)
        self.assertEqual((len(asked), self.asked), (1, []))

    def test_requests_that_do_not_fit_are_refused(self):
        self.assertEqual([self.post(1, account=2)[0], self.post(1, to="xx")[0], self.post(1, id="../..")[0], self.post(1, book="nobody-has-it")[0]], [403, 400, 400, 404])

    def test_the_lane_prepares_each_edition_once(self):
        import doors_lane
        with patch.object(doors_lane, "PAUSE_SECONDS", 0):
            lane = doors_lane.Lane(Path(self.tmp), self.mod.DOORS)
            with contextlib.closing(self.mod.db()) as conn:
                counts = [lane.round(conn), lane.round(conn), doors_lane.Lane(Path(self.tmp), self.mod.DOORS).round(conn)]
        self.assertEqual(counts, [4, 0, 0])
        self.assertEqual(sorted(self.asked), sorted(["The Winter Garden", "Atlas of the Tide", "The Ferryman", "\u51ac\u65e5\u82b1\u56ed"]))
        self.assertEqual(self.post(2, to="zh-Hans")[1]["10000001"]["rows"][0]["title"], "\u51ac\u65e5\u82b1\u56ed")


if __name__ == "__main__":
    unittest.main()
