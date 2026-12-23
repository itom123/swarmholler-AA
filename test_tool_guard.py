import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
import tool_guard

TOOL = '''
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_service
home = Path(sys.argv[sys.argv.index("--home") + 1])
kind = "check" if "--dry-run" in sys.argv else "run"
calls = home / "calls.txt"
before = calls.read_text().split("\\n") if calls.exists() else []
with calls.open("a") as stream:
    stream.write("%(name)s " + kind + "\\n")
if (home / "offline").exists():
    raise SystemExit(1)
%(body)s
if kind == "run":
    state = json.loads((home / "state.json").read_text())
    state["checkedUTC"] = time.strftime("%%Y-%%m-%%dT%%H:%%M:%%SZ", time.gmtime())
    (home / "state.json").write_text(json.dumps(state))
'''
CRASHES = "raise RuntimeError('made-up private text')"
CRASHES_FOR_REAL = "if kind == 'run':\n    raise RuntimeError('made-up private text')"
DOES_NOTHING = "raise SystemExit(0)"
LAUNCHER = (ROOT / "tools" / "launch_service.py").read_text(encoding="utf-8")


@unittest.skipUnless(sys.platform == "win32", "the tool runs on the Windows workstation")
class ToolGuardTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        (self.home / "live").mkdir()
        self.write("tools", "one")
        self.json("config.json", {"live": str(self.home / "live"), "toolCommit": "1" * 40, "installer": tool_guard.installer_id(self.home / "none")})
        self.json("state.json", {"mode": "on"})
        self.alerts = []
        self.enterContext(patch.object(tool_guard.base, "ROOT", self.home))
        self.enterContext(patch.object(tool_guard.base, "alert", side_effect=lambda key, text: self.alerts.append(text)))
        self.enterContext(patch.object(tool_guard.base, "is_ancestor", side_effect=lambda older, newer: older <= newer))

    def json(self, name, value=None):
        path = self.home / name
        if value is None:
            return tool_guard.launcher.read_json(path)
        path.write_text(json.dumps(value), encoding="utf-8")

    def launcher(self):
        return (self.home / "tools/launch_service.py").read_text(encoding="utf-8")

    def write(self, folder, name, body="", launcher=LAUNCHER):
        target = self.home / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / "go_live.py").write_text(TOOL % {"name": name, "body": body}, encoding="utf-8")
        (target / "launch_service.py").write_text(launcher, encoding="utf-8")

    def live(self, number, name, body="", **options):
        commit = str(number) * 40
        self.write("releases/%s/tools" % commit, name, body, **options)
        self.json("pin.json", {"commit": commit})
        self.json("state.json", {**self.json("state.json"), "verified": commit})
        return commit

    def turn(self, steps=("propose", "run", "update_launcher", "tell_installer")):
        calls = self.home / "calls.txt"
        calls.unlink(missing_ok=True)
        guard = tool_guard.Guard(self.home)
        for step in steps:
            getattr(guard, step)()
            guard.save()
        return calls.read_text().split("\n")[:-1] if calls.exists() else []

    def test_a_new_version_is_checked_tried_once_and_then_used(self):
        self.assertEqual(self.turn(), ["one run"])
        self.live(2, "two")
        self.assertEqual([self.turn(), self.turn()], [["two check", "two run"], ["two run"]])
        self.assertEqual((self.json("tool.json")["result"], self.alerts), ("The go-live tool from 2222222 is in use", []))
        self.live(3, "three")
        self.turn()
        self.live(4, "four")
        self.assertEqual(self.turn(), ["four check", "four run"])
        self.assertEqual(len(list((self.home / "versions").iterdir())), 2)

    def test_a_version_that_does_not_start_is_never_used(self):
        self.live(2, "two", CRASHES)
        self.assertEqual(self.turn(), ["two check", "one check", "two check", "one run"])
        self.assertEqual(self.turn(), ["one run"])
        issue = self.json("state.json")["issue"]
        self.assertEqual((issue["title"], len(self.alerts)), ("The new go-live tool does not work", 1))
        self.assertIn("2" * 40, issue["body"])
        self.assertNotRegex(issue["body"], "made-up|%s" % self.home.name)
        self.live(3, "three")
        self.assertEqual(self.turn(), ["three check", "three run"])

    def test_a_version_that_fails_in_its_real_run_is_replaced_in_the_same_turn(self):
        self.live(2, "two", CRASHES_FOR_REAL)
        self.assertEqual(self.turn(), ["two check", "two run", "one run", "two run"])
        self.assertEqual(self.turn(), ["one run"])
        self.assertEqual((self.json("tool.json")["trial"], len(self.alerts)), (False, 1))

    def test_it_goes_back_to_the_last_good_version_and_not_only_to_the_installed_one(self):
        self.live(2, "two")
        self.turn()
        self.live(3, "three", CRASHES_FOR_REAL)
        self.assertEqual(self.turn(), ["three check", "three run", "two run", "three run"])
        self.assertEqual(self.turn(), ["two run"])

    def test_a_version_that_ends_without_working_is_refused(self):
        self.live(2, "two", DOES_NOTHING)
        turns = [self.turn() for _ in range(5)]
        self.assertEqual(turns, [["two check", "two run"], ["two run"], ["two run"], ["one run"], ["one run"]])

    def test_a_trial_that_never_ends_is_refused_without_another_start(self):
        self.live(2, "two")
        self.turn(["propose"])
        self.json("tool.json", {**self.json("tool.json"), "starts": tool_guard.TRIAL_STARTS})
        self.assertEqual(self.turn(), ["one run"])
        self.assertEqual(len(self.alerts), 1)

    def test_a_pc_without_a_network_does_not_blame_a_version(self):
        self.live(2, "two")
        (self.home / "offline").touch()
        self.assertEqual(self.turn(), ["two check", "one check", "one run"])
        self.assertEqual(self.turn(), ["one run"])
        (self.home / "offline").unlink()
        self.json("tool.json", {**self.json("tool.json"), "proposeAfter": 0})
        self.turn(["propose"])
        (self.home / "offline").touch()
        for _ in range(tool_guard.TRIAL_STARTS + 2):
            self.assertEqual(self.turn(), ["two run", "one run"])
        (self.home / "offline").unlink()
        self.assertEqual(self.turn(), ["two run"])
        self.assertEqual((self.json("tool.json")["trial"], self.alerts), (False, []))

    def test_one_odd_failure_does_not_blame_a_version(self):
        self.live(2, "two", "if kind == 'run' and not any(line == 'two run' for line in before):\n    raise SystemExit(1)")
        self.assertEqual(self.turn(), ["two check", "two run", "one run", "two run"])
        self.assertEqual((self.json("tool.json")["trial"], self.alerts), (True, []))

    def test_a_version_that_breaks_later_is_replaced_after_repeated_errors(self):
        self.live(2, "two", "if (home / 'later').exists():\n    raise SystemExit(1)")
        self.turn()
        (self.home / "later").touch()
        turns = [self.turn() for _ in range(tool_guard.ERRORS_BEFORE_SWITCH)]
        self.assertEqual(turns[:-1], [["two run"]] * (tool_guard.ERRORS_BEFORE_SWITCH - 1))
        self.assertEqual((turns[-1], self.turn()), (["two run", "one run", "two run"], ["one run"]))

    def test_only_a_newer_live_version_is_tried_and_only_while_going_live_is_on(self):
        self.live(2, "two")
        for state in ({"mode": "off"}, {"mode": "stopped"}, {"mode": "on", "verified": "0" * 40}):
            with self.subTest(state):
                self.json("state.json", {**self.json("state.json"), **state})
                self.assertEqual(self.turn(), ["one run"])
        self.json("state.json", {"mode": "on"})
        self.live(0, "zero")
        self.assertEqual(self.turn(), ["one run"])

    def test_a_new_launcher_is_checked_and_kept_once_it_has_started_a_job(self):
        self.live(2, "two", launcher=LAUNCHER + "\nNEWER = 1\n")
        self.turn()
        self.assertTrue(self.launcher().endswith("NEWER = 1\n"))
        self.assertTrue(self.json("tool.json")["launcher"])
        tool_guard.launcher.write_json(self.home / "runs/reading-room.json", {"started": time.time() + 1, "exit": 1})
        self.turn()
        self.assertEqual((self.json("tool.json")["launcher"], self.alerts), (None, []))

    def test_a_launcher_that_starts_nothing_is_put_back(self):
        self.live(2, "two", launcher=LAUNCHER + "\nNEWER = 1\n")
        self.turn()
        trial = self.json("tool.json")["launcher"]
        self.json("tool.json", {**self.json("tool.json"), "launcher": {**trial, "since": time.time() - tool_guard.LAUNCHER_PROOF_SECONDS - 1}})
        for _ in range(2):
            self.turn()
            self.assertTrue(self.launcher() == LAUNCHER)
        self.assertEqual(len(self.alerts), 1)

    def test_a_broken_launcher_never_reaches_the_services(self):
        broken = LAUNCHER.replace("    if not argv:\n", "    return 1\n    if not argv:\n")
        self.assertNotEqual(broken, LAUNCHER)
        self.live(2, "two", launcher=broken)
        self.turn()
        self.assertTrue(self.launcher() == LAUNCHER)
        self.assertIn("service launcher", self.alerts[0])

    def test_a_changed_installer_raises_one_notice(self):
        commit = self.live(2, "two")
        self.turn()
        self.assertEqual(self.alerts, [])
        script = self.home / "releases" / commit / "ops/windows/install-go-live.ps1"
        script.parent.mkdir(parents=True)
        script.write_text("changed")
        for _ in range(2):
            self.turn()
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("as administrator", self.alerts[0])

    def test_the_installed_guard_starts_by_itself_and_survives_a_broken_step(self):
        for name in tool_guard.GUARD_FILES:
            (self.home / "guard").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "tools" / name, self.home / "guard" / name)
        self.write("tools", "one", launcher="VALUE = 1\n")
        self.json("pin.json", {"commit": "2" * 40})
        self.json("state.json", {"mode": "on", "verified": "2" * 40})
        code = subprocess.run([sys.executable, "-I", "-B", str(self.home / "guard/tool_guard.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual((code.returncode, code.stdout), (0, b""))
        self.assertEqual((self.home / "calls.txt").read_text(), "one run\n")
        self.assertIn("ERROR in", (self.home / "go-live.log").read_text(encoding="utf-8"))

    def test_the_real_tool_runs_from_a_version_folder(self):
        names = tool_guard.parts(ROOT / "tools")
        self.assertLessEqual({"go_live.py", "auto_sync.py", "deploy_ui.py", "issues.py", "launch_service.py", "owner_only.py", "tool_guard.py"}, set(names))
        folder = self.home / "versions/x/tools"
        folder.mkdir(parents=True)
        for name in names:
            shutil.copyfile(ROOT / "tools" / name, folder / name)
        self.json("tool.json", {"result": "The go-live tool from 2222222 is in use"})
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(folder / "go_live.py"), "--live", str(self.home / "live"), "--home", str(self.home), "--status"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(b"Tool: The go-live tool from 2222222 is in use", proc.stdout)


if __name__ == "__main__":
    unittest.main()
