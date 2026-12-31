import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from police import claude, coach, eye, judge, ledger, patrol


class MindTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.home = Path(place.name)
        self.home.mkdir(exist_ok=True)
        patch = mock.patch.object(ledger, "HOME", self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def test_claude_environment_drops_generic_secrets(self):
        with mock.patch.dict(os.environ, {"LIBRARY_SECRET": "made-up", "SERVICE_TOKEN": "made-up", "SAFE_VALUE": "kept"}):
            given = claude.environment()
        self.assertNotIn("LIBRARY_SECRET", given)
        self.assertNotIn("SERVICE_TOKEN", given)
        self.assertEqual(given["SAFE_VALUE"], "kept")

    def test_judge_rejects_a_non_boolean_broken_answer(self):
        picture = self.home / "page.jpg"
        picture.write_bytes(b"made-up picture")
        answer = claude.Answer('{"broken": "yes", "fault": "none", "why": ""}', 0.1, 0.1, True)
        with mock.patch.object(claude, "ask", return_value=answer), self.assertRaises(claude.Away):
            judge.confirm(picture, "place")

    def test_judge_rejects_an_incomplete_answer(self):
        picture = self.home / "page.jpg"
        picture.write_bytes(b"made-up picture")
        answer = claude.Answer('{"broken": true, "fault": "none", "why": ""}', 0.1, 0.1, False)
        with mock.patch.object(claude, "ask", return_value=answer), self.assertRaises(claude.Away):
            judge.confirm(picture, "place")

    def test_coach_rejects_an_incomplete_proposal(self):
        (self.home / "eye.md").write_text("old rule\n", encoding="utf-8")
        answer = claude.Answer('{"failure": "", "expectation": "", "changes": [{"old": "old rule", "new": "new rule"}]}', 0.1, 0.1, False)
        with mock.patch.object(claude, "ask", return_value=answer):
            changed, record, cost = coach.propose("eye", [], self.home, "teacher")
        self.assertIsNone(changed)
        self.assertIn("incomplete", record["failure"])
        self.assertEqual(cost, 0.1)

    def test_a_picture_that_does_not_open_does_not_stop_the_eye(self):
        self.assertEqual(eye.look_all([self.home / "gone.jpg"], ["place"]), [eye.NO_PICTURE])

    def test_eye_rejects_a_boolean_harm(self):
        with self.assertRaises(ValueError):
            eye.verdict_of({"harm": True, "fault": "none"})

    def test_eye_rejects_a_non_object_answer(self):
        with self.assertRaises(ValueError):
            eye.verdict_of([])

    def test_patrol_prioritizes_a_new_unvisited_book(self):
        old = {"item": "old", "sha256": "aa", "extension": "pdf", "pages": 2, "language": "en", "added": "2020-01-01T00:00:00Z"}
        new = {"item": "new", "sha256": "bb", "extension": "pdf", "pages": 2, "language": "en", "added": ledger.stamp()}
        with mock.patch.object(patrol, "books", return_value=[old, new]), mock.patch.object(patrol, "kept_languages", side_effect=lambda sha: ["fr"] if sha == "aa" else []):
            chosen = patrol.choose(1, "fixed")
        self.assertEqual(chosen[0]["item"], "new")

    def test_casebook_keeps_each_book_in_one_half(self):
        picture = self.home / "page.jpg"
        picture.write_bytes(b"made-up picture")
        for page in ({"item": "one", "sha256": "a" * 64, "page": 1, "to": "fr", "layout": "place", "shape": "desk"}, {"item": "one", "sha256": "a" * 64, "page": 2, "to": "fr", "layout": "place", "shape": "desk"}, {"item": "two", "sha256": "b" * 64, "page": 1, "to": "fr", "layout": "place", "shape": "desk"}):
            ledger.label(page, False, "judge", picture)
        rows = ledger.casebook()
        self.assertEqual({row["half"] for row in rows if row["sha256"] == "a" * 64}, {rows[0]["half"]})
        self.assertEqual({row["half"] for row in rows if row["sha256"] == "b" * 64}, {next(row["half"] for row in rows if row["sha256"] == "b" * 64)})

    def test_back_returns_through_two_kept_versions(self):
        (self.home / "eye.md").write_text("first\n", encoding="utf-8")
        coach.put("eye", "second\n", {"kept": True, "trial": {}, "failure": "", "expectation": ""})
        coach.put("eye", "third\n", {"kept": True, "trial": {}, "failure": "", "expectation": ""})
        self.assertIn("back to", coach.back("eye"))
        self.assertEqual(ledger.text("eye"), "second\n")
        self.assertIn("back to", coach.back("eye"))
        self.assertEqual(ledger.text("eye"), "first\n")


if __name__ == "__main__":
    unittest.main()
