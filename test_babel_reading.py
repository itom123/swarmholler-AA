from __future__ import annotations

import base64
import gzip
import hashlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
MEMBER, OTHER, ADMIN = 1, 2, 3
TOKEN = "reading-csrf-token-1234567890"
PAGE = '<!doctype html><html><head><title>Made up</title><link rel="stylesheet" href="css/app.css"><link rel="icon" href="icons/a.png"><link rel="stylesheet" href="https://made-up.example/far.css"><script type="importmap">{"imports": {"three": "./vendor/three/three.module.min.js", "far": "https://made-up.example/far.js"}}</script></head><body data-theme="light"><canvas id="stage"></canvas><script type="module" src="js/main.js"></script></body></html>'
ENGINE = {
    "index.html": PAGE,
    "css/app.css": "body { margin: 0 }",
    "js/main.js": "import { a } from './a.js';\nimport * as THREE from 'three';\nimport * as store from './store.js';\nexport const b = import('./later.js');\n",
    "js/a.js": "export { x as a } from './deep/x.js';\n",
    "js/deep/x.js": "import '../../vendor/pdfjs/pdf.min.mjs';\nexport const x = 1;\n",
    "js/later.js": "export const later = 1;\n",
    "js/store.js": "export const kept = 1;\n",
    "vendor/three/three.module.min.js": "export const three = 1;\n",
    "vendor/pdfjs/pdf.min.mjs": "export const pdf = 1;\n",
    "fonts/made-up.woff2": "font",
    "assets/type/face.bin": "face",
    "assets/catalogue/list.txt": "not wanted",
    "sw.js": "not wanted",
}


def load(name: str, path: Path):
    for folder in (ROOT, ROOT / "babel"):
        if str(folder) not in sys.path:
            sys.path.append(str(folder))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def archive(files: dict[str, str], extra: dict[str, bytes] | None = None):
    def write(target: Path, commit: str) -> None:
        with zipfile.ZipFile(target, "w") as out:
            for name, text in files.items():
                out.writestr(f"folio-made-up/{name}", text)
            for name, data in (extra or {}).items():
                out.writestr(name, data)
    return write


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = load("reader_engine_test", ROOT / "babel" / "reader_engine.py")

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="reader-engine-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        staged = self.home / "expected"
        for name, text in ENGINE.items():
            if self.engine.wanted(name):
                (staged / name).parent.mkdir(parents=True, exist_ok=True)
                (staged / name).write_bytes(text.encode())
        patcher = mock.patch.object(self.engine, "CONTENT", self.engine.content_of(staged))
        patcher.start()
        self.addCleanup(patcher.stop)
        shutil.rmtree(staged)

    def test_the_pin_names_one_commit_and_its_content(self):
        source = (ROOT / "babel" / "reader_engine.py").read_text(encoding="utf-8")
        self.assertRegex(source, r'(?m)^COMMIT = "[0-9a-f]{40}"$')
        self.assertRegex(source, r'(?m)^CONTENT = "[0-9a-f]{64}"$')

    def test_only_our_own_reader_files_are_in_the_repository(self):
        folder = ROOT / "babel" / "reader"
        self.assertEqual({f"reader/{path.name}" for path in folder.iterdir()}, set(self.engine.OURS))

    def test_going_live_follows_every_reader_file(self):
        from tools import go_live

        tree = {f"babel/{name}": "blob" for name in self.engine.OURS}
        source = (ROOT / "babel" / "reader_engine.py").read_text(encoding="utf-8")
        self.assertEqual(go_live.loaded_names(source, ("babel/", ""), tree), set(tree))

    def test_the_engine_is_installed_once_without_what_it_does_not_need(self):
        calls = []

        def get(target, commit):
            calls.append(commit)
            archive(ENGINE)(target, commit)

        folder = self.engine.install(self.home, get)
        self.assertEqual(self.engine.install(self.home, get), folder)
        self.assertEqual(calls, [self.engine.COMMIT])
        self.assertEqual([path.name for path in self.home.iterdir()], [folder.name])
        self.assertFalse((folder / "sw.js").exists() or (folder / "assets" / "catalogue").exists())
        self.assertEqual(gzip.decompress((folder / "js" / "main.js.gz").read_bytes()).decode(), ENGINE["js/main.js"])

    def test_the_version_before_stays_for_two_weeks(self):
        folder = self.engine.install(self.home, archive(ENGINE))
        recent, old = self.home / "0123456789ab", self.home / "ba9876543210"
        for spare, days in ((recent, 13), (old, 15), (folder, 90)):
            spare.mkdir(exist_ok=True)
            then = time.time() - days * 24 * 3600
            os.utime(spare, (then, then))
        with mock.patch("builtins.print"):
            self.engine.ReaderEngine()._run(self.home)
        self.assertEqual({path.name for path in self.home.iterdir()}, {folder.name, recent.name})

    def test_an_engine_without_a_part_that_we_replace_is_refused(self):
        folder = self.engine.install(self.home, archive(ENGINE))
        (folder / "js" / "store.js").unlink()
        with self.assertRaisesRegex(self.engine.Unavailable, "js/store.js"):
            self.engine.build_page(folder)

    def test_a_changed_engine_is_refused_and_leaves_nothing_behind(self):
        with self.assertRaises(self.engine.Unavailable):
            self.engine.install(self.home, archive({**ENGINE, "js/a.js": "export const a = 'changed'"}))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_no_file_lands_outside_the_engine(self):
        for name in ("../up.js", "js/../../up.js", "/root.js", "C:/up.js", "js\\up.js", "js//up.js", ""):
            with self.subTest(name=name):
                self.assertFalse(self.engine.wanted(name))
        folder = self.engine.install(self.home, archive(ENGINE, {"folio-made-up/../../escape.js": b"no"}))
        self.assertEqual([path for path in self.home.rglob("escape.js")], [])
        self.assertTrue(folder.is_dir())

    def served(self):
        reader = self.engine.ReaderEngine()
        reader.load(self.engine.install(self.home, archive(ENGINE)))
        return reader

    def test_the_page_joins_the_engine_and_our_modules(self):
        reader = self.served()
        page = reader.answer(f"{reader.version}/", {}).body.decode()
        self.assertIn('<canvas id="stage">', page)
        self.assertNotIn('src="js/main.js"', page)
        self.assertIn('src="library/boot.js"', page)
        imports = json.loads(re.search(r'<script type="importmap">(.*?)</script>', page).group(1))["imports"]
        self.assertEqual(imports["./js/store.js"], "./library/store.js")
        self.assertEqual(imports["./vendor/pdfjs/pdf.min.mjs"], "./library/pdf.js")
        self.assertEqual(imports["three"], "./vendor/three/three.module.min.js")
        self.assertNotIn("made-up.example", page)
        preloads = re.findall(r'rel="modulepreload" href="([^"]+)"', page)
        for name in ("js/main.js", "js/a.js", "js/deep/x.js", "js/store.js?engine", "vendor/pdfjs/pdf.min.mjs?engine", "vendor/three/three.module.min.js", "library/place.js"):
            self.assertIn(name, preloads)
        self.assertNotIn("js/later.js", preloads)

    def test_our_styles_win_over_every_style_of_the_engine(self):
        reader = self.served()
        page = reader.answer(f"{reader.version}/", {}).body.decode()
        self.assertIn('<style>@layer ours, engine;@import url("library/skin.css") layer(ours);@import url("css/app.css") layer(engine);</style>', page)
        self.assertNotIn('rel="stylesheet"', page)
        skin = reader.answer(f"{reader.version}/library/skin.css", {}).body.decode()
        self.assertEqual(gzip.decompress(reader.answer(f"{reader.version}/library/skin.css", {"Accept-Encoding": "gzip"}).body).decode(), skin)
        declarations = re.findall(r"[\w-]+\s*:[^{};]+;", re.sub(r"(?m)^[^;]*\{$", "", skin))
        self.assertGreater(len(declarations), 60)
        self.assertEqual([one for one in declarations if not one.endswith(" !important;")], [])

    def test_the_reader_may_talk_to_the_library_only(self):
        reader = self.served()
        answer = reader.answer(f"{reader.version}/", {})
        policy = dict(part.split(" ", 1) for part in answer.headers["Content-Security-Policy"].split("; "))
        self.assertEqual(policy["default-src"], "'none'")
        self.assertEqual(policy["connect-src"], "'self' blob: data:")
        self.assertEqual(policy["frame-ancestors"], "'self'")
        self.assertNotIn("unsafe-inline", policy["script-src"])
        import_map = re.search(rb'<script type="importmap">(.*?)</script>', answer.body).group(1)
        self.assertIn(base64.b64encode(hashlib.sha256(import_map).digest()).decode(), policy["script-src"])
        for name in ("js/main.js", "library/boot.js"):
            self.assertEqual(reader.answer(f"{reader.version}/{name}", {}).headers["Content-Security-Policy"], answer.headers["Content-Security-Policy"])

    def test_files_are_kept_by_the_browser_and_packed(self):
        reader = self.served()
        plain = reader.answer(f"{reader.version}/js/a.js", {})
        packed = reader.answer(f"{reader.version}/js/a.js", {"Accept-Encoding": "gzip"})
        self.assertEqual(gzip.decompress(packed.body), plain.body)
        self.assertEqual(packed.headers["Content-Encoding"], "gzip")
        self.assertIn("immutable", plain.headers["Cache-Control"])
        self.assertTrue(plain.headers["Cache-Control"].startswith("private"))
        self.assertNotIn("Content-Encoding", reader.answer(f"{reader.version}/assets/type/face.bin", {"Accept-Encoding": "gzip"}).headers)
        self.assertEqual(reader.answer(f"{reader.version}/js/a.js", {"If-None-Match": '"x"'}).status, 304)

    def test_an_open_tab_can_finish_with_the_same_engine(self):
        reader = self.served()
        older = f"{self.engine.COMMIT[:7]}-0000000000"
        self.assertEqual(reader.answer(f"{older}/js/later.js", {}).status, 200)
        for address in (f"{older}/", f"{older}/library/boot.js", "fffffff-0000000000/js/a.js", f"{reader.version}/js/none.js", f"{reader.version}/../server.py", "", "js/a.js"):
            with self.subTest(address=address):
                self.assertIsNone(reader.answer(address, {}))

    def test_a_failed_download_is_tried_again(self):
        reader = self.engine.ReaderEngine()
        good = self.engine.install(self.home, archive(ENGINE))
        answers = [http.client.IncompleteRead(b""), self.engine.Unavailable("changed"), good]
        with mock.patch.object(self.engine, "install", side_effect=answers), mock.patch.object(self.engine.time, "sleep") as sleep, mock.patch("builtins.print"):
            reader._run(self.home)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [60, 300])
        self.assertTrue(reader.version.startswith(self.engine.COMMIT[:7]))

    def test_the_reader_can_be_switched_off(self):
        with mock.patch.dict(os.environ, {"BABEL_READER": "0"}), mock.patch.object(self.engine.threading, "Thread") as thread:
            self.engine.ReaderEngine().start(self.home)
        thread.assert_not_called()

    def test_nothing_is_served_before_the_engine_is_there(self):
        reader = self.engine.ReaderEngine()
        self.assertIsNone(reader.version)
        self.assertIsNone(reader.answer("anything/", {}))


class ShelfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="babel-reading-test-"))
        cls.env = mock.patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.tmp / "data"), "BABEL_READING_ROOM_ROOT": str(cls.tmp / "room")})
        cls.env.start()
        cls.mod = load("babel_server_reading_test", ROOT / "babel" / "server.py")
        cls.mod.init_db()
        cls.shelf = sys.modules["reading_shelf"]
        cls.clock = mock.patch.object(cls.shelf, "_clock", return_value=0)
        cls.clock.start()
        cls.conn = sqlite3.connect(cls.mod.DB_PATH, timeout=10)
        cls.conn.row_factory = sqlite3.Row
        cls.tokens = {}
        for uid, name, role in ((MEMBER, "member_synth", "member"), (OTHER, "other_synth", "member"), (ADMIN, "admin_synth", "admin")):
            cls.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'fake-secret',?,'active')", (uid, name, f"{name}@example.invalid", name, role))
            cls.tokens[uid] = cls.mod.make_session(cls.conn, uid)
        cls.conn.commit()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.clock.stop()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def item(self, owner=MEMBER, visibility="private"):
        item_id = str(uuid.uuid4())
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES(?,?,'book','Synthetic','[]',?)", (item_id, owner, visibility))
        self.conn.commit()
        return item_id

    def req(self, method, path, uid=MEMBER, body=None, account=None, prefix="/api/v2/reading"):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        headers = {"X-CSRF-Token": TOKEN, "Cookie": f"babel_csrf={TOKEN}" + (f"; babel_session={self.tokens[uid]}" if uid else ""), "X-Library-Account": str(account or uid)}
        connection.request(method, prefix + path, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, json.loads(raw) if raw[:1] == b"{" else raw

    def keep(self, item_id, base=0, uid=MEMBER, **more):
        return self.req("PUT", f"/{item_id}", uid, {"base": base, "book": {"spread": base + 1}, **more})

    def test_a_book_keeps_its_place_and_marks_for_its_reader_alone(self):
        item_id = self.item(visibility="public")
        data = base64.b64encode(b"packed marks").decode()
        self.assertEqual(self.keep(item_id, marks={"tag": "t1", "data": data}), (200, {"ok": True, "revision": 1}))
        self.assertEqual(self.keep(item_id, 1), (200, {"ok": True, "revision": 2}))
        status, record = self.req("GET", f"/{item_id}")
        self.assertEqual((status, record["book"], record["marksTag"], record["marks"], record["revision"]), (200, {"spread": 2}, "t1", data, 2))
        self.assertGreater(record["at"], 1_700_000_000_000)
        listed = [entry for entry in self.req("GET", "")[1]["books"] if entry["id"] == item_id]
        self.assertEqual((listed[0]["revision"], "marks" in listed[0]), (2, False))
        self.assertNotIn(item_id, [entry["id"] for entry in self.req("GET", "", OTHER)[1]["books"]])
        self.assertEqual(self.req("GET", f"/{item_id}", OTHER)[0], 404)
        self.assertEqual(self.keep(item_id, 2, marks=None)[0], 200)
        self.assertEqual(self.req("GET", f"/{item_id}")[1]["marksTag"], None)

    def test_a_device_that_missed_something_gets_the_newer_record(self):
        item_id = self.item()
        self.keep(item_id)
        self.keep(item_id, 1)
        status, answer = self.keep(item_id, 1)
        self.assertEqual((status, answer["error"]["code"], answer["record"]["revision"], answer["record"]["book"]), (409, "changed", 2, {"spread": 2}))
        self.assertEqual(self.keep(item_id, 2)[1]["revision"], 3)

    def test_a_restored_backup_is_not_written_over(self):
        item_id, missing = self.item(), self.item()
        notes = {"tag": "n", "data": base64.b64encode(b"notes").decode()}
        self.keep(item_id, marks=notes)
        status, answer = self.keep(item_id, 5)
        self.assertEqual((status, answer["record"]["revision"], answer["record"]["marks"]), (409, 1, notes["data"]))
        self.assertEqual(self.req("GET", f"/{item_id}")[1]["book"], {"spread": 1})
        self.assertEqual(self.keep(missing, 5)[1]["error"]["code"], "not_found")
        self.assertEqual(self.keep(missing)[0], 200)

    def test_no_revision_is_given_twice(self):
        item_id = self.item()
        with mock.patch.object(self.shelf, "_clock", side_effect=[1000, 1000, 5000, 7000]):
            self.assertEqual([self.keep(item_id, base)[1]["revision"] for base in (0, 1000)], [1000, 1001])
            self.conn.execute("UPDATE reading_shelf SET revision=1000 WHERE item_id=?", (item_id,))
            self.conn.commit()
            self.assertEqual(self.keep(item_id, 1000)[1]["revision"], 5000)
            self.req("DELETE", f"/{item_id}")
        self.assertEqual(self.req("GET", f"/{item_id}")[1]["revision"], 7000)

    def test_a_record_names_the_last_write_of_each_browser(self):
        item_id = self.item()
        writes = lambda: self.req("GET", f"?item={item_id}")[1]["books"][0]["writes"]
        for base, by in enumerate(("one", "two", "one")):
            self.keep(item_id, base, by=by)
        self.assertEqual(writes(), {"one": 3, "two": 2})
        self.req("DELETE", f"/{item_id}")
        self.assertEqual(self.keep(item_id, 4)[0], 200)
        self.assertEqual(writes(), {"one": 3, "two": 2})
        with mock.patch.object(self.shelf, "MOST_BROWSERS", 2):
            self.keep(item_id, 5, by="three")
        self.assertEqual(writes(), {"one": 3, "three": 6})
        for by in (7, None, "x" * 33):
            self.assertEqual(self.keep(item_id, 6, by=by)[0], 400)

    def test_a_removed_book_is_remembered_as_removed_until_it_is_read_again(self):
        item_id = self.item()
        self.keep(item_id, marks={"tag": "t", "data": base64.b64encode(b"x").decode()})
        self.assertEqual(self.req("DELETE", f"/{item_id}")[0], 200)
        self.assertEqual(self.req("DELETE", f"/{item_id}")[0], 200)
        record = self.req("GET", f"/{item_id}")[1]
        self.assertEqual((record["removed"], record["revision"], record["book"], record["marks"]), (True, 2, {}, None))
        self.assertEqual(self.keep(item_id, 1)[0], 409)
        self.assertEqual(self.keep(item_id, 2)[0], 200)
        self.assertFalse(self.req("GET", f"/{item_id}")[1]["removed"])

    def test_each_form_of_a_book_keeps_its_own_place_and_notes(self):
        item_id, other = self.item(), self.item()
        notes = {"tag": "n", "data": base64.b64encode(b"notes").decode()}
        self.assertEqual(self.keep(item_id)[0], 200)
        self.assertEqual(self.keep(f"{item_id}.pages", marks=notes), (200, {"ok": True, "revision": 1}))
        self.assertEqual(self.keep(f"{item_id}.pages", 1), (200, {"ok": True, "revision": 2}))
        self.keep(other)
        text, pages = (self.req("GET", f"/{item_id}{ending}")[1] for ending in ("", ".pages"))
        self.assertEqual((text["id"], text["revision"], text["book"], text["marks"]), (item_id, 1, {"spread": 1}, None))
        self.assertEqual((pages["id"], pages["revision"], pages["book"], pages["marks"]), (f"{item_id}.pages", 2, {"spread": 2}, notes["data"]))
        self.assertEqual([entry["id"] for entry in self.req("GET", f"?item={item_id}")[1]["books"]], [item_id, f"{item_id}.pages"])
        self.assertEqual(self.keep(f"{item_id}.pages", 1)[1]["record"]["id"], f"{item_id}.pages")
        self.assertEqual(self.keep(f"{item_id}.other")[0], 404)

    def test_a_book_that_is_removed_is_removed_in_both_forms(self):
        item_id = self.item()
        for ending in ("", ".pages"):
            self.keep(item_id + ending)
        self.assertEqual(self.req("DELETE", f"/{item_id}.pages")[0], 200)
        self.assertEqual([entry["removed"] for entry in self.req("GET", f"?item={item_id}")[1]["books"]], [True, True])

    def test_a_removal_that_arrives_late_does_not_take_what_was_read_since(self):
        item_id = self.item()
        for ending in ("", ".pages"):
            self.keep(item_id + ending)
        self.assertEqual(self.req("DELETE", f"/{item_id}?since=60000"), (200, {"ok": True, "removed": False}))
        self.assertEqual([entry["removed"] for entry in self.req("GET", f"?item={item_id}")[1]["books"]], [False, False])
        self.conn.execute("UPDATE reading_shelf SET updated_at='2026-12-25T10:00:00.000Z' WHERE item_id=?", (item_id,))
        self.conn.commit()
        self.assertEqual(self.req("DELETE", f"/{item_id}?since=60000"), (200, {"ok": True, "removed": True}))
        self.assertEqual([entry["removed"] for entry in self.req("GET", f"?item={item_id}")[1]["books"]], [True, True])

    def test_records_from_before_the_forms_stay_but_not_those_of_a_user_or_an_item_that_is_gone(self):
        for missing in (("form", "writes"), ("writes",)):
            with self.subTest(missing=missing):
                self.check_that_records_stay(missing)

    def check_that_records_stay(self, missing):
        schema = (ROOT / "babel" / "schema.sql").read_text(encoding="utf-8")
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        old = re.search(r"CREATE TABLE IF NOT EXISTS reading_shelf \(.*?\n\)", schema, re.S)[0]
        for name in missing:
            old = re.sub(rf"(?m)^  {name} .*\n", "", old).replace(f", {name})", ")")
        conn.executescript(schema)
        conn.executescript(f"DROP TABLE reading_shelf; {old};")
        self.assertEqual({"form", "writes"} - {row["name"] for row in conn.execute("PRAGMA table_info(reading_shelf)")}, set(missing))
        conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'one','one@example.invalid','One','x','member','active')")
        conn.execute("INSERT INTO items(id,owner_id,kind) VALUES('item-one',1,'book')")
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        for user_id, item_id in ((1, "item-one"), (1, "item-that-is-gone"), (2, "item-one")):
            conn.execute("INSERT INTO reading_shelf(user_id,item_id,revision,book,marks,marks_tag,updated_at) VALUES(?,?,4,'{\"spread\":9}',x'0102','t','2026-12-25T10:00:00+00:00')", (user_id, item_id))
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")
        for _ in range(2):
            self.shelf.add_forms(conn, schema)
            conn.executescript(schema)
        self.assertEqual([tuple(row) for row in conn.execute("SELECT user_id, item_id, form, revision, removed, book, marks, marks_tag FROM reading_shelf")], [(1, "item-one", "book", 4, 0, '{"spread":9}', b"\x01\x02", "t")])
        self.assertEqual([row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'reading_shelf%' ORDER BY name")], ["reading_shelf", "reading_shelf_item"])

    def test_books_that_the_reader_may_not_see_are_refused_with_their_own_code(self):
        private, public = self.item(ADMIN), self.item(ADMIN, "public")
        self.assertEqual(self.keep(private)[1]["error"]["code"], "no_item")
        self.assertEqual(self.keep(str(uuid.uuid4()))[1]["error"]["code"], "no_item")
        self.assertEqual(self.keep(public)[0], 200)
        self.conn.execute("UPDATE items SET visibility='private' WHERE id=?", (public,))
        self.conn.commit()
        self.assertNotIn(public, [entry["id"] for entry in self.req("GET", "")[1]["books"]])
        self.assertEqual(self.keep(public, 1)[1]["error"]["code"], "no_item")
        self.assertEqual(self.keep(public, uid=ADMIN)[0], 200)
        self.assertNotEqual(self.req("GET", "/", prefix="/api/v2/no-such-thing")[1]["error"]["code"], "no_item")

    def test_a_request_for_another_account_is_refused(self):
        item_id = self.item(visibility="public")
        for method, path, body in (("GET", "", None), ("PUT", f"/{item_id}", {"base": 0, "book": {}}), ("DELETE", f"/{item_id}", None)):
            with self.subTest(method=method):
                status, answer = self.req(method, path, OTHER, body, account=MEMBER)
                self.assertEqual((status, answer["error"]["code"]), (403, "other_account"))
        self.assertEqual(self.req("GET", "", None, account=MEMBER)[0], 401)

    def test_sizes_and_shapes_are_checked(self):
        item_id = self.item()
        shelf = sys.modules["reading_shelf"]
        for body, status in (
            ({"book": []}, 400), ({}, 400), ({"book": {}, "base": "1"}, 400), ({"book": {}, "base": True}, 400),
            ({"book": {}, "marks": "x"}, 400), ({"book": {}, "marks": {"tag": "", "data": ""}}, 400), ({"book": {}, "marks": {"tag": "t", "data": "*"}}, 400),
            ({"book": {"x": "y" * shelf.BOOK_BYTES}}, 413),
        ):
            with self.subTest(body=str(body)[:40]):
                self.assertEqual(self.req("PUT", f"/{item_id}", body=body)[0], status)
        with mock.patch.object(shelf, "MARKS_BYTES", 8):
            self.assertEqual(self.keep(item_id, marks={"tag": "t", "data": base64.b64encode(b"123456789").decode()})[0], 413)
        self.assertEqual(self.req("GET", f"/{item_id}")[0], 404)

    def test_a_name_with_half_a_letter_is_kept_without_it(self):
        path = f"/{self.item()}"
        status, _ = self.req("PUT", path, body={"base": 0, "book": {"spread": 2, "shelfName": "Thesis \ud83d"}})
        self.assertEqual(status, 200)
        self.assertEqual(self.req("GET", path)[1]["book"], {"spread": 2, "shelfName": "Thesis ?"})

    def test_deleting_an_item_for_good_clears_it_from_every_shelf(self):
        item_id = self.item()
        self.keep(item_id)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM reading_shelf WHERE item_id=?", (item_id,)).fetchone()[0], 0)

    def test_the_reader_is_for_members_and_named_in_the_settings(self):
        def answer(address, headers):
            found = address == "made-up/js/a.js"
            return sys.modules["reader_engine"].Answer(200, address.encode(), {"Content-Type": "text/plain"}) if found else None

        with mock.patch.object(self.mod, "READER", mock.Mock(version="made-up", answer=answer)):
            self.assertEqual(self.req("GET", "/made-up/js/a.js", prefix="/reader"), (200, b"made-up/js/a.js"))
            self.assertEqual(self.req("GET", "/made-up/js/b.js", prefix="/reader")[0], 404)
            self.assertEqual(self.req("GET", "/made-up/js/a.js", None, prefix="/reader", account=MEMBER)[0], 401)
            self.assertEqual(self.req("GET", "", prefix="/api/v2/client-state")[1]["state"]["settings"]["reader"], "made-up")
            self.assertIsNone(self.req("GET", "", None, prefix="/api/v2/client-state", account=MEMBER)[1]["state"]["settings"]["reader"])
        self.assertIsNone(self.req("GET", "", prefix="/api/v2/client-state")[1]["state"]["settings"]["reader"])


class BridgeTests(unittest.TestCase):
    def test_reader_modules(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        for name in ("test_reader_bridge.mjs", "test_reader_forms.mjs", "test_reader_frame.mjs", "test_reader_sync.mjs"):
            with self.subTest(name=name):
                done = subprocess.run([node, "--no-warnings", "--test", name], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
                self.assertEqual(done.returncode, 0, done.stdout[-6000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
