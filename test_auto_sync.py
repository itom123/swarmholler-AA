import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

LIVE = "review-implementation-20261221"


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

    def test_secret_and_forbidden_file_block_the_commit(self):
        before = self.head()
        self.write(self.live, "config.py", "token = '" + "gh" + "p_" + "a" * 36 + "'\n")
        self.assertIn("possible github-token", self.tool.sync({})[1][0])
        (self.live / "config.py").unlink()
        self.write(self.live, "prod.env", "A=1\n")
        self.assertIn("forbidden paths", self.tool.sync({})[1][0])
        self.assertEqual((self.head(), self.tip(LIVE)), (before, before))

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


if __name__ == "__main__":
    unittest.main()
