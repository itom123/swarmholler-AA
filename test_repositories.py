from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import random
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))
sys.path.insert(1, str(ROOT))

import beta  # noqa: E402
import repositories as store  # noqa: E402
import repository_commands as commands_module  # noqa: E402
import repository_copy  # noqa: E402
import repository_extras as extras  # noqa: E402
import repository_sync as sync  # noqa: E402
from repository_commands import Commands, Trouble  # noqa: E402

GIT = commands_module.program("git") or "git"
TOKEN = "made-up-login-0123456789"
STORIES = int(os.environ.get("STORIES", "2"))
FAKE_GH = '''
import json
import os
import sys
from pathlib import Path


def answer(home, args, login):
    with (home / "calls.log").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"args": args, "login": login}) + "\\n")
    fault = json.loads((home / "fault.json").read_text()) if (home / "fault.json").exists() else None

    def say(status, body=None, headers=None):
        text = "" if body is None else json.dumps(body)
        lines = ["HTTP/2.0 %d Made" % status, *("%s: %s" % pair for pair in (headers or {}).items())]
        return int(status >= 300), ("\\r\\n".join(lines) + "\\r\\n\\r\\n" + text).encode(), "gh: HTTP %d" % status if status >= 300 else ""

    if args[0] != "api":
        return 1, b"", "unknown command"
    if fault and fault.get("silent"):
        return 1, b"", fault["silent"]
    if fault:
        return say(fault["status"], fault.get("body", {"message": "made up"}), fault.get("headers"))
    answers = json.loads((home / "answers.json").read_text(encoding="utf-8"))
    if "graphql" in args:
        return say(200, {"data": answers["graphql"]})
    path = args[-1]
    if any("octet-stream" in part for part in args):
        return 0, (home / "assets" / path.rsplit("/", 1)[1]).read_bytes(), ""
    bare, _, asked = path.partition("?")
    page = int(dict(part.split("=", 1) for part in asked.split("&") if part).get("page", "1"))
    if bare not in answers["rest"]:
        return say(404, {"message": "Not Found"})
    entry = answers["rest"][bare]
    if bare == "user/repos":
        etag = next((part.split(": ", 1)[1] for part in args if part.startswith("If-None-Match: ")), "")
        if etag == answers["etag"]:
            return say(304)
        return say(200, entry, {"ETag": answers["etag"], "X-RateLimit-Resource": "core", "X-RateLimit-Remaining": "4999"})
    return say(200, entry[(page - 1) * 100:page * 100] if isinstance(entry, list) else entry)


if __name__ == "__main__":
    code, said, complaint = answer(Path(sys.argv[1]), sys.argv[2:], os.environ.get("GH_TOKEN", ""))
    sys.stdout.buffer.write(said)
    sys.stderr.write(complaint)
    raise SystemExit(code)
'''


FAKE: dict = {"__name__": "fake_gh"}
exec(FAKE_GH, FAKE)


def iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def remove(folder) -> None:
    def let_go(action, path, _):
        with contextlib.suppress(OSError):
            os.chmod(path, stat.S_IRWXU)
            action(path)

    shutil.rmtree(folder, onexc=let_go)


def git(place: Path, *args: str, data: str | None = None) -> str:
    environment = {
        **{name: value for name, value in os.environ.items() if not name.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "Ann Maker", "GIT_AUTHOR_EMAIL": "ann@example.org",
        "GIT_COMMITTER_NAME": "Ann Maker", "GIT_COMMITTER_EMAIL": "ann@example.org",
    }
    done = subprocess.run([GIT, "-c", "core.longpaths=true", "-c", "core.autocrlf=false", "-C", str(place), *args], env=environment, input=data, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if done.returncode:
        raise AssertionError(f"git {args}: {done.stderr}")
    return done.stdout.strip()


class LocalCommands(Commands):
    def __init__(self, work: Path, hub: "Hub"):
        super().__init__(work, gh=[sys.executable, "-B", str(hub.home / "gh.py"), str(hub.home)], token=lambda: TOKEN, protocols="file")
        self.hub = hub

    def address(self, owner: str, name: str) -> str:
        return self.hub.address(name)

    def run(self, line, environment, stdin, seconds, told, target=None):
        if self.hub.real_gh or line[:len(self.gh_program)] != self.gh_program:
            return super().run(line, environment, stdin, seconds, told, target)
        code, said, complaint = FAKE["answer"](self.hub.home, line[len(self.gh_program):], environment.get("GH_TOKEN", ""))
        if target:
            target.write_bytes(said)
        return code, said, complaint


class Hub:
    def __init__(self, home: Path):
        self.home = home
        self.repositories: dict[int, dict] = {}
        self.numbers = 100
        self.clock = time.time() - 90000
        self.changes = 0
        self.real_gh = False
        self.tips: dict[int, dict[str, str]] = {}
        (home / "remotes").mkdir(parents=True)
        (home / "assets").mkdir()
        (home / "gh.py").write_text(FAKE_GH, encoding="utf-8")
        self.publish()

    def address(self, name: str) -> str:
        return (self.home / "remotes" / f"{name}.git").resolve().as_uri()

    def tick(self) -> str:
        self.clock += 7
        return iso(self.clock)

    def place(self, number: int) -> Path:
        return self.home / "remotes" / f"{self.repositories[number]['name']}.git"

    def make(self, name: str, branch: str = "main", files: dict[str, str] | None = None, **facts) -> int:
        self.numbers += 1
        self.repositories[self.numbers] = {"name": name, "branch": branch, "talk": [], "pulls": [], "comments": [], "remarks": [], "reviews": {}, "releases": [], "pushed": self.tick(), **facts}
        place = self.place(self.numbers)
        place.mkdir(parents=True)
        git(place, "init", "-q", "--bare", "--ref-format=reftable", f"--initial-branch={branch}")
        self.tips[self.numbers] = {}
        if files != {}:
            self.push(self.numbers, branch, files or {"README.md": f"# {name}\n"})
        self.publish()
        return self.numbers

    def push(self, number: int, branch: str, files: dict[str, str | bytes], fresh: bool = False, subject: str = "Change") -> str:
        place = self.place(number)
        parent = "" if fresh else self.heads(number).get(branch, "")
        stream = [f"commit refs/heads/{branch}\nmark :1\n".encode(), f"committer Ann Maker <ann@example.org> {int(self.clock)} +0000\n".encode()]
        said = subject.encode()
        stream.append(b"data %d\n%s\n" % (len(said), said))
        if parent:
            stream.append(f"from {parent}\n".encode())
        elif fresh:
            stream.insert(0, f"reset refs/heads/{branch}\n\n".encode())
        for path, text in files.items():
            body = text.encode() if isinstance(text, str) else text
            stream.append(b"M 100644 inline %s\ndata %d\n%s\n" % (json.dumps(path, ensure_ascii=False).encode(), len(body), body))
        marks = self.home / "marks"
        done = subprocess.run([GIT, f"--git-dir={place}", "fast-import", "--quiet", "--force", f"--export-marks={marks}"], input=b"".join(stream), capture_output=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr.decode())
        self.tips.setdefault(number, {})[branch] = marks.read_text().split()[1]
        self.repositories[number]["pushed"] = self.tick()
        self.publish()
        return self.tip(number, branch)

    def tip(self, number: int, branch: str) -> str:
        return self.heads(number)[branch]

    def heads(self, number: int) -> dict[str, str]:
        if number not in self.tips:
            said = git(self.place(number), "for-each-ref", "--format=%(objectname) %(refname:lstrip=2)", "refs/heads")
            self.tips[number] = {line.split(" ", 1)[1]: line.split(" ", 1)[0] for line in said.splitlines()}
        return dict(self.tips[number])

    def drop_branch(self, number: int, branch: str) -> None:
        git(self.place(number), "update-ref", "-d", f"refs/heads/{branch}")
        self.tips.pop(number, None)
        self.publish()

    def rename(self, number: int, name: str) -> None:
        before = self.place(number)
        self.repositories[number]["name"] = name
        os.rename(before, self.place(number))
        self.publish()

    def delete(self, number: int) -> None:
        remove(self.place(number))
        del self.repositories[number]
        self.publish()

    def rest_entry(self, number: int) -> dict:
        facts = self.repositories[number]
        return {
            "id": number, "name": facts["name"], "owner": {"login": "maker"}, "description": facts.get("description"), "private": facts.get("private", False), "fork": facts.get("fork", False),
            "archived": facts.get("archived", False), "default_branch": facts["branch"], "pushed_at": facts["pushed"], "size": 10,
        }

    def publish(self) -> None:
        self.changes += 1
        rest: dict = {"user/repos": [self.rest_entry(number) for number in sorted(self.repositories, key=lambda number: self.repositories[number]["pushed"], reverse=True)]}
        nodes = []
        for number, facts in self.repositories.items():
            base = f"repos/maker/{facts['name']}"
            rest[f"repositories/{number}"] = self.rest_entry(number)
            rest[f"{base}/issues"], rest[f"{base}/pulls"] = facts["talk"], facts["pulls"]
            rest[f"{base}/issues/comments"], rest[f"{base}/pulls/comments"] = facts["comments"], facts["remarks"]
            rest[f"{base}/releases"] = facts["releases"]
            for pull in facts["pulls"]:
                rest[f"{base}/pulls/{pull['number']}/reviews"] = facts["reviews"].get(pull["number"], [])
            heads = self.heads(number)
            nodes.append({
                "databaseId": number, "name": facts["name"], "owner": {"login": "maker"}, "description": facts.get("description"), "isPrivate": facts.get("private", False), "isFork": facts.get("fork", False),
                "isArchived": facts.get("archived", False), "pushedAt": facts["pushed"], "diskUsage": 10, "defaultBranchRef": {"name": facts["branch"]} if facts["branch"] in heads else None,
                "refs": {"pageInfo": {"hasNextPage": False}, "nodes": [{"name": name, "target": {"oid": tip}} for name, tip in heads.items()]},
                "issues": {"nodes": [{"updatedAt": facts["talk"][0]["updated_at"]}] if facts["talk"] else []},
                "pullRequests": {"nodes": [{"updatedAt": facts["pulls"][0]["updated_at"]}] if facts["pulls"] else []},
                "releases": {"totalCount": len(facts["releases"]), "nodes": [{"updatedAt": facts["releases"][0]["created_at"]}] if facts["releases"] else []},
            })
        answers = {"etag": f'W/"{self.changes}"', "rest": rest, "graphql": {"viewer": {"repositories": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}
        fresh = self.home / "answers.part"
        fresh.write_text(json.dumps(answers), encoding="utf-8")
        for _ in range(50):
            try:
                os.replace(fresh, self.home / "answers.json")
                return
            except PermissionError:
                time.sleep(0.02)
        os.replace(fresh, self.home / "answers.json")

    def fail(self, **fault) -> None:
        if fault:
            (self.home / "fault.json").write_text(json.dumps(fault), encoding="utf-8")
        else:
            (self.home / "fault.json").unlink(missing_ok=True)

    def calls(self) -> list[dict]:
        path = self.home / "calls.log"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class KeeperCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="babel-repositories-test-"))
        self.addCleanup(remove, self.home)
        self.hub = Hub(self.home / "hub")
        self.data, self.root = self.home / "data", self.home / "disk" / "Repository Backups"
        self.said = io.StringIO()
        for patch in (
            mock.patch.object(sync, "NOTICES", self.home / "notices"), mock.patch.object(sync, "FREE_BYTES", 0), mock.patch.object(sync, "close_to_others", lambda place: None),
            mock.patch.object(sync, "AGAIN_SECONDS", 0), mock.patch.object(sync, "WIKI_MS", 1 << 60), mock.patch.object(sys, "stdout", self.said), mock.patch.object(sys, "stderr", self.said),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.pools = [ThreadPoolExecutor(2), ThreadPoolExecutor(1)]
        for pool in self.pools:
            self.addCleanup(pool.shutdown)
        self.keeper = self.new_keeper()
        self.addCleanup(lambda: self.keeper.close())

    def new_keeper(self) -> sync.Keeper:
        return sync.Keeper(self.data, self.root, LocalCommands(self.data / "work", self.hub))

    def turn(self) -> None:
        self.keeper.look_at = self.keeper.compare_at = 0.0
        self.keeper.turn(*self.pools)
        self.rest()

    def rest(self) -> None:
        for work in [*self.keeper.copying.values(), *([self.keeper.adding] if self.keeper.adding else [])]:
            work.result(60)

    def until_quiet(self, turns: int = 25) -> None:
        for _ in range(turns):
            self.turn()
            row = self.keeper.conn.execute("SELECT count(*) AS n FROM repositories WHERE (due=1 AND wanted=1 AND on_github='yes') OR remove=1 OR busy=1").fetchone()
            now, chosen = store.now_ms(), store.choices(self.keeper.conn)
            more = any(self.keeper.wanted_extras(entry, chosen, now) for entry in self.keeper.conn.execute("SELECT * FROM repositories WHERE copied_at IS NOT NULL AND remove=0 AND extras_try_at<=?", (now,)))
            if not row["n"] and not more:
                return
        self.fail("the backup does not come to rest")

    def row(self, number: int) -> sqlite3.Row:
        return self.keeper.conn.execute("SELECT * FROM repositories WHERE id=?", (number,)).fetchone()

    def copy(self, number: int) -> repository_copy.Copy:
        return self.keeper.folder(self.row(number))

    def heads(self, number: int) -> dict[str, str]:
        return self.copy(number).current("heads")

    def reachable(self, number: int) -> set[str]:
        return set(self.copy(number).git("rev-list", "--all").decode().split())

    def history(self, number: int) -> list[tuple[str, str]]:
        return [(row["branch"], row["reason"]) for row in self.keeper.conn.execute("SELECT * FROM snapshots WHERE repository_id=? ORDER BY id", (number,))]

    def reasons(self, number: int) -> list[tuple[str, str]]:
        return [(row["name"], row["reason"]) for row in self.keeper.conn.execute("SELECT * FROM kept_versions WHERE repository_id=? ORDER BY kept_at, ref", (number,))]


class Copying(KeeperCase):
    def test_every_repository_is_copied_with_its_main_branch_only(self):
        one, two = self.hub.make("one"), self.hub.make("two", branch="master", private=True)
        self.hub.push(one, "work", {"a.txt": "a"})
        self.until_quiet()
        self.assertEqual(self.heads(one), {"main": self.hub.tip(one, "main")})
        self.assertEqual(self.heads(two), {"master": self.hub.tip(two, "master")})
        self.assertEqual((self.row(one)["state"], self.row(two)["private"], self.row(two)["wanted"]), ("ready", 1, 1))
        self.assertEqual(self.history(one), [("main", "first")])
        for number in (one, two):
            clone = self.home / f"clone-{number}"
            git(self.home, "clone", "-q", str(self.copy(number).place), str(clone))
            self.assertTrue((clone / "README.md").is_file())
        index = json.loads((self.root / "INDEX.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["name"] for entry in index["repositories"]], ["maker/one", "maker/two"])
        self.assertTrue((self.root / index["repositories"][0]["code"] / "HEAD").is_file())

    def test_a_busy_library_lets_only_late_backups_run(self):
        one = self.hub.make("one")
        for allowed, age, copied in (((), 30, False), ((sync.traffic.ORDERED,), 2, False), ((sync.traffic.ORDERED,), 30, True)):
            with self.subTest(allowed=allowed, age=age), mock.patch.object(sync.traffic, "may_run", side_effect=lambda data, rank: rank in allowed):
                self.turn()
                self.keeper.conn.execute("UPDATE repositories SET pushed_at=?, due=1, copied_at=NULL", (store.now_ms() - age * 3600 * 1000,))
                self.keeper.hand_out(self.pools[0])
                self.rest()
                self.assertEqual(bool(self.row(one)["copied_at"]), copied)

    def test_no_working_files_are_made(self):
        one = self.hub.make("one", files={"src/app.py": "print(1)\n"})
        self.until_quiet()
        self.assertEqual([path.name for path in self.root.rglob("app.py")], [])
        self.assertEqual({path.name for path in (self.root / self.row(one)["folder"]).iterdir()}, {"code.git"})

    def test_a_push_arrives_and_a_quiet_repository_is_left_alone(self):
        one, two = self.hub.make("one"), self.hub.make("two")
        self.until_quiet()
        tip = self.hub.push(one, "main", {"b.txt": "b"}, subject="Second")
        with mock.patch.object(self.keeper, "copy", wraps=self.keeper.copy) as copied:
            self.until_quiet()
        self.assertEqual({call.args[1]["id"] for call in copied.call_args_list}, {one})
        self.assertEqual(self.heads(one), {"main": tip})
        self.assertEqual(self.history(one), [("main", "first"), ("main", "moved")])
        newest = self.keeper.conn.execute("SELECT * FROM snapshots WHERE repository_id=? ORDER BY id DESC", (one,)).fetchone()
        self.assertEqual((newest["subject"], newest["author"], newest["commit_id"]), ("Second", "Ann Maker", tip))
        self.assertEqual(self.reasons(one), [])
        self.assertEqual(self.history(two), [("main", "first")])

    def test_an_unchanged_list_costs_one_question_and_changes_nothing(self):
        self.hub.make("one")
        self.until_quiet()
        before, asked = [tuple(row) for row in self.keeper.conn.execute("SELECT * FROM repositories")], len(self.hub.calls())
        self.keeper.look()
        call = self.hub.calls()[-1]
        self.assertEqual(len(self.hub.calls()) - asked, 1)
        self.assertTrue(any(part.startswith("If-None-Match") for part in call["args"]))
        self.assertEqual([tuple(row) for row in self.keeper.conn.execute("SELECT * FROM repositories")], before)

    def test_a_rewritten_branch_keeps_its_old_version(self):
        one = self.hub.make("one")
        old = self.hub.push(one, "main", {"secret.txt": "old"})
        self.until_quiet()
        new = self.hub.push(one, "main", {"other.txt": "new"}, fresh=True)
        self.until_quiet()
        self.assertEqual(self.heads(one), {"main": new})
        self.assertEqual(self.reasons(one), [("main", "replaced")])
        self.assertEqual(self.history(one)[-1], ("main", "rewritten"))
        self.assertLessEqual({old, new}, self.reachable(one))
        self.assertEqual(self.copy(one).git("cat-file", "blob", f"{old}:secret.txt"), b"old")

    def test_a_deleted_branch_and_one_that_comes_back(self):
        one = self.hub.make("one")
        store.set_branch_rule(self.keeper.conn, self.first_look(one), "all")
        old = self.hub.push(one, "work", {"w.txt": "w"})
        self.until_quiet()
        self.hub.drop_branch(one, "work")
        self.until_quiet()
        self.assertEqual((set(self.heads(one)), self.reasons(one)), ({"main"}, [("work", "deleted")]))
        self.assertIn(old, self.reachable(one))
        git(self.hub.place(one), "update-ref", "refs/heads/work", self.hub.tip(one, "main"))
        self.hub.tips.clear()
        self.hub.publish()
        self.until_quiet()
        self.assertEqual(self.history(one)[-1], ("work", "back"))

    def first_look(self, number: int) -> int:
        self.until_quiet()
        return number

    def test_a_branch_makes_room_for_a_folder_of_branches(self):
        one = self.hub.make("one")
        store.set_branch_rule(self.keeper.conn, self.first_look(one), "all")
        old = self.hub.push(one, "work", {"w.txt": "w"})
        self.until_quiet()
        self.hub.drop_branch(one, "work")
        new = self.hub.push(one, "work/next", {"n.txt": "n"})
        self.until_quiet()
        self.assertEqual(self.heads(one)["work/next"], new)
        self.assertIn(old, self.reachable(one))

    def test_names_that_windows_does_not_allow(self):
        one = self.hub.make("one")
        store.set_branch_rule(self.keeper.conn, self.first_look(one), "all")
        names = ["Feature/x", "feature/X", "con", "aux.txt", "a" * 180 + "/" + "b" * 60, "分支/测试", "end'quote", "a&b%PATH%"]
        for name in names:
            self.hub.push(one, name, {"n.txt": name})
        self.until_quiet()
        self.assertEqual(self.heads(one), self.hub.heads(one))
        self.assertEqual(len(self.heads(one)), len(names) + 1)

    def test_branch_rules(self):
        one = self.hub.make("one")
        for name in ("work", "later"):
            self.hub.push(one, name, {"n.txt": name})
        self.until_quiet()
        self.assertTrue(store.choose_branch(self.keeper.conn, one, "work", True))
        self.until_quiet()
        self.assertEqual(set(self.heads(one)), {"main", "work"})
        self.hub.push(one, "new", {"n.txt": "new"})
        self.until_quiet()
        self.assertEqual(set(self.heads(one)), {"main", "work"})
        store.choose(self.keeper.conn, "branches", "all")
        self.until_quiet()
        self.assertEqual(set(self.heads(one)), {"main", "work"}, "an own choice wins over the common rule")
        store.set_branch_rule(self.keeper.conn, one, None)
        self.until_quiet()
        self.assertEqual(set(self.heads(one)), {"main", "work", "later", "new"})
        store.set_branch_rule(self.keeper.conn, one, "main")
        self.until_quiet()
        self.assertEqual(set(self.heads(one)), {"main"})
        self.assertEqual({reason for _, reason in self.reasons(one)}, {"left"})
        self.assertFalse(store.choose_branch(self.keeper.conn, one, "nothing", True))

    def test_tags(self):
        one = self.hub.make("one")
        place = self.hub.place(one)
        self.hub.push(one, "side", {"s.txt": "s"}, fresh=True)
        git(place, "tag", "v1", "refs/heads/main")
        git(place, "tag", "-a", "-m", "Second", "v2", "refs/heads/main")
        git(place, "tag", "side", "refs/heads/side")
        self.until_quiet()
        self.assertEqual(set(self.copy(one).current("tags")), {"v1", "v2"})
        old = self.copy(one).current("tags")["v1"]
        self.hub.push(one, "main", {"c.txt": "c"})
        git(place, "tag", "-f", "v1", "refs/heads/main")
        self.until_quiet()
        self.assertNotEqual(self.copy(one).current("tags")["v1"], old)
        self.assertEqual(self.reasons(one), [("v1", "replaced")])
        store.set_branch_rule(self.keeper.conn, one, "all")
        self.until_quiet()
        self.assertEqual(set(self.copy(one).current("tags")), {"v1", "v2", "side"})

    def test_new_renamed_empty_and_archived_repositories(self):
        one, empty = self.hub.make("one", archived=True), self.hub.make("empty", files={})
        self.until_quiet()
        self.assertEqual((self.row(empty)["state"], self.heads(empty), self.row(one)["archived"]), ("ready", {}, 1))
        folder = self.row(one)["folder"]
        self.hub.rename(one, "other-name")
        tip = self.hub.push(one, "main", {"r.txt": "r"})
        self.hub.push(empty, "main", {"first.txt": "1"})
        late = self.hub.make("late")
        self.until_quiet()
        self.assertEqual((self.row(one)["name"], self.row(one)["folder"], self.heads(one)), ("other-name", folder, {"main": tip}))
        self.assertEqual((set(self.heads(empty)), self.row(late)["state"]), ({"main"}, "ready"))

    def test_the_default_branch_changes(self):
        one = self.hub.make("one", branch="master")
        self.until_quiet()
        tip = self.hub.push(one, "main", {"m.txt": "m"})
        git(self.hub.place(one), "symbolic-ref", "HEAD", "refs/heads/main")
        self.hub.repositories[one]["branch"] = "main"
        self.hub.publish()
        self.until_quiet()
        self.assertEqual((self.heads(one), self.reasons(one)), ({"main": tip}, [("master", "left")]))

    def test_a_repository_that_is_off_is_not_copied(self):
        store.choose(self.keeper.conn, "new_repositories", False)
        one = self.hub.make("one")
        self.until_quiet()
        self.assertEqual((self.row(one)["wanted"], self.row(one)["copied_at"], self.root.joinpath(self.row(one)["folder"]).exists()), (0, None, False))
        self.keeper.conn.execute("UPDATE repositories SET wanted=1, due=1 WHERE id=?", (one,))
        self.until_quiet()
        self.assertEqual(self.row(one)["state"], "ready")
        old = self.heads(one)
        self.keeper.conn.execute("UPDATE repositories SET wanted=0 WHERE id=?", (one,))
        self.hub.push(one, "main", {"x.txt": "x"})
        self.until_quiet()
        self.assertEqual(self.heads(one), old)

    def test_submodules_and_large_files_are_reported(self):
        one = self.hub.make("one", files={".gitattributes": "*.bin filter=lfs diff=lfs merge=lfs -text\n"})
        self.until_quiet()
        self.assertEqual((self.row(one)["large_files"], self.row(one)["submodules"]), (1, 0))

    def test_only_the_owner_can_delete_a_copy(self):
        one = self.hub.make("one")
        self.until_quiet()
        folder = self.root / self.row(one)["folder"]
        self.keeper.conn.execute("UPDATE repositories SET wanted=0, remove=1 WHERE id=?", (one,))
        self.until_quiet()
        self.assertFalse(folder.exists())
        self.assertEqual((self.row(one)["state"], self.row(one)["copied_at"], self.history(one)), ("waiting", None, []))
        self.keeper.conn.execute("UPDATE repositories SET wanted=1 WHERE id=?", (one,))
        self.until_quiet()
        self.assertEqual(self.heads(one), {"main": self.hub.tip(one, "main")})


class Gone(KeeperCase):
    def test_a_deleted_repository_stays_here(self):
        one, two = self.hub.make("one"), self.hub.make("two")
        self.until_quiet()
        tip = self.hub.tip(one, "main")
        self.hub.delete(one)
        self.turn()
        self.assertEqual(self.row(one)["on_github"], "yes")
        self.turn()
        self.assertEqual((self.row(one)["on_github"], self.row(one)["state"], self.heads(one)), ("gone", "ready", {"main": tip}))
        self.assertEqual((self.row(two)["on_github"], len(list((self.home / "notices").iterdir()))), ("yes", 1))
        again = self.hub.make("one")
        self.until_quiet()
        self.assertNotEqual(self.row(again)["folder"], self.row(one)["folder"])
        self.assertEqual(self.heads(one), {"main": tip})

    def test_an_empty_list_changes_nothing(self):
        one = self.hub.make("one")
        self.until_quiet()
        kept, self.hub.repositories = self.hub.repositories, {}
        self.hub.publish()
        for _ in range(3):
            self.turn()
        self.assertEqual((self.row(one)["on_github"], self.keeper.conn.execute("SELECT trouble FROM keeper").fetchone()[0]), ("yes", "offline"))
        self.hub.repositories = kept
        self.hub.publish()
        self.until_quiet()
        self.assertIsNone(self.keeper.conn.execute("SELECT trouble FROM keeper").fetchone()[0])

    def test_a_repository_that_moved_to_another_account(self):
        one, _ = self.hub.make("one"), self.hub.make("two")
        self.until_quiet()
        facts = self.hub.repositories.pop(one)
        with mock.patch.object(self.hub, "rest_entry", wraps=self.hub.rest_entry):
            self.hub.publish()
            answers = json.loads((self.hub.home / "answers.json").read_text())
            answers["rest"][f"repositories/{one}"] = {"id": one}
            (self.hub.home / "answers.json").write_text(json.dumps(answers))
        self.turn()
        self.turn()
        self.assertEqual(self.row(one)["on_github"], "moved")
        self.hub.repositories[one] = facts
        self.hub.publish()
        self.until_quiet()
        self.assertEqual(self.row(one)["on_github"], "yes")


class Failures(KeeperCase):
    def trouble(self) -> str | None:
        return self.keeper.conn.execute("SELECT trouble FROM keeper").fetchone()[0]

    def test_github_faults_stop_nothing_for_good(self):
        one = self.hub.make("one")
        self.until_quiet()
        old = self.heads(one)
        self.hub.push(one, "main", {"f.txt": "f"})
        for fault, code in (
            ({"status": 401}, "signed_out"), ({"status": 403, "headers": {"X-RateLimit-Remaining": "0"}}, "rate_limited"), ({"status": 429, "headers": {"Retry-After": "9"}}, "rate_limited"),
            ({"status": 500}, "offline"), ({"status": 502}, "offline"), ({"silent": "error connecting to api.github.com"}, "offline"), ({"status": 200, "body": "not a list"}, "failed"), ({"status": 200, "body": [{"id": 1}]}, "failed"),
        ):
            with self.subTest(fault):
                self.hub.fail(**fault)
                self.keeper.etag = ""
                self.turn()
                self.assertEqual(self.trouble(), code)
        self.assertEqual(self.heads(one), old)
        self.hub.fail()
        self.until_quiet()
        self.assertIsNone(self.trouble())
        self.assertEqual(self.heads(one), {"main": self.hub.tip(one, "main")})

    def test_a_problem_stays_until_github_answers_again(self):
        one = self.hub.make("one")
        self.until_quiet()
        tip = self.hub.push(one, "main", {"n.txt": "n"})
        self.hub.fail(status=401)
        self.turn()
        waits = []
        with mock.patch.object(self.keeper, "hand_out") as handed:
            for _ in range(8):
                self.keeper.turn(*self.pools)
                self.assertEqual(self.trouble(), "signed_out")
                waits.append(round(self.keeper.look_at - time.monotonic()))
                self.keeper.look_at -= 1000
            handed.assert_not_called()
        self.assertEqual(waits, [10, 30, 60, 120, 300, 300, 300, 300])
        self.assertEqual(self.keeper.failures, 8)
        self.keeper.conn.execute("UPDATE keeper SET trouble_since=trouble_since-?", (sync.ALERT_MS,))
        self.keeper.tell_owner()
        self.assertIn("refuses the saved login", next((self.home / "notices").iterdir()).read_text(encoding="utf-8"))
        self.hub.fail()
        self.until_quiet()
        self.assertEqual((self.trouble(), self.keeper.failures, self.heads(one)), (None, 0, {"main": tip}))

    def test_the_disk_is_away_or_full(self):
        one = self.hub.make("one")
        self.until_quiet()
        tip = self.hub.push(one, "main", {"n.txt": "n"})
        with mock.patch.object(self.keeper, "root", Path("Q:/not here/Repository Backups") if os.name == "nt" else Path("/proc/none")):
            self.turn()
            self.assertEqual(self.trouble(), "no_disk")
        with mock.patch.object(sync, "FREE_BYTES", 1 << 60):
            self.turn()
            self.assertEqual(self.trouble(), "disk_full")
            self.assertNotEqual(self.heads(one), {"main": tip})
        self.until_quiet()
        self.assertEqual((self.trouble(), self.heads(one)), (None, {"main": tip}))

    def test_one_repository_that_fails_does_not_stop_the_others(self):
        one, two = self.hub.make("one"), self.hub.make("two")
        self.until_quiet()
        old = self.heads(one)
        aside = self.home / "aside.git"
        os.rename(self.hub.place(one), aside)
        self.keeper.conn.execute("UPDATE repositories SET due=1")
        with contextlib.nullcontext():
            tip = git(self.hub.place(two), "commit-tree", "-p", "refs/heads/main", "-m", "More", "refs/heads/main^{tree}")
            git(self.hub.place(two), "update-ref", "refs/heads/main", tip)
            self.turn()
            self.turn()
        self.assertEqual((self.row(one)["state"], self.row(one)["error"], self.heads(one)), ("failed", "not_found", old))
        self.assertEqual(self.heads(two), {"main": tip})
        self.assertGreater(self.row(one)["next_try_at"], store.now_ms())
        self.keeper.conn.execute("UPDATE repositories SET failing_since=? WHERE id=?", (store.now_ms() - sync.ALERT_MS - 1, one))
        self.keeper.tell_owner()
        self.keeper.tell_owner()
        self.assertEqual(len(list((self.home / "notices").iterdir())), 1)
        os.rename(aside, self.hub.place(one))
        self.keeper.conn.execute("UPDATE repositories SET next_try_at=0 WHERE id=?", (one,))
        self.until_quiet()
        self.assertEqual((self.row(one)["state"], self.row(one)["error"], self.row(one)["failing_since"]), ("ready", None, None))

    def test_a_broken_off_copy_goes_on(self):
        one = self.hub.make("one")
        self.until_quiet()
        tip = self.hub.push(one, "main", {"n.txt": "n"})
        for broken in ("settle", "change", "commits"):
            with self.subTest(broken):
                with mock.patch.object(repository_copy.Copy, broken, side_effect=SystemExit), contextlib.suppress(SystemExit):
                    self.keeper.look_at = 0.0
                    self.keeper.look()
                    self.keeper.serve(one)
                left = [self.copy(one).place / name for name in ("objects/pack/tmp_pack_left", "reftable/tables.list.lock", "HEAD.lock", "objects/pack/pack-left.keep")]
                for path in left:
                    path.write_bytes(b"half")
                    os.chmod(path, stat.S_IREAD)
                self.assertEqual(self.row(one)["busy"], 1)
                self.keeper.close()
                self.keeper = self.new_keeper()
                self.until_quiet()
                self.assertEqual(self.heads(one), {"main": tip})
                self.assertFalse([path for path in left if path.exists()])
                self.assertEqual(self.copy(one).refs("refs/incoming/"), {})
                newest = self.keeper.conn.execute("SELECT commit_id FROM snapshots WHERE repository_id=? ORDER BY id DESC", (one,)).fetchone()[0]
                self.assertEqual(newest, tip)
                tip = self.hub.push(one, "main", {"n.txt": broken})

    def test_a_killed_process_leaves_the_last_good_copy(self):
        one = self.hub.make("one", files={f"f{n}.txt": hashlib.sha256(str(n).encode()).hexdigest() * 200 for n in range(400)})
        self.until_quiet()
        good = self.heads(one)
        tip = self.hub.push(one, "main", {f"g{n}.bin": random.Random(n).randbytes(20000) for n in range(300)})
        copy = self.copy(one)
        line = copy.commands.git_line(copy.place, "fetch", ["--no-tags", "--no-write-fetch-head", self.hub.address("one"), "+refs/heads/main:refs/incoming/heads/main"])
        child = subprocess.Popen(line, env=copy.commands.environment(True), cwd=copy.commands.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.25)
        commands_module.end_tree(child)
        child.wait(20)
        self.assertEqual(self.heads(one), good)
        copy.check()
        self.until_quiet()
        self.assertEqual(self.heads(one), {"main": tip})
        copy.check()

    def test_a_damaged_copy_is_made_again_and_saves_old_versions(self):
        one = self.hub.make("one")
        old = self.hub.push(one, "main", {"old.txt": "old"})
        self.until_quiet()
        self.hub.push(one, "main", {"new.txt": "new"}, fresh=True)
        self.until_quiet()
        tip = self.hub.push(one, "main", {"big.bin": random.Random(5).randbytes(400000)})
        self.until_quiet()
        copy = self.copy(one)
        pack = max(copy.packs(), key=lambda path: path.stat().st_size)
        os.chmod(pack, stat.S_IRWXU)
        with pack.open("r+b") as stream:
            stream.seek(pack.stat().st_size // 2)
            stream.write(b"damage" * 20)
        with self.assertRaises(Trouble) as caught:
            copy.check()
        self.assertEqual(caught.exception.code, "damaged")
        self.keeper.conn.execute("UPDATE repositories SET checked_at=1 WHERE id=?", (one,))
        self.until_quiet()
        copy.check()
        self.assertEqual((self.heads(one), self.row(one)["state"], self.row(one)["error"]), ({"main": tip}, "ready", None))
        self.assertIsNotNone(self.row(one)["repaired_at"])
        self.assertIn(old, self.reachable(one))
        self.assertIn(("main", "replaced"), self.reasons(one))
        self.assertEqual(self.history(one)[:2], [("main", "first"), ("main", "rewritten")])

    def test_a_missing_folder_is_copied_again(self):
        one = self.hub.make("one")
        self.until_quiet()
        remove(self.root / self.row(one)["folder"])
        self.hub.push(one, "main", {"n.txt": "n"})
        self.until_quiet()
        self.assertEqual(self.heads(one), {"main": self.hub.tip(one, "main")})

    def test_two_backups_never_share_a_folder(self):
        self.hub.make("one")
        self.until_quiet()
        other = sync.Keeper(self.home / "other", self.root, LocalCommands(self.home / "other" / "work", self.hub))
        self.addCleanup(other.close)
        other.turn(*self.pools)
        self.assertEqual(other.conn.execute("SELECT trouble FROM keeper").fetchone()[0], "in_use")
        self.assertEqual(other.conn.execute("SELECT count(*) FROM repositories").fetchone()[0], 0)


class Stories(KeeperCase):
    def test_no_commit_that_was_copied_is_ever_lost(self):
        for seed in range(0, STORIES, 2):
            with self.subTest(seed=seed):
                self.tell(random.Random(seed), f"story-{seed}")

    def test_no_commit_is_lost_in_another_story(self):
        for seed in range(1, STORIES, 2):
            with self.subTest(seed=seed):
                self.tell(random.Random(seed), f"story-{seed}")

    def tell(self, chance: random.Random, name: str) -> None:
        number = self.hub.make(name)
        self.until_quiet()
        ever: set[str] = set()
        for step in range(9):
            for _ in range(chance.randint(1, 3)):
                heads = self.hub.heads(number)
                branch = chance.choice([*heads, "main", "work", "work-2", "topic/a"])
                deed = chance.random()
                if deed < 0.55:
                    self.hub.push(number, branch, {f"{chance.randint(0, 5)}.txt": str(chance.random())})
                elif deed < 0.75:
                    self.hub.push(number, branch, {"fresh.txt": str(chance.random())}, fresh=True)
                elif deed < 0.85 and branch in heads and branch != "main":
                    self.hub.drop_branch(number, branch)
                elif deed < 0.93:
                    store.set_branch_rule(self.keeper.conn, number, chance.choice([None, "main", "all"]))
                elif branch in heads:
                    store.choose_branch(self.keeper.conn, number, branch, chance.random() < 0.6)
            if chance.random() < 0.2:
                self.keeper.close()
                self.keeper = self.new_keeper()
            self.until_quiet()
            rule = store.branch_rule(self.row(number), store.choices(self.keeper.conn))
            remote = self.hub.heads(number)
            chosen = {row["name"] for row in self.keeper.conn.execute("SELECT name FROM branches WHERE repository_id=? AND chosen=1", (number,))}
            wanted = {"main": {"main"}, "all": set(remote), "chosen": chosen}[rule] & set(remote)
            self.assertEqual(self.heads(number), {branch: remote[branch] for branch in wanted}, f"step {step}")
            here = self.reachable(number)
            self.assertLessEqual(ever, here, f"step {step}")
            ever |= here
            told = {row["name"]: row["tip"] for row in self.keeper.conn.execute("SELECT name, tip FROM branches WHERE repository_id=? AND tip IS NOT NULL", (number,))}
            self.assertEqual(told, self.heads(number))
            snapshots = {row["commit_id"] for row in self.keeper.conn.execute("SELECT commit_id FROM snapshots WHERE repository_id=?", (number,))}
            self.assertLessEqual(snapshots, here)
        self.copy(number).check()


class Keeping(KeeperCase):
    def test_old_versions_leave_only_when_the_owner_says_so(self):
        one = self.hub.make("one")
        old = self.hub.push(one, "main", {"old.txt": "old"})
        self.until_quiet()
        self.hub.push(one, "main", {"new.txt": "new"}, fresh=True)
        self.until_quiet()
        with mock.patch.object(store, "now_ms", lambda: int(time.time() * 1000) + 400 * sync.DAY_MS):
            self.until_quiet()
            self.assertIn(old, self.reachable(one))
            store.choose(self.keeper.conn, "keep_days", 365)
            self.until_quiet()
        self.assertNotIn(old, self.reachable(one))
        self.assertEqual(self.reasons(one), [])
        self.assertEqual(self.copy(one).present([old]), set())
        self.assertEqual(self.heads(one), {"main": self.hub.tip(one, "main")})

    def test_choices_are_checked(self):
        for name, value in (("branches", "chosen"), ("releases", "some"), ("keep_days", 5), ("keep_days", False), ("new_repositories", 1)):
            with self.subTest(name), self.assertRaises(ValueError):
                store.choose(self.keeper.conn, name, value)

    def test_many_small_packs_become_few(self):
        one = self.hub.make("one")
        self.until_quiet()
        with mock.patch.object(repository_copy, "MANY_PACKS", 3):
            for number in range(6):
                self.hub.push(one, "main", {"n.txt": str(number)})
                self.until_quiet()
        self.assertLessEqual(len(self.copy(one).packs()), 4)
        self.copy(one).check()


class Extras(KeeperCase):
    def entry(self, number: int, at: str, **facts) -> dict:
        return {"id": number * 10, "number": number, "title": f"Entry {number}", "updated_at": at, "created_at": at, **facts}

    def test_issues_pull_requests_and_comments(self):
        one = self.hub.make("one")
        facts, first = self.hub.repositories[one], self.hub.tick()
        facts["talk"] = [self.entry(2, first, pull_request={}), self.entry(1, first)]
        facts["pulls"] = [self.entry(2, first, head={"sha": "0" * 40})]
        facts["comments"] = [{"id": 5, "issue_url": "https://api.github.com/repos/maker/one/issues/1", "updated_at": first, "body": "中文 first"}]
        facts["remarks"] = [{"id": 6, "pull_request_url": "https://api.github.com/repos/maker/one/pulls/2", "updated_at": first, "body": "remark"}]
        facts["reviews"] = {2: [{"id": 7, "state": "APPROVED"}]}
        self.hub.publish()
        self.until_quiet()
        folder = self.root / self.row(one)["folder"]
        issue, pull = json.loads((folder / "issues/1.json").read_text(encoding="utf-8")), json.loads((folder / "pulls/2.json").read_text(encoding="utf-8"))
        self.assertEqual((issue["issue"]["title"], issue["comments"][0]["body"]), ("Entry 1", "中文 first"))
        self.assertEqual((pull["pull"]["number"], pull["remarks"][0]["body"], pull["reviews"][0]["state"]), (2, "remark", "APPROVED"))
        self.assertEqual((self.row(one)["issues"], self.row(one)["pulls"]), (1, 1))
        later = self.hub.tick()
        facts["talk"] = [self.entry(1, later, state="closed"), facts["talk"][0]]
        facts["comments"] = [{"id": 8, "issue_url": "https://api.github.com/repos/maker/one/issues/1", "updated_at": later, "body": "second"}]
        self.hub.publish()
        self.until_quiet()
        issue = json.loads((folder / "issues/1.json").read_text(encoding="utf-8"))
        self.assertEqual(([entry["body"] for entry in issue["comments"]], issue["issue"]["state"]), (["中文 first", "second"], "closed"))

    def release(self, number: int, body: bytes, **facts) -> dict:
        (self.hub.home / "assets" / str(number * 10)).write_bytes(body)
        asset = {"id": number * 10, "name": "con.zip" if number == 1 else f"tool:{number}.zip", "size": len(body), "digest": "sha256:" + hashlib.sha256(body).hexdigest()}
        return {"id": number, "tag_name": f"v{number}", "created_at": self.hub.tick(), "draft": False, "prerelease": False, "assets": [asset], **facts}

    def files(self, number: int) -> list[str]:
        return sorted(path.name for path in (self.root / self.row(number)["folder"] / "releases").glob("*/files/*"))

    def test_releases_follow_the_rule(self):
        one = self.hub.make("one")
        facts = self.hub.repositories[one]
        facts["releases"] = [self.release(1, b"first")]
        self.hub.publish()
        self.until_quiet()
        self.assertEqual((self.files(one), self.row(one)["releases"]), (["_con.zip"], 1))
        facts["releases"] = [self.release(3, b"trial", prerelease=True), self.release(2, b"second"), *facts["releases"]]
        self.hub.publish()
        self.until_quiet()
        self.assertEqual((self.files(one), self.row(one)["releases"]), (["tool_2.zip"], 3))
        store.choose(self.keeper.conn, "releases", "all")
        self.until_quiet()
        self.assertEqual(self.files(one), ["_con.zip", "tool_2.zip", "tool_3.zip"])
        store.choose(self.keeper.conn, "releases", "none")
        self.until_quiet()
        self.assertEqual(len(self.files(one)), 3, "nothing is deleted by None")

    def test_a_release_file_that_is_not_whole_is_not_kept(self):
        one = self.hub.make("one")
        release = self.release(1, b"first")
        release["assets"][0]["digest"] = "sha256:" + "0" * 64
        self.hub.repositories[one]["releases"] = [release]
        self.hub.publish()
        self.until_quiet()
        self.assertEqual((self.files(one), self.row(one)["extras_error"], self.row(one)["state"]), ([], "releases:offline", "ready"))

    def test_the_wiki_is_copied_beside_the_code(self):
        one, _ = self.hub.make("one"), self.hub.make("one.wiki", branch="master", files={"Home.md": "home"})
        with mock.patch.object(sync, "WIKI_MS", sync.DAY_MS):
            self.until_quiet()
        self.assertGreater(self.row(one)["wiki_at"], 0)
        wiki = self.copy(one).current("wiki")
        self.assertEqual(self.copy(one).git("cat-file", "blob", f"{wiki['master']}:Home.md"), b"home")

    def test_the_last_requests_are_left_for_others(self):
        self.keeper.commands.left = 900
        with self.assertRaises(extras.Later):
            extras.leave_calls(self.keeper.commands)


class Safety(KeeperCase):
    def test_only_reading_commands_run(self):
        commands = self.keeper.commands
        for verb in ("push", "send-pack", "remote", "config", "commit", "gc", "clone", "checkout", "receive-pack", "http-push"):
            with self.subTest(verb), self.assertRaises(PermissionError):
                commands.git(self.home, verb)
        for path in ("-X", "--method", "repos/a/b --method DELETE", "../secret", "https://example.org", "/etc", "repos/../user"):
            with self.subTest(path), self.assertRaises(PermissionError):
                commands.read(path)
        for text in ("mutation { deleteRef }", "query { a } mutation { b }", "subscription { a }"):
            with self.subTest(text), self.assertRaises(PermissionError):
                commands.query(text)
        with self.assertRaises(PermissionError):
            commands.save("repos/a/b", self.home / "x", 5)
        with self.assertRaises(PermissionError):
            commands.open_git(self.home, "fetch")

    def test_every_question_to_github_only_reads(self):
        self.hub.real_gh = True
        one = self.hub.make("one")
        self.hub.repositories[one]["releases"] = [Extras.release(self, 1, b"x")]
        self.hub.publish()
        self.until_quiet()
        calls = [call["args"] for call in self.hub.calls()]
        self.assertGreater(len(calls), 3)
        for args in calls:
            if "graphql" in args:
                self.assertTrue(any(part.startswith("query=query(") for part in args))
            else:
                self.assertEqual(args[args.index("--method") + 1], "GET")
            self.assertFalse({"-X", "--input", "-F"} & set(args) - ({"-F"} if "graphql" in args else set()))

    def test_the_login_stays_in_the_environment_of_the_commands(self):
        self.hub.real_gh = True
        one = self.hub.make("one")
        with mock.patch.object(commands_module.subprocess, "Popen", wraps=subprocess.Popen) as started:
            self.until_quiet()
        logins = {}
        for call in started.call_args_list:
            line, environment = call.args[0], call.kwargs["env"]
            self.assertNotIn(TOKEN, " ".join(map(str, line)))
            verb = next((part for part in line if part in commands_module.LOCAL | commands_module.REMOTE), "gh")
            logins.setdefault(verb, set()).add(environment.get("GH_TOKEN"))
            self.assertFalse([name for name in environment if name.startswith("BABEL_") or name == commands_module.SHARED_LOGIN])
        self.assertEqual({verb for verb, tokens in logins.items() if tokens != {None}}, {"fetch", "ls-remote", "gh"})
        self.assertTrue(all(call["login"] == TOKEN for call in self.hub.calls()))
        for path in [*self.data.rglob("*"), *self.root.rglob("*")]:
            if path.is_file() and path.name != "keeper.lock":
                self.assertNotIn(TOKEN.encode(), path.read_bytes(), path)
        self.assertNotIn(TOKEN, self.said.getvalue())
        self.assertNotIn("one", re.sub(r"[^a-z]+one[^ ]", " ", self.said.getvalue()).split(), "the log names repositories by number")
        self.assertIn(str(one), self.said.getvalue())

    def test_without_a_login_nothing_starts(self):
        commands = Commands(self.home / "work", token=lambda: "")
        with self.assertRaises(Trouble) as caught:
            commands.read("user/repos")
        self.assertEqual(caught.exception.code, "signed_out")

    def test_the_address_is_always_github(self):
        self.assertEqual(Commands(self.home).address("maker", "one"), "https://github.com/maker/one.git")
        self.assertEqual(Commands(self.home).environment()["GIT_ALLOW_PROTOCOL"], "https")

    def test_a_repository_cannot_name_its_folder(self):
        for name in ("..", "../../x", "con", "a/b", "a" * 300, "名字", "."):
            folder = store.folder_name(name, 7)
            with self.subTest(name):
                self.assertTrue(folder.endswith(".7") and len(folder) < 90 and not set(folder) & set('/\\:*?"<>|') and not folder.startswith("."))

    @unittest.skipUnless(os.name == "nt", "folder rights of Windows")
    def test_the_folder_is_closed_to_others(self):
        place = self.home / "closed"
        place.mkdir()
        subprocess.run(["icacls", str(place), "/grant", "*S-1-5-32-544:(OI)(CI)F", "*S-1-3-4:(OI)(CI)F"], capture_output=True, timeout=30, check=True)
        mock.patch.stopall()
        import importlib
        importlib.reload(sync).close_to_others(place)
        said = subprocess.run(["icacls", str(place)], capture_output=True, text=True, timeout=30).stdout
        self.assertEqual(said.count("(OI)(CI)(F)"), 2, said)
        self.assertNotIn("(I)", said)

    def test_a_made_up_library_never_uses_the_real_folder(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("BABEL_REPOSITORIES_ROOT", None)
            self.assertEqual(store.root_of(self.data), self.data / "repositories")
            self.assertEqual(store.root_of(store.data_root() / "babel" / "data"), Path(store.DEFAULT_ROOT))


class Beta(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("CREATE TABLE audit_log(id INTEGER PRIMARY KEY, action TEXT, target_id TEXT)")
        self.conn.execute("INSERT INTO audit_log(action, target_id) VALUES('user.bootstrap_admin', '1')")

    def test_the_repositories_are_for_the_owner_until_a_pull_request_changes_this(self):
        self.assertEqual(beta.FEATURES, {"repositories": "owner"})

    def test_who_sees_a_feature(self):
        def person(number, role="admin", status="active"):
            return {"id": number, "role": role, "status": status}

        for user, seen in ((None, False), (person(1), True), (person(2), False), (person(3, "member"), False), (person(1, "member"), False), (person(1, status="suspended"), False)):
            with self.subTest(user):
                self.assertEqual(beta.sees(self.conn, user, "repositories"), seen)
                self.assertEqual(beta.features_of(self.conn, user), ["repositories"] if seen else [])
        self.assertFalse(beta.sees(self.conn, person(1), "unknown"))
        with mock.patch.dict(beta.FEATURES, {"repositories": "admins"}):
            self.assertTrue(beta.sees(self.conn, person(2), "repositories"))
            self.assertFalse(beta.sees(self.conn, person(3, "member"), "repositories"))


class Starting(unittest.TestCase):
    def test_each_new_module_loads_from_the_folder_of_the_worker(self):
        for name in ("beta", "repositories", "repository_sync", "repository_lane"):
            done = subprocess.run([sys.executable, "-B", "-c", f"import {name}"], cwd=ROOT / "babel", env={**os.environ, "PYTHONPATH": ""}, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])

    def test_nobody_sees_a_database_that_is_half_made(self):
        home = Path(tempfile.mkdtemp(prefix="babel-repository-create-test-"))
        self.addCleanup(remove, home)
        connect, seen = store.connect, []

        def look(_statement):
            with contextlib.closing(sqlite3.connect(home / store.DATABASE)) as other:
                made = other.execute("SELECT count(*) FROM sqlite_master WHERE name='keeper'").fetchone()[0]
                seen.append(other.execute("SELECT count(*) FROM keeper").fetchone()[0] if made else None)

        def watched(data):
            conn = connect(data)
            conn.set_trace_callback(look)
            return conn

        with mock.patch.object(store, "connect", watched):
            store.create(home)
        self.assertEqual(set(seen), {None})
        with contextlib.closing(connect(home)) as conn:
            self.assertEqual(conn.execute("SELECT seen_at FROM keeper").fetchone()["seen_at"], 0)

    @unittest.skipUnless(os.name == "nt", "the lane runs on Windows")
    def test_the_lane_starts_its_process_again_and_ends_it(self):
        home = Path(tempfile.mkdtemp(prefix="babel-repository-lane-test-"))
        self.addCleanup(remove, home)
        import repository_lane

        keeper = home / "keeper.py"
        keeper.write_text(
            f"import sys, time\nsys.path[:0] = [{str(ROOT / 'babel')!r}, {str(ROOT)!r}]\nimport repositories as store\nfrom pathlib import Path\n"
            "data = Path(sys.argv[1])\nstore.create(data)\nconn = store.connect(data)\nruns = data / 'runs'\nruns.write_text((runs.read_text() if runs.exists() else '') + 'x')\n"
            "while True:\n    conn.execute('UPDATE keeper SET seen_at=?', (store.now_ms(),))\n    time.sleep(0.05)\n", encoding="utf-8")
        said = io.StringIO()
        for patch in (
            mock.patch.object(repository_lane, "KEEPER", keeper), mock.patch.object(repository_lane.server, "DATA_DIR", home), mock.patch.object(repository_lane, "LOOK_SECONDS", 0.05),
            mock.patch.object(repository_lane, "START_AGAIN_SECONDS", (0.05,)), mock.patch.object(sys, "stdout", said),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        lane = repository_lane.Lane()
        lane.start()

        def wait(check):
            deadline = time.monotonic() + 30
            while not check():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)

        runs = home / "runs"
        wait(lambda: runs.exists() and lane.silent_for() < 1)
        lane.last_sign -= 500
        wait(lambda: lane.silent_for() < 100)
        lane.interrupt()
        wait(lambda: runs.read_text() == "xx")
        child = lane.child
        lane.halt.set()
        lane.join(30)
        self.assertFalse(lane.is_alive())
        self.assertIsNotNone(child.poll())


if __name__ == "__main__":
    unittest.main()
