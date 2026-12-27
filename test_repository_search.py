from __future__ import annotations

import contextlib
import random
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))
sys.path.insert(1, str(ROOT))

import repositories as store  # noqa: E402
import repository_search as search  # noqa: E402
import repository_sync as sync  # noqa: E402
import test_repositories as engine  # noqa: E402

FILES = {
    "README.md": "# Harbour Atlas\nTide tables for every harbour.\n", "src/tides.py": "import json\n\ndef makeBackup(value):\n    return useState(value)\n", "src/deep/tides_test.py": "def test_tides():\n    pass\n",
    "docs/guide.md": "Run docker compose up.\nThen docker again.\n", "文档/说明.md": "# 说明\n登录后选择模型列表。\n", "go.mod": "module example.org/harbour\n", "logo.bin": bytes(range(256)) * 20, "empty.txt": "",
    "min.js": "a" * 3000 + "needleInside" + "b" * 3000, "large.txt": "largeword " * 60000,
}


class SearchCase(engine.KeeperCase):
    def setUp(self):
        super().setUp()
        self.reading = ThreadPoolExecutor(1)
        self.addCleanup(self.reading.shutdown)
        self.one = self.hub.make("one", files=FILES)
        self.two = self.hub.make("two", files={"src/tides.py": FILES["src/tides.py"], "other.txt": "second repository"})
        self.catch_up()

    def catch_up(self) -> None:
        self.until_quiet()
        for _ in range(10):
            self.keeper.turn(*self.pools, self.reading)
            if self.keeper.indexing:
                self.keeper.indexing.result(60)

    def known(self) -> dict:
        return {row["id"]: {"main": row["default_branch"], "pushed": row["pushed_at"]} for row in self.keeper.conn.execute("SELECT * FROM repositories WHERE copied_at IS NOT NULL")}

    def find(self, query: str) -> list[dict]:
        with contextlib.closing(search.connect(self.data)) as conn:
            return search.search(conn, self.known(), query)[0]

    def paths(self, query: str) -> list[tuple[int, str]]:
        return [(entry["repository"], entry["path"]) for entry in self.find(query)]

    def count(self, table: str) -> int:
        with contextlib.closing(search.connect(self.data)) as conn:
            return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


class Finding(SearchCase):
    def test_names_come_first_and_the_best_name_leads(self):
        self.assertEqual([path for _, path in self.paths("tides")], ["src/tides.py", "src/tides.py", "src/deep/tides_test.py"])
        self.assertEqual({number for number, _ in self.paths("tides")[:2]}, {self.one, self.two})
        self.assertEqual(self.paths("deep tides"), [(self.one, "src/deep/tides_test.py")])
        self.assertEqual(self.paths("go.mod")[0], (self.one, "go.mod"))

    def test_contents_are_found_with_their_lines(self):
        for query, path, line, text in (
            ("makebackup", "src/tides.py", 3, "def makeBackup(value):"), ("State(val", "src/tides.py", 4, "return useState(value)"), ("compose docker", "docs/guide.md", 1, "Run docker compose up."),
            ("登录", "文档/说明.md", 2, "登录后选择模型列表。"), ("模型列表", "文档/说明.md", 2, "登录后选择模型列表。"),
        ):
            with self.subTest(query):
                entry = next(entry for entry in self.find(query) if entry["repository"] == self.one)
                self.assertEqual((entry["path"], entry["lines"][0]), (path, {"line": line, "text": text}))
                self.assertEqual(entry["tip"], self.hub.tip(self.one, "main"))

    def test_a_long_line_is_cut_around_the_word(self):
        entry = self.find("needleinside")[0]
        self.assertIn("needleInside", entry["lines"][0]["text"])
        self.assertLessEqual(len(entry["lines"][0]["text"]), search.LINE_CHARS + 2)

    def test_what_is_not_there_is_not_found(self):
        for query in ("", "   ", "nothing-like-this", "docker nothing", "largeword", "\"", "' OR 1=1", "a AND b*", "%", "_%_", "录登"):
            with self.subTest(query):
                self.assertEqual(self.find(query), [])

    def test_short_words_search_the_names_and_the_start_of_words(self):
        self.assertEqual(self.paths("js")[0], (self.one, "min.js"))
        self.assertEqual({path for _, path in self.paths("js")}, {"min.js", "src/tides.py"})
        self.assertNotIn((self.one, "src/tides.py"), self.paths("so"))
        self.assertIn("文档/说明.md", {path for _, path in self.paths("说")})

    def test_each_answer_is_true(self):
        chance = random.Random(3)
        texts = {(self.one, path): body for path, body in FILES.items() if isinstance(body, str) and len(body) < search.MOST_BYTES}
        for _ in range(150):
            body = chance.choice([text for text in texts.values() if len(text) > 20])
            at = chance.randrange(len(body) - 8)
            words = search.words_of(body[at:at + chance.randint(3, 14)])
            if not words or not any(len(word) >= 3 for word in words):
                continue
            true = {key for key, text in texts.items() if all(word in text.lower() for word in words)}
            found = {key for key in self.paths(" ".join(words)) if key[0] == self.one}
            self.assertLessEqual(true, found, words)
            for _, path in found - true:
                self.assertTrue(all(word in path.lower() for word in words), words)


class Following(SearchCase):
    def test_a_push_changes_what_is_found(self):
        self.hub.push(self.one, "main", {"src/tides.py": "def renamedHarbour(): pass\n", "fresh.txt": "brandnewword"})
        self.catch_up()
        self.assertEqual(self.paths("renamedharbour"), [(self.one, "src/tides.py")])
        self.assertEqual(self.paths("brandnewword"), [(self.one, "fresh.txt")])
        self.assertEqual(self.paths("makebackup"), [(self.two, "src/tides.py")])

    def test_old_texts_leave_the_index(self):
        before = self.count("texts")
        self.hub.push(self.one, "main", {"only.txt": "lonelyword"}, fresh=True)
        self.catch_up()
        self.assertEqual(self.paths("guide"), [])
        self.assertEqual(self.paths("docker"), [])
        self.assertLess(self.count("texts"), before)
        self.assertEqual({path for _, path in self.paths("txt")}, {"only.txt", "other.txt"})

    def test_a_second_branch_shows_only_what_is_different(self):
        self.hub.push(self.one, "work", {**FILES, "branch-only.txt": "branchword"})
        store.set_branch_rule(self.keeper.conn, self.one, "all")
        self.catch_up()
        self.assertEqual([(entry["path"], entry["branch"]) for entry in self.find("branchword")], [("branch-only.txt", "work")])
        self.assertEqual([entry["branch"] for entry in self.find("compose")], [None])
        store.set_branch_rule(self.keeper.conn, self.one, "main")
        self.catch_up()
        self.assertEqual(self.find("branchword"), [])

    def test_a_deleted_copy_is_not_found_any_more(self):
        self.keeper.conn.execute("UPDATE repositories SET wanted=0, remove=1 WHERE id=?", (self.one,))
        self.catch_up()
        self.assertEqual({number for number, _ in self.paths("tides")}, {self.two})
        self.keeper.close()
        self.keeper = self.new_keeper()
        self.catch_up()
        self.assertEqual(self.count("files"), 2)

    def test_a_failure_is_tried_again_and_an_old_index_is_made_new(self):
        self.hub.push(self.one, "main", {"later.txt": "laterword"})
        with mock.patch.object(search, "index_branch", side_effect=OSError):
            self.catch_up()
        self.assertEqual(self.find("laterword"), [])
        self.assertGreater(self.keeper.index_at, time.monotonic())
        self.keeper.index_at = 0.0
        self.catch_up()
        self.assertEqual(self.paths("laterword"), [(self.one, "later.txt")])
        self.keeper.close()
        with mock.patch.object(search, "VERSION", 2):
            self.keeper = self.new_keeper()
            self.assertEqual(self.count("texts"), 0)
            self.catch_up()
            self.assertEqual(self.paths("laterword"), [(self.one, "later.txt")])

    def test_the_index_waits_for_space(self):
        self.hub.push(self.one, "main", {"later.txt": "laterword"})
        with mock.patch.object(sync, "INDEX_FREE_BYTES", 1 << 60):
            self.catch_up()
        self.assertEqual(self.find("laterword"), [])
        self.assertEqual(self.row(self.one)["state"], "ready")


if __name__ == "__main__":
    unittest.main()
