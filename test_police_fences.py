import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from police import claude, gate, ledger, repair, workbench


HAS_FENCES = bool(shutil.which("node")) and not subprocess.run([shutil.which("node"), "--permission", "--test-reporter=tap", "-e", "0"], capture_output=True).returncode


class FenceTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.home = Path(place.name)
        patch = mock.patch.object(ledger, "HOME", self.home / "police")
        patch.start()
        self.addCleanup(patch.stop)

    def repository(self):
        repo = self.home / "repo"
        (repo / "babel" / "reader").mkdir(parents=True)
        (repo / "docs").mkdir()
        (repo / "babel" / "reader" / "flow.js").write_text('export const value = "old";\n', encoding="utf-8")
        (repo / "test_reader_flow.mjs").write_text('import assert from "node:assert/strict";\nimport test from "node:test";\nimport { value } from "./babel/reader/flow.js";\ntest("flow", () => assert.equal(value, "old"));\n', encoding="utf-8")
        (repo / "docs" / "TRANSLATION.md").write_text("translation\n", encoding="utf-8")
        self.git(repo, "init", "-q")
        self.git(repo, "config", "user.email", "test@example.invalid")
        self.git(repo, "config", "user.name", "Made Up Tester")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "base")
        return repo, self.git(repo, "rev-parse", "HEAD")

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()

    def case(self):
        return {"id": "made-up-case", "state": ledger.OPEN, "kind": ["overlap", "typed"], "reader": "old", "opened": ledger.stamp(), "tries": 0, "tried": "", "cost": 0.0, "pull": 0, "pages": [{"item": "item", "sha256": "ab" * 32, "page": 1, "to": "fr", "layout": "place", "shape": "desk", "harm": 3, "shot": "page.jpg", "why": "made-up"}], "history": []}

    def test_a_short_book_line_is_refused_by_the_gate(self):
        repo, base = self.repository()
        path = repo / "babel" / "reader" / "flow.js"
        path.write_text("violet lanterns cross the quiet estuary\n", encoding="utf-8")
        (repo / "test_reader_flow.mjs").write_text("test('violet lanterns cross the quiet estuary', () => {});\n", encoding="utf-8")
        case = {"pages": [{"sha256": "ab" * 32, "shot": "page.jpg"}]}
        with mock.patch.object(gate, "secrets", return_value=["text: violet lanterns cross the quiet estuary"]), mock.patch.object(gate, "tests"), mock.patch.object(gate, "healed", return_value=[0]), mock.patch.object(gate, "no_book_worse", return_value=0):
            with self.assertRaisesRegex(gate.Refused, "book text"):
                gate.check(repo, repo, base, case, self.home / "proofs")

    def test_reader_and_new_test_are_the_only_allowed_files(self):
        repo, base = self.repository()
        (repo / "babel" / "reader" / "flow.js").write_text('export const value = "old";\nexport const newValue = "new";\n', encoding="utf-8")
        (repo / "test_reader_new.mjs").write_text('import assert from "node:assert/strict";\nimport test from "node:test";\nimport { newValue } from "./babel/reader/flow.js";\ntest("new value", () => assert.equal(newValue, "new"));\n', encoding="utf-8")
        self.assertEqual(gate.files(repo, base), ["babel/reader/flow.js", "test_reader_new.mjs"])

    def test_a_change_without_the_reader_is_refused(self):
        repo, base = self.repository()
        (repo / "test_reader_flow.mjs").write_text("changed\n", encoding="utf-8")
        with self.assertRaisesRegex(gate.Refused, "reader itself"):
            gate.files(repo, base)

    def test_a_change_without_a_new_test_is_refused(self):
        repo, base = self.repository()
        (repo / "babel" / "reader" / "flow.js").write_text('export const value = "new";\n', encoding="utf-8")
        with self.assertRaisesRegex(gate.Refused, "new rule"):
            gate.files(repo, base)

    @unittest.skipUnless(HAS_FENCES, "this Node has no permissions")
    def test_the_new_test_fails_with_the_old_reader_and_old_tests_pass(self):
        repo, base = self.repository()
        (repo / "babel" / "reader" / "flow.js").write_text('export const value = "old";\nexport const newValue = "new";\n', encoding="utf-8")
        (repo / "test_reader_new.mjs").write_text('import assert from "node:assert/strict";\nimport test from "node:test";\nimport { newValue } from "./babel/reader/flow.js";\ntest("new value", () => assert.equal(newValue, "new"));\n', encoding="utf-8")
        gate.tests(repo, base, gate.files(repo, base))

    def test_the_workbench_rejects_a_change_outside_the_reader(self):
        repo, base = self.repository()
        (repo / "README.md").write_text("made-up\n", encoding="utf-8")
        bench = workbench.Workbench(repo, base, [], self.home / "work")
        answer = bench.call("run_tests", {})[0]["text"]
        self.assertIn("not allowed", answer)

    def mend_with(self, verdict, whole=True, sent=None):
        repo, base = self.repository()
        case = self.case()
        ledger.save(case)
        pushed = mock.Mock(side_effect=sent)

        def answer(*args, **kwargs):
            (repo / "babel" / "reader" / "flow.js").write_text('export const value = "new";\n', encoding="utf-8")
            return claude.Answer("made-up", 0.1, 0.1, whole)

        gate_patch = mock.patch.object(repair.gate, "check", side_effect=verdict) if isinstance(verdict, BaseException) else mock.patch.object(repair.gate, "check", return_value=verdict)
        patches = (
            mock.patch.object(repair, "workshop", return_value=repo),
            mock.patch.object(repair, "fresh", return_value=base),
            mock.patch.object(repair, "photograph", return_value=case["pages"]),
            mock.patch.object(repair.claude, "ask", side_effect=answer),
            gate_patch,
            mock.patch.object(repair, "put_out", pushed),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return repair.mend(case), pushed

    def test_a_gate_refusal_never_pushes(self):
        result, pushed = self.mend_with(gate.Refused("made-up refusal"))
        self.assertEqual(result["pull"], 0)
        pushed.assert_not_called()

    def test_an_incomplete_answer_is_still_checked_by_gate(self):
        result, pushed = self.mend_with({"healed": [0], "moved": 0, "files": ["babel/reader/flow.js"]}, False)
        self.assertTrue(result["passed"])
        self.assertEqual(result["cost"], 0.1)
        pushed.assert_called_once()

    def test_a_repair_that_was_not_sent_goes_out_later_without_a_new_agent(self):
        passed = {"healed": [0], "moved": 0, "files": ["babel/reader/flow.js"]}
        with self.assertRaises(claude.Away):
            self.mend_with(passed, sent=claude.Away("no way out"))
        repo = self.home / "repo"
        self.git(repo, "checkout", "--force", "--quiet", ".")
        repair.claude.ask.reset_mock()
        repair.put_out.side_effect = None
        repair.put_out.return_value = 7
        result = repair.mend(self.case())
        self.assertEqual((result["pull"], result["cost"], result["passed"]), (7, 0.0, True))
        repair.claude.ask.assert_not_called()
        self.assertIn("new", (repo / "babel" / "reader" / "flow.js").read_text("utf-8"))
        self.assertFalse(list((self.home / "police" / "work").glob("*.patch")))

    def test_an_agent_that_is_too_late_counts_with_its_whole_budget(self):
        with mock.patch.object(repair.claude, "ask", side_effect=claude.Late("late")), mock.patch.object(repair, "set_up"), self.assertRaises(claude.Late):
            repair.ask(self.case(), "", self.home, "base", self.home)
        self.assertEqual(ledger.spent(ledger.today(), "agent"), repair.BUDGET)

    def test_a_repair_reaches_the_other_side_with_a_name(self):
        repo, _ = self.repository()
        self.git(repo, "branch", "-M", "main")
        far = self.home / "far.git"
        subprocess.run(["git", "clone", "--quiet", "--bare", str(repo), str(far)], check=True, capture_output=True)
        tool = mock.Mock(REPO="made/up", base=repair.issue_tool().base)
        tool.gh.side_effect = lambda *args, **_: "[]" if args[1] == "list" else "https://github.com/made/up/pull/4"
        with mock.patch.object(repair, "ROOT", repo), mock.patch.object(repair, "address", return_value=str(far)), mock.patch.object(repair, "issue_tool", return_value=tool), mock.patch.object(repair, "rules_say_no", return_value=""):
            clone = repair.workshop()
            base = repair.fresh(clone, "police/a-case", "origin/main")
            (clone / "babel" / "reader" / "flow.js").write_text('export const value = "new";\n', encoding="utf-8")
            self.assertEqual(repair.put_out(clone, base, "police/a-case", self.case(), {"healed": [0], "moved": 0, "files": ["babel/reader/flow.js"]}), 4)
        self.assertEqual(self.git(far, "log", "-1", "--format=%an", "police/a-case"), "Made Up Tester")
        self.assertEqual(self.git(far, "for-each-ref", "--format=%(refname:short)", "refs/heads").split(), ["main", "police/a-case"])
        tool.set_to_merge.assert_called_once_with(4, "police/a-case", self.git(far, "rev-parse", "police/a-case"))

    def test_stop_never_pushes(self):
        (self.home / "police").mkdir(parents=True, exist_ok=True)
        (self.home / "police" / "STOP").write_text("stop\n", encoding="utf-8")
        result, pushed = self.mend_with(None)
        self.assertEqual(result["why"], "stopped")
        pushed.assert_not_called()

    def test_repository_rules_refusal_never_pushes(self):
        repo, base = self.repository()
        calls = []
        with mock.patch.object(repair, "git", side_effect=lambda folder, *args, **kwargs: calls.append(args) or ""), mock.patch.object(repair, "rules_say_no", return_value="made-up rule"):
            with self.assertRaises(claude.Away):
                repair.put_out(repo, base, "police/case", {"kind": ["overlap", "typed"], "pages": []}, {"healed": [], "moved": 0, "files": ["babel/reader/flow.js"]})
        self.assertFalse(any(args and args[0] == "push" for args in calls))

    def test_commit_and_pull_request_keep_required_attribution(self):
        repo, base = self.repository()
        calls = []
        tool = mock.Mock()
        tool.REPO = "made/up"
        tool.gh.side_effect = lambda *args, **kwargs: calls.append((args, kwargs)) or ("[]" if args[1] == "list" else "https://github.com/made/up/pull/4")
        tool.set_to_merge.return_value = None
        with mock.patch.object(repair, "issue_tool", return_value=tool), mock.patch.object(repair, "rules_say_no", return_value=""), mock.patch.object(repair, "git", side_effect=lambda folder, *args, **kwargs: calls.append((args, kwargs)) or ("4" if args[0] == "rev-parse" else "")):
            repair.put_out(repo, base, "police/case", {"kind": ["overlap", "typed"], "pages": []}, {"healed": [], "moved": 0, "files": ["babel/reader/flow.js"]})
        text = "\n".join(str(item) for item in calls)
        self.assertIn("Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>", text)
        self.assertIn("Generated with [Claude Code](https://claude.com/claude-code)", text)

    @unittest.skipUnless(HAS_FENCES, "this Node has no permissions")
    def test_a_changed_test_cannot_hide_that_the_old_one_fails(self):
        repo, base = self.repository()
        (repo / "babel" / "reader" / "flow.js").write_text('export const value = "new";\n', encoding="utf-8")
        test = repo / "test_reader_flow.mjs"
        test.write_text(test.read_text("utf-8").replace('"old"', '"new"'), encoding="utf-8")
        with self.assertRaisesRegex(gate.Refused, "Tests that were there before"):
            gate.tests(repo, base, gate.files(repo, base))

    def test_repair_work_never_writes_the_live_tree(self):
        repo, base = self.repository()
        live = self.home / "live"
        (live / "babel" / "reader").mkdir(parents=True)
        marker = live / "babel" / "reader" / "live.js"
        marker.write_text("live\n", encoding="utf-8")
        case = self.case()
        ledger.save(case)

        def answer(*args, **kwargs):
            (repo / "babel" / "reader" / "flow.js").write_text('export const value = "new";\n', encoding="utf-8")
            return claude.Answer("made-up", 0.1, 0.1, True)

        with mock.patch.object(repair, "workshop", return_value=repo), mock.patch.object(repair, "fresh", return_value=base), mock.patch.object(repair, "photograph", return_value=case["pages"]), mock.patch.object(repair.claude, "ask", side_effect=answer), mock.patch.object(repair.gate, "check", return_value={"healed": [0], "moved": 0, "files": ["babel/reader/flow.js"]}), mock.patch.object(repair, "put_out", return_value=4):
            repair.mend(case)
        self.assertEqual(marker.read_text("utf-8"), "live\n")


if __name__ == "__main__":
    unittest.main()
