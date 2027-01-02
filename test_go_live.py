import contextlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import deploy_ui  # noqa: E402
import go_live  # noqa: E402
import launch_service  # noqa: E402

PYTHON = getattr(sys, "_base_executable", sys.executable)

WEB_SERVICE = '''
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import wording
DATA = Path(os.environ["SWARMHOLLER_DATA_ROOT"])
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        if self.path == "/":
            body = Path(os.environ["%(page)s"]).read_bytes()
        elif self.path == "/text":
            body = wording.TEXT.encode()
        elif self.path == "%(health)s":
            busy = DATA / "%(name)s-active"
            active = int(busy.read_text()) if busy.exists() else 0
            body = json.dumps({"ok": wording.HEALTHY, "release": os.environ["SWARMHOLLER_RELEASE"], "active": active, "login": not {"SWARMHOLLER_GH_TOKEN", "SCRY_API_KEY"}.isdisjoint(os.environ)}).encode()
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
HTTPServer(("127.0.0.1", int((DATA / "%(name)s-port").read_text())), Handler).serve_forever()
'''

WORKER = '''
import os, sqlite3, time
from pathlib import Path
import server_text
while True:
    conn = sqlite3.connect(Path(os.environ["SWARMHOLLER_DATA_ROOT"]) / "babel/data/user-library.sqlite3")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + ".999Z"
    conn.execute("INSERT OR REPLACE INTO worker_heartbeats VALUES ('w', ?, 'idle')", (stamp,))
    conn.commit()
    conn.close()
    time.sleep(0.1)
'''

WORDING = "TEXT = %r\nHEALTHY = %r\n"
CRASH = "raise SystemExit(1)\n"
ALREADY_READ = {"_trees": {}, "_texts": {}, "_loaded": {}}
COLUMNS = """def columns(conn):
    for name in (%s):
        conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} TEXT")
"""
TABLES = "def tables(conn):\n    conn.execute('CREATE TABLE IF NOT EXISTS %s (id INTEGER)')\n"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def library_page(text):
    return ('<!doctype html><html data-build="live"><body>%s /api/jobs swarmholler.client</body></html>' % text).encode()


def babel_page(text):
    return ("<!doctype html><html><title>The Library of Babel</title><body>%s babel_csrf X-CSRF-Token</body></html>" % text).encode()


class FakeTasks:
    def __init__(self, home):
        self.home = home
        self.processes = {}
        self.disabled = set()
        self.direct = set()
        self.log = []

    def service(self, name):
        return next(s.name for s in go_live.SERVICES if s.task == name)

    def start(self, name):
        service = self.service(name)
        self.log.append("start " + service)
        self.processes[service] = subprocess.Popen(
            [PYTHON, "-I", "-B", str(self.home / "tools" / "launch_service.py"), service],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def stop(self, name):
        service = self.service(name)
        self.log.append("stop " + service)
        process = self.processes.get(service)
        if process:
            process.kill()
            process.wait()

    def state(self, name):
        service = self.service(name)
        if service in self.disabled:
            return "disabled"
        process = self.processes.get(service)
        return "running" if process and process.poll() is None else "ready"

    def command(self, name):
        return "server.py" if self.service(name) in self.direct else "launch_service.py --port 1"

    def close(self):
        for process in self.processes.values():
            process.kill()
            process.wait()


FIRST = {
    ".gitattributes": "* text=auto eol=lf\n",
    "swarmholler_headless.py": WEB_SERVICE % {"page": "SWARMHOLLER_PAGE", "health": "/api/health", "name": "library"},
    "wording.py": WORDING % ("one", True),
    "sg_worker.py": "REMOTE = 1\n",
    "babel/server.py": (WEB_SERVICE % {"page": "BABEL_PAGE", "health": "/api/v2/health", "name": "babel"}).replace("wording", "server_text"),
    "babel/server_text.py": WORDING % ("babel one", True),
    "babel/worker.py": WORKER,
    "babel/mail_connector.py": "import time, server_text\nwhile True:\n    time.sleep(1)\n",
    "babel/reading_room_sync.py": "import server_text\n",
    "live-ui/src/main.tsx": "one\n", "live-ui/package.json": "{}\n",
    "babel/frontend/src/main.tsx": "one\n", "babel/frontend/package.json": "{}\n",
    "requirements.txt": "a==1\n", "babel/requirements.txt": "b==1\n",
    "index.html": library_page("one").decode(),
    "babel/frontend/dist-live/index.html": babel_page("one").decode(),
    **{name: (ROOT / name).read_text(encoding="utf-8") for name in go_live.TOOL_FILES},
}


def write_files(folder, files):
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())


@unittest.skipUnless(sys.platform == "win32", "the services run on the Windows workstation")
class GoLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        cls.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TEMPLATE_DIR="",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve() / "template"
        live = cls.template / "live"
        live.mkdir(parents=True)
        cls.git(cls.template, "init", "-q", "--bare", "-b", "main", "origin.git")
        cls.git(live, "init", "-q", "-b", "main")
        cls.git(live, "remote", "add", "origin", "../origin.git")
        write_files(live, FIRST)
        cls.git(live, "add", "--", ".")
        cls.git(live, "commit", "-q", "-m", "change")
        cls.git(live, "push", "-q", "-u", "origin", "main")
        cls.first = cls.git(live, "rev-parse", "HEAD")

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve() / "copy"
        shutil.copytree(self.template, self.root)
        self.live, self.home = self.root / "live", self.root / "release"
        self.ci, self.alerts = {self.first: "success"}, []
        for target, name, value in (
            (go_live.base, "BASE_ENV", self.env),
            (go_live.base, "ROOT", self.live),
            (go_live, "STEADY_SECONDS", 0.3),
            (go_live, "IDLE_GAP_SECONDS", 0),
            (go_live, "POLL_SECONDS", 0.05),
            (go_live, "START_SECONDS", 6),
            (go_live, "STOP_SECONDS", 6),
        ):
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch.object(go_live.base, "ci_state", side_effect=lambda sha: self.ci.get(sha, "pending")))
        self.enterContext(patch.object(go_live.base, "alert", side_effect=lambda key, text: self.alerts.append(text)))
        self.enterContext(patch.object(go_live.Site, "build", self.fake_build))
        self.enterContext(patch.object(go_live.Site, "__init__", self.remembering(go_live.Site.__init__)))
        self.github, self.issues = {}, []
        self.enterContext(patch.object(go_live.base, "gh", side_effect=self.fake_github))
        self.enterContext(patch.object(go_live.issues, "gh", side_effect=self.fake_issues))
        self.wake = self.enterContext(patch.object(go_live.issues, "wake_worker"))
        self.built = {}
        self.ports = {"library": free_port(), "babel": free_port()}
        for name, port in self.ports.items():
            (self.live / (name + "-port")).write_text(str(port))
        (self.live / "babel/data/vault/uploads/item").mkdir(parents=True)
        (self.live / "babel/.env").write_text("BABEL_BIND_PORT=%d\n" % self.ports["babel"])
        (self.live / "babel/secrets.env").write_text("")
        (self.live / "swarmholler.db").write_bytes(b"")
        self.jobs("CREATE TABLE jobs (id TEXT, status TEXT)")
        self.accounts(
            "CREATE TABLE enrichment_jobs (status TEXT)", "CREATE TABLE upload_sessions (state TEXT)",
            "CREATE TABLE email_outbox (status TEXT)",
            "CREATE TABLE worker_heartbeats (worker_id TEXT PRIMARY KEY, last_seen TEXT, state TEXT)",
        )
        self.tasks = FakeTasks(self.home)
        self.addCleanup(self.tasks.close)
        self.state = {}

    @classmethod
    def git(cls, folder, *args):
        return subprocess.run(["git", *args], cwd=folder, env=cls.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()

    def g(self, *args):
        return self.git(self.live, *args)

    @staticmethod
    def remembering(start):
        def started(site, *args, **options):
            start(site, *args, **options)
            for name, known in ALREADY_READ.items():
                setattr(site, name, known)

        return started

    def database(self, name, statements):
        with contextlib.closing(sqlite3.connect(self.live / name)) as conn:
            for statement in statements:
                conn.execute(statement)
            conn.commit()

    def jobs(self, *statements):
        self.database("swarmholler-jobs.db", statements)

    def accounts(self, *statements):
        self.database("babel/data/user-library.sqlite3", statements)

    def commit(self, files, ci="success"):
        write_files(self.live, files)
        self.g("add", "--", *files)
        self.g("commit", "-q", "-m", "change")
        self.g("push", "-q", "origin", "main")
        sha = self.g("rev-parse", "HEAD")
        self.ci[sha] = ci
        return sha

    def fake_github(self, command, address):
        self.assertEqual(command, "api")
        path = address.split("?")[0].removeprefix("repos/%s/" % go_live.base.REPO_SLUG)
        return json.dumps(self.github.get(path, [] if path.endswith(("/pulls", "/approvals")) else {"check_runs": [], "workflow_runs": []}))

    def fake_issues(self, *args, stdin=None, timeout=60):
        if args[:2] == ("issue", "create"):
            number = len(self.issues) + 1
            labels = [args[at + 1] for at, word in enumerate(args) if word == "--label"]
            url = "https://github.com/%s/issues/%d" % (go_live.base.REPO_SLUG, number)
            self.issues.append({"number": number, "title": args[args.index("--title") + 1], "body": stdin, "labels": labels, "url": url})
            return url
        self.assertIn(args[:2], (("issue", "list"), ("label", "list"), ("label", "create")))
        return json.dumps(self.issues if args[0] == "issue" else [])

    def owner_approves(self, sha):
        head = "head-of-" + sha
        self.github["commits/%s/pulls" % sha] = [
            {"merged_at": "2026-12-23T00:00:00Z", "merge_commit_sha": sha, "base": {"ref": "main"}, "head": {"sha": head}},
        ]
        self.github["commits/%s/check-runs" % head] = {"check_runs": [{"app": {"slug": "github-actions"}, "conclusion": "success"}]}
        self.github["actions/runs"] = {"workflow_runs": [{"id": 7, "path": ".github/workflows/owner-approval.yml"}]}
        self.github["actions/runs/7/approvals"] = [
            {"state": "approved", "user": {"login": go_live.base.GITHUB_LOGIN}, "environments": [{"name": "owner-approval"}]},
        ]
        return head

    def fake_build(self, page, commit):
        text = self.g("show", "%s:%s/src/main.tsx" % (commit, page.app))
        if text == "broken":
            raise go_live.Failure("the build broke")
        path = self.root / ("built-%s.html" % page.name)
        path.write_bytes({"library": library_page, "babel": babel_page}[page.name](text))
        return path

    def site(self):
        return go_live.Site(self.live, self.home, self.tasks)

    def switched_over(self):
        site = self.site()
        go_live.prepare(site, self.state)
        self.state["pages"] = {page.name: site.page_key(self.first, page) for page in go_live.PAGES}
        (self.home / go_live.SAVED_TASKS).write_text("[]")
        site.config.update({name + "_url": "http://127.0.0.1:%d" % port for name, port in self.ports.items()})
        launch_service.write_json(self.home / "config.json", site.config)
        go_live.switch_over(self.site(), self.state, 0)
        self.state["mode"] = "on"
        self.tasks.log.clear()

    def run_once(self, **options):
        result = go_live.scheduled_run(self.site(), self.state, **options)[0]
        go_live.count_trouble(self.state, result)
        return result

    def answer(self, name, path):
        return go_live.fetch("http://127.0.0.1:%d%s" % (self.ports[name], path))[1].decode()

    def test_a_service_does_not_get_the_github_login_or_the_scry_key(self):
        with patch.dict(os.environ, SWARMHOLLER_GH_TOKEN="made-up-login", SCRY_API_KEY="made-up-key"):
            self.switched_over()
            self.assertIs(self.site().health(go_live.SERVICES[0])["login"], False)

    def test_a_green_change_restarts_only_the_service_that_loads_it(self):
        self.switched_over()
        pin = self.commit({"wording.py": WORDING % ("two", True)})
        self.assertIn("restarted library", self.run_once())
        self.assertEqual(self.tasks.log, ["stop library", "start library"])
        self.assertEqual((self.answer("library", "/text"), self.state["verified"]), ("two", pin))
        self.assertEqual(self.run_once(), "Current")
        self.assertEqual(self.alerts, [])

    def test_shared_babel_code_restarts_the_three_babel_services(self):
        self.switched_over()
        self.commit({"babel/server_text.py": WORDING % ("babel two", True)})
        self.assertIn("restarted babel, worker, mail", self.run_once())
        self.assertEqual(self.answer("babel", "/text"), "babel two")

    def test_untested_and_failed_commits_do_not_go_live(self):
        self.switched_over()
        for ci in ("pending", "failure"):
            self.commit({"wording.py": WORDING % (ci, True)}, ci=ci)
            self.assertEqual(self.run_once(), "Current")
        self.assertEqual((self.answer("library", "/text"), self.tasks.log), ("one", []))

    def test_a_restart_never_loads_edits_from_the_live_folder(self):
        self.switched_over()
        (self.live / "wording.py").write_text(WORDING % ("unfinished edit", True))
        task = go_live.SERVICES[0].task
        self.tasks.stop(task)
        self.tasks.start(task)
        self.assertTrue(go_live.wait_until(lambda: self.answer("library", "/text") == "one", 6))
        self.assertEqual(self.run_once(), "Current")

    def test_every_kind_of_work_in_progress_delays_the_restart(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True), "babel/server_text.py": WORDING % ("babel two", True)})
        upload = self.live / "babel/data/vault/uploads/item/.incoming-1"
        active = self.live / "library-active"
        cases = (
            ("downloads", lambda: self.jobs("INSERT INTO jobs VALUES ('a', 'downloading')"), lambda: self.jobs("UPDATE jobs SET status='ready'")),
            ("enrichment jobs", lambda: self.accounts("INSERT INTO enrichment_jobs VALUES ('queued')"), lambda: self.accounts("DELETE FROM enrichment_jobs")),
            ("upload sessions", lambda: self.accounts("INSERT INTO upload_sessions VALUES ('uploading')"), lambda: self.accounts("DELETE FROM upload_sessions")),
            ("unsent mails", lambda: self.accounts("INSERT INTO email_outbox VALUES ('queued')"), lambda: self.accounts("UPDATE email_outbox SET status='sent'")),
            ("uploads", lambda: upload.write_bytes(b"part"), lambda: os.utime(upload, (1, 1))),
            ("open library requests", lambda: active.write_text("1"), lambda: active.unlink()),
        )
        for label, begin, end in cases:
            with self.subTest(label):
                begin()
                self.assertIn("waiting for 1 " + label, self.run_once())
                end()
        self.assertEqual(self.tasks.log, [])
        self.assertIn("Took", self.run_once())

    def test_a_restart_waits_only_for_the_services_it_touches(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        self.accounts("INSERT INTO enrichment_jobs VALUES ('queued')", "INSERT INTO email_outbox VALUES ('queued')")
        (self.live / "babel/data/vault/uploads/item/.incoming-1").write_bytes(b"part")
        active = self.live / "babel-active"
        active.write_text("1")
        self.assertIn("waiting for 1 open babel requests", self.run_once())
        active.unlink()
        self.assertIn("restarted library", self.run_once())
        self.accounts("DELETE FROM enrichment_jobs", "DELETE FROM email_outbox")
        (self.live / "babel/data/vault/uploads/item/.incoming-1").unlink()
        self.jobs("INSERT INTO jobs VALUES ('a', 'downloading')")
        self.commit({"babel/server_text.py": WORDING % ("babel two", True)})
        self.assertIn("restarted babel, worker, mail", self.run_once())

    def test_an_unreadable_queue_counts_as_busy(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        self.jobs("ALTER TABLE jobs RENAME TO gone")
        self.assertIn("downloads could not be read", self.run_once())

    def leave_an_interrupted_write(self, name):
        source = self.live / name
        files = (source, source.with_name(source.name + "-journal"))
        with contextlib.closing(sqlite3.connect(source)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS filler (text TEXT)")
            conn.commit()
            conn.execute("PRAGMA cache_size=1")
            conn.executemany("INSERT INTO filler VALUES (?)", [("x" * 1000,)] * 200)
            interrupted = [path.read_bytes() for path in files]
        for path, data in zip(files, interrupted):
            path.write_bytes(data)
        with contextlib.closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as conn:
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly database"):
                conn.execute("SELECT count(*) FROM filler")

    def test_a_write_that_a_killed_service_left_behind_does_not_count_as_busy(self):
        name = "babel/data/user-library.sqlite3"
        self.leave_an_interrupted_write(name)
        self.assertEqual(self.site().busy(), [])
        self.assertEqual(go_live.rows(self.live / name, "SELECT count(*) FROM filler"), [(0,)])

    def test_a_write_that_a_killed_service_left_behind_does_not_stop_the_backup(self):
        name, target = "babel/data/user-library.sqlite3", self.root / "copy.db"
        self.leave_an_interrupted_write(name)
        go_live.copy_database(self.live / name, target)
        self.assertEqual(go_live.rows(target, "SELECT count(*) FROM filler"), [(0,)])

    def test_reading_a_missing_database_does_not_create_it(self):
        missing = self.live / "missing.db"
        self.assertRaises(sqlite3.OperationalError, go_live.rows, missing, "SELECT 1")
        self.assertFalse(missing.exists())

    def test_a_long_wait_raises_one_card_and_the_owner_can_skip_it(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        self.jobs("INSERT INTO jobs VALUES ('a', 'queued')")
        with patch.object(go_live, "WAIT_ALERT_SECONDS", -1):
            self.run_once()
            self.run_once()
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("Took", self.run_once(even_if_busy=True))

    def test_an_unhealthy_version_is_rolled_back(self):
        self.switched_over()
        bad = self.commit({"wording.py": WORDING % ("two", False)})
        self.assertIn("Rolled back to " + self.first[:7], self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.site().pin), ("one", self.first))
        self.assertEqual((self.state["mode"], self.state["verified"], len(self.alerts)), ("on", self.first, 1))
        self.tasks.log.clear()
        self.assertIn("Waiting for a version that changes library", self.run_once())
        self.assertEqual((self.tasks.log, len(self.alerts)), ([], 1))
        self.assertNotEqual(bad, self.first)

    def test_a_crashing_service_takes_its_whole_version_back(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True), "babel/mail_connector.py": "raise RuntimeError('broken')\n"})
        began = time.monotonic()
        with patch.multiple(go_live, START_SECONDS=90, STEADY_SECONDS=5):
            self.assertIn("mail stopped again (exit 1). Rolled back", self.run_once())
        self.assertLess(time.monotonic() - began, 60)
        self.assertEqual(self.answer("library", "/text"), "one")
        site = self.site()
        self.assertTrue(all(site.running(s) and site.run_record(s)["commit"] == self.first for s in go_live.SERVICES if not s.periodic))

    def test_a_rollback_leaves_services_that_never_moved_alone(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        self.run_once()
        worker = self.site().run_record(go_live.SERVICES[2])
        self.assertEqual(worker["commit"], self.first)
        self.commit({"babel/server.py": "raise RuntimeError('broken')\n", "babel/worker.py": WORKER + "\n"})
        self.assertIn("babel stopped again (exit 1). Rolled back", self.run_once())
        self.assertEqual(self.site().run_record(go_live.SERVICES[2]), worker)

    def test_a_newer_version_goes_live_only_if_it_changes_what_failed(self):
        self.switched_over()
        self.commit({"wording.py": CRASH})
        self.assertIn("FAILED: library", self.run_once())
        self.tasks.log.clear()
        self.commit({"babel/server_text.py": WORDING % ("babel two", True), "live-ui/src/main.tsx": "two\n"})
        self.assertIn("Waiting for a version that changes library", self.run_once())
        self.assertEqual((self.tasks.log, self.site().pin), ([], self.first))
        fixed = self.commit({"wording.py": WORDING % ("three", True)})
        self.assertIn("Took " + fixed[:7], self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.answer("babel", "/text")), ("three", "babel two"))
        self.assertEqual((self.answer("library", "/"), self.run_once(), len(self.alerts)), (library_page("two").decode(), "Current", 1))
        self.assertNotIn("failed", self.state)

    def test_an_older_version_is_never_tried_after_a_failed_one(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        self.commit({"wording.py": CRASH})
        self.assertIn("FAILED", self.run_once())
        self.assertIn("Waiting for a version", self.run_once())
        self.assertEqual(self.site().pin, self.first)

    def test_a_third_failure_in_a_row_stops_the_tool(self):
        self.switched_over()
        results = []
        for text in ("two", "three", "four"):
            self.commit({"wording.py": WORDING % (text, True)})
            with patch.object(go_live.Site, "confirm", side_effect=[go_live.Failure("odd"), None]):
                results.append(self.run_once().split(":")[0])
        self.assertEqual((results, self.state["mode"], len(self.alerts)), (["FAILED", "FAILED", "STOPPED"], "stopped", 3))
        self.assertIn("STOPPED", self.run_once())
        go_live.launcher.write_json(self.home / "state.json", self.state)
        self.call("--mode", "on")
        self.state = go_live.launcher.read_json(self.home / "state.json")
        self.assertIn("Took", self.run_once())

    def test_a_failed_version_opens_one_issue_without_the_error_text(self):
        self.switched_over()
        (self.live / "babel/secrets.env").write_text("BABEL_SECRET=made-up-secret-value\n")
        crash = "import time\ntime.sleep(0.2)\nraise SystemExit('made-up-secret-value in C:/private/folder')\n"
        bad = self.commit({"babel/mail_connector.py": crash, "babel/server_text.py": WORDING % ("babel two", True)})
        go_live.launcher.write_json(self.home / "state.json", self.state)
        with patch.multiple(go_live, START_SECONDS=60, STEADY_SECONDS=5):
            self.assertEqual([self.call(), self.call()], [0, 0])
        issue, = self.issues
        self.assertEqual((issue["title"], issue["labels"]), ("Going live fails for mail", ["bug", go_live.issues.QUEUE]))
        for expected in (bad, self.first, "| mail | 1 |", "- `babel/mail_connector.py`", "- `babel/server_text.py`"):
            self.assertIn(expected, issue["body"])
        for private in ("made-up", "private", str(self.root), "stopped again"):
            self.assertNotIn(private, issue["body"])
        self.wake.assert_called_once()
        state = go_live.launcher.read_json(self.home / "state.json")
        self.assertNotIn("issue", state)
        self.assertEqual(state["issueResult"], "Filed: " + issue["url"])
        self.assertIn("Last issue: Filed: " + issue["url"], go_live.status(self.site(), state))

    def test_a_failed_page_opens_an_issue_with_its_own_files_only(self):
        self.switched_over()
        self.commit({"live-ui/src/main.tsx": "broken\n", "babel/frontend/src/main.tsx": "two\n", "docs.md": "text\n"})
        self.assertIn("FAILED: the build broke", self.run_once())
        self.assertIn("Filed", go_live.file_issue(self.state))
        self.assertEqual(self.issues[0]["title"], "Going live fails for library page")
        self.assertIn("| library page | none |", self.issues[0]["body"])
        self.assertIn("`live-ui/src/main.tsx`", self.issues[0]["body"])
        self.assertNotRegex(self.issues[0]["body"], "frontend|docs.md|the build broke")

    def test_a_second_failure_of_the_same_part_adds_no_issue_while_one_is_open(self):
        self.switched_over()
        for text in ("two", "three"):
            self.commit({"wording.py": "TEXT = %r\n" % text + CRASH})
            self.assertIn("FAILED", self.run_once())
            result = go_live.file_issue(self.state)
        self.assertIn("Already open", result)
        self.assertEqual(len(self.issues), 1)

    def test_an_issue_waits_for_github_and_is_dropped_once_a_fix_is_live(self):
        self.switched_over()
        self.commit({"wording.py": CRASH})
        self.run_once()
        with patch.object(go_live.issues, "gh", side_effect=RuntimeError("no network")):
            self.assertIn("tries again", go_live.file_issue(self.state))
            self.assertIn("issue", self.state)
            cards = len(self.alerts)
            late = {**self.state, "issue": {**self.state["issue"], "until": 0}}
            self.assertIn("no network", go_live.file_issue(late))
        self.assertEqual((len(self.alerts), "issue" in late), (cards + 1, False))
        self.commit({"wording.py": WORDING % ("three", True)})
        self.assertIn("Took", self.run_once())
        self.assertNotIn("issue", self.state)

    def test_an_issue_with_private_text_is_refused_and_raises_a_card(self):
        state = {"issue": {"title": "Going live fails for mail", "body": "Write to someone@example.com about this failure", "until": time.time() + 60}}
        self.assertIn("email address", go_live.file_issue(state))
        self.assertEqual((self.issues, len(self.alerts), "issue" in state), ([], 1, False))

    def test_a_run_keeps_its_lock_until_everything_is_written(self):
        self.switched_over()
        go_live.launcher.write_json(self.home / "state.json", self.state)
        self.commit({"wording.py": CRASH})
        seen = []

        def look(*args):
            seen.append((go_live.launcher.hold_lock(self.home / "go-live.lock"), go_live.launcher.read_json(self.home / "state.json").get("failed", {}).get("parts")))
            return "Filed: here"

        with patch.object(go_live.issues, "new_issue", side_effect=look):
            self.call()
        self.assertEqual(seen, [(None, ["library"])])

    def test_two_restarts_within_a_second_are_told_apart(self):
        self.switched_over()
        mail, pids = go_live.SERVICES[3], []
        for _ in range(2):
            self.site().restart(mail, self.first)
            pids.append(self.site().run_record(mail)["pid"])
        self.assertEqual((self.tasks.log, len(set(pids))), (["stop mail", "start mail"] * 2, 2))

    def test_a_failed_rollback_is_tried_again_and_the_third_stops_the_tool(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        results = []
        with patch.object(go_live.Site, "confirm", side_effect=go_live.Failure("odd")), patch.object(go_live, "DISTURBED_SECONDS", 0):
            for _ in range(go_live.FAILED_LIMIT):
                results.append(self.run_once())
        self.assertEqual([result.split(":")[0] for result in results], ["WAITING", "WAITING", "STOPPED"])
        self.assertTrue(all("odd. Rolling back to" in result for result in results))
        self.assertEqual((self.state["mode"], len(self.alerts)), ("stopped", 3))
        self.assertNotIn("issue", self.state)

    def test_a_version_goes_live_after_its_rollback_failed_once(self):
        self.switched_over()
        target = self.commit({"wording.py": WORDING % ("two", True)})
        with patch.object(go_live.Site, "confirm", side_effect=go_live.Failure("odd")):
            self.assertIn("next try is in 10 minutes", self.run_once())
        self.assertIn("WAITING", self.run_once())
        self.state["disturbed"]["until"] = 0
        self.assertIn("Took " + target[:7], self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.state["mode"]), ("two", "on"))
        self.assertNotIn("disturbed", self.state)

    def test_a_service_that_ended_is_started_again(self):
        self.switched_over()
        for mode in ("on", "stopped"):
            with self.subTest(mode):
                self.state["mode"] = mode
                self.tasks.stop(go_live.SERVICES[0].task)
                self.tasks.log.clear()
                self.run_once()
                self.assertEqual(self.tasks.log, ["start library"])
                self.assertTrue(go_live.wait_until(lambda: self.site().health(go_live.SERVICES[0]).get("ok"), 6))
                self.run_once()
                self.assertEqual((self.tasks.log, self.alerts), (["start library"], []))
                self.assertNotIn("down", self.state)

    def test_a_service_stays_down_if_the_owner_wants_it(self):
        self.switched_over()
        self.tasks.stop(go_live.SERVICES[0].task)
        self.tasks.log.clear()
        for mode in ("off", "dry-run"):
            self.state["mode"] = mode
            self.run_once()
        self.state["mode"] = "on"
        self.tasks.disabled.add("library")
        self.run_once()
        self.assertEqual(self.tasks.log, [])

    def test_a_service_that_keeps_ending_raises_one_notice(self):
        self.switched_over()
        self.tasks.stop(go_live.SERVICES[0].task)
        with patch.object(self.tasks, "start") as start:
            for _ in range(go_live.FAILED_LIMIT + 2):
                self.run_once()
        self.assertEqual((start.call_count, len(self.alerts)), (go_live.FAILED_LIMIT + 2, 1))
        self.assertIn("library does not keep running", self.alerts[0])

    def test_a_broken_build_waits_for_its_page_to_change(self):
        self.switched_over()
        self.commit({"live-ui/src/main.tsx": "broken\n"})
        self.assertIn("FAILED: the build broke", self.run_once())
        self.commit({"docs.md": "text\n"})
        with patch.object(go_live.Site, "build") as build:
            self.assertIn("Waiting for a version that changes library page", self.run_once())
        build.assert_not_called()
        self.commit({"live-ui/src/main.tsx": "two\n"})
        self.assertIn("deployed the library page", self.run_once())

    def test_an_interrupted_run_is_finished_by_the_next_one(self):
        self.switched_over()
        target = self.commit({"wording.py": WORDING % ("two", True)})
        with patch.object(go_live.Site, "restart", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_once()
        self.assertEqual((self.site().pin, self.state["verified"]), (target, self.first))
        self.assertIn("Took", self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.state["verified"]), ("two", target))

    def test_owner_changes_are_held_until_approved(self):
        self.switched_over()
        for name, text in (("sg_worker.py", "REMOTE = 2\n"), ("requirements.txt", "a==2\n"), ("live-ui/package.json", '{"a": 1}\n')):
            with self.subTest(name):
                extra = {"wording.py": "import pathlib\nWORKER = 'sg_worker.py'\n" + WORDING % (name, True)}
                held = self.commit({name: text, **extra})
                before = len(self.alerts)
                self.assertIn("HELD: " + held[:7], self.run_once())
                self.run_once()
                self.assertEqual(len(self.alerts), before + 1)
                self.assertIn(name, self.alerts[-1])
                plan = go_live.make_plan(self.site(), self.state)
                self.state["approved"] = self.state.get("approved", []) + [hold.key for hold in plan.held]
                self.assertIn("Took " + held[:7], self.run_once())

    def test_a_database_change_approved_on_github_is_backed_up_and_goes_live(self):
        self.switched_over()
        self.jobs("INSERT INTO jobs VALUES ('a', 'ready')")
        held = self.commit({"download_jobs.py": TABLES % "new", "wording.py": "import download_jobs\n" + WORDING % ("two", True)})
        self.assertIn("HELD", self.run_once())
        self.owner_approves(held)
        self.assertIn("HELD", self.run_once())
        self.state["unproven"].clear()
        self.tasks.log.clear()
        self.assertRegex(self.run_once(), "backed up swarmholler-jobs.db to .*; Took " + held[:7])
        copies = list((self.home / "backups").glob("*/*"))
        self.assertEqual([copy.name for copy in copies], ["swarmholler-jobs.db"])
        self.assertEqual(go_live.rows(copies[0], "SELECT * FROM jobs"), [("a", "ready")])
        self.assertEqual((self.answer("library", "/text"), self.run_once()), ("two", "Current"))

    def test_without_a_backup_a_database_change_does_not_go_live(self):
        self.switched_over()
        held = self.commit({"download_jobs.py": TABLES % "new", "wording.py": "import download_jobs\n" + WORDING % ("two", True)})
        self.owner_approves(held)
        with patch.object(go_live, "copy_database", side_effect=go_live.Failure("the disk is odd")) as copy:
            for _ in range(3):
                self.assertIn("the backup failed: the disk is odd", self.run_once())
        self.assertEqual((copy.call_count, len(self.alerts), self.tasks.log, self.site().pin), (1, 1, [], self.first))
        self.assertEqual(list((self.home / "backups").iterdir()), [])
        self.state["backupFailed"]["until"] = 0
        self.assertIn("Took " + held[:7], self.run_once())

    def test_a_backup_that_differs_is_refused(self):
        source, target = self.live / "swarmholler-jobs.db", self.root / "copy.db"
        self.jobs("PRAGMA journal_mode=WAL", "INSERT INTO jobs VALUES ('a', 'ready')")
        go_live.copy_database(source, target)
        self.assertEqual(go_live.rows(target, "SELECT * FROM jobs"), [("a", "ready")])
        with patch.object(go_live, "contents", side_effect=[1, 2]), self.assertRaisesRegex(go_live.Failure, "not a true copy"):
            go_live.copy_database(source, self.root / "other.db")
        self.assertRaises(OSError, self.site().back_up, "abc", ["missing.db"])
        with patch.object(go_live, "BACKUP_SPARE_BYTES", 1 << 60), self.assertRaisesRegex(go_live.Failure, "free space"):
            self.site().back_up("abc", ["swarmholler-jobs.db"])

    def test_only_a_recorded_approval_by_the_owner_counts(self):
        head = self.owner_approves("abc")
        self.assertTrue(go_live.owner_reviewed(head))
        checks, runs, reviews = "commits/%s/check-runs" % head, "actions/runs", "actions/runs/7/approvals"
        cases = (
            (checks, {"check_runs": [{"app": {"slug": "github-actions"}, "conclusion": "skipped"}]}),
            (checks, {"check_runs": [{"app": {"slug": "another-app"}, "conclusion": "success"}]}),
            (runs, {"workflow_runs": [{"id": 7, "path": ".github/workflows/other.yml"}]}),
            (reviews, []),
            (reviews, [{"state": "rejected", "user": {"login": go_live.base.GITHUB_LOGIN}, "environments": [{"name": "owner-approval"}]}]),
            (reviews, [{"state": "approved", "user": {"login": "someone-else"}, "environments": [{"name": "owner-approval"}]}]),
            (reviews, [{"state": "approved", "user": {"login": go_live.base.GITHUB_LOGIN}, "environments": [{"name": "other"}]}]),
        )
        for path, reply in cases:
            with self.subTest(path=path, reply=reply), patch.dict(self.github, {path: reply}):
                self.assertFalse(go_live.owner_reviewed(head))

    def test_every_commit_behind_a_database_change_needs_the_approval(self):
        self.switched_over()
        first = self.commit({"download_jobs.py": TABLES % "new", "wording.py": "import download_jobs\n" + WORDING % ("two", True)})
        self.owner_approves(first)
        from_live_folder = self.commit({"download_jobs.py": TABLES % "newer"})
        self.commit({"download_jobs.py": TABLES % "newer" + "OTHER = 1\n"})
        self.assertIn("Took " + first[:7], self.run_once())
        self.assertIn("HELD", self.run_once())
        self.state["unproven"].clear()
        self.owner_approves(from_live_folder)
        self.assertIn("Took", self.run_once())

    def test_going_live_waits_for_the_approval_that_the_merge_check_asks_for(self):
        self.switched_over()
        first = self.commit({"download_jobs.py": COLUMNS % "'a',", "wording.py": "import download_jobs\n" + WORDING % ("two", True)})
        self.owner_approves(first)
        self.assertIn("Took " + first[:7], self.run_once())
        second = self.commit({"download_jobs.py": COLUMNS % "'a', 'b'"})
        self.assertEqual(go_live.owner_only.reasons(first, second, self.live), ["download_jobs.py (database schema)"])
        self.assertIn("HELD", self.run_once())
        self.assertIn("download_jobs.py", self.alerts[-1])
        self.owner_approves(second)
        self.state["unproven"].clear()
        self.assertIn("Took " + second[:7], self.run_once())

    def test_github_approval_is_enough_for_the_page_setup_but_not_for_manual_work(self):
        self.switched_over()
        worker = {"wording.py": "import pathlib\nWORKER = 'sg_worker.py'\n" + WORDING % ("two", True)}
        self.commit(worker)
        self.assertIn("HELD", self.run_once())
        self.state["approved"] = [hold.key for hold in go_live.make_plan(self.site(), self.state).held]
        self.assertIn("Took", self.run_once())
        setup = self.commit({"live-ui/package.json": '{"a": 1}\n', "live-ui/src/main.tsx": "two\n"})
        self.owner_approves(setup)
        self.assertIn("deployed the library page", self.run_once())
        for name, text in (("sg_worker.py", "REMOTE = 3\n"), ("requirements.txt", "a==3\n")):
            with self.subTest(name):
                self.owner_approves(self.commit({name: text}))
                self.assertIn("HELD", self.run_once())

    def test_rewritten_history_raises_one_card(self):
        self.switched_over()
        go_live.launcher.write_json(self.home / "state.json", self.state)
        self.g("commit", "-q", "--amend", "-m", "rewritten")
        self.g("push", "-q", "--force", "origin", "main")
        with patch.object(go_live, "Tasks", return_value=self.tasks):
            self.call()
            self.assertEqual(self.alerts, [])
            for _ in range(3):
                self.call()
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("main no longer contains the running version", self.alerts[0])
        self.assertEqual(self.tasks.log, [])

    def test_a_tested_change_before_a_held_one_still_goes_live(self):
        self.switched_over()
        fine = self.commit({"wording.py": WORDING % ("two", True)})
        self.commit({"requirements.txt": "a==2\n"})
        self.assertIn("Took " + fine[:7], self.run_once())
        self.assertIn("HELD", self.run_once())

    def test_an_approved_database_change_is_never_rolled_back(self):
        self.switched_over()
        held = self.commit({"wording.py": TABLES % "new" + CRASH})
        self.assertIn("HELD", self.run_once())
        self.state["approved"] = [hold.key for hold in go_live.make_plan(self.site(), self.state).held]
        self.assertIn("was not rolled back", self.run_once())
        self.assertEqual((self.site().pin, self.state["mode"]), (held, "on"))
        fixed = self.commit({"wording.py": WORDING % ("three", True)})
        self.assertIn("Took " + fixed[:7], self.run_once())
        self.assertEqual(self.answer("library", "/text"), "three")

    def test_a_page_change_is_deployed_without_a_restart(self):
        self.switched_over()
        self.commit({"live-ui/src/main.tsx": "two\n"})
        self.assertIn("deployed the library page", self.run_once())
        self.assertEqual((self.answer("library", "/"), self.tasks.log), (library_page("two").decode(), []))
        self.assertEqual(len(list((self.home / "pages/library/releases").glob("*.html"))), 1)
        self.assertEqual((self.live / "index.html").read_bytes(), library_page("one"))
        self.assertEqual(self.run_once(), "Current")

    def test_a_page_that_is_not_served_as_built_is_put_back(self):
        self.switched_over()
        self.commit({"babel/frontend/src/main.tsx": "two\n"})
        with patch.object(go_live.Site, "served", return_value="something else"):
            self.assertIn("the previous page is back", self.run_once())
        self.assertEqual(self.answer("babel", "/"), babel_page("one").decode())
        self.assertEqual((self.state["mode"], self.run_once(), len(self.alerts)), ("on", "FAILED: the babel page was not served as built; the previous page is back. Waiting for a version that changes babel page", 1))

    def test_a_broken_build_changes_nothing(self):
        self.switched_over()
        self.commit({"live-ui/src/main.tsx": "broken\n", "wording.py": WORDING % ("two", True)})
        self.assertIn("the build broke", self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.tasks.log, self.site().pin), ("one", [], self.first))

    def test_a_disabled_service_is_left_alone(self):
        self.switched_over()
        self.tasks.stop(go_live.SERVICES[0].task)
        self.tasks.disabled.add("library")
        self.tasks.log.clear()
        self.commit({"wording.py": WORDING % ("two", True)})
        self.assertIn("Took", self.run_once())
        self.assertEqual(self.tasks.log, [])

    def test_tampering_is_reported_and_nothing_goes_live(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        copy = self.home / "releases" / self.first / "wording.py"
        original = copy.read_bytes()
        copy.write_bytes(original + b"EDITED = 1\n")
        for _ in range(4):
            self.assertIn("the release copy was edited: wording.py", self.run_once())
        self.assertEqual(len(self.alerts), 1)
        copy.write_bytes(original)
        self.tasks.direct.add("babel")
        self.assertIn("no longer starts through the release folder", self.run_once())
        self.assertEqual(self.tasks.log, [])

    def test_dry_run_and_off_change_nothing(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True), "live-ui/src/main.tsx": "two\n"})
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file() and p.suffix != ".lock"}
        self.state["mode"] = "dry-run"
        result, lines = go_live.scheduled_run(self.site(), self.state)
        self.assertEqual(result, "DRY RUN")
        self.assertIn("  library: restart (wording.py)", lines)
        self.assertIn("  library page: build and deploy", lines)
        self.state["mode"] = "off"
        self.assertEqual(self.run_once(), "OFF")
        after = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file() and p.suffix != ".lock"}
        self.assertEqual((before, self.tasks.log), (after, []))

    def test_dry_run_works_before_the_switch(self):
        lines = go_live.preview(self.site(), {}, False)
        self.assertIn("Nothing blocks the switch.", lines)
        self.assertFalse(self.home.exists())

    def test_the_switch_waits_for_live_edits_to_reach_main(self):
        (self.live / "babel/server_text.py").write_text(WORDING % ("unreviewed", True))
        with self.assertRaisesRegex(go_live.Failure, "babel/server_text.py"):
            go_live.prepare(self.site(), {})
        self.assertFalse(self.home.exists())

    def test_installing_again_updates_the_tool_but_not_the_running_version(self):
        self.switched_over()
        newer = self.commit({"tools/go_live.py": (ROOT / "tools/go_live.py").read_text(encoding="utf-8") + "\nNEWER = 1\n", "wording.py": WORDING % ("two", True)})
        launch_service.write_json(self.home / "tool.json", {"current": {"id": "older", "commit": self.first}})
        go_live.prepare(self.site(), self.state)
        guard = go_live.tool_guard.Guard(self.home)
        self.assertEqual(guard.current, {"id": "", "commit": newer})
        self.assertEqual(guard.config["installer"], go_live.tool_guard.installer_id(self.home / "releases" / newer))
        self.assertEqual({p.name for p in (self.home / "guard").iterdir()}, set(go_live.tool_guard.GUARD_FILES))
        self.assertIn("NEWER = 1", (self.home / "tools/go_live.py").read_text(encoding="utf-8"))
        self.assertEqual((self.site().pin, self.state["mode"]), (self.first, "on"))
        self.assertNotEqual(newer, self.first)

    def call(self, *args):
        with patch.object(go_live, "Tasks", return_value=self.tasks):
            return go_live.main(["--live", str(self.live), "--home", str(self.home), *args])

    def test_services_are_not_restarted_while_a_new_launcher_is_unproven(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        launch_service.write_json(self.home / "tool.json", {"launcher": {"since": time.time()}})
        self.assertIn("waiting until the new service launcher has started a job", self.run_once())
        self.assertEqual(self.tasks.log, [])
        launch_service.write_json(self.home / "tool.json", {"launcher": None})
        self.assertIn("restarted library", self.run_once())

    def test_a_server_that_does_not_answer_counts_as_busy(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        with patch.object(go_live.Site, "health", return_value={}):
            self.assertIn("waiting for an answer from library", self.run_once())
        self.assertEqual(self.tasks.log, [])

    def test_waiting_builds_nothing(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True), "live-ui/src/main.tsx": "two\n"})
        self.jobs("INSERT INTO jobs VALUES ('a', 'downloading')")
        with patch.object(go_live.Site, "build") as build:
            self.assertIn("waiting for 1 downloads", self.run_once())
        build.assert_not_called()

    def test_any_error_during_the_switch_rolls_back(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True)})
        with patch.object(go_live.Site, "confirm", side_effect=[OSError("odd"), None]):
            self.assertIn("odd. Rolled back", self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.state["mode"]), ("one", "on"))
        self.assertNotIn("failed", self.state)
        with patch.object(go_live.subprocess, "run", side_effect=subprocess.TimeoutExpired("schtasks.exe", 60)):
            for command in (go_live.Tasks().stop, go_live.Tasks().start, go_live.Tasks().state, go_live.Tasks().command):
                self.assertRaisesRegex(go_live.Disturbance, "did not answer", command, "any")
        with patch.object(go_live.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"access is denied")):
            self.assertRaisesRegex(go_live.Disturbance, "could not be started: access is denied", go_live.Tasks().start, "any")

    def test_a_windows_error_before_a_switch_is_tried_again(self):
        self.switched_over()
        target = self.commit({"wording.py": WORDING % ("two", True)})
        plan = go_live.make_plan(self.site(), self.state)
        with patch.object(go_live, "make_plan", return_value=plan), patch.object(self.tasks, "state", side_effect=go_live.Disturbance("Task Scheduler did not answer")):
            self.assertIn("WAITING: Task Scheduler did not answer. The cause is this PC", self.run_once())
        self.assertEqual((self.tasks.log, self.state["mode"], self.alerts), ([], "on", []))
        self.assertIn("next try", self.run_once())
        self.assertEqual(self.tasks.log, [])
        self.state["disturbed"]["until"] = 0
        self.assertIn("Took " + target[:7], self.run_once())
        self.assertNotIn("disturbed", self.state)

    def test_a_windows_error_during_a_switch_does_not_blame_the_version(self):
        self.switched_over()
        target = self.commit({"wording.py": WORDING % ("two", True)})
        start, broken = self.tasks.start, [True]

        def fail_once(name):
            if broken:
                broken.clear()
                raise go_live.Disturbance("the task could not be started")
            start(name)

        with patch.object(self.tasks, "start", side_effect=fail_once):
            self.assertIn("could not be started. Rolled back to", self.run_once())
        self.assertEqual((self.answer("library", "/text"), self.state["mode"], self.alerts), ("one", "on", []))
        self.assertTrue({"failed", "issue"}.isdisjoint(self.state))
        self.state["disturbed"]["until"] = 0
        self.assertIn("Took " + target[:7], self.run_once())
        self.assertEqual(self.answer("library", "/text"), "two")

    def test_a_windows_error_after_a_database_change_is_finished_by_the_next_try(self):
        self.switched_over()
        target = self.commit({"wording.py": TABLES % "new" + WORDING % ("two", True)})
        self.state["approved"] = [hold.key for hold in go_live.make_plan(self.site(), self.state).held]
        with patch.object(go_live.Site, "confirm", side_effect=go_live.Disturbance("Task Scheduler did not answer")):
            self.assertIn("was not rolled back", self.run_once())
        self.assertEqual((self.site().pin, self.state["verified"], "failed" in self.state), (target, self.first, False))
        self.state["disturbed"]["until"] = 0
        self.assertIn("Took " + target[:7], self.run_once())
        self.assertEqual(self.answer("library", "/text"), "two")

    def test_repeated_windows_errors_wait_longer_and_raise_one_card(self):
        waits = []
        for _ in range(12):
            go_live.try_again_later(self.state, "odd")
            waits.append(round(self.state["disturbed"]["until"] - time.time()))
        self.assertEqual((waits[:3], waits[-1], len(self.alerts)), ([600, 1200, 2400], go_live.WAIT_ALERT_SECONDS, 1))

    def test_a_server_that_is_silent_during_a_page_deploy_does_not_blame_the_page(self):
        self.switched_over()
        self.commit({"babel/frontend/src/main.tsx": "two\n"})
        with patch.object(go_live.Site, "served", return_value=""):
            self.assertIn("WAITING: the babel page was not served", self.run_once())
        self.state["disturbed"]["until"] = 0
        self.assertIn("deployed the babel page", self.run_once())

    def test_a_rollback_tries_every_service(self):
        self.switched_over()
        self.commit({"wording.py": WORDING % ("two", True), "babel/server_text.py": CRASH})
        restart = go_live.Site.restart

        def stuck(site, service, commit):
            if service.name == "library" and commit == self.first:
                raise go_live.Failure("library is stuck")
            return restart(site, service, commit)

        with patch.object(go_live.Site, "restart", stuck):
            self.assertRegex(self.run_once(), "Rolling back to .* failed too: library is stuck")
        self.assertEqual(self.answer("babel", "/text"), "babel one")

    def test_a_page_of_a_disabled_service_waits_for_it(self):
        self.switched_over()
        library = go_live.SERVICES[0].task
        self.tasks.stop(library)
        self.tasks.disabled.add("library")
        self.commit({"live-ui/src/main.tsx": "two\n"})
        self.run_once()
        self.assertEqual((self.run_once(), self.state["mode"]), ("Current", "on"))
        self.tasks.disabled.clear()
        self.tasks.start(library)
        self.assertTrue(go_live.wait_until(lambda: self.site().health(go_live.SERVICES[0]).get("ok"), 6))
        self.assertIn("deployed the library page", self.run_once())

    def test_repeated_errors_raise_one_card(self):
        self.switched_over()
        go_live.launcher.write_json(self.home / "state.json", self.state)
        with patch.object(go_live, "TROUBLE_RUNS", 2), patch.object(go_live, "scheduled_run", side_effect=RuntimeError("odd")):
            self.assertEqual([self.call() for _ in range(3)], [1, 1, 1])
        self.assertEqual(len(self.alerts), 1)
        with patch.object(go_live, "scheduled_run", return_value=("Current", [])):
            self.call()
        self.assertNotIn("troubleRuns", go_live.launcher.read_json(self.home / "state.json"))

    def test_the_owner_waits_for_a_run_in_progress_but_a_run_does_not(self):
        self.switched_over()
        lock = go_live.launcher.hold_lock(self.home / "go-live.lock")
        with patch.object(go_live, "scheduled_run") as run:
            self.assertEqual(self.call(), 0)
        run.assert_not_called()
        ending = threading.Timer(0.5, lock.close)
        ending.start()
        self.addCleanup(ending.join)
        self.assertEqual(self.call("--mode", "off"), 0)
        self.assertEqual(go_live.launcher.read_json(self.home / "state.json")["mode"], "off")

    def test_the_installer_can_wait_for_work_to_end(self):
        self.switched_over()
        self.assertEqual(self.call("--wait-idle", "--wait-minutes", "0"), 0)
        self.jobs("INSERT INTO jobs VALUES ('a', 'downloading')")
        self.assertEqual(self.call("--wait-idle", "--wait-minutes", "0"), 1)

    def test_going_back_keeps_the_page_and_leaves_services_that_never_moved_alone(self):
        self.switched_over()
        self.commit({"live-ui/src/main.tsx": "two\n"})
        self.run_once()
        worker = go_live.SERVICES[2].task
        self.tasks.stop(worker)
        self.tasks.processes["worker"] = subprocess.Popen([PYTHON, "-c", "import time; time.sleep(60)"])
        self.tasks.log.clear()
        go_live.hand_back(self.site(), 0)
        self.assertEqual(self.tasks.log, ["stop library", "start library", "stop babel", "start babel", "stop mail", "start mail"])
        self.assertEqual((self.live / "index.html").read_bytes(), library_page("two"))
        self.assertEqual([p.read_bytes() for p in (self.home / "pages/library/live-folder").glob("*.html")], [library_page("one")])

    def test_going_back_tries_every_service(self):
        self.switched_over()
        stop = self.tasks.stop

        def stuck(name):
            if name == go_live.SERVICES[1].task:
                raise go_live.Failure("babel is stuck")
            stop(name)

        with patch.object(self.tasks, "stop", stuck), self.assertRaisesRegex(go_live.Failure, "babel is stuck"):
            go_live.hand_back(self.site(), 0)
        self.assertEqual([line for line in self.tasks.log if line.startswith("start")], ["start library", "start worker", "start mail"])

    def test_installing_after_going_back_starts_afresh(self):
        self.switched_over()
        self.state["mode"] = "off"
        (self.home / go_live.SAVED_TASKS).unlink()
        newer = self.commit({"wording.py": WORDING % ("two", True), "index.html": library_page("two").decode()})
        edited = self.live / "wording.py"
        edited.write_text("edited = 1\n")
        with self.assertRaisesRegex(go_live.Failure, "live files differ"):
            go_live.prepare(self.site(), self.state)
        self.assertEqual(self.site().pin, self.first)
        self.g("checkout", "--", "wording.py")
        go_live.prepare(self.site(), self.state)
        self.assertEqual((self.site().pin, self.state), (newer, {"mode": "dry-run"}))
        self.assertEqual((self.home / "pages/library/index.html").read_bytes(), library_page("two"))

    def test_old_releases_are_pruned_but_never_a_running_one(self):
        self.switched_over()
        for number in range(6):
            self.commit({"wording.py": WORDING % (number, True)})
            self.run_once()
        kept = {p.name for p in (self.home / "releases").iterdir()}
        self.assertIn(self.first, kept)
        self.assertEqual(len(kept), go_live.KEEP_RELEASES + 2)

    def test_the_launcher_refuses_to_start_without_the_real_data(self):
        self.switched_over()
        self.tasks.stop(go_live.SERVICES[0].task)
        (self.live / "swarmholler-jobs.db").rename(self.live / "moved.db")
        with self.assertRaisesRegex(launch_service.Refused, "data is missing: swarmholler-jobs.db"):
            launch_service.launch(self.home, "library", [])
        self.assertFalse((self.live / "swarmholler-jobs.db").exists())
        self.assertEqual(self.site().stray_data(self.first), [])

    def test_two_copies_of_a_service_cannot_run_together(self):
        self.switched_over()
        with patch.object(launch_service, "LOCK_WAIT_SECONDS", 0), self.assertRaisesRegex(launch_service.Refused, "already running"):
            launch_service.launch(self.home, "mail", [])

    def test_data_inside_a_release_copy_is_noticed(self):
        self.switched_over()
        (self.home / "releases" / self.first / "babel/data").mkdir()
        self.assertEqual(self.site().stray_data(self.first), ["babel/data"])


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(go_live.base, "ROOT", ROOT))

    def loaded(self, name):
        paths = [p for folder in (ROOT, ROOT / "babel") for p in folder.iterdir() if p.is_file()]
        site = go_live.Site(ROOT, ROOT / "unused")
        site._trees["here"] = {p.relative_to(ROOT).as_posix(): p.relative_to(ROOT).as_posix() for p in paths}
        site.text = lambda blob: (ROOT / blob).read_text(encoding="utf-8")
        return set(site.loaded("here", next(s for s in go_live.SERVICES if s.name == name)))

    def test_loaded_files_cover_what_each_service_imports(self):
        for name, folder, module in (("library", "", "webapp"), ("babel", "babel", "server"), ("worker", "babel", "worker"), ("mail", "babel", "mail_connector"), ("reading-room", "babel", "reading_room_sync")):
            code = (
                "import sys, pathlib; root = pathlib.Path(sys.argv[1]); sys.path.insert(0, str(root / sys.argv[2])); __import__(sys.argv[3])\n"
                "for m in list(sys.modules.values()):\n"
                "    p = getattr(m, '__file__', None)\n"
                "    p = p and pathlib.Path(p)\n"
                "    if p and p.parent in (root, root / 'babel'): print(p.relative_to(root).as_posix())"
            )
            with tempfile.TemporaryDirectory() as data:
                env = {**os.environ, "SWARMHOLLER_DATA_ROOT": data, "BABEL_DATA_DIR": data}
                out = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT), folder, module], env=env, stdout=subprocess.PIPE, check=True).stdout.decode()
            imported = set(out.split())
            self.assertGreater(len(imported), 1)
            self.assertEqual(imported - self.loaded(name), set(), name)

    def test_files_that_services_read_or_load_late_are_covered(self):
        self.assertLessEqual({"swarmholler", "spelling.py", "papers.py", "sg_worker.py", "zlib3.py", "data_home.py"}, self.loaded("library"))
        self.assertLessEqual({"babel/studio_api.py", "babel/schema.sql", "data_home.py", "instance_lock.py"}, self.loaded("babel"))
        self.assertLessEqual({"babel/enrichment.schema.json", "babel/worker-system-prompt.md"}, self.loaded("worker"))
        self.assertLessEqual({"babel/repository_sync.py", "babel/repository_extras.py", "babel/repositories.py"}, self.loaded("worker"))
        self.assertNotIn("index.html", self.loaded("library"))
        self.assertNotIn("babel/worker.py", self.loaded("babel"))

    def test_each_table_change_backs_up_its_own_database(self):
        self.assertEqual(go_live.database_of("babel/repositories.py"), "babel/data/repositories.sqlite3")
        self.assertEqual(go_live.database_of("babel/schema.sql"), go_live.USER_LIBRARY)
        self.assertEqual(go_live.database_of("manycopies_live.py"), "manycopies_live.db")
        self.assertEqual(go_live.database_of("proquest_live.py"), "proquest_live.db")
        self.assertEqual((go_live.database_of("zlib_live.py"), go_live.database_of("other.py")), ("zlib_live.db", ""))

    def test_a_database_that_its_service_did_not_make_yet_needs_no_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            site = go_live.Site(Path(folder) / "live", Path(folder) / "home")
            self.assertEqual(list(site.back_up("a" * 40, ["babel/data/repositories.sqlite3", "manycopies_live.db", "proquest_live.db"]).iterdir()), [])
            with self.assertRaises(FileNotFoundError):
                site.back_up("b" * 40, [go_live.USER_LIBRARY])

    def test_only_the_search_side_loads_the_remote_worker(self):
        for name in ("babel", "worker", "mail", "reading-room"):
            self.assertNotIn("sg_worker.py", self.loaded(name), name)

    def test_a_release_copy_without_data_refuses_to_run(self):
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / "data_home.py", folder)
            (Path(folder) / "RELEASE.json").write_text("{}")
            env = {k: v for k, v in os.environ.items() if k != "SWARMHOLLER_DATA_ROOT"}
            code = "import data_home; print(data_home.data_root())"
            refused = subprocess.run([sys.executable, "-B", "-c", code], cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertIn(b"release copy without data", refused.stderr)
            allowed = subprocess.run([sys.executable, "-B", "-c", code], cwd=folder, env={**env, "SWARMHOLLER_DATA_ROOT": str(ROOT)}, stdout=subprocess.PIPE)
            self.assertEqual(Path(allowed.stdout.decode().strip()), ROOT)

    def test_the_babel_page_gate(self):
        self.assertEqual(deploy_ui.babel_gate_failures(babel_page("fine")), [])
        self.assertEqual(deploy_ui.babel_gate_failures((ROOT / "babel/frontend/dist-live/index.html").read_bytes()), [])
        self.assertTrue(deploy_ui.babel_gate_failures((ROOT / "babel/frontend/index.html").read_bytes()))
        self.assertTrue(deploy_ui.babel_gate_failures(library_page("wrong page")))


if __name__ == "__main__":
    unittest.main()
