from __future__ import annotations

import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))
sys.path.insert(1, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="babel-repository-api-test-"))
os.environ["BABEL_DATA_DIR"] = str(_TMP / "data")
os.environ["BABEL_READING_ROOM_ROOT"] = str(_TMP / "room")

import repositories as store  # noqa: E402
import repository_api  # noqa: E402
import repository_reader  # noqa: E402
import repository_sync as sync  # noqa: E402
import server  # noqa: E402
import test_repositories as engine  # noqa: E402

ODD = {
    "src/über & co.txt": "grüße\n", "src/深/文件.md": "# 标题\n中文内容\n", "page.html": "<script>alert(1)</script>", "icon.svg": "<svg onload='alert(1)'/>", "data.bin": bytes(range(256)) * 40,
    "gb.txt": "中文内容".encode("gb18030"), "wide.txt": "wide".encode("utf-16"), "big.txt": "x" * (3 * 1024 * 1024), "hidden/secret.txt": "kept", ".gitattributes": "hidden export-ignore\nversion.txt export-subst\n*.txt text eol=crlf\n*.md filter=lfs ident\n",
    "version.txt": "$Format:%H$\n", "empty.txt": "", "a b/c'd.txt": "quote",
}


def setUpModule():
    os.environ["BABEL_DATA_DIR"] = str(_TMP / "data")
    server.init_db()


def tearDownModule():
    engine.remove(_TMP)


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = engine.Hub(_TMP / "hub")
        cls.data = server.DATA_DIR
        for patch in (mock.patch.object(sync, "NOTICES", _TMP / "notices"), mock.patch.object(sync, "FREE_BYTES", 0), mock.patch.object(sync, "close_to_others", lambda place: None), mock.patch.object(sync, "WIKI_MS", 1 << 60), mock.patch.object(sys, "stdout", io.StringIO())):
            patch.start()
            cls.addClassCleanup(patch.stop)
        cls.keeper = sync.Keeper(cls.data, _TMP / "disk" / "copies", engine.LocalCommands(_TMP / "work", cls.hub))
        cls.addClassCleanup(cls.keeper.close)
        cls.one = cls.hub.make("one", files=ODD, private=True, description="Made up")
        cls.two = cls.hub.make("two")
        cls.first = cls.hub.tip(cls.one, "main")
        cls.settle()
        cls.second = cls.hub.push(cls.one, "main", {"src/new.txt": "new"}, subject="Second change")
        cls.third = cls.hub.push(cls.two, "main", {"fresh.txt": "f"}, fresh=True)
        cls.settle()
        conn = server.db()
        cls.sessions = {}
        for number, (name, role) in enumerate((("owner", "admin"), ("second", "admin"), ("member", "member")), 1):
            conn.execute("INSERT INTO users(id, username, email, display_name, password_hash, role) VALUES(?,?,?,?,?,?)", (number, name, f"{name}@example.org", name.title(), "x", role))
            cls.sessions[name] = server.make_session(conn, number)
        conn.execute("INSERT INTO audit_log(action, target_type, target_id) VALUES('user.bootstrap_admin', 'user', '1')")
        conn.commit()
        conn.close()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.httpd.server_close)
        cls.addClassCleanup(cls.httpd.shutdown)

    @classmethod
    def settle(cls, turns: int = 4):
        with ThreadPoolExecutor(2) as pool, ThreadPoolExecutor(1) as side, ThreadPoolExecutor(1) as reading:
            for _ in range(turns):
                cls.keeper.look_at = cls.keeper.compare_at = 0.0
                cls.keeper.turn(pool, side, reading)
                for work in [*cls.keeper.copying.values(), *([cls.keeper.indexing] if cls.keeper.indexing else [])]:
                    work.result(60)

    def ask(self, method: str, path: str, body=None, who: str | None = "owner", csrf: bool = True) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=60)
        cookies = ["babel_csrf=made-up-token-0123456789"] + ([f"{server.SESSION_COOKIE}={self.sessions[who]}"] if who else [])
        headers = {"Cookie": "; ".join(cookies), **({"X-CSRF-Token": "made-up-token-0123456789"} if csrf else {}), "Content-Type": "application/json"}
        connection.request(method, "/api/v2" + path, None if body is None else json.dumps(body), headers)
        said = connection.getresponse()
        data = b"" if method == "HEAD" else said.read()
        connection.close()
        return said.status, {name.lower(): value for name, value in said.getheaders()}, data

    def get(self, address: str, **query) -> dict:
        status, _, data = self.ask("GET", address + ("?" + urllib.parse.urlencode(query) if query else ""))
        self.assertEqual(status, 200, data[:300])
        return json.loads(data)

    def test_all_others_get_nothing(self):
        paths = [("GET", ""), ("PATCH", ""), ("GET", f"/{self.one}"), ("PATCH", f"/{self.one}"), ("POST", f"/{self.one}/sync"), ("DELETE", f"/{self.one}/copy"), ("GET", "/999"), ("GET", "/nonsense"), ("GET", "/search?q=secret")]
        paths += [("GET", f"/{self.one}/{what}?at={self.first}&path=page.html") for what in ("look", "raw", "archive", "bundle", "history")]
        plain = self.ask("GET", "/nothing-like-this", who="member")
        for who in (None, "second", "member"):
            for method, path in paths:
                with self.subTest(who=who, method=method, path=path):
                    status, _, data = self.ask(method, "/repositories" + path, {} if method != "GET" else None, who=who)
                    self.assertEqual((status, data), (404, plain[2]))
            state = json.dumps(json.loads(self.ask("GET", "/client-state", who=who)[2]))
            self.assertNotIn("beta", state)
            self.assertNotIn("Made up", state)
        self.assertEqual(store.connect(self.data).execute("SELECT count(*) FROM repositories WHERE remove=1").fetchone()[0], 0)
        self.assertEqual(json.loads(self.ask("GET", "/client-state")[2])["state"]["beta"], ["repositories"])

    def test_a_change_needs_the_token_of_the_page(self):
        self.assertEqual(self.ask("PATCH", "/repositories", {"branches": "all"}, csrf=False)[0], 403)

    def test_the_list(self):
        said = self.get("/repositories")
        one = next(entry for entry in said["repositories"] if entry["id"] == self.one)
        self.assertEqual((one["name"], one["private"], one["state"], one["branches"], one["branchRuleNow"], one["branchRule"], one["onGithub"]), ("one", True, "ready", 1, "main", None, "yes"))
        self.assertEqual((said["keeper"]["online"], said["keeper"]["trouble"]), (True, None))
        self.assertEqual(said["choices"], {"newRepositories": True, "branches": "main", "releases": "latest", "keepDays": 0})
        self.assertGreater(one["size"], 0)
        self.assertEqual(self.ask("GET", f"/repositories?since={said['cursor']}")[0], 204)

    def test_one_repository_and_its_kept_versions(self):
        said = self.get(f"/repositories/{self.two}")
        self.assertEqual([(entry["name"], entry["tip"]) for entry in said["branches"]], [("main", self.third)])
        self.assertEqual([(entry["branch"], entry["reason"]) for entry in said["kept"]], [("main", "replaced")])
        old = said["kept"][0]["commit"]
        self.assertEqual([entry["name"] for entry in self.get(f"/repositories/{self.two}/look", at=old)["entries"]], ["README.md"])
        self.assertEqual(self.ask("GET", "/repositories/999")[0], 404)

    def test_folders_and_files_at_each_time(self):
        top = self.get(f"/repositories/{self.one}/look", at=self.first)["entries"]
        self.assertEqual([entry["name"] for entry in top][:3], ["a b", "hidden", "src"])
        self.assertEqual(top[0]["kind"], "folder")
        self.assertEqual([entry["name"] for entry in self.get(f"/repositories/{self.one}/look", at=self.first, path="src")["entries"]], ["深", "über & co.txt"])
        self.assertIn("new.txt", [entry["name"] for entry in self.get(f"/repositories/{self.one}/look", at=self.second, path="src")["entries"]])
        for path, text in (("src/über & co.txt", "grüße\n"), ("src/深/文件.md", "# 标题\n中文内容\n"), ("page.html", "<script>alert(1)</script>"), ("gb.txt", "中文内容"), ("wide.txt", "wide"), ("empty.txt", ""), ("a b/c'd.txt", "quote")):
            with self.subTest(path):
                self.assertEqual(self.get(f"/repositories/{self.one}/look", at=self.first, path=path)["text"], text)
        self.assertEqual((self.get(f"/repositories/{self.one}/look", at=self.first, path="data.bin")["text"], self.get(f"/repositories/{self.one}/look", at=self.first, path="big.txt")["tooLarge"]), (None, True))

    def test_one_reader_serves_many_questions_and_then_ends(self):
        readers = repository_reader.Readers()
        commands, place = engine.Commands(_TMP / "work", token=lambda: ""), Path(self.get(f"/repositories/{self.one}")["repository"]["folder"]) / "code.git"
        with readers.reading(commands, place) as first:
            self.assertIsNone(first.facts([f"{self.first}:nothing"])[0])
        with readers.reading(commands, place) as again:
            self.assertIs(again, first)
            self.assertEqual(again.contents(f"{self.first}:hidden/secret.txt"), b"kept")
        first.child.kill()
        first.child.wait(10)
        with readers.reading(commands, place) as fresh:
            self.assertIsNot(fresh, first)
        with mock.patch.object(repository_reader, "IDLE_SECONDS", 0):
            readers.close_idle()
        self.assertEqual((readers.open, fresh.is_alive), ({}, False))

    def test_a_reader_that_does_not_answer_is_ended(self):
        readers = repository_reader.Readers()
        commands = engine.Commands(_TMP / "work", token=lambda: "")
        with mock.patch.object(repository_reader, "ANSWER_SECONDS", 0.3), mock.patch.object(commands, "git_line", lambda *_: [sys.executable, "-c", "import time; time.sleep(60)"]):
            with self.assertRaises(repository_reader.Trouble), readers.reading(commands, _TMP) as reader:
                reader.facts(["x"])
        reader.child.wait(20)
        self.assertFalse(reader.is_alive)

    def test_a_path_stays_in_the_repository(self):
        for path in ("../one", "src/../../x", "/etc/passwd", "src//new.txt", "./page.html", "a\nb", "src\0", "C:\\Windows", "nothing.txt", "src/"):
            for what in ("look", "raw"):
                with self.subTest(path=path, what=what):
                    self.assertEqual(self.ask("GET", f"/repositories/{self.one}/{what}?" + urllib.parse.urlencode({"at": self.first, "path": path}))[0], 404)
        for at in ("", "main", "HEAD", "--all", "0" * 40, self.third, "x" * 40):
            with self.subTest(at=at):
                self.assertEqual(self.ask("GET", f"/repositories/{self.one}/look?" + urllib.parse.urlencode({"at": at}))[0], 404)
        self.assertEqual(self.ask("GET", f"/repositories/{self.one}/raw?at={self.first}")[0], 404)
        self.assertEqual(self.ask("GET", f"/repositories/{self.one}/raw?at={self.first}&path=src")[0], 404)

    def test_a_download_is_never_a_page(self):
        for path in ("page.html", "icon.svg", "data.bin", "src/深/文件.md"):
            status, headers, data = self.ask("GET", f"/repositories/{self.one}/raw?" + urllib.parse.urlencode({"at": self.first, "path": path}))
            wanted = ODD[path]
            self.assertEqual((status, data), (200, wanted if isinstance(wanted, bytes) else wanted.encode()))
            self.assertEqual((headers["content-type"], headers["content-disposition"].split(";")[0], headers["x-content-type-options"], headers["content-security-policy"]), ("application/octet-stream", "attachment", "nosniff", "sandbox"))
        self.assertEqual(self.ask("HEAD", f"/repositories/{self.one}/archive?at={self.first}")[0], 200)

    def test_an_archive_has_every_file_as_it_is(self):
        status, headers, data = self.ask("GET", f"/repositories/{self.one}/archive?at={self.first}")
        self.assertEqual((status, headers["transfer-encoding"]), (200, "chunked"))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = {name.split("/", 1)[1]: name for name in archive.namelist() if not name.endswith("/")}
            self.assertEqual(set(names), set(ODD))
            for path, wanted in ODD.items():
                self.assertEqual(archive.read(names[path]), wanted if isinstance(wanted, bytes) else wanted.encode(), path)

    def test_a_bundle_gives_everything_back(self):
        place = _TMP / "two.bundle"
        place.write_bytes(self.ask("GET", f"/repositories/{self.two}/bundle")[2])
        clone = _TMP / "from-bundle"
        engine.git(_TMP, "clone", "-q", "--mirror", str(place), str(clone))
        refs = engine.git(clone, "for-each-ref", "--format=%(refname)")
        self.assertIn("refs/heads/main", refs)
        self.assertIn("refs/kept/heads/main/", refs)

    def test_a_broken_stream_is_not_a_whole_file(self):
        with mock.patch.object(repository_api.Commands, "git_line", lambda self, place, verb, args: [sys.executable, "-c", "import sys; sys.stdout.write('half'); sys.exit(3)"] if verb == "archive" else engine.Commands.git_line_real(self, place, verb, args)):
            with self.assertRaises((http.client.IncompleteRead, ConnectionError)):
                self.ask("GET", f"/repositories/{self.one}/archive?at={self.first}")

    def test_search(self):
        said = self.get("/repositories/search", q="made up")
        self.assertEqual(said["named"], [self.one])
        said = self.get("/repositories/search", q="alert(1)")
        self.assertEqual({entry["path"]: entry["lines"][0]["text"] for entry in said["files"]}, {"page.html": "<script>alert(1)</script>", "icon.svg": "<svg onload='alert(1)'/>"})
        self.assertEqual(said["repositories"], {str(self.one): {"name": "one", "private": True}})
        self.assertEqual(self.get("/repositories/search", q="中文内容")["files"][0]["repository"], self.one)
        for query in ("", " ", "x" * 5000, "\0", '"', "nothing-like-this"):
            with self.subTest(query[:9]):
                self.assertEqual(self.get("/repositories/search", q=query)["files"], [])

    def test_history(self):
        said = self.get(f"/repositories/{self.one}/history", at=self.second)
        self.assertEqual([(entry["commit"], entry["subject"]) for entry in said["commits"]], [(self.second, "Second change"), (self.first, "Change")])
        self.assertFalse(said["more"])
        with mock.patch.object(repository_api, "PAGE", 1):
            self.assertTrue(self.get(f"/repositories/{self.one}/history", at=self.second)["more"])
            self.assertEqual(self.get(f"/repositories/{self.one}/history", at=self.second, skip=1)["commits"][0]["commit"], self.first)

    def test_choices(self):
        conn = store.connect(self.data)
        self.addCleanup(conn.close)
        self.addCleanup(lambda: conn.execute("DELETE FROM choices"))
        for body in ({}, {"branches": "chosen"}, {"keepDays": 4}, {"keepDays": "90"}, {"newRepositories": "yes"}, {"other": 1}, {"releases": []}):
            with self.subTest(body):
                self.assertEqual(self.ask("PATCH", "/repositories", body)[0], 400)
        self.assertEqual(self.ask("PATCH", "/repositories", {"branches": "all", "keepDays": 90, "releases": "none", "newRepositories": False})[0], 200)
        self.assertEqual(self.get("/repositories")["choices"], {"newRepositories": False, "branches": "all", "releases": "none", "keepDays": 90})
        for body in ({}, {"wanted": 1}, {"branchRule": "some"}, {"releaseRule": "x"}, {"branch": {"name": "none", "wanted": True}}, {"branch": "main"}):
            with self.subTest(body):
                self.assertEqual(self.ask("PATCH", f"/repositories/{self.two}", body)[0], 400)
        self.assertEqual(self.ask("PATCH", f"/repositories/{self.two}", {"wanted": False, "releaseRule": "all"})[0], 200)
        two = self.get(f"/repositories/{self.two}")["repository"]
        self.assertEqual((two["wanted"], two["releaseRule"]), (False, "all"))
        self.assertEqual(self.ask("PATCH", f"/repositories/{self.two}", {"wanted": True, "releaseRule": None, "branch": {"name": "main", "wanted": True}})[0], 200)
        self.assertEqual(self.get(f"/repositories/{self.two}")["repository"]["branchRule"], "chosen")
        self.assertEqual(self.ask("PATCH", f"/repositories/{self.two}", {"branchRule": None})[0], 200)
        self.assertEqual(self.ask("POST", f"/repositories/{self.two}/sync", {})[0], 202)
        with server.db() as main:
            notes = [row["detail_json"] for row in main.execute("SELECT detail_json FROM audit_log WHERE target_type='repository'")]
        self.assertTrue(notes)
        self.assertNotIn("two", " ".join(notes))

    def test_deleting_a_copy(self):
        three = self.hub.make("three")
        self.settle()
        self.assertEqual(self.ask("DELETE", f"/repositories/{three}/copy", {})[0], 202)
        self.assertTrue(self.get(f"/repositories/{three}")["repository"]["removing"])
        self.assertEqual(self.ask("GET", f"/repositories/{three}/look?at={self.first}")[0], 409)
        self.settle(2)
        said = self.get(f"/repositories/{three}")["repository"]
        self.assertEqual((said["wanted"], said["copiedAt"], Path(said["folder"]).exists()), (False, None, False))

    def test_the_page_never_gets_the_login(self):
        with mock.patch.dict(os.environ, {"BABEL_GITHUB_TOKEN": engine.TOKEN}), mock.patch.object(repository_api.Commands, "open_git", autospec=True, side_effect=repository_api.Commands.open_git) as opened:
            for path in ("/repositories", f"/repositories/{self.one}", f"/repositories/{self.one}/look?at={self.first}", f"/repositories/{self.one}/archive?at={self.first}"):
                self.assertNotIn(engine.TOKEN.encode(), self.ask("GET", path)[2])
            self.assertNotIn("GH_TOKEN", opened.call_args.args[0].environment())


engine.Commands.git_line_real = engine.Commands.git_line


if __name__ == "__main__":
    unittest.main()
