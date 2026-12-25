import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCHEMA = 'SCHEMA = """\nCREATE TABLE IF NOT EXISTS accounts (\n  alias TEXT,\n  used INTEGER\n);\n"""\n'


def load_tool():
    path = Path(__file__).resolve().parent / "tools" / "owner_only.py"
    spec = importlib.util.spec_from_file_location("owner_only_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OwnerOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        self.g("init", "-q", "-b", "main")
        self.base = self.commit({"pool.py": SCHEMA + "LIMIT = 1\n", "app.py": "x = 1\n", "ops/run.ps1": "a\n", "db.sql": "select 1;\n"})

    def g(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True, stdout=subprocess.PIPE).stdout.decode().strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.root / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "c")
        return self.g("rev-parse", "HEAD")

    def reasons(self, files):
        self.g("checkout", "-q", "--detach", self.base)
        return self.tool.reasons(self.base, self.commit(files), self.root)

    def test_automation_and_served_pages_are_owner_only(self):
        paths = [
            ".github/workflows/owner-approval.yml", ".claude/agents/x.md", "tools/issues.py", "tools/owner_only.py", "index.html",
            "sg_worker.py", "babel/frontend/package.json", "babel/frontend/dist-live/index.html", "ops/windows/a.ps1",
        ]
        self.assertEqual(self.tool.owner_paths(paths), paths)
        self.assertEqual(self.tool.owner_paths(["webapp.py", "test_webapp.py", "babel/frontend/src/App.tsx"]), [])

    def test_a_new_commit_cancels_the_old_request_and_a_cancelled_run_cannot_pass(self):
        workflow = (Path(__file__).resolve().parent / ".github/workflows/owner-approval.yml").read_text(encoding="utf-8")
        self.assertIn("group: owner-approval-${{ github.event.pull_request.number || github.sha }}", workflow)
        self.assertIn("cancel-in-progress: true", workflow)
        self.assertIn("  owner-approval:\n    if: always()\n", workflow)

    def test_ordinary_changes_need_nobody(self):
        self.assertEqual(self.reasons({"app.py": "x = 2\n", "pool.py": SCHEMA + "LIMIT = 2\n", "docs/a.md": "ALTER TABLE x\n"}), [])
        self.assertEqual(self.reasons({"app.py": "x = 'create a table view of the results'\n"}), [])
        self.assertEqual(self.reasons({"db.sql": "select  1;\n"}), [])
        self.assertEqual(self.reasons({"test_pool.py": "SQL = 'ALTER TABLE accounts ADD COLUMN a'\n"}), [])

    def test_schema_changes_in_python_and_sql_need_the_owner(self):
        for files, path in (
            ({"app.py": "def f(db):\n    db.execute('ALTER TABLE accounts ADD COLUMN reported INTEGER')\n"}, "app.py"),
            ({"app.py": "def f(db, n):\n    db.execute(f'DROP TABLE {n}')\n"}, "app.py"),
            ({"app.py": "Q = ('CREATE UNIQUE '\n     'INDEX i ON a(b)')\n"}, "app.py"),
            ({"pool.py": SCHEMA.replace("used INTEGER", "used INTEGER,\n  reported INTEGER") + "LIMIT = 1\n"}, "pool.py"),
            ({"pool.py": None}, "pool.py"),
            ({"db.sql": "select 2;\n"}, "db.sql"),
            ({"app.py": "def broken(:\n"}, "app.py"),
        ):
            with self.subTest(files=files):
                self.assertEqual(self.reasons(files), [path + " (database schema)"])

    def test_any_edit_in_a_function_that_holds_table_code_needs_the_owner(self):
        source = "def f(db):\n    for n in (%s):\n        db.execute(f'ALTER TABLE t ADD COLUMN {n}')\n    return %d\n\n\ndef other():\n    return %d\n"
        before = (source % ("'a',", 1, 1)).encode()
        for path in ("app.py", "swarmholler"):
            for values, expected in ((("'a', 'b'", 1, 1), True), (("'a',", 2, 1), True), (("'a',", 1, 2), False)):
                with self.subTest(path=path, values=values):
                    self.assertEqual(self.tool.changes_schema(path, before, (source % values).encode()), expected)

    def test_deleting_an_owner_only_file_needs_the_owner(self):
        self.assertEqual(self.reasons({"ops/run.ps1": None}), ["ops/run.ps1 (owner-only)"])

    def test_changes_made_on_main_meanwhile_are_not_blamed(self):
        self.g("checkout", "-q", "-b", "work", self.base)
        head = self.commit({"app.py": "x = 3\n"})
        self.g("checkout", "-q", "main")
        main = self.commit({"ops/run.ps1": "b\n"})
        self.assertEqual(self.tool.reasons(main, head, self.root), [])

    def test_command_reports_to_github(self):
        output, report = self.root / "output", self.root / "report.md"
        for found, hold in ((["ops/`x`.ps1 (owner-only)"], "true"), ([], "false")):
            with patch.object(self.tool, "reasons", return_value=found), patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}):
                self.assertEqual(self.tool.main(["a", "b", "--report", str(report)]), 0)
            self.assertEqual(output.read_text().splitlines()[-1], "hold=" + hold)
            self.assertEqual(report.read_text(), "- `ops/?x?.ps1 (owner-only)`\n" if found else "")


if __name__ == "__main__":
    unittest.main()
