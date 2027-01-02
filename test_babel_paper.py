from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
import logging
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [folder for folder in (str(ROOT / "babel"), str(ROOT)) if folder not in sys.path]

import paper_index  # noqa: E402
import paper_words  # noqa: E402

OWNER, ADMIN, MEMBER, GUEST = 1, 2, 3, 4
TOKEN = "paper-csrf-token-1234567890"
WHEN = "2026-01-01T00:00:00+00:00"
NOTES = """
CREATE TABLE facts(name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE documents(key INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, owner TEXT NOT NULL, source TEXT NOT NULL, title TEXT NOT NULL,
  folder TEXT NOT NULL, kind TEXT NOT NULL, modified_ms INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('present','trashed','missing')),
  first_seen TEXT NOT NULL, changed_at TEXT NOT NULL);
CREATE TABLE pages(key INTEGER PRIMARY KEY, document INTEGER NOT NULL REFERENCES documents(key), id TEXT NOT NULL, number INTEGER,
  source_page INTEGER, signature TEXT NOT NULL DEFAULT '', newest INTEGER REFERENCES revisions(key), revision INTEGER REFERENCES revisions(key),
  UNIQUE(document, id));
CREATE INDEX pages_revision ON pages(revision);
CREATE TABLE inks(key INTEGER PRIMARY KEY, owner TEXT NOT NULL, digest TEXT NOT NULL, strokes BLOB NOT NULL, failures INTEGER NOT NULL DEFAULT 0,
  UNIQUE(owner, digest));
CREATE TABLE revisions(key INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, page INTEGER NOT NULL REFERENCES pages(key), digest TEXT NOT NULL,
  format TEXT NOT NULL, reader TEXT NOT NULL, tried TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('read','partial','pending')),
  reason TEXT NOT NULL, ink INTEGER REFERENCES inks(key), marks INTEGER NOT NULL, hidden INTEGER NOT NULL, lost INTEGER NOT NULL,
  first_seen TEXT NOT NULL, UNIQUE(page, digest));
CREATE INDEX revisions_ink ON revisions(ink);
CREATE TABLE transcripts(key INTEGER PRIMARY KEY, ink INTEGER NOT NULL REFERENCES inks(key), text TEXT NOT NULL,
  method TEXT NOT NULL CHECK(method IN ('program','offline','person')), engine TEXT NOT NULL, engine_version TEXT NOT NULL, language TEXT NOT NULL,
  confidence REAL, input_sha256 TEXT NOT NULL, made_at TEXT NOT NULL, stored_at TEXT NOT NULL);
CREATE TABLE passages(key INTEGER PRIMARY KEY, note TEXT NOT NULL, revision INTEGER NOT NULL REFERENCES revisions(key),
  kind TEXT NOT NULL CHECK(kind IN ('typed','highlight','ink')), position INTEGER NOT NULL, text TEXT NOT NULL, style TEXT NOT NULL,
  colour TEXT NOT NULL, boxes TEXT NOT NULL, transcript INTEGER REFERENCES transcripts(key), is_current INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX passages_now ON passages(revision, note) WHERE is_current;
CREATE VIRTUAL TABLE search USING fts5(words, content='', tokenize='ascii');
CREATE TABLE ink_candidates(ink INTEGER NOT NULL REFERENCES inks(key), language TEXT NOT NULL, text TEXT NOT NULL,
  folded TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY (ink, language));
INSERT INTO facts VALUES('folding', '1');
PRAGMA application_id=1112559153;
PRAGMA user_version=1;
"""
LEDGER = """
CREATE TABLE facts(name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE originals(document TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('pdf','epub')), size INTEGER NOT NULL CHECK(size >= 0),
  changed_ns INTEGER NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256) = 64), is_whole INTEGER NOT NULL CHECK(is_whole IN (0,1)),
  read_at TEXT NOT NULL, PRIMARY KEY(document, kind, size, changed_ns, sha256)) WITHOUT ROWID;
CREATE TABLE latest(document TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, changed_ns INTEGER NOT NULL) WITHOUT ROWID;
CREATE VIEW known_files AS SELECT document, kind, size, changed_ns, min(sha256) AS sha256, min(is_whole) AS is_whole, min(read_at) AS checked_at
  FROM originals GROUP BY document, kind, size, changed_ns HAVING count(*) = 1;
CREATE VIEW pdfs AS SELECT k.document, f.value AS owner, k.sha256, k.size, k.checked_at FROM latest l JOIN known_files k ON k.document = l.document
  AND k.kind = l.kind AND k.size = l.size AND k.changed_ns = l.changed_ns JOIN facts f ON f.name = 'account' WHERE k.kind = 'pdf' AND k.is_whole = 1
  AND NOT EXISTS (SELECT 1 FROM originals o WHERE o.document = k.document AND o.is_whole = 1 AND o.sha256 <> k.sha256);
INSERT INTO facts VALUES('account', '1');
PRAGMA application_id=1112557873;
PRAGMA user_version=1;
"""
LAYERS = """
CREATE TABLE layers(revision TEXT PRIMARY KEY, owner TEXT NOT NULL, format INTEGER NOT NULL, data BLOB NOT NULL) WITHOUT ROWID;
CREATE TABLE sheets(revision TEXT PRIMARY KEY, owner TEXT NOT NULL, template TEXT NOT NULL, left REAL NOT NULL, top REAL NOT NULL, wide REAL NOT NULL,
  high REAL NOT NULL, screen REAL NOT NULL, small BLOB NOT NULL) WITHOUT ROWID;
CREATE TABLE pictures(revision TEXT NOT NULL, name TEXT NOT NULL, owner TEXT NOT NULL, data BLOB, PRIMARY KEY(revision, name)) WITHOUT ROWID;
PRAGMA application_id=1112558641;
PRAGMA user_version=1;
"""


def tokens(text: str) -> str:
    found = []
    for run in paper_words.flat(text).text.split():
        found += [run] if paper_words.kind_of(run[0]) == paper_words.WORD else [run[at:at + 2] for at in range(len(run))]
    return " ".join(found)


class Notes:
    def __init__(self, path: Path):
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.conn.executescript("PRAGMA synchronous=OFF;" + NOTES)
        self.clock = 0

    def add(self, table: str, **values) -> int:
        return self.conn.execute(f"INSERT INTO {table}({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values())).lastrowid

    def value(self, query: str, *values):
        row = self.conn.execute(query, values).fetchone()
        return row and row[0]

    def document(self, title: str = "Notebook", kind: str = "notebook", owner: int = OWNER) -> str:
        self.clock += 1
        name = str(uuid.uuid4())
        self.add("documents", id=name, owner=str(owner), source="tablet-source", title=title, folder='["Folder name"]', kind=kind, modified_ms=self.clock, state="present", first_seen=WHEN, changed_at=WHEN)
        return name

    def page(self, document: str, *pieces: tuple[str, str], source_page: int | None = None, ink: bool = False, state: str = "read") -> str:
        key, owner = self.conn.execute("SELECT key, owner FROM documents WHERE id=?", (document,)).fetchone()
        number = 1 + self.value("SELECT count(*) FROM pages WHERE document=?", key)
        page = self.add("pages", document=key, id=str(uuid.uuid4()), number=number, source_page=source_page)
        return self.revise(page, pieces, self.ink(owner) if ink else None, state)

    def ink(self, owner: str) -> int:
        return self.add("inks", owner=owner, digest=uuid.uuid4().hex, strokes=b"")

    def revise(self, page: int, pieces, ink: int | None, state: str = "read") -> str:
        name = str(uuid.uuid4())
        revision = self.add(
            "revisions", id=name, page=page, digest=uuid.uuid4().hex, format="6", reader="made-up", tried="made-up", state=state, reason="", ink=ink, marks=0, hidden=0, lost=int(state == "partial"), first_seen=WHEN)
        for position, (kind, text) in enumerate(pieces):
            self.passage(revision, str(uuid.uuid4()), kind, text, position)
        self.conn.execute("UPDATE pages SET newest=?1, revision=CASE WHEN ?2='pending' THEN revision ELSE ?1 END WHERE key=?3", (revision, state, page))
        return name

    def passage(self, revision: int, note: str, kind: str, text: str, position: int = 0, transcript: int | None = None) -> None:
        text = paper_words.clean(text)
        self.conn.execute("UPDATE passages SET is_current=0 WHERE revision=? AND note=?", (revision, note))
        key = self.add("passages", revision=revision, note=note, kind=kind, position=position, text=text, style="", colour="", boxes="[]", transcript=transcript)
        self.conn.execute("INSERT INTO search(rowid, words) VALUES(?,?)", (key, tokens(text)))

    def edit(self, revision: str, *pieces: tuple[str, str], state: str = "read") -> str:
        page, ink = self.conn.execute("SELECT page, ink FROM revisions WHERE id=?", (revision,)).fetchone()
        return self.revise(page, pieces, ink, state)

    def read_ink(self, revision: str, text: str, method: str = "program", ink: int | None = None) -> None:
        key, own = self.conn.execute("SELECT key, ink FROM revisions WHERE id=?", (revision,)).fetchone()
        transcript = self.add("transcripts", ink=ink or own, text=text, method=method, engine="made-up", engine_version="1", language="", input_sha256="", made_at=WHEN, stored_at=WHEN)
        self.passage(key, f"ink of {revision}", "ink", text, transcript=transcript)

    def guess(self, revision: str, text: str, status: str = "candidate", language: str = "ko") -> None:
        self.add("ink_candidates", ink=self.value("SELECT ink FROM revisions WHERE id=?", revision), language=language, text=text, folded=paper_words.folded(text), status=status)

    def state(self, document: str, state: str) -> None:
        self.conn.execute("UPDATE documents SET state=? WHERE id=?", (state, document))


class PaperCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="babel-paper-test-"))
        cls.addClassCleanup(shutil.rmtree, cls.home, ignore_errors=True)
        cls.enterClassContext(patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.home / "data"), "BABEL_READING_ROOM_ROOT": str(cls.home / "room")}))
        spec = importlib.util.spec_from_file_location(f"babel_server_{cls.__name__.lower()}", ROOT / "babel" / "server.py")
        cls.server = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.server
        cls.addClassCleanup(sys.modules.pop, spec.name)
        spec.loader.exec_module(cls.server)
        cls.server.live_usage_snapshot = lambda: {"usage": {}, "default": 10}
        cls.server.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.addClassCleanup(lambda: cls.server._FEED and cls.server._FEED[1].close())
        cls.addClassCleanup(cls.httpd.server_close)
        cls.addClassCleanup(cls.httpd.shutdown)

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=self.home))
        self.path = self.folder / "notes.sqlite3"
        self.notes = Notes(self.path)
        self.addCleanup(self.notes.conn.close)
        self.enterContext(self.setting(self.path))
        self.conn = self.server.db()
        self.conn.execute("PRAGMA synchronous=OFF")
        self.addCleanup(self.conn.close)
        for table in ("paper_shares", "remarkable_documents", "audit_log", "item_files", "items", "sessions", "product_access", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        for number, name, role, scope in ((OWNER, "librarian", "admin", "library"), (ADMIN, "second", "admin", "library"), (MEMBER, "member", "member", "library"), (GUEST, "guest", "member", "shared")):
            self.conn.execute(
                "INSERT INTO users(id,username,email,display_name,password_hash,role,account_scope) VALUES(?,?,?,?,'x',?,?)", (number, name, f"{name}@example.invalid", name.title(), role, scope))
        self.conn.execute("INSERT INTO audit_log(action,target_type,target_id) VALUES('user.bootstrap_admin','user',?)", (str(OWNER),))
        self.conn.execute("INSERT INTO remarkable_documents(id,status,available_at,created_at) VALUES(?,'known',?,?)", (self.notes.document("A book of the library", "pdf"), WHEN, WHEN))
        self.sessions = {number: self.server.make_session(self.conn, number) for number in (OWNER, ADMIN, MEMBER, GUEST)}
        self.conn.commit()

    @contextlib.contextmanager
    def setting(self, value):
        before = paper_index.path()
        with patch.dict(os.environ, {"BABEL_PAPER_INDEX": str(value)}):
            paper_index.start()
        try:
            yield
        finally:
            paper_index._place = before

    def send(self, path: str, body=None, who: int | None = OWNER, account: object = None, csrf: str | None = TOKEN, method: str = "POST") -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Cookie": f"babel_csrf={TOKEN}" + (f"; babel_session={self.sessions[who]}" if who else ""), "Content-Type": "application/json", "X-Library-Account": str(account or who or "")}
        connection.request(method, "/api/v2" + path, json.dumps(body) if isinstance(body, (dict, list)) else body, {**headers, **({"X-CSRF-Token": csrf} if csrf else {})})
        answer = connection.getresponse()
        said = answer.status, {name.lower(): value for name, value in answer.getheaders()}, answer.read()
        connection.close()
        return said

    def ask(self, path: str, body=None, who: int | None = OWNER, status: int = 200, **more) -> dict:
        found, _, data = self.send(path, body, who, **more)
        self.assertEqual(found, status, data[:300])
        return json.loads(data)

    def refused(self, status: int, code: str, path: str, body=None, who: int | None = OWNER, **more) -> None:
        self.assertEqual(self.ask(path, body, who, status, **more)["error"]["code"], code)

    def search(self, query: str, who: int = OWNER, **more) -> dict:
        return self.ask("/paper/search", {"q": query, **more}, who)

    def texts(self, query: str, who: int = OWNER, **more) -> list[str]:
        return [hit["text"] for hit in self.search(query, who, **more)["hits"]]

    def look(self, revision: str, who: int = OWNER) -> dict:
        return self.ask("/paper/page", {"revision": revision}, who)

    def share(self, revision: str) -> dict:
        return self.ask("/paper/share", {"revision": revision, "shared": True, "digest": self.look(revision)["digest"]})

    def kept(self) -> list[str]:
        return [row["revision"] for row in self.conn.execute("SELECT revision FROM paper_shares ORDER BY shared_at, revision")]

    def beta(self, who: int) -> list[str]:
        return self.ask("/client-state", who=who, method="GET")["state"].get("beta", [])


class Access(PaperCase):
    def setUp(self):
        super().setUp()
        self.name = self.notes.document("Private title")
        self.secret = self.notes.page(self.name, ("typed", "private secret 手写笔记"), ("highlight", "marked secret"), ink=True)
        self.notes.guess(self.secret, "guessed secret")

    def test_without_the_setting_it_is_off(self):
        for setting in ("", "0", "  "):
            with self.subTest(setting), self.setting(setting), patch.object(paper_index, "_opened", side_effect=AssertionError):
                for who in (OWNER, MEMBER):
                    self.assertEqual(self.search("secret", who), {"enabled": False, "total": 0, "hits": [], "possibleInk": []})
                    self.refused(503, "disabled", "/paper/page", {"revision": self.secret}, who)
                    self.assertNotIn("paper", self.beta(who))
                self.refused(503, "disabled", "/paper/share", {"revision": self.secret, "shared": True, "digest": "0" * 64})

    def test_only_a_started_service_takes_the_setting_over(self):
        with self.setting(""), patch.dict(os.environ, {"BABEL_PAPER_INDEX": str(self.path)}):
            self.assertFalse(self.search("secret")["enabled"])
            self.assertEqual(self.beta(OWNER), ["repositories"])

    def test_another_library_cannot_use_the_index(self):
        self.share(self.secret)
        for others in ((), (str(uuid.uuid4()), "a made-up name")):
            self.conn.execute("DELETE FROM remarkable_documents")
            self.conn.executemany("INSERT INTO remarkable_documents(id,status,available_at,created_at) VALUES(?,'taken',?,?)", [(name, WHEN, WHEN) for name in others])
            self.conn.commit()
            with self.assertLogs("paper", "WARNING") as log:
                for who in (OWNER, MEMBER):
                    self.refused(503, "unavailable", "/paper/search", {"q": "secret"}, who)
                    self.refused(503, "unavailable", "/paper/page", {"revision": self.secret}, who)
                self.refused(503, "unavailable", "/paper/share", {"revision": self.secret, "shared": True, "digest": "0" * 64})
            self.assertIn("another library", log.output[0])
        self.assertEqual(self.kept(), [self.secret])

    def test_only_the_first_owner_sees_private_notes(self):
        self.assertEqual(self.search("secret")["total"], 2)
        for who in (ADMIN, MEMBER):
            for query in ("secret", "手写", "Private title", "guessed"):
                self.assertEqual(self.search(query, who), {"enabled": True, "total": 0, "hits": [], "possibleInk": []})
            unknown = self.send("/paper/page", {"revision": str(uuid.uuid4())}, who)
            known = self.send("/paper/page", {"revision": self.secret}, who)
            self.assertEqual((known[0], known[2]), (404, unknown[2]))

    def test_visitors_and_accounts_without_access_get_nothing(self):
        self.share(self.secret)
        asks = (("/paper/search", {"q": "secret"}), ("/paper/page", {"revision": self.secret}), ("/paper/share", {"revision": self.secret, "shared": False}))
        for path, body in asks:
            for who in (None, GUEST):
                self.refused(401, "unauthenticated", path, body, who)
        self.assertEqual(self.search("secret", MEMBER)["total"], 2)
        self.assertEqual(self.kept(), [self.secret])

    def test_access_that_is_taken_away_ends_at_once(self):
        self.share(self.secret)
        self.conn.execute("INSERT INTO product_access VALUES(?,'library','granted')", (GUEST,))
        self.conn.commit()
        for who, taken in (
            (GUEST, "UPDATE product_access SET status='locked' WHERE user_id=4"),
            (MEMBER, "UPDATE users SET status='suspended' WHERE id=3"),
            (ADMIN, "UPDATE sessions SET revoked_at='2026-01-01T00:00:00Z' WHERE user_id=2"),
        ):
            with self.subTest(taken):
                self.assertEqual(self.search("secret", who)["total"], 2)
                self.conn.execute(taken)
                self.conn.commit()
                for path, body in (("/paper/search", {"q": "secret"}), ("/paper/page", {"revision": self.secret})):
                    self.refused(401, "unauthenticated", path, body, who)

    def test_the_notes_of_an_owner_without_access_are_closed_for_all(self):
        self.share(self.secret)
        self.conn.execute("UPDATE users SET status='suspended' WHERE id=?", (OWNER,))
        self.conn.commit()
        self.refused(401, "unauthenticated", "/paper/search", {"q": "secret"})
        self.assertEqual(self.search("secret", MEMBER)["total"], 0)
        self.refused(404, "not_found", "/paper/page", {"revision": self.secret}, MEMBER)
        self.assertNotIn("paper", self.beta(MEMBER))

    def test_without_a_first_owner_nobody_owns_the_notes(self):
        self.share(self.secret)
        self.conn.execute("DELETE FROM audit_log WHERE action='user.bootstrap_admin'")
        self.conn.commit()
        for who in (OWNER, ADMIN, MEMBER):
            self.assertEqual(self.search("secret", who)["total"], 0)
            self.refused(404, "not_found", "/paper/share", {"revision": self.secret, "shared": False}, who)

    def test_the_account_header_can_only_refuse(self):
        for who, account in ((MEMBER, OWNER), (OWNER, MEMBER), (MEMBER, "nobody")):
            for path in ("/paper/search", "/paper/page", "/paper/share"):
                self.refused(403, "other_account", path, {"q": "secret"}, who, account=account)

    def test_a_request_needs_the_token_of_the_page(self):
        for csrf in (None, "another-token-1234567890"):
            for path, body in (("/paper/search", {"q": "secret"}), ("/paper/share", {"revision": self.secret, "shared": False})):
                self.refused(403, "forbidden", path, body, csrf=csrf)

    def test_a_body_with_anything_else_is_refused(self):
        for more in ({"viewer": 1}, {"owner": "1"}, {"user": OWNER}, {"account": 1}, {"limit": True}, {"limit": 0}, {"limit": 51}, {"limit": 2.0}, {"limit": "5"}, {"limit": None}, {"offset": -1}, {"offset": 10001}, {"offset": False}, {"q": ""}, {"q": " \n"}, {"q": None}, {"q": ["secret"]}, {"q": "字" * 161}):
            with self.subTest(more):
                self.refused(400, "invalid_request", "/paper/search", {"q": "secret", **more}, MEMBER)
        for body in ({}, {"revision": 5}, {"revision": "x"}, {"revision": self.secret + "\n"}, {"revision": self.secret.upper()}, {"revision": self.secret, "owner": 1}):
            with self.subTest(body):
                self.refused(400, "invalid_request", "/paper/page", body)
        good = {"revision": self.secret, "shared": True, "digest": self.look(self.secret)["digest"]}
        for more in ({"shared": 1}, {"shared": "true"}, {"shared": None}, {"digest": None}, {"digest": ""}, {"digest": 5}, {"reader": "3"}, {"revision": None}):
            with self.subTest(more):
                self.refused(400, "invalid_request", "/paper/share", {**good, **more})
        for body in (b"", b"[]", b"{", b'"secret"', b"\xff"):
            with self.subTest(body):
                self.refused(400, "invalid_request", "/paper/search", body)
        self.refused(413, "invalid_request", "/paper/search", {"q": "x" * 9000})
        self.assertEqual(self.kept(), [])

    def test_other_methods_and_addresses_have_nothing(self):
        for method, path in (("GET", "/paper/search"), ("GET", f"/paper/page?revision={self.secret}"), ("DELETE", "/paper/share"), ("PUT", "/paper/share"), ("POST", "/paper/pages"), ("POST", "/paper/")):
            self.refused(404, "not_found", path, method=method)

    def test_answers_are_never_stored_on_the_way(self):
        for path, body in (("/paper/search", {"q": "secret"}), ("/paper/page", {"revision": self.secret}), ("/paper/page", {"revision": "x"})):
            self.assertEqual(self.send(path, body)[1]["cache-control"], "no-store")

    def test_the_page_learns_who_can_use_the_notes(self):
        self.assertEqual((self.beta(OWNER), self.beta(ADMIN), self.beta(MEMBER)), (["repositories", "paper"], [], []))
        self.share(self.secret)
        self.assertEqual((self.beta(ADMIN), self.beta(MEMBER)), (["paper"], ["paper"]))
        self.ask("/paper/share", {"revision": self.secret, "shared": False})
        self.assertEqual((self.beta(OWNER), self.beta(MEMBER)), (["repositories", "paper"], []))
        self.assertIsNone(self.ask("/client-state", who=None, method="GET")["state"].get("beta"))

    def test_the_notes_of_another_account_in_the_index_stay_closed(self):
        other = self.notes.page(self.notes.document("Theirs", owner=MEMBER), ("typed", "their secret"), ink=True)
        self.notes.guess(other, "their guess")
        for who in (OWNER, ADMIN, MEMBER):
            self.assertNotIn("their secret", self.texts("secret", who))
            self.assertEqual(self.search("their guess", who)["possibleInk"], [])
            self.refused(404, "not_found", "/paper/page", {"revision": other}, who)
        self.refused(409, "changed", "/paper/share", {"revision": other, "shared": True, "digest": "0" * 64})


class Search(PaperCase):
    def test_words_of_all_languages_are_found_for_the_owner_and_for_a_reader(self):
        texts = (
            "今天学习手写笔记的整理方法。", "明天再写", "手 写 体", "東京でカメラを買いました", "ﾊﾟｿｺﾝ と ガラス", "한국어를 공부합니다", "한국 사람", "\u1112\u1161\u11ab\u1100\u1173\u11af 메모",
            "cafe\u0301 Ünïcode STRASSE", "ＦＵＬＬ　ｗｉｄｔｈ", "The reMarkable tablet, version 3.15", "学习Python笔记3本", "so\u00adft hy\u200bphen")
        self.share(self.notes.page(self.notes.document(), *(("typed", text) for text in texts)))
        for query, count in (
            ("写", 3), ("手写", 2), ("笔记", 2), ("手写笔记", 1), ("学习手写笔记的整理方法", 1), ("记笔", 0), ("学手", 0), ("今天 整理", 1), ("今天 明天", 0), ("カメラ", 1), ("東京", 1), ("パソコン", 1), ("ｶﾞﾗｽ", 1),
            ("한국", 2), ("한국어", 1), ("공부", 1), ("국사", 0), ("한글", 1), ("café", 1), ("CAFE", 1), ("unicode", 1), ("straße", 1), ("full width", 1), ("remark", 1), ("markable", 0), ("tablet version", 1), ("3.15", 1),
            ("tablet missing", 0), ("python", 1), ("学习python", 1), ("soft", 1), ("hyphen", 1),
        ):
            with self.subTest(query):
                own, received = self.search(query, limit=50), self.search(query, MEMBER, limit=50)
                self.assertEqual((own["total"], received["total"]), (count, count))
                self.assertEqual([hit["text"] for hit in own["hits"]], [hit["text"] for hit in received["hits"]])

    def test_the_folding_is_the_one_of_the_index(self):
        self.assertEqual(paper_words.FOLDING, "1")
        self.assertEqual(tokens("手写笔记 Ünï-code 한국 사람"), "手写 写笔 笔记 记 uni code 한국 국 사람 람")
        self.assertEqual(tokens("手 写，笔\n记"), "手写 写 笔记 记")
        self.assertEqual(paper_words.match(["手写笔", "字", "word"]), '"手写 写笔" AND "字"* AND "word"*')

    def test_signs_in_a_query_are_not_commands(self):
        self.share(self.notes.page(self.notes.document(), ("typed", "alpha beta"), ("typed", "手写")))
        for query in ('"', "alpha OR beta", "NEAR(alpha beta)", "-beta", 'alpha" OR "x', "words:alpha", "'; DROP TABLE search; --", "^alpha", "(", "%", "\0", "😀", "\ud800", "alpha\ud800"):
            for who in (OWNER, MEMBER):
                with self.subTest(query=query, who=who):
                    self.search(query, who)
        self.assertEqual((self.texts("alpha* beta"), self.texts("alpha OR beta"), self.search("😀")["total"]), (["alpha beta"], [], 0))

    def test_pages_stay_together_in_parts_of_the_answer(self):
        document = self.notes.document()
        pages = [self.notes.page(document, *(("typed", f"word {'word ' * (row % 3)}{number} {row}") for row in range(5))) for number in range(5)]
        for revision in pages:
            self.share(revision)
        for who in (OWNER, MEMBER):
            parts = [self.search("word", who, limit=4, offset=offset) for offset in range(0, 28, 4)]
            hits = [hit for part in parts for hit in part["hits"]]
            order = [hit["revision"] for hit in hits]
            self.assertEqual((len(hits), len({hit["id"] for hit in hits}), {part["total"] for part in parts}), (25, 25, {25}))
            self.assertEqual(len([at for at in range(25) if at == 0 or order[at] != order[at - 1]]), 5)
            for revision in pages:
                self.assertEqual([hit["text"][-1] for hit in hits if hit["revision"] == revision], list("01234"))

    def test_a_long_text_comes_whole_with_a_short_piece_around_the_word(self):
        text = "start " + "long words " * 60 + "最后的手写 " + "more words " * 60 + "end"
        self.share(self.notes.page(self.notes.document(), ("typed", text)))
        for who in (OWNER, MEMBER):
            hit = self.search("最后", who)["hits"][0]
            self.assertEqual(hit["text"], text)
            self.assertIn("最后的手写", hit["snippet"])
            self.assertEqual((hit["snippet"][0], hit["snippet"][-1], len(hit["snippet"])), ("…", "…", 162))
            self.assertTrue(self.look(hit["revision"], who)["hits"][0]["snippet"].startswith("start long"))

    def test_the_fields_of_a_hit(self):
        document = self.notes.document("Lecture", "pdf")
        revision = self.notes.page(document, ("highlight", "a marked word"), source_page=12)
        self.share(revision)
        fields = {"revision": revision, "kind": "highlight", "origin": None, "title": "Lecture", "page": 1, "sourcePage": 12, "text": "a marked word", "snippet": "a marked word", "shared": True, "format": "pdf", "itemId": None, "notebook": None}
        for who, more in ((OWNER, {"owner": True, "ownerName": None}), (MEMBER, {"owner": False, "ownerName": "Librarian"})):
            hit = self.search("marked", who)["hits"][0]
            self.assertTrue(hit.pop("id"))
            self.assertEqual(hit, {**fields, **more})
        self.conn.execute("UPDATE users SET show_on_public_items=0 WHERE id=?", (OWNER,))
        self.conn.commit()
        self.assertIsNone(self.search("marked", MEMBER)["hits"][0]["ownerName"])

    def test_an_epub_has_no_place_in_the_book(self):
        for kind, name in (("epub", "epub"), ("notebook", "notebook"), ("", "notebook"), ("something new", "notebook")):
            self.notes.page(self.notes.document(kind=kind), ("typed", f"word of {kind or 'nothing'}"), source_page=7)
            hit = self.search(f"word {kind or 'nothing'}")["hits"][0]
            self.assertEqual((hit["format"], hit["sourcePage"], hit["itemId"], hit["page"]), (name, None, None, 1))

    def test_guesses_are_pages_to_look_at_and_only_for_the_owner(self):
        document = self.notes.document("Sketches")
        first, second, old, unread, read = (self.notes.page(document, ("typed", f"page {number}"), ink=True) for number in range(5))
        for revision in (first, second, old, unread, read):
            self.notes.guess(revision, "하늘 Garden", status="failed" if revision == unread else "candidate")
        self.notes.guess(first, "garden", language="en")
        self.notes.read_ink(read, "a reading")
        self.notes.edit(old, ("typed", "page 2"))
        self.notes.conn.execute("UPDATE revisions SET ink=NULL WHERE id NOT IN (?,?,?,?,?)", (first, second, old, unread, read))
        self.share(second)
        found = self.search("garden")
        self.assertEqual((found["total"], found["hits"]), (0, []))
        self.assertEqual(found["possibleInk"], [{"revision": revision, "title": "Sketches", "page": number, "format": "notebook", "notebook": None} for number, revision in ((1, first), (2, second))])
        self.assertEqual(len(self.search("GARDEN 하늘")["possibleInk"]), 2)
        self.assertEqual(self.search("garden other")["possibleInk"], [])
        self.assertEqual(self.search("garden", offset=20)["possibleInk"], [])
        for who in (ADMIN, MEMBER):
            self.assertEqual(self.search("garden", who), {"enabled": True, "total": 0, "hits": [], "possibleInk": []})

    def test_an_index_without_guesses_works(self):
        self.notes.conn.execute("DROP TABLE ink_candidates")
        self.notes.page(self.notes.document(), ("typed", "a word"))
        self.assertEqual((self.texts("word"), self.search("word")["possibleInk"]), (["a word"], []))

    def test_old_and_absent_pages_are_not_found(self):
        gone, trashed, missing = (self.notes.document(name) for name in ("gone", "trashed", "missing"))
        pages = [self.notes.page(document, ("typed", "a word")) for document in (gone, trashed, missing)]
        self.notes.conn.execute("UPDATE pages SET number=NULL WHERE revision=(SELECT key FROM revisions WHERE id=?)", (pages[0],))
        self.notes.state(trashed, "trashed")
        self.notes.state(missing, "missing")
        edited = self.notes.page(self.notes.document("edited"), ("typed", "an old word"))
        self.notes.edit(edited, ("typed", "a new word"))
        self.assertEqual(self.texts("word"), ["a new word"])
        for revision in (*pages, edited):
            self.refused(404, "not_found", "/paper/page", {"revision": revision})


class Sharing(PaperCase):
    def setUp(self):
        super().setUp()
        self.document = self.notes.document("Shared title")
        self.revision = self.notes.page(self.document, ("typed", "typed word"), ("highlight", "marked word"), ink=True)

    def test_a_share_needs_the_text_that_the_owner_saw(self):
        seen = self.look(self.revision)
        self.assertEqual(([hit["text"] for hit in seen["hits"]], seen["shared"], seen["owner"], seen["unread"]), (["typed word", "marked word"], False, True, 1))
        self.assertEqual(self.share(self.revision), {"revision": self.revision, "shared": True})
        for who in (ADMIN, MEMBER):
            self.assertEqual(self.texts("word", who), ["typed word", "marked word"])
            page = self.look(self.revision, who)
            self.assertEqual(([hit["text"] for hit in page["hits"]], page["shared"], page["owner"], page["digest"], page["unread"]), (["typed word", "marked word"], True, False, None, 0))
        self.assertEqual({hit["shared"] for hit in self.search("word")["hits"]}, {True})
        self.assertTrue(self.look(self.revision)["shared"])

    def test_text_that_arrives_between_the_look_and_the_share_is_not_published(self):
        for change in (
            lambda: self.notes.read_ink(self.revision, "a confirmed word", "person"),
            lambda: self.notes.read_ink(self.revision, "a corrected word", "person"),
            lambda: self.notes.conn.execute("UPDATE documents SET title='Another title'"),
            lambda: self.notes.edit(self.revision, ("typed", "typed word"), ("highlight", "marked word"), ("typed", "new word")),
        ):
            digest = self.look(self.revision)["digest"]
            change()
            self.refused(409, "changed", "/paper/share", {"revision": self.revision, "shared": True, "digest": digest})
            self.assertEqual((self.kept(), self.search("word", MEMBER)["total"]), ([], 0))

    def test_the_digest_of_one_page_does_not_share_another(self):
        twin = self.notes.page(self.document, ("typed", "typed word"), ("highlight", "marked word"))
        self.refused(409, "changed", "/paper/share", {"revision": twin, "shared": True, "digest": self.look(self.revision)["digest"]})
        self.refused(409, "changed", "/paper/share", {"revision": str(uuid.uuid4()), "shared": True, "digest": self.look(self.revision)["digest"]})
        self.assertEqual(self.kept(), [])

    def test_nobody_else_can_share_or_stop_a_share(self):
        body = {"revision": self.revision, "shared": True, "digest": self.look(self.revision)["digest"]}
        for who in (ADMIN, MEMBER):
            self.refused(404, "not_found", "/paper/share", body, who)
            self.assertEqual(self.kept(), [])
        self.share(self.revision)
        for who in (ADMIN, MEMBER):
            self.refused(404, "not_found", "/paper/share", {"revision": self.revision, "shared": False}, who)
            self.assertEqual(self.kept(), [self.revision])

    def test_ink_that_only_a_machine_read_is_never_published(self):
        for method in ("program", "offline"):
            self.notes.read_ink(self.revision, f"a machine word by {method}", method)
            hit = self.search("machine")["hits"][0]
            self.assertEqual((hit["kind"], hit["origin"], hit["shared"]), ("ink", "machine", False))
            seen = self.look(self.revision)
            self.assertEqual((len(seen["hits"]), seen["unread"]), (2, 1))
            self.share(self.revision)
            self.assertFalse(self.search("machine")["hits"][0]["shared"])
            self.assertEqual((self.search("machine", MEMBER)["total"], self.texts("word", MEMBER)), (0, ["typed word", "marked word"]))
            self.assertNotIn(b"machine", self.send("/paper/page", {"revision": self.revision}, MEMBER)[2])

    def test_ink_that_a_person_confirmed_can_be_shared(self):
        self.notes.read_ink(self.revision, "a confirmed word", "person")
        self.share(self.revision)
        for who in (OWNER, MEMBER):
            hit = self.search("confirmed", who)["hits"][0]
            self.assertEqual((hit["kind"], hit["origin"], hit["shared"]), ("ink", "person", True))
        self.assertEqual(self.look(self.revision)["unread"], 0)

    def test_a_reading_of_other_ink_does_not_count_as_confirmed(self):
        for ink in (self.notes.ink(str(OWNER)), self.notes.ink(str(MEMBER))):
            self.notes.read_ink(self.revision, "a borrowed word", "person", ink)
            self.assertEqual((self.search("borrowed")["hits"][0]["origin"], len(self.look(self.revision)["hits"])), ("machine", 2))
        self.notes.conn.execute("UPDATE revisions SET ink=? WHERE id=?", (self.notes.ink(str(MEMBER)), self.revision))
        self.notes.read_ink(self.revision, "a borrowed word", "person")
        self.assertEqual((self.search("borrowed")["hits"][0]["origin"], len(self.look(self.revision)["hits"])), ("machine", 2))

    def test_a_page_without_confirmed_text_cannot_be_shared(self):
        page = self.notes.page(self.document, ink=True)
        self.assertEqual({**self.look(page)}, {"revision": page, "hits": [], "shared": False, "owner": True, "digest": None, "unread": 1})
        self.notes.read_ink(page, "a machine word")
        self.assertEqual((self.look(page)["digest"], self.look(page)["hits"]), (None, []))
        self.refused(409, "changed", "/paper/share", {"revision": page, "shared": True, "digest": "0" * 64})

    def test_a_page_that_is_not_read_completely_cannot_be_shared(self):
        partial = self.notes.page(self.document, ("typed", "a part of a word"), state="partial")
        self.notes.edit(self.revision, state="pending")
        for revision in (partial, self.revision):
            seen = self.look(revision)
            self.assertTrue(seen["hits"])
            self.assertIsNone(seen["digest"])

    def test_each_change_ends_the_share_for_good(self):
        person = lambda: self.notes.read_ink(self.revision, "a word of ink", "person")
        key = "(SELECT key FROM revisions WHERE id=?)"
        changes = {
            "an edit": (lambda: self.notes.edit(self.revision, ("typed", "typed word")), lambda: self.notes.conn.execute(f"UPDATE pages SET revision={key}, newest={key} WHERE number=1", (self.revision, self.revision))),
            "an edit that cannot be read": (lambda: self.notes.edit(self.revision, state="pending"), lambda: self.notes.conn.execute(f"UPDATE pages SET newest={key} WHERE number=1", (self.revision,))),
            "a new name": (lambda: self.notes.conn.execute("UPDATE documents SET title='New name'"), lambda: self.notes.conn.execute("UPDATE documents SET title='Shared title'")),
            "the bin": (lambda: self.notes.state(self.document, "trashed"), lambda: self.notes.state(self.document, "present")),
            "a missing document": (lambda: self.notes.state(self.document, "missing"), lambda: self.notes.state(self.document, "present")),
            "a removed page": (lambda: self.notes.conn.execute("UPDATE pages SET number=NULL"), lambda: self.notes.conn.execute("UPDATE pages SET number=1")),
            "confirmed ink": (person, lambda: self.notes.conn.execute("UPDATE passages SET is_current=0 WHERE kind='ink'")),
            "another account": (lambda: self.notes.conn.execute("UPDATE documents SET owner='3' WHERE id=?", (self.document,)), lambda: self.notes.conn.execute("UPDATE documents SET owner='1'")),
        }
        for name, (change, back) in changes.items():
            with self.subTest(name):
                self.share(self.revision)
                self.assertEqual(self.search("typed", MEMBER)["total"], 1)
                change()
                self.assertEqual(self.search("typed", MEMBER)["total"], 0)
                self.assertEqual(self.kept(), [])
                self.refused(404, "not_found", "/paper/page", {"revision": self.revision}, MEMBER)
                back()
                self.assertEqual(self.search("typed", MEMBER)["total"], 0)
                self.assertFalse(self.look(self.revision)["shared"])
        ended = self.conn.execute("SELECT actor_user_id, target_id FROM audit_log WHERE action='item.unpublish'").fetchall()
        self.assertEqual([tuple(row) for row in ended], [(None, self.revision)] * len(changes))

    def test_a_correction_of_shared_ink_ends_the_share(self):
        self.notes.read_ink(self.revision, "a first word", "person")
        self.share(self.revision)
        self.notes.read_ink(self.revision, "a second word", "person")
        self.assertEqual((self.texts("first", MEMBER), self.texts("second", MEMBER), self.texts("typed", MEMBER)), ([], [], []))
        self.assertEqual((self.texts("first"), self.texts("second")), ([], ["a second word"]))
        self.share(self.revision)
        for who in (OWNER, MEMBER):
            self.assertEqual([hit["text"] for hit in self.look(self.revision, who)["hits"]], ["typed word", "marked word", "a second word"])

    def test_a_new_place_in_the_pdf_ends_the_share(self):
        page = self.notes.page(self.notes.document("A book", "pdf"), ("highlight", "placed word"), source_page=4)
        self.share(page)
        self.notes.conn.execute("UPDATE pages SET source_page=5 WHERE source_page=4")
        self.assertEqual((self.texts("placed", MEMBER), self.kept()), ([], []))

    def test_each_kind_of_request_ends_a_share_that_is_not_true(self):
        for path, body, who in (("/paper/search", {"q": "nothing"}, OWNER), ("/paper/page", {"revision": str(uuid.uuid4())}, MEMBER), ("/paper/page", {"revision": str(uuid.uuid4())}, OWNER)):
            page = self.notes.page(self.document, ("typed", "typed word"))
            self.share(page)
            self.notes.edit(page, ("typed", "other text"))
            self.send(path, body, who)
            self.assertEqual(self.kept(), [])

    def test_a_reader_learns_nothing_from_private_notes(self):
        self.share(self.revision)
        asks = [("/paper/search", {"q": query, **more}) for query in ("word", "typed", "secret", "手写", "Shared title") for more in ({}, {"offset": 1}, {"limit": 1})] + [("/paper/page", {"revision": self.revision})]
        before = [self.send(path, body, MEMBER)[2] for path, body in asks]
        self.notes.read_ink(self.revision, "a secret word 手写")
        for number in range(30):
            page = self.notes.page(self.document if number % 2 else self.notes.document("A secret title"), ("typed", f"typed secret word 手写 {number}"), ink=True)
            self.notes.guess(page, "a secret word 手写")
        self.assertEqual([self.send(path, body, MEMBER)[2] for path, body in asks], before)
        self.assertEqual((self.search("secret", limit=50)["total"], len(self.search("secret")["possibleInk"])), (31, 30))

    def test_the_page_number_of_a_share_does_not_tell_of_other_pages(self):
        self.share(self.revision)
        self.notes.conn.execute("UPDATE pages SET number=9 WHERE number=1")
        self.assertEqual((self.search("typed", MEMBER)["hits"][0]["page"], self.look(self.revision, MEMBER)["hits"][0]["page"]), (1, 1))
        self.assertEqual((self.search("typed")["hits"][0]["page"], self.kept()), (9, [self.revision]))

    def test_a_reader_gets_no_marks_of_the_source(self):
        self.share(self.revision)
        row = self.notes.conn.execute("SELECT d.id, g.id, i.digest FROM revisions r JOIN pages g ON g.key=r.page JOIN documents d ON d.key=g.document JOIN inks i ON i.key=r.ink WHERE r.id=?", (self.revision,)).fetchone()
        for path, body in (("/paper/search", {"q": "word"}), ("/paper/page", {"revision": self.revision}), ("/paper/page", {"revision": str(uuid.uuid4())})):
            data = self.send(path, body, MEMBER)[2].decode()
            for private in (*row, "tablet-source", "Folder name", self.path.name, str(self.folder.name), "made-up", self.conn.execute("SELECT digest FROM paper_shares").fetchone()[0]):
                self.assertNotIn(private, data)

    def test_a_share_can_always_be_stopped(self):
        stop = {"revision": self.revision, "shared": False}
        for setting in (str(self.path), "", str(self.folder / "not there.sqlite3")):
            with self.subTest(setting):
                self.share(self.revision)
                with self.setting(setting):
                    self.assertEqual(self.ask("/paper/share", stop), {"revision": self.revision, "shared": False})
                    self.assertEqual(self.ask("/paper/share", stop), {"revision": self.revision, "shared": False})
                self.assertEqual((self.kept(), self.search("word", MEMBER)["total"], self.look(self.revision)["shared"]), ([], 0, False))

    def test_the_library_keeps_no_text_of_a_note(self):
        self.notes.read_ink(self.revision, "a confirmed word", "person")
        self.share(self.revision)
        kept = "\n".join(self.conn.iterdump())
        for text in ("typed word", "marked word", "confirmed word", "Shared title"):
            self.assertNotIn(text, kept)
        self.assertEqual([tuple(row) for row in self.conn.execute("SELECT actor_user_id, action, target_type, target_id FROM audit_log WHERE action LIKE 'item.%'")], [(OWNER, "item.publish", "paper", self.revision)])

    def test_a_share_that_cannot_be_written_down_does_not_exist(self):
        digest = self.look(self.revision)["digest"]
        with patch.object(self.server, "audit", side_effect=RuntimeError("typed word")), self.assertLogs("paper", "ERROR") as log:
            self.refused(500, "internal_error", "/paper/share", {"revision": self.revision, "shared": True, "digest": digest})
        self.assertNotIn("typed word", "\n".join(log.output))
        self.assertEqual((self.kept(), self.search("word", MEMBER)["total"]), ([], 0))

    def test_a_locked_library_shows_nothing_that_is_not_true(self):
        self.share(self.revision)
        self.notes.edit(self.revision, ("typed", "typed word of today"))

        def impatient():
            conn = sqlite3.connect(self.server.DB_PATH, timeout=0.05)
            conn.row_factory = sqlite3.Row
            return conn

        with patch.object(self.server, "db", impatient), contextlib.closing(sqlite3.connect(self.server.DB_PATH, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.search("typed", MEMBER)["total"], 0)
            self.assertEqual(self.kept(), [self.revision])
            other.execute("ROLLBACK")
        self.assertEqual((self.search("typed", MEMBER)["total"], self.kept()), (0, []))


class Files(PaperCase):
    def setUp(self):
        super().setUp()
        self.revision = self.notes.page(self.notes.document("Private title"), ("typed", "private word"))

    def test_the_index_is_only_read(self):
        self.notes.conn.close()
        before = self.path.read_bytes()
        self.share(self.revision)
        self.search("word")
        self.search("word", MEMBER)
        self.assertEqual((self.path.read_bytes(), [path.name for path in self.folder.iterdir()]), (before, ["notes.sqlite3"]))
        for change in ("DELETE FROM documents", "UPDATE facts SET value='2'", "CREATE TABLE more(a)"):
            with paper_index.reading(OWNER) as index, self.assertRaises(sqlite3.OperationalError):
                index.conn.execute(change)

    def test_an_index_that_cannot_be_read_closes_the_notes_and_keeps_the_shares(self):
        self.share(self.revision)
        self.notes.conn.close()
        good = self.path.read_bytes()

        def spoil(statement):
            with contextlib.closing(sqlite3.connect(self.path)) as conn:
                conn.executescript(statement)

        for name, change in (
            ("not there", self.path.unlink), ("no database", lambda: self.path.write_bytes(b"private word " * 500)), ("damaged", lambda: self.path.write_bytes(good[:4096] + b"private word " * 500)),
            ("another file", lambda: spoil("PRAGMA application_id=5")), ("another version", lambda: spoil("PRAGMA user_version=2")), ("other words", lambda: spoil("UPDATE facts SET value='2'")), ("no words", lambda: spoil("DELETE FROM facts")),
        ):
            with self.subTest(name):
                self.path.write_bytes(good)
                change()
                with self.assertLogs("paper", "WARNING") as log:
                    for who in (OWNER, MEMBER):
                        self.refused(503, "unavailable", "/paper/search", {"q": "word"}, who)
                        self.refused(503, "unavailable", "/paper/page", {"revision": self.revision}, who)
                    self.refused(503, "unavailable", "/paper/share", {"revision": self.revision, "shared": True, "digest": "0" * 64})
                self.assertNotIn("private", "\n".join(log.output))
                self.assertNotIn(self.folder.name, "\n".join(log.output))
        self.path.write_bytes(good)
        self.assertEqual((self.search("word", MEMBER)["total"], self.kept()), (1, [self.revision]))

    def test_a_relative_path_is_not_used(self):
        with self.setting("notes.sqlite3"), self.assertLogs("paper", "WARNING"):
            self.refused(503, "unavailable", "/paper/search", {"q": "word"})

    def test_an_index_that_is_busy_is_tried_again_later(self):
        self.share(self.revision)
        self.notes.conn.execute("BEGIN EXCLUSIVE")
        with patch.object(paper_index, "WAIT_SECONDS", 0.05), self.assertLogs("paper", "WARNING"):
            self.refused(503, "unavailable", "/paper/search", {"q": "word"}, MEMBER)
        self.notes.conn.execute("ROLLBACK")
        self.assertEqual(self.search("word", MEMBER)["total"], 1)

    def test_no_log_has_a_word_of_a_request_or_a_note(self):
        said, stream = io.StringIO(), io.StringIO()
        handler = logging.StreamHandler(said)
        root = logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            with contextlib.redirect_stderr(stream):
                self.share(self.revision)
                self.search("private word")
                self.search("private word", MEMBER)
                self.send("/paper/search", {"q": "private word", "viewer": "private word"})
                self.send("/paper/search", b'{"q": "private word')
                for trouble in (sqlite3.OperationalError("private word"), RuntimeError("private word"), KeyError("private word")):
                    with patch.object(paper_index.Index, "pages", side_effect=trouble):
                        self.assertIn(self.send("/paper/search", {"q": "private word"})[0], (500, 503))
        finally:
            root.removeHandler(handler)
            root.setLevel(level)
        self.assertIn("/api/v2/paper/search", said.getvalue())
        self.assertIn("RuntimeError in", said.getvalue())
        self.assertNotIn("private", said.getvalue() + stream.getvalue())
        self.assertNotIn(self.revision, said.getvalue() + stream.getvalue())

    def test_the_check_prints_numbers_only(self):
        page = self.notes.page(self.notes.document("Private book", "pdf"), ("highlight", "하늘 private 手写"), ink=True, source_page=1)
        self.notes.read_ink(page, "private machine")
        done = subprocess.run([sys.executable, "-B", str(ROOT / "babel" / "paper_index.py")], env={**os.environ, "BABEL_PAPER_INDEX": str(self.path)}, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        found = json.loads(done.stdout)[0]
        self.assertLess(found.pop("milliseconds"), 60_000)
        self.assertEqual(found, {
            "owner": "1", "pages": 2, "can_be_shared": 2, "unread_ink": 1, "pieces": {"typed": 1, "highlight": 1, "ink machine": 1},
            "searches": 3, "searches_that_agree": 3, "pdfs": 1, "pdfs_with_a_checksum": 0})
        self.assertNotIn("private", done.stdout + done.stderr)
        broken = subprocess.run([sys.executable, "-B", str(ROOT / "babel" / "paper_index.py")], env={**os.environ, "BABEL_PAPER_INDEX": str(self.folder / "none")}, capture_output=True, text=True, timeout=60)
        self.assertEqual((broken.returncode, broken.stdout, broken.stderr.strip()), (1, "", "The index cannot be read: OperationalError"))

    @unittest.skipUnless(os.name == "nt", "the services of the library run on Windows")
    def test_the_service_starter_passes_the_setting_of_the_windows_user_on(self):
        self.share(self.revision)
        home, live, commit = self.folder / "release", self.folder / "live", "a" * 40
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        for path, said in (
            (home / "config.json", json.dumps({"live": str(live)})), (home / "pin.json", json.dumps({"commit": commit})), (home / "releases" / commit / "RELEASE.json", json.dumps({"commit": commit})),
            (home / "releases" / commit / "babel" / "server.py", f"import runpy\nrunpy.run_path({str(ROOT / 'babel' / 'server.py')!r}, run_name='__main__')\n"),
            (home / "tools" / "launch_service.py", (ROOT / "tools" / "launch_service.py").read_text(encoding="utf-8")),
            (live / "babel" / ".env", f"BABEL_BIND_PORT={port}\nBABEL_READER=0\nBABEL_LEGACY_ORIGIN=http://127.0.0.1:9\n"), (live / "babel" / "secrets.env", ""), (live / "babel" / "data" / "user-library.sqlite3", ""),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(said, encoding="utf-8")
        with contextlib.closing(sqlite3.connect(live / "babel" / "data" / "user-library.sqlite3")) as copy:
            self.conn.backup(copy)
        env = {name: value for name, value in os.environ.items() if not name.startswith(("BABEL_", "SWARMHOLLER_"))}
        child = subprocess.Popen(
            [sys.executable, "-I", "-B", str(home / "tools" / "launch_service.py"), "babel"], env={**env, "BABEL_PAPER_INDEX": str(self.path)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with patch.object(type(self), "port", port):
                for _ in range(200):
                    with contextlib.suppress(OSError):
                        self.assertEqual(self.search("word")["total"], 1)
                        break
                    self.assertIsNone(child.poll(), "the service ended")
                    time.sleep(0.1)
                else:
                    self.fail("the service does not answer")
                self.assertEqual((self.search("word", MEMBER)["total"], self.beta(MEMBER)), (1, ["paper"]))
        finally:
            child.kill()
            child.wait(20)


class Notebooks(PaperCase):
    def setUp(self):
        super().setUp()
        self.held = sqlite3.connect(self.folder / "layers.sqlite3", isolation_level=None)
        self.addCleanup(self.held.close)
        self.held.executescript(LAYERS)

    def drawn(self, revision: str, high: float = 2160.0, owner: int = OWNER) -> dict:
        self.held.execute("INSERT INTO sheets VALUES(?,?,'lines small',-810,0,1620,?,2160,?)", (revision, str(owner), high, zlib.compress(json.dumps({"small": revision}).encode())))
        self.held.execute("INSERT INTO layers VALUES(?,?,4,?)", (revision, str(owner), zlib.compress(json.dumps({"whole": revision}).encode())))
        return {"template": "lines small", "left": -810.0, "top": 0.0, "wide": 1620.0, "high": high, "screen": 2160.0}

    def diary(self) -> tuple[str, str, str, dict]:
        document = self.notes.document("Diary")
        first, second = (self.notes.page(document, ("typed", f"sheet {number}"), ink=True) for number in (1, 2))
        self.drawn(first)
        return document, first, second, self.drawn(second, 9000.0)

    def test_the_owner_sees_each_notebook_with_its_first_page(self):
        document, first, _, tall = self.diary()
        later = self.notes.document("Sketches")
        self.drawn(self.notes.page(later, ink=True))
        found = self.ask("/paper/notebooks", {})["notebooks"]
        self.assertEqual([(one["title"], one["pages"]) for one in found], [("Sketches", 1), ("Diary", 2)])
        self.assertEqual((found[1]["id"], found[1]["first"]["revision"], found[1]["first"]["number"]), (document, first, 1))
        whole = self.ask("/paper/notebook", {"id": document})
        self.assertEqual((whole["title"], [page["number"] for page in whole["pages"]], whole["pages"][1]), ("Diary", [1, 2], {"revision": whole["pages"][1]["revision"], "number": 2, **tall}))

    def test_a_page_that_was_put_into_a_book_is_there_and_the_pages_of_the_book_are_not(self):
        book = self.notes.document("Lecture", "pdf")
        own, added = self.notes.page(book, ink=True, source_page=1), self.notes.page(book, ink=True)
        for revision in (own, added):
            self.drawn(revision)
        self.assertEqual([page["revision"] for page in self.ask("/paper/notebook", {"id": book})["pages"]], [added])

    def test_a_page_comes_light_for_the_table_and_whole_for_reading(self):
        _, first, second, _ = self.diary()
        self.assertEqual(self.ask("/paper/sheets", {"revisions": [first, second]}), {"sheets": {first: {"small": first}, second: {"small": second}}})
        self.assertEqual(self.ask("/paper/sheets", {"revisions": [second], "whole": True}), {"sheets": {second: {"whole": second}}})

    def hang(self, revision: str, data: bytes | None, owner: int = OWNER, ending: str = "png") -> dict:
        name = f"{uuid.uuid4()}.{ending}"
        self.held.execute("INSERT INTO pictures VALUES(?,?,?,?)", (revision, name, str(owner), data))
        return {"revision": revision, "name": name}

    def test_only_the_owner_gets_a_picture_of_a_page(self):
        _, first, second, _ = self.diary()
        png, jpg = b"\x89PNG\r\n\x1a\nmade up", b"\xff\xd8\xffmade up"
        asked = self.hang(first, png)
        self.assertEqual(self.ask("/paper/picture", asked), {"type": "image/png", "data": base64.b64encode(png).decode()})
        self.assertEqual(self.ask("/paper/picture", self.hang(second, jpg, ending="jpg"))["type"], "image/jpeg")
        self.share(first)
        for who in (ADMIN, MEMBER):
            self.refused(404, "not_found", "/paper/picture", asked, who)
        self.refused(401, "unauthenticated", "/paper/picture", asked, None)

    def test_a_picture_that_waits_is_no_picture_or_belongs_elsewhere_is_not_there(self):
        _, first, second, _ = self.diary()
        theirs = self.notes.page(self.notes.document("Theirs", owner=MEMBER), ink=True)
        self.drawn(theirs, owner=MEMBER)
        png = b"\x89PNG\r\n\x1a\nmade up"
        for asked in (self.hang(first, None), self.hang(first, b"<svg onload=x>"), self.hang(theirs, png, MEMBER), {**self.hang(first, png), "revision": second}):
            self.refused(404, "not_found", "/paper/picture", asked)
        for asked in ({"revision": first}, {"revision": first, "name": "../x.png"}, {"revision": first, "name": f"{uuid.uuid4()}.svg"}):
            self.refused(400, "invalid_request", "/paper/picture", asked)
        self.held.execute("DROP TABLE pictures")
        self.refused(404, "not_found", "/paper/picture", {"revision": first, "name": f"{uuid.uuid4()}.png"})

    def test_a_found_word_leads_to_its_page_in_the_notebook(self):
        document, first, _, _ = self.diary()
        self.assertEqual(self.search("sheet 1")["hits"][0]["notebook"], document)
        self.notes.guess(first, "garden")
        self.assertEqual(self.search("garden")["possibleInk"][0]["notebook"], document)
        self.share(first)
        self.assertIsNone(self.search("sheet 1", MEMBER)["hits"][0]["notebook"])

    def test_nobody_else_sees_a_notebook_also_when_a_page_is_shared(self):
        document, first, _, _ = self.diary()
        self.share(first)
        for who in (ADMIN, MEMBER):
            self.assertEqual(self.ask("/paper/notebooks", {}, who), {"notebooks": []})
            self.refused(404, "not_found", "/paper/notebook", {"id": document}, who)
            self.refused(404, "not_found", "/paper/sheets", {"revisions": [first]}, who)
        for who in (None, GUEST):
            self.refused(401, "unauthenticated", "/paper/notebooks", {}, who)
        with self.setting(""):
            self.assertEqual(self.ask("/paper/notebooks", {}), {"notebooks": []})

    def test_pages_of_another_account_and_old_pages_stay_closed(self):
        theirs = self.notes.page(self.notes.document("Theirs", owner=MEMBER), ink=True)
        self.drawn(theirs, owner=MEMBER)
        document, first, _, _ = self.diary()
        self.notes.edit(first, ("typed", "new"))
        self.assertEqual(self.ask("/paper/sheets", {"revisions": [theirs, first]}), {"sheets": {}})
        self.assertEqual([one["pages"] for one in self.ask("/paper/notebooks", {})["notebooks"]], [1])

    def test_a_request_for_pages_is_checked(self):
        name = str(uuid.uuid4())
        for body in ({}, {"revisions": []}, {"revisions": [name] * 25}, {"revisions": [name] * 3, "whole": True}, {"revisions": ["x"]}, {"revisions": [1]}, {"revisions": [name], "whole": 1}, {"revisions": name}):
            with self.subTest(body):
                self.refused(400, "invalid_request", "/paper/sheets", body)
        self.refused(400, "invalid_request", "/paper/notebook", {"id": "../x"})
        self.refused(404, "not_found", "/paper/notebook", {"id": name})

    def test_a_file_of_an_older_tablet_reader_has_no_notebooks(self):
        document, _, _, _ = self.diary()
        self.held.execute("DROP TABLE sheets")
        self.assertEqual(self.ask("/paper/notebooks", {}), {"notebooks": []})
        self.refused(404, "not_found", "/paper/notebook", {"id": document})


class Books(PaperCase):
    def setUp(self):
        super().setUp()
        self.ledger = sqlite3.connect(self.folder / "identity.sqlite3", isolation_level=None)
        self.addCleanup(self.ledger.close)
        self.ledger.executescript("PRAGMA synchronous=OFF;" + LEDGER)
        self.document = self.notes.document("A book", "pdf")
        self.revision = self.notes.page(self.document, ("highlight", "marked word"), source_page=3)
        self.sum = hashlib.sha256(b"a made-up file").hexdigest()

    def original(self, document: str, sha256: str, kind: str = "pdf", changed_ns: int = 1, is_whole: int = 1) -> None:
        self.ledger.execute("INSERT INTO originals VALUES(?,?,10,?,?,?,?)", (document, kind, changed_ns, sha256, is_whole, WHEN))
        self.ledger.execute("INSERT OR REPLACE INTO latest VALUES(?,?,10,?)", (document, kind, changed_ns))

    def item(self, sha256: str | None = None, owner: int = OWNER, visibility: str = "private", extension: str = "pdf", pages: int | None = 5) -> str:
        name = str(uuid.uuid4())
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,visibility) VALUES(?,?,'book','Made up',?)", (name, owner, visibility))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,page_count) VALUES(?,?,?,'x',?,'x',1,?,?)",
            (str(uuid.uuid4()), name, f"uploads/{name}/original.{extension}", extension, sha256 or self.sum, pages))
        self.conn.commit()
        return name

    def link(self, who: int = OWNER) -> str | None:
        links = {hit["itemId"] for hit in (*self.search("marked", who)["hits"], *self.look(self.revision, who)["hits"])}
        self.assertEqual(len(links), 1)
        return links.pop()

    def test_the_same_file_has_a_link_for_the_owner_only(self):
        for visibility in ("private", "public"):
            with self.subTest(visibility):
                self.conn.execute("DELETE FROM items")
                self.ledger.execute("DELETE FROM originals")
                self.original(self.document, self.sum)
                item = self.item(visibility=visibility)
                self.assertEqual(self.link(), item)
                self.share(self.revision)
                self.assertEqual((self.link(), self.link(MEMBER), self.link(ADMIN)), (item, None, None))

    def test_there_is_no_link_without_an_exact_and_single_match(self):
        self.original(self.document, self.sum)
        for name, change in {
            "another file": lambda: self.item(hashlib.sha256(b"cut into pages").hexdigest()),
            "a private book of another member": lambda: self.item(owner=MEMBER),
            "a public book of another member": lambda: self.item(owner=MEMBER, visibility="public"),
            "a book in the bin": lambda: self.conn.execute("UPDATE items SET deleted_at='2026-01-01' WHERE id=?", (self.item(),)),
            "two books": lambda: (self.item(), self.item(visibility="public")),
            "another type": lambda: self.item(extension="epub"),
            "a shorter file": lambda: self.item(pages=2),
        }.items():
            with self.subTest(name):
                self.conn.execute("DELETE FROM items")
                change()
                self.conn.commit()
                self.assertIsNone(self.link())

    def test_the_books_of_other_members_do_not_change_the_link(self):
        self.original(self.document, self.sum)
        item = self.item()
        for visibility in ("private", "public"):
            self.item(owner=MEMBER, visibility=visibility)
            self.assertEqual(self.link(), item)

    def layers(self, **made) -> None:
        held = sqlite3.connect(self.folder / "layers.sqlite3", isolation_level=None)
        self.addCleanup(held.close)
        held.executescript("CREATE TABLE IF NOT EXISTS layers(revision TEXT PRIMARY KEY, owner TEXT NOT NULL, format INTEGER NOT NULL, data BLOB NOT NULL) WITHOUT ROWID; PRAGMA application_id=1112558641; PRAGMA user_version=1;")
        for revision, data in made.items():
            held.execute("INSERT INTO layers VALUES(?,'1',1,?)", (revision, zlib.compress(json.dumps(data).encode())))

    def drawn_book(self) -> tuple[str, str, str]:
        self.original(self.document, self.sum)
        item = self.item(self.sum)
        first, second = (self.notes.page(self.document, ("highlight", f"marked words {number}"), source_page=number, ink=True) for number in (3, 7))
        self.notes.page(self.document, ("typed", "marked on an added page"), ink=True)
        self.notes.guess(second, "guessed words")
        self.layers(**{first: {"old": False, "strokes": [[17, "#000000", [1, 2, 3]]], "lit": []}, second: {"old": True, "strokes": [], "lit": [["yellow", "words", [[1, 2, 3, 4]]]]}})
        return item, first, second

    def test_the_owner_gets_the_drawn_pages_of_exactly_this_file(self):
        item, _, _ = self.drawn_book()
        pages = self.ask("/paper/layer", {"book": item})["pages"]
        self.assertEqual((list(pages), len(set(pages.values()))), (["3", "7"], 2))
        self.assertEqual(self.ask("/paper/layer", {"book": item, "pages": [3, 4]}), {"layers": [{"page": 3, "old": False, "strokes": [[17, "#000000", [1, 2, 3]]], "lit": []}]})
        self.assertEqual(self.ask("/paper/layer", {"book": self.item("e" * 64)}), {"enabled": True, "pages": {}})

    def test_an_epub_gets_its_notes_with_the_page_of_the_tablet(self):
        novel, digest = self.notes.document("Novel", "epub"), "7" * 64
        self.original(novel, digest, kind="epub")
        item = self.item(digest, extension="epub")
        self.notes.page(novel)
        page = self.notes.page(novel, ("highlight", "the harbour was quiet"), ink=True)
        note = {"notes": [{"k": "lit", "c": "yellow", "t": "the harbour was quiet", "b": "", "a": ""}]}
        self.layers(**{page: note})
        self.assertEqual(list(self.ask("/paper/layer", {"book": item})["pages"]), ["2"])
        self.assertEqual(self.ask("/paper/layer", {"book": item, "pages": [2]}), {"layers": [{"page": 2, **note}]})
        self.assertEqual(self.ask("/paper/layer", {"book": item, "q": "harbour"}), {"found": [{"page": 2, "text": "the harbour was quiet"}]})
        self.assertEqual(self.ask("/paper/layer", {"book": self.item("8" * 64, extension="epub")}), {"enabled": True, "pages": {}})

    def test_the_words_of_the_tablet_are_found_in_their_book(self):
        item, _, _ = self.drawn_book()
        self.assertEqual(self.ask("/paper/layer", {"book": item, "q": "marked"}), {"found": [{"page": 3, "text": "marked word"}, {"page": 3, "text": "marked words 3"}, {"page": 7, "text": "marked words 7"}]})
        self.assertEqual(self.ask("/paper/layer", {"book": item, "q": "guessed"}), {"found": [{"page": 7, "text": None}]})

    def pdf_file(self, place: Path, sizes: list[tuple[int, int]], rotation: int = 0) -> str:
        from pypdf import PdfWriter
        writer = PdfWriter()
        for size in sizes:
            writer.add_blank_page(*size).rotate(rotation)
        place.parent.mkdir(parents=True, exist_ok=True)
        writer.write(str(place))
        return hashlib.sha256(place.read_bytes()).hexdigest()

    def cut_book(self, rotation: int = 0) -> str:
        import page_cut
        data = Path(self.server.DATA_DIR)
        made = self.folder / "first.pdf"
        before = self.pdf_file(made, [(400, 600), (800, 600), (800, 600), (400, 600)], rotation)
        kept = data / "uncut-originals" / f"{before}.pdf"
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(made, kept)
        item = str(uuid.uuid4())
        place = self.server.VAULT / f"uploads/{item}/original.pdf"
        place.parent.mkdir(parents=True)
        self.assertEqual(page_cut.write(kept, place, {1: 0.5, 2: 0.48}), 6)
        now = hashlib.sha256(place.read_bytes()).hexdigest()
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,visibility) VALUES(?,1,'book','Cut','private')", (item,))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,page_count) VALUES(?,?,?,'x','pdf','x',1,?,6)", (str(uuid.uuid4()), item, f"uploads/{item}/original.pdf", now))
        self.conn.execute("DELETE FROM page_cuts")
        self.conn.execute("INSERT INTO page_cuts(sha256,status,made,available_at,created_at) VALUES(?,'cut',?,?,?)", (before, now, WHEN, WHEN))
        self.conn.commit()
        document = self.notes.document("Two pages on each sheet", "pdf")
        self.original(document, before)
        pages = [self.notes.page(document, ("highlight", f"on sheet {number}"), source_page=number, ink=True) for number in (1, 3)]
        self.layers(**{revision: {"old": False, "strokes": [], "lit": []} for revision in pages})
        return item

    def test_a_book_with_cut_sheets_gets_the_notes_on_both_halves(self):
        item = self.cut_book()
        self.assertEqual(list(self.ask("/paper/layer", {"book": item})["pages"]), ["1", "4", "5"])
        sheet = {"sheet": [0, 0, 800, 600], "old": False, "strokes": [], "lit": []}
        self.assertEqual(self.ask("/paper/layer", {"book": item, "pages": [2, 4, 5]}), {"layers": [{"page": 4, **sheet}, {"page": 5, **sheet}]})
        self.assertEqual(self.ask("/paper/layer", {"book": item, "q": "sheet 3"}), {"found": [{"page": 4, "text": "on sheet 3"}]})

    def test_a_turned_or_a_different_file_gets_no_notes_of_an_earlier_one(self):
        self.assertEqual(self.ask("/paper/layer", {"book": self.cut_book(90)}), {"enabled": True, "pages": {}})
        item = self.cut_book()
        place = self.server.VAULT / f"uploads/{item}/original.pdf"
        self.pdf_file(place, [(400, 600)] * 5)
        self.assertEqual(self.ask("/paper/layer", {"book": item}), {"enabled": True, "pages": {}})

    def test_an_entry_has_notes_of_the_tablet_only_if_a_page_of_its_file_was_written_on(self):
        import noted_files
        self.original(self.document, self.sum)
        plain, other, novel = self.notes.document("No notes", "pdf"), self.notes.document("Of another account", "pdf", MEMBER), self.notes.document("Novel", "epub")
        for document, name, kind in ((plain, "1", "pdf"), (other, "2", "pdf"), (novel, "3", "epub")):
            self.original(document, name * 64, kind)
        self.notes.page(other, ("highlight", "not ours"), source_page=1)
        unread = self.notes.page(novel, ("highlight", "a line"), ink=True, state="pending")
        self.conn.execute("INSERT INTO page_cuts(sha256,status,made,available_at,created_at) VALUES(?,'cut',?,?,?)", (self.sum, "4" * 64, WHEN, WHEN))
        files = {"with notes": self.sum, "without": "1" * 64, "of another account": "2" * 64, "not read yet": "3" * 64, "cut from a file with notes": "4" * 64, "not on the tablet": "5" * 64}
        self.assertTrue(unread)
        self.assertEqual({name for name, one in files.items() if noted_files.has_tablet_notes(self.conn, one)}, {"with notes", "not read yet", "cut from a file with notes"})
        self.notes.state(self.document, "trashed")
        self.assertFalse(noted_files.has_tablet_notes(self.conn, self.sum))
        for name in ("notes.sqlite3", "identity.sqlite3"):
            with self.subTest(name), patch.object(paper_index, "_place", self.folder / "elsewhere" / "notes.sqlite3"):
                with self.assertRaises(paper_index.Unreadable):
                    noted_files.has_tablet_notes(self.conn, self.sum)
        with self.setting(""):
            with self.assertRaises(paper_index.Unreadable):
                noted_files.has_tablet_notes(self.conn, self.sum)
            self.conn.execute("DELETE FROM remarkable_documents")
            self.assertFalse(noted_files.has_tablet_notes(self.conn, self.sum))

    def test_nobody_else_gets_a_layer(self):
        item, first, _ = self.drawn_book()
        self.conn.execute("UPDATE items SET visibility='public'")
        self.conn.commit()
        self.share(first)
        for who in (ADMIN, MEMBER):
            for book in (item, str(uuid.uuid4())):
                self.assertEqual(self.ask("/paper/layer", {"book": book}, who), {"enabled": False, "pages": {}})
                for more in ({"pages": [3]}, {"q": "marked"}):
                    self.refused(404, "not_found", "/paper/layer", {"book": book, **more}, who)
        with self.setting(""):
            for who in (OWNER, MEMBER):
                self.assertEqual(self.ask("/paper/layer", {"book": item}, who), {"enabled": False, "pages": {}})
        for who in (None, GUEST):
            self.refused(401, "unauthenticated", "/paper/layer", {"book": item}, who)

    def test_a_layer_request_is_checked(self):
        item, _, _ = self.drawn_book()
        for more in ({"pages": []}, {"pages": list(range(9))}, {"pages": ["3"]}, {"pages": [True]}, {"pages": 3}, {"q": ""}, {"q": "x", "pages": [3]}, {"owner": 1}, {"book": "../x"}, {"book": None}):
            with self.subTest(more):
                self.refused(400, "invalid_request", "/paper/layer", {"book": item, **more})
        self.refused(404, "not_found", "/paper/layer", {"book": str(uuid.uuid4())})

    def test_without_the_file_of_layers_there_are_no_drawn_pages(self):
        item, _, _ = self.drawn_book()
        (self.folder / "layers.sqlite3").write_bytes(b"something else")
        self.assertEqual((self.ask("/paper/layer", {"book": item}), self.ask("/paper/layer", {"book": item, "pages": [3]})), ({"enabled": True, "pages": {}}, {"layers": []}))

    def test_there_is_no_link_without_a_sure_checksum(self):
        self.item()
        for name, change in {
            "no entry": lambda: None,
            "a replaced file": lambda: (self.original(self.document, hashlib.sha256(b"before").hexdigest()), self.original(self.document, self.sum, changed_ns=2)),
            "an unfinished file": lambda: self.original(self.document, self.sum, is_whole=0),
            "an epub": lambda: self.original(self.document, self.sum, "epub"),
            "another account": lambda: (self.original(self.document, self.sum), self.ledger.execute("UPDATE facts SET value='3' WHERE name='account'")),
        }.items():
            with self.subTest(name):
                self.ledger.executescript("DELETE FROM originals; DELETE FROM latest; UPDATE facts SET value='1' WHERE name='account';")
                change()
                self.assertIsNone(self.link())

    def test_a_page_without_a_place_in_the_pdf_has_no_link(self):
        self.item()
        for kind, source_page in (("pdf", None), ("epub", 3), ("notebook", 3)):
            document = self.notes.document(kind=kind)
            self.notes.page(document, ("typed", f"unplaced {kind}"), source_page=source_page)
            self.original(document, self.sum)
            self.assertIsNone(self.search(f"unplaced {kind}")["hits"][0]["itemId"])

    def test_a_ledger_that_cannot_be_read_gives_no_link_and_no_error(self):
        self.original(self.document, self.sum)
        item = self.item()
        self.assertEqual(self.link(), item)
        self.ledger.execute("PRAGMA user_version=2")
        self.assertIsNone(self.link())
        self.ledger.execute("PRAGMA user_version=1")
        self.ledger.execute("BEGIN EXCLUSIVE")
        with patch.object(paper_index, "WAIT_SECONDS", 0.05):
            self.assertIsNone(self.link())
        self.ledger.execute("ROLLBACK")
        self.ledger.close()
        (self.folder / "identity.sqlite3").write_bytes(b"no database" * 500)
        self.assertIsNone(self.link())
        (self.folder / "identity.sqlite3").unlink()
        self.assertIsNone(self.link())
        self.assertEqual([path.name for path in self.folder.iterdir()], ["notes.sqlite3"])


if __name__ == "__main__":
    unittest.main()
