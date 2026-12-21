"""Tests for tools/deploy_ui.py: the live-page gate, backups, atomic swap, logging and rollback.

Every test works in temporary directories; the repository's real index.html is never read or written.
"""

import contextlib
import hashlib
import io
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import deploy_ui  # noqa: E402


def live_page(body: str = "LIVE") -> bytes:
    return (
        '<!doctype html><html lang="en-GB" data-theme="light" data-build="live"><head>'
        '<script>window.__client="swarmholler.client"</script></head>'
        f"<body><p>{body}</p><script>fetch('/api/jobs?client=x')</script></body></html>"
    ).encode("utf-8")


def prototype_page() -> bytes:
    return (
        '<!doctype html><html lang="en-GB" data-theme="light" data-build="production"><head></head>'
        "<body><p>Prototype controls</p><p>Sample record</p></body></html>"
    ).encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DeployUiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dist = self.root / "live-ui" / "dist-live" / "index.html"
        self.target = self.root / "index.html"
        self.releases = self.root / "live-ui" / "releases"
        self.log = self.root / "docs" / "ui-deployments.md"
        self.dist.parent.mkdir(parents=True, exist_ok=True)

    def write_dist(self, data: bytes) -> None:
        self.dist.write_bytes(data)

    def deploy(self, data: bytes) -> dict:
        self.write_dist(data)
        return deploy_ui.deploy(self.dist, self.target, self.releases, self.log)

    # ---- gate ----

    def test_gate_accepts_a_live_build(self):
        self.assertEqual(deploy_ui.gate_failures(live_page()), [])

    def test_gate_requires_each_live_marker(self):
        good = live_page().decode("utf-8")
        cases = {
            'missing data-build="live"': good.replace(' data-build="live"', ""),
            "missing /api/jobs": good.replace("/api/jobs?client=x", "/nothing"),
            "missing swarmholler.client": good.replace("swarmholler.client", "other.key"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                problems = deploy_ui.gate_failures(text.encode("utf-8"))
                self.assertTrue(problems, name)

    def test_data_build_must_be_an_attribute_of_the_html_tag(self):
        sneaky = (
            '<!doctype html><html lang="en-GB"><head></head><body>'
            '<script>var x = \'data-build="live"\'; fetch("/api/jobs"); window.k="swarmholler.client"</script>'
            "</body></html>"
        ).encode("utf-8")
        problems = deploy_ui.gate_failures(sneaky)
        self.assertEqual(len(problems), 1)
        self.assertIn('data-build="live"', problems[0])

    def test_gate_rejects_each_prototype_marker(self):
        for marker in deploy_ui.FORBIDDEN_MARKERS:
            with self.subTest(marker):
                page = live_page().replace(b"LIVE", marker.encode("utf-8"))
                problems = deploy_ui.gate_failures(page)
                self.assertTrue(any(marker in problem for problem in problems), problems)

    def test_gate_rejects_the_prototype_build(self):
        problems = deploy_ui.gate_failures(prototype_page())
        self.assertTrue(any('data-build="live"' in p for p in problems))
        self.assertTrue(any("Prototype controls" in p for p in problems))

    # ---- deploy ----

    def test_deploy_backs_up_swaps_logs_and_prints_hashes(self):
        old = b"<html><body>previous page</body></html>"
        new = live_page("NEW BUILD")
        self.target.write_bytes(old)

        out, err = io.StringIO(), io.StringIO()
        self.write_dist(new)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy_ui.main(["--dist", str(self.dist), "--target", str(self.target), "--releases", str(self.releases), "--log", str(self.log)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(self.target.read_bytes(), new)

        # The previous page is kept as live-ui/releases/index.<UTC time>.html.
        backups = sorted(self.releases.glob("index.*.html"))
        self.assertEqual(len(backups), 1)
        self.assertRegex(backups[0].name, r"^index\.\d{8}T\d{6}\.\d{6}Z\.html$")
        self.assertEqual(backups[0].read_bytes(), old)

        # The staged file is gone: it was moved over the target, not copied.
        self.assertFalse(self.target.with_name("index.html.new").exists())

        # Both hashes are printed and logged, with the backup name.
        self.assertIn(sha(old), out.getvalue())
        self.assertIn(sha(new), out.getvalue())
        log = self.log.read_text(encoding="utf-8")
        self.assertIn("| Action |", log)
        row = [line for line in log.splitlines() if "| deploy |" in line]
        self.assertEqual(len(row), 1)
        self.assertIn(sha(old), row[0])
        self.assertIn(sha(new), row[0])
        self.assertIn(backups[0].name, row[0])

    def test_deploy_refuses_a_bad_build_and_changes_nothing(self):
        old = b"<html><body>still here</body></html>"
        self.target.write_bytes(old)
        self.write_dist(prototype_page())
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy_ui.main(["--dist", str(self.dist), "--target", str(self.target), "--releases", str(self.releases), "--log", str(self.log)])
        self.assertEqual(code, 2)
        self.assertIn("refusing to deploy", err.getvalue())
        self.assertEqual(self.target.read_bytes(), old)
        self.assertFalse(self.releases.exists())
        self.assertFalse(self.log.exists())
        self.assertFalse(self.target.with_name("index.html.new").exists())

    def test_deploy_without_existing_target_creates_no_backup(self):
        new = live_page("FIRST")
        result = self.deploy(new)
        self.assertIsNone(result["old_sha256"])
        self.assertIsNone(result["backup"])
        self.assertEqual(self.target.read_bytes(), new)
        self.assertEqual(sorted(self.releases.glob("index.*.html")) if self.releases.exists() else [], [])
        self.assertIn("(none)", self.log.read_text(encoding="utf-8"))

    def test_deploy_keeps_only_the_newest_ten_releases(self):
        self.target.write_bytes(live_page("v0"))
        for i in range(1, 14):
            self.deploy(live_page(f"v{i}"))
        backups = sorted(self.releases.glob("index.*.html"))
        self.assertEqual(len(backups), 10)
        self.assertEqual([p.read_bytes() for p in backups], [live_page(f"v{i}") for i in range(3, 13)])
        self.assertEqual(self.target.read_bytes(), live_page("v13"))
        rows = [line for line in self.log.read_text(encoding="utf-8").splitlines() if "| deploy |" in line]
        self.assertEqual(len(rows), 13)

    def test_failed_replace_leaves_the_old_page_and_removes_the_staged_file(self):
        old = b"<html><body>old page</body></html>"
        self.target.write_bytes(old)
        self.write_dist(live_page("NEW"))
        with patch.object(deploy_ui.os, "replace", side_effect=PermissionError("locked by reader")):
            with self.assertRaises(PermissionError):
                deploy_ui.deploy(self.dist, self.target, self.releases, self.log)
        self.assertEqual(self.target.read_bytes(), old)
        self.assertFalse(self.target.with_name("index.html.new").exists())
        self.assertFalse(self.log.exists())

    def test_release_names_stay_unique_and_time_ordered_within_one_microsecond(self):
        fixed = datetime(2026, 12, 21, 11, 0, 0, 123456, tzinfo=timezone.utc)
        self.target.write_bytes(live_page("v0"))
        with patch.object(deploy_ui, "_utc_now", return_value=fixed):
            self.deploy(live_page("v1"))
            self.deploy(live_page("v2"))
        backups = sorted(self.releases.glob("index.*.html"))
        self.assertEqual(len(backups), 2)
        self.assertEqual([p.read_bytes() for p in backups], [live_page("v0"), live_page("v1")])

    def test_deploy_swaps_through_a_staged_file_with_os_replace(self):
        self.target.write_bytes(live_page("old"))
        self.write_dist(live_page("new"))
        calls = []
        real_replace = deploy_ui.os.replace

        def spy(src, dst):
            calls.append((Path(src), Path(dst)))
            return real_replace(src, dst)

        with patch.object(deploy_ui.os, "replace", side_effect=spy):
            deploy_ui.deploy(self.dist, self.target, self.releases, self.log)
        self.assertEqual(calls, [(self.target.with_name("index.html.new"), self.target)])

    # ---- rollback ----

    def test_rollback_restores_the_newest_release_and_logs_it(self):
        self.target.write_bytes(live_page("v0"))
        self.deploy(live_page("v1"))
        self.deploy(live_page("v2"))
        self.assertEqual(self.target.read_bytes(), live_page("v2"))

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy_ui.main(["--rollback", "--target", str(self.target), "--releases", str(self.releases), "--log", str(self.log)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(self.target.read_bytes(), live_page("v1"))
        self.assertIn(sha(live_page("v1")), out.getvalue())

        log = self.log.read_text(encoding="utf-8")
        rows = [line for line in log.splitlines() if "| rollback |" in line]
        self.assertEqual(len(rows), 1)
        self.assertIn(sha(live_page("v2")), rows[0])
        self.assertIn(sha(live_page("v1")), rows[0])

        # Rolling back again restores the same newest saved release.
        result = deploy_ui.rollback(self.target, self.releases, self.log)
        self.assertEqual(result["new_sha256"], sha(live_page("v1")))
        self.assertEqual(self.target.read_bytes(), live_page("v1"))

    def test_rollback_without_releases_fails_and_changes_nothing(self):
        old = live_page("current")
        self.target.write_bytes(old)
        with self.assertRaises(deploy_ui.DeployError):
            deploy_ui.rollback(self.target, self.releases, self.log)
        self.assertEqual(self.target.read_bytes(), old)
        self.assertFalse(self.log.exists())

    def test_rollback_refuses_a_prototype_page_in_releases(self):
        old = live_page("current")
        self.target.write_bytes(old)
        self.releases.mkdir(parents=True, exist_ok=True)
        (self.releases / "index.29991231T000000.000000Z.html").write_bytes(prototype_page())
        with self.assertRaises(deploy_ui.DeployError):
            deploy_ui.rollback(self.target, self.releases, self.log)
        self.assertEqual(self.target.read_bytes(), old)

    # ---- --check ----

    def test_check_reports_pass_and_fail_without_writing(self):
        self.write_dist(live_page())
        ok, digest, problems = deploy_ui.check(self.dist)
        self.assertTrue(ok)
        self.assertEqual(digest, sha(live_page()))
        self.assertEqual(problems, [])

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(deploy_ui.main(["--check", "--dist", str(self.dist)]), 0)
        self.assertIn(digest, out.getvalue())

        self.write_dist(prototype_page())
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(deploy_ui.main(["--check", "--dist", str(self.dist)]), 2)
        self.assertIn("REFUSED", err.getvalue())
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
