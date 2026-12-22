import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def load_tool():
    path = Path(__file__).resolve().parent / "tools" / "issues.py"
    spec = importlib.util.spec_from_file_location("issues_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def issue(number=7, author="itom123", labels=("agent-fix",)):
    return {
        "number": number, "title": "Search fails", "body": "It fails on empty input.",
        "author": {"login": author}, "labels": [{"name": name} for name in labels],
    }


def pull(**changes):
    row = {
        "number": 9, "headRefName": "agent/issue-7", "headRefOid": "a" * 40, "author": {"login": "itom123"},
        "labels": [], "isCrossRepository": False, "mergeable": "MERGEABLE", "autoMergeRequest": {"x": 1},
    }
    return {**row, **changes}


class IssueRules(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def test_only_queued_issues_from_the_owner_are_eligible(self):
        self.assertTrue(self.tool.eligible(issue()))
        self.assertFalse(self.tool.eligible(issue(author="stranger")))
        self.assertFalse(self.tool.eligible(issue(labels=("bug",))))
        self.assertFalse(self.tool.eligible(issue(labels=("agent-fix", "needs-owner"))))

    def test_only_own_branches_are_treated_as_agent_pulls(self):
        self.assertTrue(self.tool.agent_pr(pull()))
        self.assertFalse(self.tool.agent_pr(pull(isCrossRepository=True)))
        self.assertFalse(self.tool.agent_pr(pull(author={"login": "stranger"})))
        self.assertFalse(self.tool.agent_pr(pull(headRefName="feature")))
        self.assertFalse(self.tool.agent_pr(pull(labels=[{"name": "needs-owner"}])))

    def test_next_step(self):
        step = self.tool.next_step
        self.assertEqual(step(pull(), "pending", 1), "wait")
        self.assertEqual(step(pull(), "success", 1), "wait")
        self.assertEqual(step(pull(autoMergeRequest=None), "success", 1), "merge")
        self.assertEqual(step(pull(), "failure", 2), "repair")
        self.assertEqual(step(pull(), "failure", 3), "hold")
        self.assertEqual(step(pull(mergeable="CONFLICTING"), "success", 1), "rebuild")

    def test_private_text_is_refused_before_anything_is_sent(self):
        address = "someone" + "@" + "example.org"
        for text in (address, "host 100.67.1.2 is down", "gh" + "p_" + "b" * 36):
            with patch.object(self.tool, "gh") as gh, self.assertRaises(SystemExit):
                self.tool.new_issue("Broken", "This is a long enough body: " + text, "bug", True)
            gh.assert_not_called()
        self.assertEqual(self.tool.private_data("127.0.0.1:8743 and 192.0.2.10, version 1.2.3"), [])

    def test_duplicate_title_is_not_filed_twice(self):
        rows = json.dumps([{"number": 3, "title": "Search  Fails", "url": "https://example.invalid/3"}])
        with patch.object(self.tool, "gh", return_value=rows) as gh:
            result = self.tool.new_issue("search fails", "A long enough description.", "bug", True)
        self.assertEqual((result, gh.call_count), ("Already open: https://example.invalid/3", 1))

    def test_worker_is_woken_only_once_the_issue_is_listed(self):
        replies = iter([[], [], [{"number": 5}]])
        with (
            patch.object(self.tool, "queued_issues", side_effect=lambda: next(replies)) as listed,
            patch.object(self.tool.time, "sleep") as sleep,
        ):
            self.tool.wait_until_queued(5)
        self.assertEqual((listed.call_count, sleep.call_count), (3, 2))

    def test_automation_and_served_pages_are_owner_only(self):
        paths = [
            ".github/workflows/ci.yml", ".claude/agents/x.md", "tools/issues.py", "index.html", "sg_worker.py",
            "babel/frontend/package.json", "babel/frontend/dist-live/index.html", "ops/windows/a.ps1",
        ]
        self.assertEqual(self.tool.owner_only(paths), paths)
        self.assertEqual(self.tool.owner_only(["webapp.py", "test_webapp.py", "babel/frontend/src/App.tsx"]), [])


@unittest.skipUnless(sys.platform == "win32", "the worker runs on the Windows workstation")
class WorkerFlow(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.origin = root / "origin.git"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        seed = root / "seed"
        self.g(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.g(root, "clone", "-q", str(self.origin), str(seed))
        self.g(seed, "switch", "-q", "-c", "main")
        (seed / "app.py").write_bytes(b"old\n")
        self.g(seed, "add", "-A")
        self.g(seed, "commit", "-q", "-m", "base")
        self.g(seed, "push", "-q", "origin", "main")
        self.calls = []
        self.edits = {}
        self.pulls = []
        self.ci = "pending"
        work = root / "agent"
        work.mkdir()
        for name, value in {"WORK_DIR": work, "CLONE": work / "repo", "STATE_PATH": work / "state.json"}.items():
            self.enterContext(patch.object(self.tool, name, value))
        self.enterContext(patch.object(self.tool.base, "ORIGIN_URL", str(self.origin)))
        self.enterContext(patch.object(self.tool.base, "BASE_ENV", self.env))
        self.enterContext(patch.object(self.tool.base, "ci_state", side_effect=lambda _sha: self.ci))
        self.enterContext(patch.object(self.tool, "gh", side_effect=self.gh))
        self.enterContext(patch.object(self.tool, "run_agent", side_effect=self.agent))

    def g(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()

    def gh(self, *args, stdin=None, timeout=60):
        self.calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps([issue()])
        if args[:2] == ("issue", "view"):
            return json.dumps(issue())
        if args[:2] == ("pr", "list"):
            return json.dumps([] if "--head" in args else self.pulls)
        if args[:2] == ("pr", "create"):
            return "https://example.invalid/pull/9"
        return "[]"

    def agent(self, _prompt):
        for name, text in self.edits.items():
            path = self.tool.CLONE / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        return "Fixed the empty input.", 0.1

    def called(self, *start):
        return [call for call in self.calls if call[:len(start)] == start]

    def branches(self):
        return self.g(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def test_fix_opens_a_pull_request_with_auto_merge(self):
        self.edits = {"app.py": "new\n"}
        line, notice = self.tool.tick()
        self.assertIn("merges when CI is green", line)
        self.assertIsNone(notice)
        self.assertEqual(self.g(self.origin, "show", "agent/issue-7:app.py"), "new")
        self.assertIn("--auto", self.called("pr", "merge")[0])

    def test_owner_only_change_is_never_auto_merged(self):
        self.edits = {".github/workflows/ci.yml": "x\n"}
        _, notice = self.tool.tick()
        self.assertIn("needs you", notice["title"])
        self.assertEqual(self.called("pr", "merge"), [])

    def test_secret_or_empty_change_is_not_pushed(self):
        self.edits = {"app.py": "k = '" + "AKIA" + "B" * 16 + "'\n"}
        self.assertIn("safety check", self.tool.tick()[0])
        self.edits = {}
        self.assertIn("no change", self.tool.tick()[0])
        self.assertEqual(self.branches(), ["main"])

    def test_red_ci_is_repaired_then_held(self):
        self.edits = {"app.py": "new\n"}
        self.tool.tick()
        self.pulls = [pull()]
        self.assertIn("waiting for CI", self.tool.tick()[0])
        self.ci = "failure"
        for number in (2, 3):
            self.edits = {"app.py": "attempt %d\n" % number}
            self.assertIn("repair round %d" % number, self.tool.tick()[0])
        self.assertEqual(self.g(self.origin, "show", "agent/issue-7:app.py"), "attempt 3")
        line, notice = self.tool.tick()
        self.assertIn("stopped after 3 rounds", line)
        self.assertEqual(notice["key"], "pr-9")


if __name__ == "__main__":
    unittest.main()
