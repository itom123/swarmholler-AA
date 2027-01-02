import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from police import ledger
from tools import page_police as police


class PoliceLifeTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.home = Path(place.name)
        self.data = self.home / "data"
        self.home.joinpath("cases").mkdir()
        self.home.joinpath("doubts").mkdir()
        self.patch_home = mock.patch.object(ledger, "HOME", self.home)
        self.patch_home.start()
        self.addCleanup(self.patch_home.stop)
        self.patch_data = mock.patch.object(police.darkroom, "library_data", lambda: self.data)
        self.patch_data.start()
        self.addCleanup(self.patch_data.stop)
        self.patch_choose = mock.patch.object(police.patrol, "choose", return_value=[])
        self.patch_choose.start()
        self.addCleanup(self.patch_choose.stop)
        self.patch_visited = mock.patch.object(police.patrol, "visited")
        self.patch_visited.start()
        self.addCleanup(self.patch_visited.stop)

    def page(self, **more):
        return {"item": "item-one", "sha256": "a" * 64, "page": 1, "to": "fr", "layout": "place", "shape": "desk", **more}

    def report(self, number="one", **more):
        folder = self.data / "police" / "inbox"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{number}.json"
        ledger.write(path, self.page(**more) | {"numbers": {"page": 1}})
        path.with_suffix(".jpg").write_bytes(b"picture")
        return path

    def case(self, state=ledger.OPEN, tries=0):
        case = {
            "id": "case-one",
            "state": state,
            "kind": ["overlap", "typed"],
            "reader": "reader-one",
            "opened": ledger.stamp(),
            "tries": tries,
            "tried": "",
            "cost": 0.0,
            "pull": 0,
            "pages": [self.page(why="overlap", harm=2, shot="page.jpg")],
            "history": [],
        }
        ledger.save(case)
        return case

    def test_monthly_limit_reserves_a_full_repair_attempt(self):
        self.case()
        ledger.log("agent", cost=59.0)
        answer = {"cost": 8.0, "passed": False, "rounds": 2, "healed": [], "pull": 0, "why": "no change"}
        with mock.patch.object(police.repair, "mend", return_value=answer) as mend:
            self.assertEqual(police.mend(), "enough repairs for now")
        mend.assert_not_called()
        ledger.log("agent", cost=0.6)
        picture = self.home / "page.jpg"
        picture.write_bytes(b"picture")
        police.doubt(self.page(), {"broken": True, "harm": 3}, "typed", "reader-one", picture, False)
        with mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.judge, "confirm", return_value={"broken": True, "fault": "overlap", "why": "overlap"}) as confirm:
            self.assertEqual(police.confirm(), "0 judged")
        confirm.assert_not_called()
        with mock.patch.object(police.coach, "run") as coach:
            self.assertEqual(police.learn(), "not this week")
        coach.assert_not_called()

    def test_read_damaged_repaired_merged_and_healed_case_closes(self):
        self.report()
        live = self.home / "live"
        def develop(tree, pages, folder):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "0.jpg").write_bytes(b"picture")
            return [{"numbers": {"page": 1}, "page": 1, "seconds": 0}]
        with mock.patch.object(police.release, "live_tree", return_value=live), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.darkroom, "develop_many", side_effect=develop), mock.patch.object(police.eye, "look_all", return_value=[{"broken": True, "harm": 3, "fault": "overlap", "where": "line", "seen": "bad"}, {"broken": True, "harm": 3, "fault": "overlap", "where": "line", "seen": "bad"}]):
            self.assertEqual(police.look(), "1 pages")
        with mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.judge, "confirm", return_value={"broken": True, "fault": "overlap", "why": "overlap"}):
            self.assertEqual(police.confirm(), "1 judged")
        answer = {"cost": 1.0, "passed": True, "rounds": 1, "healed": [0], "pull": 17, "why": ""}
        with mock.patch.object(police.repair, "mend", return_value=answer):
            self.assertIn("proposed", police.mend())
        tool = mock.Mock(REPO="made-up/repository")
        tool.gh.return_value = json.dumps({"state": "MERGED", "mergeCommit": {"oid": "abc123"}})
        case_id = ledger.cases()[0]["id"]
        with mock.patch.object(police.repair, "issue_tool", return_value=tool), mock.patch.object(police.release, "is_live", return_value=True), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.darkroom, "develop_many", side_effect=develop), mock.patch.object(police.eye, "look", return_value={"broken": False}), mock.patch.object(police.judge, "confirm"):
            self.assertIn(case_id, police.follow())
        self.assertEqual(ledger.cases()[0]["state"], ledger.CLOSED)

    def test_eye_away_keeps_report_for_a_later_round(self):
        report = self.report()
        patrol_page = self.page(number="patrol")
        with mock.patch.object(police.release, "live_tree", return_value=self.home), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.patrol, "choose", return_value=[patrol_page]), mock.patch.object(police.patrol, "visited") as visited, mock.patch.object(police.darkroom, "develop_many", return_value=[{"numbers": {"page": 1}, "page": 1, "seconds": 0}]), mock.patch.object(police.eye, "look_all", return_value=[None]):
            self.assertEqual(police.look(), "the eye did not answer")
        self.assertTrue(report.is_file())
        self.assertFalse(list((self.home / "doubts").glob("*.json")))
        visited.assert_not_called()

    def test_merged_repair_that_stays_broken_returns_to_open(self):
        case = self.case(ledger.MERGED, 1)
        (ledger.folder_of(case) / "page.jpg").write_bytes(b"picture")
        def develop(tree, pages, folder):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "0.jpg").write_bytes(b"picture")
            return [{"numbers": {"page": 1}, "page": 1, "seconds": 0}]
        with mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.darkroom, "develop_many", side_effect=develop), mock.patch.object(police.eye, "look", return_value={"broken": True}), mock.patch.object(police.judge, "confirm", return_value={"broken": True}):
            police.recheck(case, "reader-two")
        self.assertEqual(ledger.cases()[0]["state"], ledger.OPEN)
        self.assertEqual(ledger.cases()[0]["tries"], 1)

    def test_a_waiting_case_costs_no_judge_when_the_reader_changes(self):
        case = self.case()
        (ledger.folder_of(case) / "page.jpg").write_bytes(b"picture")
        def develop(tree, pages, folder):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "0.jpg").write_bytes(b"new picture")
            return [{"numbers": {"page": 1}, "page": 1, "seconds": 0}]
        with mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.darkroom, "develop_many", side_effect=develop), mock.patch.object(police.judge, "confirm") as confirm:
            with mock.patch.object(police.eye, "look", return_value={"broken": True}):
                police.recheck(case, "reader-two")
            self.assertEqual((ledger.cases()[0]["state"], len(ledger.cases()[0]["pages"])), (ledger.OPEN, 1))
            with mock.patch.object(police.eye, "look", return_value={"broken": False}):
                police.recheck(case, "reader-three")
        confirm.assert_not_called()
        self.assertEqual(ledger.cases()[0]["state"], ledger.CLOSED)

    def test_closed_pull_request_returns_case_to_open(self):
        case = self.case(ledger.PROPOSED)
        case.update(pull=19)
        ledger.save(case)
        tool = mock.Mock(REPO="made-up/repository")
        tool.gh.return_value = json.dumps({"state": "CLOSED"})
        with mock.patch.object(police.repair, "issue_tool", return_value=tool), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.release, "live_tree", return_value=self.home):
            police.follow()
        found = ledger.cases()[0]
        self.assertEqual(found["state"], ledger.OPEN)
        self.assertEqual(found["pull"], 0)

    def test_private_book_closes_case_after_live_recheck(self):
        case = self.case(ledger.MERGED)
        case["merged"] = "abc123"
        ledger.save(case)
        tool = mock.Mock(REPO="made-up/repository")
        with mock.patch.object(police.repair, "issue_tool", return_value=tool), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.release, "live_tree", return_value=self.home), mock.patch.object(police.release, "is_live", return_value=True), mock.patch.object(police.patrol, "is_watched", return_value=set()):
            police.follow()
        self.assertEqual(ledger.cases()[0]["state"], ledger.CLOSED)

    def test_a_repair_that_could_not_be_sent_is_the_first_one_later(self):
        self.case()
        with mock.patch.object(police.repair, "mend", side_effect=police.repair.claude.Away("git push: no way")):
            self.assertEqual(police.mend(), "the repair could not run")
        found = ledger.cases()[0]
        self.assertEqual((found["tries"], found["tried"], found["state"]), (0, "", ledger.OPEN))

    def test_old_proofs_are_cleared_and_new_ones_stay(self):
        old, new = self.home / "work" / "one-proofs", self.home / "work" / "two-proofs"
        for folder in (old, new):
            folder.mkdir(parents=True)
        os.utime(old, (0, 0))
        ledger.tidy()
        self.assertEqual((old.is_dir(), new.is_dir()), (False, True))

    def test_stop_is_checked_before_each_stage(self):
        names = ("follow", "look", "confirm", "mend", "learn", "tell")
        for at, stopped in enumerate(names):
            with self.subTest(stopped):
                stages = {name: mock.Mock(return_value="done") for name in names}
                for name, stage in stages.items():
                    stage.__name__ = name
                with mock.patch.object(ledger, "is_stopped", side_effect=[False] * at + [True]), mock.patch.multiple(police, **stages):
                    result = police.work()
                self.assertEqual(result[stopped], "stopped")
                for name in names[:at]:
                    stages[name].assert_called_once_with()
                for name in names[at:]:
                    stages[name].assert_not_called()

    def test_away_follow_does_not_stop_later_stages(self):
        stages = {name: mock.Mock(return_value="done") for name in ("look", "confirm", "mend", "learn", "tell")}
        for name, stage in stages.items():
            stage.__name__ = name
        follow = mock.Mock(side_effect=police.eye.Away("away"))
        follow.__name__ = "follow"
        with mock.patch.object(police, "follow", follow), mock.patch.multiple(police, **stages):
            result = police.work()
        self.assertIn("Away", result["follow"])
        for stage in stages.values():
            stage.assert_called_once_with()

    def test_the_heavy_stages_wait_while_the_library_is_busy(self):
        stages = {name: mock.Mock(return_value="done") for name in ("follow", "look", "confirm", "mend", "learn", "tell")}
        for name, stage in stages.items():
            stage.__name__ = name
        with mock.patch.multiple(police, **stages), mock.patch.object(police.traffic, "may_run", return_value=False):
            result = police.work()
        self.assertEqual({name: result[name] for name in stages}, {name: "waits for a calmer hour" if name in ("look", "confirm", "mend") else "done" for name in stages})
        for name in ("look", "confirm", "mend"):
            stages[name].assert_not_called()

    def test_a_hundred_reports_of_one_page_make_one_eye_request(self):
        for number in range(100):
            self.report(str(number))
        with mock.patch.object(police.release, "live_tree", return_value=self.home), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.darkroom, "develop_many", return_value=[{"numbers": {"page": 1}, "page": 1, "seconds": 0}]), mock.patch.object(police.eye, "look_all", return_value=[{"broken": False}]) as looked:
            self.assertEqual(police.look(), "1 pages")
        self.assertEqual(len(looked.call_args.args[0]), 2)
        self.assertFalse(list((self.data / "police" / "inbox").glob("*.json")))

    def test_a_broken_report_is_discarded_without_stopping_look(self):
        folder = self.data / "police" / "inbox"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "broken.json"
        ledger.write(path, self.page() | {"numbers": {"touching": "bad"}})
        path.with_suffix(".jpg").write_bytes(b"picture")
        with mock.patch.object(police.release, "live_tree", return_value=self.home), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}):
            self.assertEqual(police.look(), "nothing to look at")
        self.assertFalse(path.exists())

    def test_a_malformed_release_pin_falls_back_to_the_checkout(self):
        with tempfile.TemporaryDirectory() as place:
            releases = Path(place)
            (releases / "releases").mkdir()
            ledger.write(releases / "pin.json", {"commit": ".."})
            with mock.patch.object(police.release, "RELEASES", releases):
                self.assertEqual(police.release.live_tree(), police.release.ROOT)

    def test_device_picture_is_kept_when_darkroom_cannot_repeat_it(self):
        self.report()
        with mock.patch.object(police.release, "live_tree", return_value=self.home), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(police.patrol, "is_watched", return_value={"item-one"}), mock.patch.object(police.darkroom, "develop_many", return_value=[{"numbers": None, "errors": ["gone"], "seconds": 0}]), mock.patch.object(police.eye, "look_all", return_value=[{"broken": True, "harm": 3, "fault": "overlap", "where": "line", "seen": "bad"}]):
            police.look()
        doubts = list((self.home / "doubts").glob("*.json"))
        self.assertEqual(len(doubts), 1)
        self.assertTrue(ledger.read(doubts[0], {})["device"])

    def test_the_judges_of_a_repair_do_not_use_up_the_doubts_of_a_day(self):
        for _ in range(40):
            ledger.log("judge", "a-case")
        ledger.log("judge")
        self.assertEqual(police.done_today("judge"), 1)

    def test_daily_limits_stop_eye_and_repairs(self):
        with mock.patch.object(police.release, "live_tree", return_value=self.home), mock.patch.object(police.release, "reader_of", return_value="reader-one"), mock.patch.object(ledger, "spent", return_value=police.DAILY["eye"]), mock.patch.object(police.eye, "look_all") as looked:
            self.assertEqual(police.look(), "the eye has seen enough today")
        looked.assert_not_called()
        case = self.case()
        with mock.patch.object(police, "done_today", return_value=police.DAILY["repair"]), mock.patch.object(police.repair, "mend") as mend:
            self.assertEqual(police.mend(), "enough repairs for now")
        mend.assert_not_called()
        self.assertEqual(ledger.cases()[0]["id"], case["id"])

    def child(self, code):
        environment = os.environ.copy()
        environment.update(SWARMHOLLER_POLICE_DIR=str(self.home), TMP=str(self.home), TEMP=str(self.home))
        return subprocess.Popen([sys.executable, "-B", "-c", code], cwd=Path(__file__).parent, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def stop_child(self, process):
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()

    def test_two_processes_cannot_hold_the_ledger_lock(self):
        code = "from police import ledger\nimport time\nwith ledger.lock() as mine:\n print(mine, flush=True)\n time.sleep(2)"
        first = self.child(code)
        self.addCleanup(self.stop_child, first)
        self.assertEqual(first.stdout.readline().strip(), "True")
        second = self.child("from police import ledger\nwith ledger.lock() as mine: print(mine)")
        output, _ = second.communicate(timeout=5)
        self.assertEqual(output.strip(), "False")
        self.stop_child(first)
        second.stdout.close()
        second.stderr.close()
        time.sleep(0.2)
        first = self.child("from police import ledger\nimport time\nwith ledger.lock() as mine:\n print(mine, flush=True)\n time.sleep(10)")
        self.addCleanup(self.stop_child, first)
        self.assertEqual(first.stdout.readline().strip(), "True")
        first.kill()
        first.wait(timeout=5)
        second = self.child("from police import ledger\nwith ledger.lock() as mine: print(mine)")
        output, _ = second.communicate(timeout=5)
        self.assertEqual(output.strip(), "True")


if __name__ == "__main__":
    unittest.main()
