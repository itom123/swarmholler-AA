import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

LIVE = "review-implementation-20261221"
EPUB = b"PK\x03\x04\x14\0\0\0mimetypeapplication/epub+zip"


def load_tool():
    path = Path(__file__).resolve().parent / "tools" / "auto_sync.py"
    spec = importlib.util.spec_from_file_location("auto_sync_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(sys.platform == "win32", "the sync runs on the Windows workstation")
class AutoSyncTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.live = self.root / "live"
        self.other = self.root / "other"
        self.origin = self.root / "origin.git"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        self.g(self.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.g(self.root, "clone", "-q", str(self.origin), str(self.live))
        self.g(self.live, "switch", "-q", "-c", "main")
        self.write(self.live, "app.py", "one\ntwo\nthree\nfour\nfive\nsix\n")
        self.write(self.live, "old.py", "old\n")
        self.write(self.live, ".gitattributes", "* text=auto eol=lf\n")
        self.g(self.live, "add", "-A")
        self.g(self.live, "commit", "-q", "-m", "base")
        self.g(self.live, "switch", "-q", "-c", LIVE)
        self.g(self.live, "push", "-q", "origin", "main", LIVE)
        self.g(self.root, "clone", "-q", str(self.origin), str(self.other))
        self.tool = load_tool()
        self.ci = {}
        for name, value in {
            "ROOT": self.live, "ORIGIN_URL": str(self.origin), "STATE_DIR": self.root / "state",
            "BASE_ENV": self.env, "QUIET_SECONDS": 0,
        }.items():
            self.enterContext(patch.object(self.tool, name, value))
        (self.root / "state").mkdir()
        self.enterContext(patch.object(self.tool, "gh", return_value=self.tool.GITHUB_LOGIN))
        self.enterContext(patch.object(self.tool, "ci_state", side_effect=lambda sha: self.ci.get(sha, "pending")))

    def g(self, cwd, *args):
        return subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ).stdout.decode().strip()

    def write(self, base, name, text):
        (base / name).write_bytes(text.encode())

    def read(self, name):
        return (self.live / name).read_bytes().decode()

    def head(self):
        return self.g(self.live, "rev-parse", "HEAD")

    def tip(self, branch):
        return self.g(self.origin, "rev-parse", "refs/heads/" + branch)

    def merged_pr(self, name, text, ci="success"):
        self.g(self.other, "fetch", "-q", "origin")
        self.g(self.other, "checkout", "-q", "-B", "main", "origin/main")
        self.write(self.other, name, text)
        self.g(self.other, "add", "-A")
        self.g(self.other, "commit", "-q", "-m", "pr")
        self.g(self.other, "push", "-q", "origin", "main")
        sha = self.g(self.other, "rev-parse", "HEAD")
        self.ci[sha] = ci
        return sha

    def test_edits_reach_live_branch_and_main_only_after_green_ci(self):
        base = self.tip("main")
        self.write(self.live, "app.py", "changed\n")
        (self.live / "old.py").unlink()
        result, problems = self.tool.sync({})
        self.assertEqual(problems, [])
        self.assertEqual(self.tip(LIVE), self.head())
        self.assertEqual(self.tip("main"), base)
        self.ci[self.head()] = "failure"
        result, problems = self.tool.sync({})
        self.assertIn("CI failed", problems[0])
        self.assertEqual(self.tip("main"), base)
        self.ci[self.head()] = "success"
        result, problems = self.tool.sync({})
        self.assertIn("Promoted", result)
        self.assertEqual(self.tip("main"), self.head())
        self.assertEqual(self.tool.sync({}), ("Current", []))

    def test_green_ancestor_is_promoted_while_newer_commit_is_pending(self):
        self.write(self.live, "app.py", "first\n")
        self.tool.sync({})
        first = self.head()
        self.write(self.live, "app.py", "second\n")
        self.ci[first] = "success"
        self.tool.sync({})
        self.assertNotEqual(self.head(), first)
        self.assertEqual(self.tip("main"), first)

    def test_missing_ci_result_is_reported_after_the_deadline(self):
        self.write(self.live, "app.py", "changed\n")
        self.assertEqual(self.tool.sync({})[1], [])
        with patch.object(self.tool, "CI_OVERDUE_SECONDS", -5):
            self.assertIn("no CI result", self.tool.sync({})[1][0])

    def test_merged_pr_fast_forwards_live(self):
        sha = self.merged_pr("fix.py", "fixed\n")
        result, problems = self.tool.sync({})
        self.assertEqual((self.head(), problems), (sha, []))
        self.assertEqual(self.read("fix.py"), "fixed\n")
        self.assertEqual(self.tip(LIVE), sha)

    def test_merged_pr_waits_for_green_main(self):
        before = self.head()
        self.merged_pr("fix.py", "fixed\n", ci="pending")
        result, problems = self.tool.sync({})
        self.assertIn("WAITING", result)
        self.assertEqual((self.head(), problems), (before, []))
        with patch.object(self.tool, "CI_OVERDUE_SECONDS", -5):
            self.assertIn("no CI result yet", self.tool.sync({})[1][0])

    def test_merged_pr_combines_with_newer_live_edit(self):
        sha = self.merged_pr("app.py", "ONE\ntwo\nthree\nfour\nfive\nsix\n")
        self.write(self.live, "app.py", "one\ntwo\nthree\nfour\nfive\nSIX\n")
        result, problems = self.tool.sync({})
        self.assertEqual(problems, [])
        self.assertEqual(self.read("app.py"), "ONE\ntwo\nthree\nfour\nfive\nSIX\n")
        self.assertTrue(self.tool.is_ancestor(sha, self.head()))
        self.assertEqual(self.g(self.live, "status", "--porcelain"), "")
        self.assertEqual(self.tip("main"), sha)
        self.ci[self.head()] = "success"
        self.tool.sync({})
        self.assertEqual(self.tip("main"), self.head())

    def test_conflict_keeps_live_file_and_both_histories(self):
        sha = self.merged_pr("app.py", "theirs\n")
        self.write(self.live, "app.py", "mine\n")
        result, problems = self.tool.sync({})
        self.assertIn("conflicts with live edits in app.py", problems[0])
        self.assertEqual(self.read("app.py"), "mine\n")
        self.assertEqual(self.tip("main"), sha)
        self.assertEqual(self.tip(LIVE), self.head())

    def test_uncommitted_overlapping_edit_is_never_overwritten(self):
        before = self.head()
        self.merged_pr("app.py", "theirs\n")
        self.write(self.live, "app.py", "half finished\n")
        with patch.object(self.tool, "checkpoint", side_effect=self.tool.Pause("editing")):
            result, problems = self.tool.sync({})
        self.assertIn("waits for uncommitted live edits", result)
        self.assertEqual(self.read("app.py"), "half finished\n")
        self.assertEqual((self.head(), problems), (before, []))

    def test_file_changing_between_scans_is_not_committed(self):
        before = self.head()
        self.write(self.live, "app.py", "draft 1\n")
        with patch.object(self.tool.time, "sleep", side_effect=lambda _s: self.write(self.live, "app.py", "draft 2\n")):
            result, problems = self.tool.sync({})
        self.assertIn("still being edited", result)
        self.assertEqual(self.head(), before)

    def test_refused_new_files_are_left_out_and_the_rest_goes_on(self):
        sha = self.merged_pr("fix.py", "fixed\n")
        self.write(self.live, "app.py", "changed\n")
        self.write(self.live, "config.py", "token = '" + "gh" + "p_" + "a" * 36 + "'\n")
        self.write(self.live, "prod.env", "A=1\n")
        (self.live / "0a1b2c3d").write_bytes(EPUB)
        result, problems = self.tool.sync({})
        self.assertEqual(problems, ["left out, move or delete it: " + text for text in (
            "0a1b2c3d (binary content that is not an image or font)", "config.py (possible github-token)",
            "prod.env (environment/secret file)")])
        self.assertIn("Committed", result)
        self.assertTrue(self.tool.is_ancestor(sha, self.head()))
        self.assertEqual(self.tip(LIVE), self.head())
        self.assertEqual(self.g(self.live, "status", "--porcelain"), "?? 0a1b2c3d\n?? config.py\n?? prod.env")
        self.assertEqual((self.live / "0a1b2c3d").read_bytes(), EPUB)
        self.assertEqual(self.g(self.origin, "show", LIVE + ":app.py"), "changed")
        before = self.head()
        self.assertEqual(self.tool.sync({})[1], problems)
        self.assertEqual(self.head(), before)

    def test_secret_in_a_tracked_file_stops_the_commit(self):
        before = self.head()
        self.write(self.live, "app.py", "token = '" + "gh" + "p_" + "a" * 36 + "'\n")
        self.write(self.live, "new.py", "x\n")
        self.assertIn("tracked file: app.py (possible github-token)", self.tool.sync({})[1][0])
        self.assertEqual((self.head(), self.tip(LIVE)), (before, before))

    def test_books_are_never_committed(self):
        before = self.head()
        (self.live / "novel.EPUB").write_bytes(EPUB)
        self.assertIn("novel.EPUB (book or archive file)", self.tool.sync({})[1][0])
        (self.live / "novel.EPUB").rename(self.live / "0a1b2c3d")
        self.assertIn("0a1b2c3d (binary content that is not an image or font)", self.tool.sync({})[1][0])
        self.assertEqual((self.head(), self.tip(LIVE)), (before, before))

    def test_each_problem_is_reported_once_even_while_another_stays(self):
        counts, due = {}, []
        for problems in (["old"], ["old"], ["old"], ["old", "new"], ["old", "new"], ["old", "new"], ["old"]):
            counts, now = self.tool.count_problems(counts, problems)
            due.append(now)
        self.assertEqual(due, [[], [], ["old"], [], [], ["new"], []])
        self.assertEqual(self.tool.count_problems(None, []), ({}, []))

    def test_images_and_code_about_books_are_committed(self):
        (self.live / "site-icons").mkdir()
        (self.live / "site-icons" / "cover.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0")
        (self.live / "src").mkdir()
        (self.live / "src" / "vault").mkdir()
        self.write(self.live, "src/vault/reader.py", "SIGNATURE = b'%PDF-'\n")
        self.assertEqual(self.tool.sync({})[1], [])
        self.assertIn("src/vault/reader.py", self.g(self.live, "ls-files"))

    def test_deleting_a_tracked_book_is_allowed(self):
        self.write(self.live, "old.lit", "ITOLITLS")
        self.g(self.live, "add", "-A")
        self.g(self.live, "commit", "-q", "-m", "book")
        (self.live / "old.lit").unlink()
        self.assertEqual(self.tool.sync({})[1], [])
        self.assertNotIn("old.lit", self.g(self.live, "ls-files"))

    def test_unknown_remote_live_commit_is_backed_up(self):
        self.g(self.other, "checkout", "-q", "-B", "x", "origin/" + LIVE)
        self.write(self.other, "stray.py", "stray\n")
        self.g(self.other, "add", "-A")
        self.g(self.other, "commit", "-q", "-m", "stray")
        self.g(self.other, "push", "-q", "origin", "x:" + LIVE)
        stray = self.g(self.other, "rev-parse", "HEAD")
        result, _ = self.tool.sync({})
        self.assertIn("preserved at refs/heads/autosync-backup/", result)
        self.assertEqual(self.tip(LIVE), self.head())
        self.assertIn(stray, self.g(self.origin, "for-each-ref", "--format=%(objectname)", "refs/heads/autosync-backup"))

    def test_check_range_reports_forbidden_and_secret(self):
        base = self.head()
        self.write(self.live, "ok.py", "fine\n")
        self.g(self.live, "add", "-A")
        self.g(self.live, "commit", "-q", "-m", "ok")
        self.assertEqual(self.tool.check_range(base, "HEAD"), 0)
        self.write(self.live, "leak.py", "k = '" + "AKIA" + "A" * 16 + "'\n")
        self.write(self.live, "x.db", "data\n")
        self.g(self.live, "add", "-A")
        self.g(self.live, "commit", "-q", "-m", "bad")
        self.assertEqual(self.tool.check_range(base, "HEAD"), 1)

    def test_check_range_reports_renamed_book(self):
        base = self.head()
        (self.live / "readme").write_bytes(b"AT&TFORM\0\0\0\0DJVU")
        self.g(self.live, "add", "-A")
        self.g(self.live, "commit", "-q", "-m", "book")
        self.assertEqual(self.tool.check_range(base, "HEAD"), 1)


class BookRuleTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def test_book_names_and_folders_are_refused(self):
        for name in ("a.pdf", "docs/B.EPUB", "x.azw3", "x.fb2.zip", "x.djvu", "x.lit", "vault/chapter.txt", "Books/a.html"):
            self.assertTrue(self.tool.forbidden_reason(name), name)
        for name in ("src/vault/reader.py", "live-ui/src/library/a.tsx", "ebook_convert.py", "site-icons/cover.png", "vault"):
            self.assertIsNone(self.tool.forbidden_reason(name), name)

    def test_what_an_agent_left_in_the_main_folder_is_refused(self):
        for name in ("out.txt", "search-results.html", "Page.PNG", "table.csv"):
            self.assertTrue(self.tool.forbidden_reason(name), name)
        for name in ("index.html", "requirements.txt", "source.json", "README.md", "docs/notes.txt"):
            self.assertIsNone(self.tool.forbidden_reason(name), name)

    def test_temporary_scratch_files_are_refused(self):
        for name in (".old_snap_hash_tmp.json", "fallback_tmp.json", "data.tmp.json", ".cache.json", "dir/_tmp.json"):
            self.assertTrue(self.tool.forbidden_reason(name), name)
        for name in ("source.json", "upstreams.lock.json", "arxiv_source.json", "zlib3_source.json", "tmp_report.py", "sync_tmp.py"):
            self.assertIsNone(self.tool.forbidden_reason(name), name)

    def test_book_content_is_refused_under_any_name(self):
        for data in (
            EPUB, b"%PDF-1.7\n", b"\xef\xbb\xbf\n%PDF-1.7\n", b"{\\rtf1 text}", b"<?xml version='1.0'?>\n<FictionBook>",
            b"Title" + b"\0" * 55 + b"BOOKMOBI", b"AT&TFORM\0\0\0\0DJVU", b"ITOLITLS\1\0", b"PAR1\0\0",
        ):
            self.assertTrue(self.tool.content_reason(data), data[:20])
        for data in (
            b"", b"plain text\n", b"SIGNATURE = b'%PDF-'\n", b"\x89PNG\r\n\x1a\n\0", b"\xff\xd8\xff\xe0\0",
            b"RIFF\0\0\0\0WEBPVP8 ", b"wOF2\0",
        ):
            self.assertIsNone(self.tool.content_reason(data), data[:20])


class LoginTests(unittest.TestCase):
    def tool_with(self, **values):
        self.enterContext(patch.dict(os.environ, values))
        tool = load_tool()
        self.enterContext(patch.object(tool, "log"))
        return tool

    def test_the_stored_login_reaches_git_and_gh_but_not_other_programs(self):
        tool = self.tool_with(SWARMHOLLER_GH_TOKEN="made-up-login", GH_TOKEN="other")
        self.assertTrue({"SWARMHOLLER_GH_TOKEN", "GH_TOKEN"}.isdisjoint(tool.BASE_ENV))
        code = "import os; print(os.environ.get('GH_TOKEN'), 'SWARMHOLLER_GH_TOKEN' in os.environ)"
        self.assertEqual(tool.run([sys.executable, "-c", code]).stdout.decode().split(), ["made-up-login", "False"])

    @unittest.skipUnless(sys.platform == "win32", "needs Windows")
    def test_the_login_is_read_from_the_user_settings_when_the_task_has_no_variable(self):
        import winreg
        tool = self.tool_with(SWARMHOLLER_GH_TOKEN="")
        with patch.object(winreg, "QueryValueEx", return_value=("made-up-login", 1)):
            self.assertEqual(tool.login_env(), {"GH_TOKEN": "made-up-login"})
        with patch.object(winreg, "QueryValueEx", side_effect=FileNotFoundError):
            self.assertEqual(tool.login_env(), {})

    def test_the_login_check_needs_the_stored_login_the_right_account_and_push_access(self):
        tool = self.tool_with()
        good = {"login_env": {"GH_TOKEN": "x"}, "gh": tool.GITHUB_LOGIN, "git": ""}
        for change, expected in (({}, 0), ({"login_env": {}}, 1), ({"gh": "someone-else"}, 1), ({"git": RuntimeError("denied")}, 1)):
            with self.subTest(change), patch.object(tool.shutil, "which", return_value="x"):
                values = {**good, **change}
                fakes = {k: patch.object(tool, k, side_effect=v if isinstance(v, Exception) else None, return_value=v) for k, v in values.items()}
                with fakes["login_env"], fakes["gh"], fakes["git"]:
                    self.assertEqual(tool.main(["--check-login"]), expected)


class RepositoryContentTests(unittest.TestCase):
    def test_no_tracked_file_is_a_book_or_private(self):
        root = Path(__file__).resolve().parent
        if not (root / ".git").exists():
            self.skipTest("needs a git checkout")
        tool = load_tool()
        raw = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
        names = [n for n in raw.decode().split("\0") if n and (root / n).is_file()]
        self.assertGreater(len(names), 100)
        problems = {n: tool.forbidden_reason(n) or tool.content_reason((root / n).read_bytes()) for n in names}
        self.assertEqual({n: reason for n, reason in problems.items() if reason}, {})


if __name__ == "__main__":
    unittest.main()
