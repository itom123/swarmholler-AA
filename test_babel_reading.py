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
SHELF_OF_ITEMS = """
DROP TRIGGER reading_goes_with_the_last_item;
DROP TRIGGER reading_follows_a_new_file;
DROP TRIGGER reading_name_of_an_item_that_returns;
DROP TABLE reading_shelf;
DROP TABLE reading_names;
CREATE TABLE reading_shelf (
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  item_id    TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  form       TEXT NOT NULL DEFAULT 'book' CHECK (form IN ('book', 'pages')),
  revision   INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
  writes     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(writes) AND json_type(writes) = 'object'),
  removed    INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1)),
  book       TEXT NOT NULL CHECK (json_valid(book) AND json_type(book) = 'object'),
  marks      BLOB,
  marks_tag  TEXT CHECK (marks_tag IS NULL OR length(marks_tag) BETWEEN 1 AND 64),
  updated_at TEXT NOT NULL,
  PRIMARY KEY (user_id, item_id, form)
);
CREATE INDEX reading_shelf_item ON reading_shelf(item_id);
"""
WITHOUT_FORMS = re.sub(r"(?m)^  (?:form|writes) .*\n", "", SHELF_OF_ITEMS).replace("item_id, form)", "item_id)")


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

    def test_files_that_no_member_needs_do_not_come(self):
        for name in ("desktop/main.cjs", ".github/workflows/desktop.yml", "sw.js"):
            self.assertFalse(self.engine.wanted(name), name)
        self.assertTrue(self.engine.wanted("LICENSE") and self.engine.wanted("COPYRIGHT"))

    def test_members_can_read_the_licences_and_find_the_source(self):
        reader = self.served()
        page = reader.answer(f"{reader.version}/", {}).body.decode()
        head = page[:page.index("<html")]
        self.assertIn(self.engine.SOURCE + self.engine.COMMIT, head)
        self.assertNotIn("see LICENSE", head)
        ours = reader.answer(f"{reader.version}/library/LICENSE", {})
        self.assertEqual((ours.status, ours.headers["Content-Type"]), (200, "text/plain; charset=utf-8"))
        self.assertIn(b"GNU GENERAL PUBLIC LICENSE", ours.body)
        folder = self.engine.install(self.home, archive(ENGINE))
        for name in self.engine.LICENCES:
            (folder / name).write_text("Made-up terms", encoding="utf-8")
        reader.load(folder)
        self.assertIn("see LICENSE and COPYRIGHT", reader.answer(f"{reader.version}/", {}).body.decode())
        self.assertEqual(reader.answer(f"{reader.version}/LICENSE", {}).body, b"Made-up terms")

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

    def test_a_worker_gets_our_pdf_module_too(self):
        reader = self.served()
        name = "vendor/pdfjs/pdf.min.mjs"
        for headers in ({}, {"Accept-Encoding": "gzip"}):
            answer = reader.answer(f"{reader.version}/{name}", headers)
            body = gzip.decompress(answer.body) if headers else answer.body
            self.assertEqual((body, answer.headers["Content-Type"]), (b"export * from '../../library/pdf.js'\n", "text/javascript; charset=utf-8"))
        older = f"{self.engine.COMMIT[:7]}-0000000000"
        for address in (f"{reader.version}/{name}?engine", f"{older}/{name}", f"{older}/{name}?engine"):
            with self.subTest(address=address):
                self.assertEqual(reader.answer(address, {}).body.decode(), ENGINE[name])
        self.assertEqual(reader.answer(f"{reader.version}/js/store.js", {}).body, reader.answer(f"{reader.version}/js/store.js?engine", {}).body)

    def test_our_styles_win_over_every_style_of_the_engine(self):
        reader = self.served()
        page = reader.answer(f"{reader.version}/", {}).body.decode()
        self.assertIn('<style>@layer ours, components, engine;@import url("library/skin.css") layer(ours);@import url("css/app.css") layer(engine);</style>', page)
        self.assertNotIn('rel="stylesheet"', page)
        skin = reader.answer(f"{reader.version}/library/skin.css", {}).body.decode()
        self.assertEqual(gzip.decompress(reader.answer(f"{reader.version}/library/skin.css", {"Accept-Encoding": "gzip"}).body).decode(), skin)
        steps = re.findall(r"@keyframes [\w-]+ \{\n(?:  .*\n)*\}\n", skin)
        self.assertGreater(len(steps), 0)
        self.assertNotIn("!important", "".join(steps))
        numbers = re.findall(r"@property --[\w-]+ \{\n(?:  .*\n)*\}\n", skin)
        self.assertGreater(len(numbers), 0)
        self.assertNotIn("!important", "".join(numbers))
        for one in steps + numbers:
            skin = skin.replace(one, "")
        self.assertNotRegex(skin, "@keyframes|@property")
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


class Breakable(sqlite3.Connection):
    breaks_at = None

    def execute(self, sql, *values):
        if self.breaks_at and sql.startswith(self.breaks_at):
            raise KeyboardInterrupt
        return super().execute(sql, *values)


class ShelfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="babel-reading-test-"))
        cls.env = mock.patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.tmp / "data"), "BABEL_READING_ROOM_ROOT": str(cls.tmp / "room")})
        cls.env.start()
        cls.mod = load("babel_server_reading_test", ROOT / "babel" / "server.py")
        cls.mod.init_db()
        cls.records = sys.modules["reading_shelf"]
        cls.clock = mock.patch.object(cls.records, "_clock", return_value=0)
        cls.clock.start()
        cls.conn = cls.mod.db()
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
        cls.mod.library_feed().close()
        cls.clock.stop()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def item(self, owner=MEMBER, visibility="private", words=None):
        item_id = str(uuid.uuid4())
        words = (words or f"Made-up words of {item_id}").encode()
        key = f"uploads/{item_id}/original.txt"
        (self.mod.VAULT / key).parent.mkdir(parents=True)
        (self.mod.VAULT / key).write_bytes(words)
        sha256 = hashlib.sha256(words).hexdigest()
        if owner != ADMIN:
            sys.modules["reading_shelf"].keep_name(self.conn, owner, sha256)
        published = "2026-12-24T10:00:00Z" if visibility == "public" else None
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,published_at) VALUES(?,?,'book','Synthetic','[]',?,?)", (item_id, owner, visibility, published))
        self.change(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'words.txt','txt','text/plain',?,?)",
            str(uuid.uuid4()), item_id, key, len(words), sha256,
        )
        return item_id

    def change(self, sql, *values):
        self.conn.execute(sql, values)
        self.conn.commit()

    def show(self, item_id, visibility):
        self.assertEqual(self.req("PATCH", f"/{item_id}", ADMIN, {"visibility": visibility}, prefix="/api/v2/items")[0], 200)

    def trash(self, item_id, uid=MEMBER):
        self.assertEqual(self.req("DELETE", f"/{item_id}", uid, prefix="/api/v2/items")[0], 200)

    def restore(self, item_id, uid=MEMBER):
        self.assertEqual(self.req("POST", f"/{item_id}/restore", uid, {}, prefix="/api/v2/items")[0], 200)

    def purge(self, item_id, uid=MEMBER):
        self.trash(item_id, uid)
        self.trash(f"{item_id}?permanent=1", uid)

    def words(self, name, uid=MEMBER):
        status, answer = self.req("GET", f"/{name}/download", uid, prefix="/api/v2/items")
        return answer.decode() if status == 200 else status

    def shelf(self, uid=MEMBER):
        return {entry["id"]: entry["book"].get("spread") for entry in self.req("GET", "", uid)[1]["books"]}

    def place(self, name, uid=MEMBER):
        status, answer = self.req("GET", f"/{name}", uid)
        return answer["book"].get("spread") if status == 200 else answer["error"]["code"]

    def names(self, words, uid=MEMBER):
        return [row[0] for row in self.conn.execute("SELECT book_id FROM reading_names WHERE user_id=? AND sha256=?", (uid, hashlib.sha256(words.encode()).hexdigest()))]

    def kept(self, words):
        sha256 = hashlib.sha256(words.encode()).hexdigest()
        return tuple({row[0] for row in self.conn.execute(f"SELECT user_id FROM {table} WHERE sha256=?", (sha256,))} for table in ("reading_names", "reading_shelf"))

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

    def saved(self, name, revision):
        return 200, {"ok": True, "id": name, "revision": revision, "file": mock.ANY}

    def designers(self):
        jackets = self.mod.jackets
        for table in ("jackets", "covers", "reading_shelf"):
            self.change(f"DELETE FROM {table}")
            self.addCleanup(self.change, f"DELETE FROM {table}")
        return jackets, mock.Mock(side_effect=lambda order, nearby: self.made(order["title"]))

    def made(self, title):
        return {"width": 1067, "height": 1600, "tint": "0f3b36", "pictures": [[width, base64.b64encode(f"{title} at {width}".encode()).decode()] for width in (160, 320, 640, 1200)], "drawing": f"<svg>{title}</svg>"}

    def work(self, designer):
        with mock.patch("builtins.print"):
            return self.mod.jackets.run_one(self.mod, self.conn, designer)

    def picture(self, item, width=320, uid=MEMBER):
        status, answer = self.req("GET", f"/{item}/jacket/{width}", uid, prefix="/api/v2/items")
        return answer.decode() if status == 200 else status

    def read(self, item, uid=MEMBER, base=0, **look):
        answer = self.req("PUT", f"/{item}", uid, {"base": base, "book": {"pages": 36, "look": look, "shelf": "Private shelf"}})
        self.assertEqual(answer[0], 200)
        return answer[1]["revision"]

    def jacket(self, item, uid=MEMBER):
        viewer = self.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        listed = next((entry.get("jacket") for entry in self.mod.library_feed().changes(viewer).items if entry["id"] == item), None)
        row = self.conn.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone()
        if row["visibility"] == "public" or uid in (row["owner_id"], ADMIN):
            self.assertEqual(self.mod.item_for(self.conn, viewer, row).get("jacket"), listed)
        return listed

    def art(self, item, status="made", hidden=0):
        size = (600, 900, "112233") if status == "made" else (None, None, None)
        self.change("INSERT OR REPLACE INTO covers(sha256,status,width,height,tint,hidden,available_at,created_at) SELECT sha256,?,?,?,?,?,'now','now' FROM item_files WHERE item_id=?", status, *size, hidden, item)

    def test_a_read_puts_a_bare_book_on_the_shelf_and_it_gets_a_jacket(self):
        _, designer = self.designers()
        item = self.item()
        self.assertFalse(self.work(designer))
        self.read(item)
        self.assertIsNone(self.jacket(item))
        self.assertTrue(self.work(designer))
        self.assertEqual({**self.jacket(item), "version": ""}, {"width": 1067, "height": 1600, "tint": "0f3b36", "version": ""})
        self.assertEqual((self.picture(item), self.picture(item, 1200), self.picture(item, 5)), ("Synthetic at 320", "Synthetic at 1200", 404))
        self.assertFalse(self.work(designer))
        self.read(item, base=1)
        self.assertFalse(self.work(designer))
        designer.assert_called_once()

    def test_a_book_that_was_on_the_shelf_before_gets_a_jacket_too(self):
        _, designer = self.designers()
        old, paper = self.item(), self.item()
        self.change("UPDATE items SET kind='journal' WHERE id=?", paper)
        for item in (old, paper):
            self.read(item)
            self.art(item, "none")
        self.change("UPDATE reading_shelf SET updated_at='2026-01-01T00:00:00.000Z'")
        self.assertEqual([self.work(designer) for _ in range(3)], [True, True, False])
        self.assertTrue(self.jacket(old) and self.jacket(paper))
        self.assertEqual({call.args[0]["kind"] for call in designer.call_args_list}, {"book", "paper"})

    def test_an_import_a_vault_a_download_and_a_look_never_order_a_jacket(self):
        _, designer = self.designers()
        item = self.item(OTHER, "public")
        self.assertEqual(self.req("POST", f"/{item}/keep", body={}, prefix="/api/v2/items")[0], 200)
        self.assertIsInstance(self.words(item), str)
        self.assertEqual(self.req("GET", "")[0], 200)
        self.assertIsNone(self.jacket(item))
        self.assertFalse(self.work(designer))
        designer.assert_not_called()

    def test_one_design_serves_each_reader_of_the_same_edition_and_nobody_else(self):
        _, designer = self.designers()
        item, other = self.item(visibility="public", words="Identical invented edition"), self.item(OTHER, words="Identical invented edition")
        self.read(item)
        self.assertTrue(self.work(designer))
        self.assertTrue(self.jacket(item))
        self.assertEqual((self.jacket(other, OTHER), self.jacket(item, ADMIN)), (None, None))
        self.read(other, OTHER)
        self.assertEqual(self.jacket(other, OTHER), self.jacket(item))
        self.assertEqual((self.picture(other, uid=OTHER), self.picture(item, uid=ADMIN)), ("Synthetic at 320", 404))
        self.assertFalse(self.work(designer))
        designer.assert_called_once()
        self.assertNotRegex(json.dumps(designer.call_args.args[0]), f"Private|member_synth|{item}|{other}")
        self.assertEqual(self.req("DELETE", f"/{other}", OTHER)[0], 200)
        self.assertIsNone(self.jacket(other, OTHER))
        self.assertEqual(self.picture(other, uid=OTHER), 404)

    def test_a_real_cover_and_the_choice_of_the_member_win(self):
        _, designer = self.designers()
        real, chosen, refused = self.item(), self.item(), self.item()
        self.read(real)
        self.art(real)
        self.read(chosen, own=1)
        self.assertFalse(self.work(designer))
        self.read(refused)
        self.art(refused, hidden=1)
        self.assertTrue(self.work(designer))
        self.assertTrue(self.jacket(refused))
        self.art(refused)
        self.assertIsNone(self.jacket(refused))
        self.assertEqual(self.picture(refused), 404)
        self.assertEqual((self.jacket(real), self.jacket(chosen)), (None, None))
        self.art(refused, "none")
        self.assertTrue(self.jacket(refused))
        self.read(refused, base=1, own=1)
        self.assertIsNone(self.jacket(refused))

    def test_a_member_who_selects_the_cover_gets_and_keeps_the_jacket(self):
        _, designer = self.designers()
        item, stamped = self.item(), self.item()
        self.read(item, own=1, coverMode="image")
        self.read(stamped, own=1, coverMode="cloth")
        self.assertEqual([self.work(designer) for _ in range(2)], [True, False])
        self.assertTrue(self.jacket(item))
        self.assertIsNone(self.jacket(stamped))
        self.assertEqual((self.picture(item), self.picture(stamped)), ("Synthetic at 320", 404))

    def test_a_book_waits_until_the_search_for_its_real_cover_is_over(self):
        _, designer = self.designers()
        item = self.item()
        self.read(item)
        self.art(item, "queued")
        self.assertFalse(self.work(designer))
        self.art(item, "none")
        self.change("INSERT INTO cover_searches(item_id,status,asked,available_at,created_at) VALUES(?,'queued','','now','now')", item)
        self.assertFalse(self.work(designer))
        self.change("UPDATE cover_searches SET status='none' WHERE item_id=?", item)
        self.assertTrue(self.work(designer))

    def test_a_new_title_gets_a_new_jacket(self):
        _, designer = self.designers()
        item = self.item()
        self.read(item)
        self.assertTrue(self.work(designer))
        self.change("UPDATE items SET title='Harbour Lights' WHERE id=?", item)
        self.assertIsNone(self.jacket(item))
        self.assertTrue(self.work(designer))
        self.assertEqual(self.picture(item), "Harbour Lights at 320")

    def test_two_workers_do_not_buy_the_same_jacket(self):
        _, designer = self.designers()
        self.read(self.item())
        start, results = threading.Barrier(2), []

        def lane():
            conn = self.mod.db()
            start.wait(timeout=5)
            results.append(self.mod.jackets.run_one(self.mod, conn, designer))
            conn.close()

        with mock.patch("builtins.print"):
            lanes = [threading.Thread(target=lane) for _ in range(2)]
            [one.start() for one in lanes]
            [one.join() for one in lanes]
        self.assertEqual(sorted(results), [False, True])
        designer.assert_called_once()

    def test_a_failure_is_written_down_and_tried_again_later_but_not_for_ever(self):
        jackets, designer = self.designers()
        item = self.item()
        self.read(item)
        now = time.time()
        designer.side_effect = [ValueError("an empty answer"), {}, self.made("Synthetic")]
        with mock.patch.object(jackets.time, "time", side_effect=lambda: now):
            self.assertTrue(self.work(designer))
            self.assertIn("an empty answer", self.conn.execute("SELECT error FROM jackets").fetchone()[0])
            self.assertFalse(self.work(designer))
            now += jackets.WAIT_SECONDS
            self.assertTrue(self.work(designer))
            self.assertIsNone(self.jacket(item))
            now += 2 * jackets.WAIT_SECONDS
            self.assertTrue(self.work(designer))
            self.assertTrue(self.jacket(item))
            self.change("UPDATE jackets SET width=NULL")
            now += 100 * jackets.WAIT_SECONDS
            self.assertFalse(self.work(designer))

    def test_the_day_has_a_limit_and_the_switch_of_the_library_stops_the_work(self):
        jackets, designer = self.designers()
        for _ in range(2):
            self.read(self.item())
        self.change("UPDATE settings SET value='false' WHERE key='llm_enabled'")
        self.addCleanup(self.change, "UPDATE settings SET value='true' WHERE key='llm_enabled'")
        self.assertFalse(self.work(designer))
        self.change("UPDATE settings SET value='true' WHERE key='llm_enabled'")
        with mock.patch.object(jackets, "MOST_A_DAY", 1):
            self.assertEqual([self.work(designer) for _ in range(2)], [True, False])

    def test_a_drawing_that_is_there_already_is_used_and_not_bought_again(self):
        jackets, designer = self.designers()
        item = self.item()
        self.change("UPDATE items SET authors='[\"Ines Varga\"]' WHERE id=?", item)
        self.read(item)
        self.assertTrue(self.work(designer))
        [path] = (self.mod.DATA_DIR / "jackets").glob(f"{self.conn.execute('SELECT key FROM jackets').fetchone()[0]}.svg")
        path.write_text('<svg><rect fill="#0f3b36"/><text>Synthetic Ines Varga</text></svg>', encoding="utf-8")
        self.change("DELETE FROM jackets")
        with mock.patch.object(jackets.jacket_studio, "finished", return_value={**self.made("Kept"), "drawing": ""}):
            self.assertTrue(self.work(designer))
        designer.assert_called_once()
        self.assertEqual(self.picture(item), "Kept at 320")

    def test_a_new_drawing_takes_the_place_of_a_jacket_that_is_shown(self):
        jackets, designer = self.designers()
        item = self.item()
        self.change("UPDATE items SET authors='[\"Ines Varga\"]' WHERE id=?", item)
        self.read(item)
        now = time.time()
        with mock.patch.object(jackets.time, "time", side_effect=lambda: now):
            self.assertTrue(self.work(designer))
            self.assertFalse(self.work(designer))
            before = self.jacket(item)["version"]
            now += 60
            path = jackets.drawing_of(self.mod.DATA_DIR, self.conn.execute("SELECT key FROM jackets").fetchone()[0])
            path.write_text('<svg><rect fill="#0f3b36"/><text>Synthetic Ines Varga</text></svg>', encoding="utf-8")
            os.utime(path, (now, now))
            with mock.patch.object(jackets.jacket_studio, "finished", return_value={**self.made("Better"), "drawing": ""}):
                self.assertTrue(self.work(designer))
        designer.assert_called_once()
        self.assertEqual(self.picture(item), "Better at 320")
        self.assertNotEqual(self.jacket(item)["version"], before)

    def test_a_database_that_is_busy_does_not_end_the_lane(self):
        jackets = self.mod.jackets
        lane = jackets.Lane(self.mod)
        answers = [sqlite3.OperationalError("database is locked"), False]
        with mock.patch.object(jackets, "run_one", side_effect=answers) as work, mock.patch.object(lane, "rest", side_effect=lambda halt, _: work.call_count == 2 and halt.set()), mock.patch("builtins.print"):
            lane.run()
        self.assertEqual(work.call_count, 2)

    def test_a_designer_who_is_away_costs_no_attempt(self):
        jackets, designer = self.designers()
        item = self.item()
        self.read(item)
        designer.side_effect = [jackets.jacket_studio.Away("not logged in")] * 5 + [self.made("Synthetic")]
        for _ in range(5):
            with self.assertRaises(jackets.jacket_studio.Away):
                self.work(designer)
        self.assertTrue(self.work(designer))
        self.assertTrue(self.jacket(item))

    def test_the_lane_needs_no_setting_of_its_own(self):
        jackets = self.mod.jackets
        for change, tools, expected in (({}, "found", (True, "claude-opus-5-6")), ({"BABEL_JACKET_MODEL": "mine"}, "found", (True, "mine")), ({"BABEL_JACKETS": "0"}, "found", (False, "claude-opus-5-6")), ({}, None, (False, "claude-opus-5-6"))):
            with self.subTest(change=change, tools=tools), mock.patch.dict(os.environ, change), mock.patch.object(jackets.jacket_studio, "program", return_value=tools), mock.patch.object(jackets.closed_browser, "program", return_value="found"):
                self.assertEqual((jackets.is_on(), jackets.model()), expected)

    def test_a_book_keeps_its_place_and_marks_for_its_reader_alone(self):
        item_id = self.item(visibility="public")
        data = base64.b64encode(b"packed marks").decode()
        self.assertEqual(self.keep(item_id, marks={"tag": "t1", "data": data}), self.saved(item_id, 1))
        self.assertEqual(self.keep(item_id, 1), self.saved(item_id, 2))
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
        notes = {"tag": "n", "data": base64.b64encode(b"notes of the backup").decode()}
        self.keep(item_id, marks=notes)
        status, answer = self.keep(item_id, 5)
        self.assertEqual((status, answer["record"]["revision"], answer["record"]["marks"]), (409, 1, notes["data"]))
        self.assertEqual(self.req("GET", f"/{item_id}")[1]["book"], {"spread": 1})
        self.assertEqual(self.keep(item_id, 1), self.saved(item_id, 2))
        self.assertEqual(self.keep(missing, 5)[1]["error"]["code"], "not_found")
        self.assertEqual(self.keep(missing), self.saved(missing, 1))

    def test_no_revision_is_given_twice(self):
        item_id = self.item()
        with mock.patch.object(self.records, "_clock", side_effect=[1000, 1000, 5000, 7000]):
            self.assertEqual([self.keep(item_id, base)[1]["revision"] for base in (0, 1000)], [1000, 1001])
            self.change("UPDATE reading_shelf SET revision=1000 WHERE sha256=(SELECT sha256 FROM item_files WHERE item_id=?)", item_id)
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
        with mock.patch.object(self.records, "MOST_BROWSERS", 2):
            self.keep(item_id, 5, by="three")
        self.assertEqual(writes(), {"one": 3, "three": 6})
        for by in (7, None, "x" * 33):
            self.assertEqual(self.keep(item_id, 6, by=by)[0], 400)

    def test_the_answer_names_the_book_under_which_the_file_is_known(self):
        shared = self.item(OTHER, "public", "Two names")
        self.keep(shared)
        own = self.item(words="Two names")
        self.assertEqual(self.keep(own, 1), self.saved(shared, 2))
        self.assertEqual(self.keep(f"{own}.pages"), self.saved(f"{shared}.pages", 1))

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
        self.assertEqual(self.keep(f"{item_id}.pages", marks=notes), self.saved(f"{item_id}.pages", 1))
        self.assertEqual(self.keep(f"{item_id}.pages", 1), self.saved(f"{item_id}.pages", 2))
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
        self.change("UPDATE reading_shelf SET updated_at='2026-12-25T10:00:00.000Z' WHERE sha256=(SELECT sha256 FROM item_files WHERE item_id=?)", item_id)
        self.assertEqual(self.req("DELETE", f"/{item_id}?since=60000"), (200, {"ok": True, "removed": True}))
        self.assertEqual([entry["removed"] for entry in self.req("GET", f"?item={item_id}")[1]["books"]], [True, True])

    def database_of_items(self, shape):
        schema = (ROOT / "babel" / "schema.sql").read_text(encoding="utf-8")
        conn = sqlite3.connect(":memory:", factory=Breakable)
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.executescript(schema + shape)
        for uid in (1, 2):
            conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,'One','x','member','active')", (uid, f"one{uid}", f"one{uid}@example.invalid"))
        for item_id, letter in (("item-one", "a"), ("item-two", "b"), ("item-twin", "b"), ("item-bare", None)):
            conn.execute("INSERT INTO items(id,owner_id,kind) VALUES(?,1,'book')", (item_id,))
            if letter:
                conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'a.txt','txt','text/plain',1,?)", (item_id, item_id, item_id, letter * 64))
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")
        return conn, schema

    def keep_old(self, conn, item_id, spread, day, uid=1, removed=0, **form):
        values = {"user_id": uid, "item_id": item_id, "revision": 4, "removed": removed, "book": json.dumps({"spread": spread}), "marks": b"\x01\x02", "marks_tag": "t", "updated_at": f"2026-12-{day}T10:00:00+00:00", **form}
        conn.execute(f"INSERT INTO reading_shelf({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
        conn.commit()

    def kept_as(self, *pages, **book):
        marks = gzip.compress(json.dumps([[page, [{"line": line} for line in lines]] for page, lines in pages]).encode()) if pages else None
        return {"book": json.dumps({"pages": 300, **book}), "marks": marks, "marks_tag": f"tag {len(pages)}" if pages else None}

    def record_of(self, conn, sql="SELECT * FROM reading_shelf"):
        row = conn.execute(sql).fetchone()
        return row["revision"], json.loads(row["book"]), json.loads(gzip.decompress(row["marks"])) if row["marks"] else None, row["marks_tag"]

    def start(self, conn, schema):
        sys.modules["reading_shelf"].move_to_files(conn, schema)
        conn.executescript(schema)

    def rows(self, conn):
        found = conn.execute("SELECT n.book_id, r.user_id, r.sha256, r.form, r.revision, r.removed, r.book, r.marks, r.marks_tag FROM reading_shelf r JOIN reading_names n USING (user_id, sha256) ORDER BY 1, 2, 3, 4")
        return [(row["book_id"], row["user_id"], row["sha256"][0], row["form"], json.loads(row["book"])["spread"], *tuple(row)[4:6], *tuple(row)[7:]) for row in found]

    def test_records_of_items_become_records_of_files(self):
        kept = lambda name, uid, letter, form, spread: (name, uid, letter, form, spread, 4, 0, b"\x01\x02", "t")
        for label, shape, forms in (("one form", WITHOUT_FORMS, ({},)), ("two forms", SHELF_OF_ITEMS, ({"form": "book"}, {"form": "pages"}))):
            with self.subTest(shape=label):
                conn, schema = self.database_of_items(shape)
                for number, form in enumerate(forms):
                    self.keep_old(conn, "item-one", 9 + number, 25, **form)
                    self.keep_old(conn, "item-one", 5 + number, 24, uid=2, **form)
                for _ in range(3):
                    self.start(conn, schema)
                names = ("book", "pages")[: len(forms)]
                self.assertEqual(self.rows(conn), [kept("item-one", uid, "a", form, spread + number) for uid, spread in ((1, 9), (2, 5)) for number, form in enumerate(names)])
                self.assertEqual([row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'reading\\_s%' ESCAPE '\\'")], ["reading_shelf"])
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_two_records_of_one_file_become_the_later_one(self):
        conn, schema = self.database_of_items(SHELF_OF_ITEMS)
        self.keep_old(conn, "item-two", 3, 20)
        self.keep_old(conn, "item-twin", 7, 22)
        self.keep_old(conn, "item-two", 4, 21, form="pages")
        self.keep_old(conn, "item-two", 0, 24, uid=2, removed=1)
        self.keep_old(conn, "item-twin", 6, 23, uid=2)
        self.start(conn, schema)
        self.assertEqual([row[:5] for row in self.rows(conn)], [("item-twin", 1, "b", "book", 7), ("item-twin", 1, "b", "pages", 4), ("item-twin", 2, "b", "book", 6)])

    def test_two_records_of_one_file_keep_the_notes_of_both(self):
        conn, schema = self.database_of_items(SHELF_OF_ITEMS)
        self.keep_old(conn, "item-two", 0, 20, revision=7, writes='{"one": 7, "two": 3}', **self.kept_as((3, "ab"), (9, "c"), spread=40, placeAt=9, bookmarks=[2, 8], flagNames={"8": "Eight"}))
        self.keep_old(conn, "item-twin", 0, 22, revision=2, writes='{"two": 5, "three": 2}', **self.kept_as((3, "bd"), spread=5, side=1, placeAt=4, bookmarks=[8, 1], shelf="Mine"))
        self.start(conn, schema)
        revision, book, marks, tag = self.record_of(conn)
        self.assertEqual((revision, book), (8, {"pages": 300, "shelf": "Mine", "spread": 40, "placeAt": 9, "bookmarks": [1, 2, 8], "flagNames": {"8": "Eight"}}))
        self.assertEqual(marks, [[3, [{"line": "b"}, {"line": "d"}, {"line": "a"}]], [9, [{"line": "c"}]]])
        self.assertRegex(tag, "^[0-9a-f]{16}$")
        self.assertEqual(json.loads(conn.execute("SELECT writes FROM reading_shelf").fetchone()[0]), {"one": 7, "two": 5, "three": 2})

    def test_a_joined_record_names_the_latest_browsers_only(self):
        conn, schema = self.database_of_items(SHELF_OF_ITEMS)
        self.keep_old(conn, "item-two", 0, 20, writes='{"one": 7, "two": 3}', **self.kept_as(spread=1))
        self.keep_old(conn, "item-twin", 0, 22, writes='{"two": 5, "three": 2}', **self.kept_as(spread=5))
        with mock.patch.object(sys.modules["reading_shelf"], "MOST_BROWSERS", 2):
            self.start(conn, schema)
        self.assertEqual(conn.execute("SELECT writes FROM reading_shelf").fetchone()[0], '{"two": 5, "one": 7}')

    def test_notes_of_the_earlier_record_stay_if_the_later_one_has_none(self):
        conn, schema = self.database_of_items(WITHOUT_FORMS)
        self.keep_old(conn, "item-two", 0, 20, **self.kept_as((3, "ab"), spread=3))
        self.keep_old(conn, "item-twin", 0, 22, **self.kept_as(spread=5))
        self.keep_old(conn, "item-two", 0, 23, uid=2, **self.kept_as((4, "c"), spread=8))
        self.keep_old(conn, "item-twin", 0, 24, uid=2, removed=1)
        self.start(conn, schema)
        of = "SELECT * FROM reading_shelf WHERE user_id="
        self.assertEqual(self.record_of(conn, of + "1"), (5, {"pages": 300, "spread": 5}, [[3, [{"line": "a"}, {"line": "b"}]]], "tag 1"))
        self.assertEqual(self.record_of(conn, of + "2"), (5, {"pages": 300, "spread": 8}, [[4, [{"line": "c"}]]], "tag 1"))
        self.assertEqual(conn.execute("SELECT name FROM sqlite_master WHERE name='reading_shelf_of_items'").fetchall(), [])

    def test_records_that_do_not_fit_together_are_not_thrown_away(self):
        for label, other in (("another type", {"pages": 280}), ("damaged notes", {"pages": 300}), ("too many notes", {"pages": 300})):
            with self.subTest(label):
                conn, schema = self.database_of_items(SHELF_OF_ITEMS)
                earlier = self.kept_as((3, "ab"), spread=3, **other)
                if label == "damaged notes":
                    earlier["marks"] = b"\x01"
                self.keep_old(conn, "item-two", 0, 20, **earlier)
                self.keep_old(conn, "item-twin", 0, 22, **self.kept_as((4, "c"), spread=5))
                limit = len(earlier["marks"]) if label == "too many notes" else 1000
                with mock.patch.object(sys.modules["reading_shelf"], "MARKS_BYTES", limit):
                    for _ in range(2):
                        self.start(conn, schema)
                self.assertEqual(self.record_of(conn), (5, {"pages": 300, "spread": 5}, [[4, [{"line": "c"}]]], "tag 1"))
                self.assertEqual([row["marks"] for row in conn.execute("SELECT marks FROM reading_shelf_of_items WHERE item_id='item-two'")], [earlier["marks"]])

    def test_records_without_a_reader_or_a_file_do_not_stop_the_start(self):
        for label, shape in (("one form", WITHOUT_FORMS), ("two forms", SHELF_OF_ITEMS)):
            with self.subTest(shape=label):
                conn, schema = self.database_of_items(shape)
                conn.execute("PRAGMA foreign_keys=OFF")
                self.keep_old(conn, "item-one", 9, 25)
                for item_id, uid in (("item-one", 77), ("item-gone", 1), ("item-bare", 1), ("item-two", 2)):
                    self.keep_old(conn, item_id, 1, 24, uid=uid)
                conn.execute("DELETE FROM items WHERE id='item-two'")
                conn.commit()
                conn.execute("PRAGMA foreign_keys=ON")
                self.start(conn, schema)
                self.assertEqual([row[:5] for row in self.rows(conn)], [("item-one", 1, "a", "book", 9)])

    def test_a_move_that_breaks_off_leaves_the_old_records_for_the_next_start(self):
        for moment in ("ALTER", "CREATE", "INSERT OR IGNORE INTO reading_names", "INSERT OR IGNORE INTO reading_shelf", "DROP"):
            with self.subTest(moment=moment):
                conn, schema = self.database_of_items(SHELF_OF_ITEMS)
                self.keep_old(conn, "item-one", 9, 25)
                conn.breaks_at = moment
                with self.assertRaises(KeyboardInterrupt):
                    self.start(conn, schema)
                conn.breaks_at = None
                self.assertEqual(conn.execute("SELECT item_id, book FROM reading_shelf").fetchone()[:], ("item-one", '{"spread": 9}'))
                self.start(conn, schema)
                self.assertEqual([row[:5] for row in self.rows(conn)], [("item-one", 1, "a", "book", 9)])

    def test_a_database_from_before_the_reading_room_has_every_trigger_at_once(self):
        schema = (ROOT / "babel" / "schema.sql").read_text(encoding="utf-8")
        users, items, files = (re.search(rf"CREATE TABLE IF NOT EXISTS {name} \(.*?\n\);", schema, re.S)[0] for name in ("users", "items", "item_files"))
        home = self.tmp / "before"
        home.mkdir()
        conn = sqlite3.connect(home / "user-library.sqlite3")
        self.addCleanup(conn.close)
        conn.executescript(users + items.replace("'document', ", "") + files.replace("extension          TEXT NOT NULL,", "extension          TEXT NOT NULL CHECK (extension IN ('pdf','txt')),"))
        with mock.patch.dict(os.environ, {"BABEL_DATA_DIR": str(home)}):
            load("babel_server_before_test", ROOT / "babel" / "server.py").init_db()
        wanted = set(re.findall(r"CREATE TRIGGER IF NOT EXISTS (\w+)", schema))
        self.assertEqual({name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}, wanted)

    def test_notes_of_a_device_that_was_away_reach_the_own_copy(self):
        for later in ("public", "private", "deleted"):
            with self.subTest(public_book=later):
                shared = self.item(OTHER, "public", f"One book, {later} later")
                own = self.item(words=f"One book, {later} later")
                self.assertEqual(self.keep(shared), self.saved(shared, 1))
                if later == "private":
                    self.show(shared, "private")
                if later == "deleted":
                    self.purge(shared, OTHER)
                notes = {"tag": "n", "data": base64.b64encode(b"notes from the train").decode()}
                status, answer = self.keep(shared, marks=notes)
                self.assertEqual((status, answer["record"]["id"], answer["record"]["revision"]), (409, shared, 1))
                self.assertEqual(self.keep(shared, 1, marks=notes), self.saved(shared, 2))
                self.assertEqual((self.shelf()[shared], own in self.shelf()), (2, False))
                self.assertEqual(self.words(shared), f"One book, {later} later")
                for name in (shared, own):
                    record = self.req("GET", f"/{name}")[1]
                    self.assertEqual((record["id"], record["revision"], record["marks"]), (name, 2, notes["data"]))

    def test_notes_find_the_file_when_their_own_item_is_out_of_sight(self):
        first, second = self.item(OTHER, "public", "Two of them"), self.item(ADMIN, "public", "Two of them")
        self.show(first, "private")
        self.assertEqual((self.keep(first), self.place(second), self.words(first)), (self.saved(first, 1), 1, "Two of them"))
        own = self.item(words="Made public later")
        self.trash(own)
        shared = self.item(OTHER, "public", "Made public later")
        self.assertEqual((self.keep(own), self.place(shared), self.words(own)), (self.saved(own, 1), 1, "Made public later"))
        self.assertEqual((self.req("DELETE", f"/{own}")[0], self.req("GET", f"/{shared}")[1]["removed"]), (200, True))

    def test_the_place_stays_while_copies_come_and_go(self):
        shared = self.item(OTHER, "public", "Copies come and go")
        self.keep(shared)
        own = self.item(words="Copies come and go")
        for step, change in enumerate((lambda: None, lambda: self.trash(own), lambda: self.restore(own), lambda: self.show(shared, "private"), lambda: self.show(shared, "public"), lambda: self.purge(own))):
            with self.subTest(step=step):
                change()
                self.assertEqual((self.place(shared), self.shelf().get(shared), self.words(shared)), (1, 1, "Copies come and go"))

    def test_a_hidden_book_has_its_place_when_it_is_back(self):
        shared = self.item(OTHER, "public", "Hidden for a while")
        self.keep(shared)
        own = self.item(words="Hidden for a while")
        self.show(shared, "private")
        self.trash(own)
        self.assertEqual((self.place(shared), self.place(own), shared in self.shelf(), self.words(shared), self.words(own)), ("no_item", "no_item", False, 404, 404))
        self.restore(own)
        self.assertEqual((self.place(shared), self.shelf().get(shared), self.words(own)), (1, 1, "Hidden for a while"))

    def test_a_book_that_was_read_before_has_its_place_when_it_is_uploaded(self):
        shared = self.item(OTHER, "public", "Read before")
        self.keep(shared)
        self.show(shared, "private")
        self.assertEqual(self.place(shared), "no_item")
        own = self.item(words="Read before")
        self.assertEqual((self.place(shared), self.place(own), self.shelf().get(shared)), (1, 1, 1))

    def test_the_name_is_the_first_one_that_the_reader_could_know(self):
        shelf = sys.modules["reading_shelf"]
        self.item(OTHER, "private", "Known to one")
        self.item(words="Known to one")
        self.assertEqual(self.names("Known to one"), [])
        first, second = (self.item(owner, "public", "Known to all") for owner in (ADMIN, OTHER))
        self.change("UPDATE items SET created_at='2026-12-01T00:00:00Z' WHERE id=?", second)
        self.item(words="Known to all")
        self.assertEqual(self.names("Known to all"), [second])
        for item_id in (first, second):
            self.purge(item_id, ADMIN)
        shelf.keep_name(self.conn, MEMBER, hashlib.sha256(b"Known to all").hexdigest())
        self.assertEqual(self.names("Known to all"), [second])
        before = self.item(words="Known from the trash")
        self.trash(before)
        again = self.item(words="Known from the trash")
        self.assertEqual((self.names("Known from the trash"), self.keep(before), self.place(again)), ([before], self.saved(before, 1), 1))

    def test_two_members_with_the_same_file_do_not_meet(self):
        mine, theirs = self.item(words="Two of us"), self.item(OTHER, words="Two of us")
        self.keep(mine)
        self.keep(theirs, uid=OTHER)
        self.keep(theirs, 1, uid=OTHER)
        self.assertEqual((self.place(mine), self.place(theirs, OTHER)), (1, 2))
        self.assertEqual([self.keep(theirs)[1]["error"]["code"], self.place(theirs), self.words(theirs), theirs in self.shelf()], ["no_item", "no_item", 404, False])
        self.assertEqual(self.req("DELETE", f"/{theirs}")[0], 200)
        self.assertEqual((self.place(mine), self.place(theirs, OTHER)), (1, 2))
        self.purge(theirs, OTHER)
        self.assertEqual((self.place(mine), self.kept("Two of us")), (1, ({MEMBER}, {MEMBER})))

    def test_a_removal_reaches_the_file_under_each_of_its_names(self):
        shared = self.item(OTHER, "public", "Taken off")
        own = self.item(words="Taken off")
        for name in (own, shared):
            for ending in ("", ".pages"):
                self.assertEqual(self.keep(shared + ending, self.req("GET", f"/{shared}{ending}")[1].get("revision", 0))[0], 200)
            self.assertEqual(self.req("DELETE", f"/{name}"), (200, {"ok": True, "removed": True}))
            self.assertEqual([entry["removed"] for entry in self.req("GET", f"?item={shared}")[1]["books"]], [True, True])
        self.keep(shared, 4)
        self.show(shared, "private")
        self.trash(own)
        self.assertEqual(self.req("DELETE", f"/{shared}")[0], 200)
        self.restore(own)
        self.assertTrue(self.req("GET", f"/{shared}")[1]["removed"])
        self.assertEqual(self.req("DELETE", f"/{uuid.uuid4()}"), (200, {"ok": True, "removed": True}))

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

    def test_deleting_the_last_item_for_good_clears_the_file_from_every_shelf(self):
        shared = self.item(OTHER, "public", "The last one")
        for uid in (MEMBER, OTHER, ADMIN):
            self.keep(shared, uid=uid)
        self.show(shared, "private")
        self.assertEqual(self.kept("The last one"), ({MEMBER, OTHER, ADMIN},) * 2)
        self.purge(shared, OTHER)
        self.assertEqual(self.kept("The last one"), (set(), set()))

    def test_deleting_an_item_for_good_leaves_no_trace_of_an_item_that_the_reader_cannot_see(self):
        shared = self.item(OTHER, "public", "No trace")
        twin = self.item(ADMIN, words="No trace")
        self.keep(shared)
        self.show(shared, "private")
        self.purge(self.item(ADMIN, words="No trace"), ADMIN)
        self.assertEqual(self.kept("No trace"), ({MEMBER}, {MEMBER}))
        self.show(shared, "public")
        self.assertEqual(self.place(shared), 1)
        self.show(shared, "private")
        self.purge(shared, OTHER)
        self.assertEqual(self.kept("No trace"), (set(), set()))
        own = self.item(words="No trace")
        self.assertEqual(self.place(own), "not_found")
        self.purge(twin, ADMIN)

    def test_who_deletes_the_own_copy_for_good_keeps_the_place_only_in_a_public_book(self):
        for visibility, left in (("public", {MEMBER}), ("private", set())):
            with self.subTest(other_item=visibility):
                shared = self.item(OTHER, "public", f"Own copy and a {visibility} one")
                own = self.item(words=f"Own copy and a {visibility} one")
                self.keep(shared)
                self.show(shared, visibility)
                self.purge(own)
                self.assertEqual(self.kept(f"Own copy and a {visibility} one"), (left, left))

    def test_an_own_item_in_the_trash_keeps_the_place(self):
        shared = self.item(OTHER, "public", "Waits in the trash")
        own = self.item(words="Waits in the trash")
        self.keep(shared)
        self.trash(own)
        self.purge(shared, OTHER)
        self.assertEqual((self.place(shared), self.kept("Waits in the trash")), ("no_item", ({MEMBER}, {MEMBER})))
        self.restore(own)
        self.assertEqual(self.place(shared), 1)

    def test_the_time_limit_of_the_trash_clears_the_shelf_too(self):
        item_id = self.item(words="Expired")
        self.keep(item_id)
        self.trash(item_id)
        self.change("UPDATE items SET purge_after='2026-12-01T00:00:00Z' WHERE id=?", item_id)
        admin = load("babel_admin_cli_reading_test", ROOT / "babel" / "admin_cli.py")
        with mock.patch.object(admin, "server", self.mod), mock.patch("builtins.print"):
            admin.purge_expired(None)
        self.assertEqual(self.kept("Expired"), (set(), set()))

    def replace_file(self, item_id, words):
        (self.mod.VAULT / f"uploads/{item_id}/original.txt").write_text(words, encoding="utf-8")
        self.change("UPDATE item_files SET sha256=?, size_bytes=? WHERE item_id=?", hashlib.sha256(words.encode()).hexdigest(), len(words), item_id)

    def test_the_place_goes_with_an_item_that_gets_a_new_file(self):
        shared = self.item(ADMIN, "public", "First print")
        notes = {"tag": "n", "data": base64.b64encode(b"notes").decode()}
        self.keep(shared, marks=notes)
        self.keep(f"{shared}.pages")
        self.replace_file(shared, "Second print")
        self.assertEqual((self.place(shared), self.place(f"{shared}.pages"), self.req("GET", f"/{shared}")[1]["marks"]), (1, 1, notes["data"]))
        self.assertEqual((self.kept("First print"), self.kept("Second print")), ((set(), set()), ({MEMBER}, {MEMBER})))

    def test_an_own_copy_keeps_the_place_when_the_public_book_gets_a_new_file(self):
        shared = self.item(ADMIN, "public", "First edition")
        own = self.item(words="First edition")
        self.keep(shared)
        before = self.shelf()
        self.replace_file(shared, "Second edition")
        [name] = self.shelf().keys() - before.keys()
        self.assertEqual(str(uuid.UUID(name, version=4)), name)
        self.assertEqual([(self.place(one), self.words(one)) for one in (own, name, shared)], [(1, "First edition"), (1, "First edition"), ("not_found", "Second edition")])
        self.assertEqual([self.keep(name, 1)[0], self.keep(shared)[0]], [200, 200])
        self.purge(shared, ADMIN)
        self.assertEqual((self.place(own), self.shelf()[name]), (2, 2))

    def test_a_new_file_that_the_reader_knows_already_joins_the_two_books(self):
        shared, other = self.item(ADMIN, "public", "Third edition"), self.item(ADMIN, "public", "Fourth edition")
        self.keep(shared)
        self.keep(other)
        self.replace_file(shared, "Fourth edition")
        self.assertEqual([name for name in (shared, other) if name in self.shelf()], [other])
        status, answer = self.keep(shared)
        self.assertEqual((status, answer["record"]["id"], answer["record"]["revision"]), (409, shared, 1))
        self.assertEqual(self.keep(shared, 1), self.saved(other, 2))
        self.assertEqual(self.place(other), 2)
        self.replace_file(other, "Fifth edition")
        self.assertEqual((self.place(shared), self.keep(other), self.words(other)), (2, self.saved(other, 1), "Fifth edition"))
        own = self.item(words="Third edition")
        self.assertEqual(self.place(own), 1)
        for item_id, words in ((own, "Third edition"), (shared, "Fourth edition"), (other, "Fifth edition")):
            [name] = self.names(words)
            self.assertEqual((self.words(name), self.words(item_id)), (words, words))

    def test_a_device_with_the_old_file_writes_to_the_record_of_the_old_file(self):
        old, new = (hashlib.sha256(words.encode()).hexdigest() for words in ("Old print", "New print"))
        shared = self.item(ADMIN, "public", "Old print")
        self.keep(shared)
        own = self.item(words="Old print")
        self.replace_file(shared, "New print")
        [name] = self.names("Old print")
        self.assertEqual(self.req("PUT", f"/{shared}?file={old}", body={"base": 1, "book": {"spread": 2}}), self.saved(name, 2))
        status, answer = self.req("PUT", f"/{shared}?file={old}", body={"base": 0, "book": {"spread": 9}})
        self.assertEqual((status, answer["record"]["id"], answer["record"]["book"], answer["record"]["file"]), (409, shared, {"spread": 2}, old))
        self.assertEqual(self.keep(shared), self.saved(shared, 1))
        self.assertEqual([self.req("GET", f"/{shared}{hint}")[1]["book"]["spread"] for hint in ("", f"?file={old}", f"?file={new}", f"?file={'0' * 64}", "?file=x")], [1, 2, 1, 1, 1])
        self.assertEqual([[(book["id"], book["file"]) for book in self.req("GET", f"?item={shared}{hint}")[1]["books"]] for hint in ("", f"&file={old}")], [[(shared, new)], [(shared, old)]])
        self.assertEqual((self.place(own), self.words(shared)), (2, "New print"))
        self.assertTrue(self.req("DELETE", f"/{shared}?file={old}")[1]["removed"])
        self.assertEqual([self.req("GET", f"/{one}")[1]["removed"] for one in (own, shared)], [True, False])

    def test_a_device_that_missed_editions_finds_the_one_with_its_notes(self):
        editions = [f"{number} of a long line" for number in ("First", "Second", "Third", "Fourth")]
        files = [hashlib.sha256(words.encode()).hexdigest() for words in editions]
        shared = self.item(ADMIN, "public", editions[0])
        self.keep(shared)
        self.replace_file(shared, editions[1])
        self.item(words=editions[1])
        self.replace_file(shared, editions[2])
        self.replace_file(shared, editions[3])
        [name] = self.names(editions[1])
        self.assertEqual([self.req("GET", f"/{shared}?file={file}")[1].get("file") for file in files], [files[1], files[1], None, None])
        self.assertEqual(self.req("PUT", f"/{shared}?file={files[0]}", body={"base": 1, "book": {"spread": 2}}), self.saved(name, 2))
        self.replace_file(shared, editions[0])
        self.assertEqual(self.req("GET", f"/{shared}?file={files[0]}")[1]["error"]["code"], "not_found")

    def test_the_file_that_a_device_names_tells_nothing_of_other_members(self):
        hidden = self.item(OTHER, words="Hidden print")
        self.keep(hidden, uid=OTHER)
        old = hashlib.sha256(b"Hidden print").hexdigest()
        item_id = self.item()
        for uid in (MEMBER, ADMIN):
            self.assertEqual(self.req("GET", f"/{item_id}?file={old}", uid)[1]["error"]["code"], "not_found")
        self.assertEqual(self.req("PUT", f"/{item_id}?file={old}", body={"base": 0, "book": {"spread": 1}}), self.saved(item_id, 1))
        self.assertEqual(self.req("GET", f"/{uuid.uuid4()}?file={old}")[1]["error"]["code"], "no_item")
        self.assertEqual(self.place(hidden, OTHER), 1)

    def test_an_item_that_returns_with_another_file_takes_no_name(self):
        shared = self.item(OTHER, "public", "Sixth edition")
        self.keep(shared)
        own = self.item(words="Sixth edition")
        self.purge(shared, OTHER)
        self.assertEqual(self.names("Sixth edition"), [shared])
        self.change("INSERT INTO items(id,owner_id,kind,title,authors,visibility,published_at) VALUES(?,?,'book','Synthetic','[]','public','2026-12-24T10:00:00Z')", shared, ADMIN)
        key = f"uploads/{shared}/original.txt"
        (self.mod.VAULT / key).parent.mkdir(parents=True, exist_ok=True)
        (self.mod.VAULT / key).write_text("Seventh edition", encoding="utf-8")
        self.change("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'words.txt','txt','text/plain',15,?)", str(uuid.uuid4()), shared, key, hashlib.sha256(b"Seventh edition").hexdigest())
        [name] = self.names("Sixth edition")
        self.assertEqual(str(uuid.UUID(name, version=4)), name)
        self.assertNotEqual(name, shared)
        self.assertEqual([(self.place(one), self.words(one)) for one in (own, name, shared)], [(1, "Sixth edition"), (1, "Sixth edition"), ("not_found", "Seventh edition")])
        self.assertEqual([self.keep(name, 1)[0], self.keep(shared)[0], self.place(own), self.place(shared)], [200, 200, 2, 1])

    def test_a_new_file_of_an_item_that_the_reader_cannot_see_moves_nothing(self):
        first, second = self.item(OTHER, "public", "Seen by all"), self.item(OTHER, "public", "Seen by all")
        self.keep(first)
        hidden = self.item(ADMIN, words="Seen by all")
        self.purge(first, OTHER)
        self.show(second, "private")
        self.replace_file(hidden, "Seen by one")
        self.show(second, "public")
        self.assertEqual((self.place(second), self.kept("Seen by one")), (1, (set(), set())))

    def test_an_older_name_gives_the_original_pages_too(self):
        shared = self.item(OTHER, "public", "Pages of a name")
        self.item(words="Pages of a name")
        self.change("UPDATE item_files SET extension='epub', original_filename='words.epub' WHERE sha256=?", hashlib.sha256(b"Pages of a name").hexdigest())
        self.purge(shared, OTHER)
        for method, path, status in (("GET", "pages", 200), ("POST", "pages", 200), ("GET", "pages.pdf", 404)):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.req(method, f"/{shared}/{path}", body={} if method == "POST" else None, prefix="/api/v2/items")[0], status)
        self.assertEqual(self.req("GET", f"/{shared}/pages", ADMIN, prefix="/api/v2/items")[0], 404)

    def test_the_reader_is_for_members_and_named_in_the_settings(self):
        def answer(address, headers):
            found = address.partition("?")[0] == "made-up/js/a.js"
            return sys.modules["reader_engine"].Answer(200, address.encode(), {"Content-Type": "text/plain"}) if found else None

        with mock.patch.object(self.mod, "READER", mock.Mock(version="made-up", answer=answer)):
            self.assertEqual(self.req("GET", "/made-up/js/a.js", prefix="/reader"), (200, b"made-up/js/a.js"))
            self.assertEqual(self.req("GET", "/made-up/js/a.js?engine", prefix="/reader"), (200, b"made-up/js/a.js?engine"))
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
        for name in sorted(file.name for file in ROOT.glob("test_reader_*.mjs")):
            with self.subTest(name=name):
                done = subprocess.run([node, "--no-warnings", "--test", name], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
                self.assertEqual(done.returncode, 0, done.stdout[-6000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
