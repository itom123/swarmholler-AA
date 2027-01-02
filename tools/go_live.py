#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_sync as base
import deploy_ui
import issues
import launch_service as launcher
import owner_only
import tool_guard

HERE = Path(__file__).resolve().parent.parent
MODES = ("off", "dry-run", "on")
TOOL_FILES = ("tools/go_live.py", "tools/launch_service.py", "tools/auto_sync.py", "tools/deploy_ui.py", "tools/issues.py", "tools/owner_only.py", "tools/tool_guard.py")
LOOK_BACK = 20
KEEP_RELEASES = 3
STOP_SECONDS = 45
START_SECONDS = 150
STEADY_SECONDS = 20
IDLE_GAP_SECONDS = 10
UPLOAD_FRESH_SECONDS = 30 * 60
WAIT_ALERT_SECONDS = 6 * 3600
TROUBLE_RUNS = 15
FAILED_LIMIT = 3
BACKUP_RETRY_SECONDS = 3600
BACKUP_SPARE_BYTES = 1 << 30
UNPROVEN_SECONDS = 3600
ISSUE_RETRY_SECONDS = 24 * 3600
ISSUE_FILES = 40
DISTURBED_SECONDS = 600
APPROVAL_WORKFLOW = ".github/workflows/owner-approval.yml"
APPROVAL_ENVIRONMENT = "owner-approval"
TASK_SECONDS = 60
BUILD_SECONDS = 15 * 60
BUILD_CORES = 4
POLL_SECONDS = 0.5
HEALTH = {"library": "/api/health", "babel": "/api/v2/health"}
CALLED_BY = {"library": ("library",), "babel": ("babel", "library")}
JOB_STATES = ("queued", "resolving", "downloading", "verifying", "converting")
STRAY_DATA = ("*.db", "*.sqlite3", "babel/data", "babel/logs", "downloads", "logs", "manifests", "aa-index")


class Failure(Exception):
    part = ""


class Disturbance(Failure):
    pass


@dataclass(frozen=True)
class Service:
    name: str
    task: str
    folders: tuple[str, ...]
    requirements: str
    periodic: bool = False


SERVICES = (
    Service("library", "Swarmholler Library (loopback 8743)", ("",), "requirements.txt"),
    Service("babel", "Babel Library Service", ("babel/", ""), "babel/requirements.txt"),
    Service("worker", "Babel Enrichment Worker", ("babel/", ""), "babel/requirements.txt"),
    Service("mail", "Babel Mail Connector", ("babel/", ""), "babel/requirements.txt"),
    Service("reading-room", "Babel Reading Room Sync", ("babel/", ""), "babel/requirements.txt", periodic=True),
)


@dataclass(frozen=True)
class Page:
    name: str
    app: str
    served_copy: str
    gate: Callable[[bytes], list[str]]


PAGES = (
    Page("library", "live-ui", "index.html", deploy_ui.gate_failures),
    Page("babel", "babel/frontend", "babel/frontend/dist-live/index.html", deploy_ui.babel_gate_failures),
)
BUILD_SETUP = ("package.json", "package-lock.json", "vite.config.ts")
SAVED_TASKS = "saved-tasks.json"
PAGE_FILES = (*BUILD_SETUP, "index.html", "tsconfig.json")
USER_LIBRARY = "babel/data/user-library.sqlite3"
DATABASES = {
    "download_jobs.py": "swarmholler-jobs.db",
    "zlib_accounts.py": "data/zlib-accounts/account_pool.db",
    "zlib_live.py": "zlib_live.db",
    "manycopies_live.py": "manycopies_live.db",
    "proquest_live.py": "proquest_live.db",
    "babel/repositories.py": "babel/data/repositories.sqlite3",
}

MADE_BY_SERVICES = ("babel/data/repositories.sqlite3", "manycopies_live.db", "proquest_live.db")


@dataclass(frozen=True)
class Hold:
    key: str
    path: str
    reason: str
    database: bool = False
    manual: bool = False


class Tasks:
    def _call(self, args: list[str], **options: Any) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=TASK_SECONDS,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **options,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise Disturbance("Task Scheduler did not answer (%s)" % type(exc).__name__) from exc

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return self._call(["schtasks.exe", *args], stderr=subprocess.STDOUT)

    def stop(self, name: str) -> None:
        self._run("/End", "/TN", name)

    def start(self, name: str) -> None:
        proc = self._run("/Run", "/TN", name)
        if proc.returncode:
            raise Disturbance("%s could not be started: %s" % (name, proc.stdout.decode("utf-8", "replace").strip()[:200]))

    def state(self, name: str) -> str:
        script = "$t = Get-ScheduledTask -TaskName $env:SWARMHOLLER_TASK -ErrorAction SilentlyContinue; if ($t) { [int]$t.State }"
        proc = self._call(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "SWARMHOLLER_TASK": name}, stderr=subprocess.DEVNULL,
        )
        return {"1": "disabled", "2": "queued", "3": "ready", "4": "running"}.get(proc.stdout.decode().strip(), "missing")

    def command(self, name: str) -> str:
        proc = self._run("/Query", "/TN", name, "/XML")
        text = proc.stdout.replace(b"\0", b"").decode("utf-8", "replace")
        found = re.search(r"<Arguments>(.*?)</Arguments>", text, re.S)
        return found.group(1) if found and not proc.returncode else ""


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def loaded_names(source: str, folders: tuple[str, ...], tree: dict[str, str]) -> set[str]:
    module = ast.parse(source)
    nodes = list(ast.walk(module))
    by_name = any(isinstance(node, ast.Attribute) and node.attr == "import_module" for node in nodes)
    modules: set[str] = set()
    found: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules.add(node.module.split(".")[0])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if by_name:
                modules.add(node.value)
            found.update(folder + node.value for folder in folders)
    for name in modules:
        path = next((folder + name + ".py" for folder in folders if folder + name + ".py" in tree), None)
        if path:
            found.add(path)
    pages = {page.served_copy for page in PAGES}
    return {path for path in found if path in tree and path not in pages}


@contextlib.contextmanager
def few_cores(count: int):
    if sys.platform != "win32":
        yield
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
    kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    process = kernel.GetCurrentProcess()
    current, system = ctypes.c_size_t(), ctypes.c_size_t()
    kernel.GetProcessAffinityMask(process, ctypes.byref(current), ctypes.byref(system))
    chosen = [bit for bit in range(64) if current.value >> bit & 1][:count]
    changed = bool(chosen) and kernel.SetProcessAffinityMask(process, sum(1 << bit for bit in chosen))
    try:
        yield
    finally:
        if changed:
            kernel.SetProcessAffinityMask(process, current.value)


def wait_until(check: Callable[[], bool], seconds: float, pause: float | None = None) -> bool:
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS if pause is None else pause)
    return True


def fetch(url: str, timeout: float = 10) -> tuple[int, bytes]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except OSError:
        return 0, b""


def fetch_json(url: str) -> dict[str, Any]:
    status, body = fetch(url)
    try:
        value = json.loads(body) if status == 200 else {}
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def rows(path: Path, query: str, values: tuple = ()) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as conn:
        return conn.execute(query, values).fetchall()


def database_of(path: str) -> str:
    return DATABASES.get(path) or (USER_LIBRARY if path.startswith("babel/") else "")


def contents(conn: sqlite3.Connection) -> dict[str, Any]:
    entries = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    tables = [name for kind, name, sql in entries if kind == "table" and not str(sql).upper().startswith("CREATE VIRTUAL")]
    counts = {name: conn.execute('SELECT count(*) FROM "%s"' % name.replace('"', '""')).fetchone()[0] for name in tables}
    return {"entries": entries, "counts": counts}


def copy_database(source: Path, target: Path) -> None:
    with (
        contextlib.closing(sqlite3.connect(source.as_uri() + "?mode=rw", uri=True, timeout=10)) as old,
        contextlib.closing(sqlite3.connect(target)) as new,
    ):
        old.execute("BEGIN")
        expected = contents(old)
        old.backup(new)
        new.execute("PRAGMA journal_mode=DELETE")
        if new.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or contents(new) != expected:
            raise Failure("the backup of %s is not a true copy" % source.name)


def short(commit: str) -> str:
    return commit[:7] or "nothing"


def github(path: str) -> Any:
    return json.loads(base.gh("api", "repos/%s/%s" % (base.REPO_SLUG, path)))


def owner_reviewed(head: str) -> bool:
    checks = github("commits/%s/check-runs?check_name=hold&per_page=50" % head)["check_runs"]
    if not any(check["app"]["slug"] == "github-actions" and check["conclusion"] == "success" for check in checks):
        return False
    runs = github("actions/runs?head_sha=%s&event=pull_request&per_page=50" % head)["workflow_runs"]
    return any(
        review["state"] == "approved" and review["user"]["login"] == base.GITHUB_LOGIN
        and any(place["name"] == APPROVAL_ENVIRONMENT for place in review["environments"])
        for run in runs if run["path"] == APPROVAL_WORKFLOW
        for review in github("actions/runs/%d/approvals" % run["id"])
    )


class Site:
    def __init__(self, live: Path, home: Path, tasks: Tasks | None = None):
        self.live, self.home = Path(live), Path(home)
        self.tasks = tasks or Tasks()
        self.config = launcher.read_json(self.home / "config.json")
        self._trees: dict[str, dict[str, str]] = {}
        self._texts: dict[str, str] = {}
        self._loaded: dict[tuple[str, str], dict[str, str]] = {}
        base.ROOT = self.live

    @property
    def installed(self) -> bool:
        return bool(self.config.get("live"))

    @property
    def pin(self) -> str:
        return str(launcher.read_json(self.home / "pin.json").get("commit") or "")

    def set_pin(self, commit: str) -> None:
        launcher.write_json(self.home / "pin.json", {"commit": commit, "since": base.utc_now()})

    def task(self, service: Service) -> str:
        return (self.config.get("tasks") or {}).get(service.name, service.task)

    def url(self, name: str) -> str:
        return str(self.config.get(name + "_url") or {"library": "http://127.0.0.1:8743", "babel": "http://127.0.0.1:8750"}[name])

    def tree(self, commit: str) -> dict[str, str]:
        if commit not in self._trees:
            entries = base.git("ls-tree", "-r", "-z", commit).split("\0")
            self._trees[commit] = {e.split("\t", 1)[1]: e.split()[2] for e in entries if "\t" in e}
        return self._trees[commit]

    def text(self, blob: str) -> str:
        if blob not in self._texts:
            self._texts[blob] = base.run([base.GIT, "cat-file", "blob", blob]).stdout.decode("utf-8", "replace")
        return self._texts[blob]

    def loaded(self, commit: str, service: Service) -> dict[str, str]:
        key = (commit, service.name)
        if key not in self._loaded:
            tree = self.tree(commit)
            pending, seen = [launcher.ENTRIES[service.name][0]], {}
            while pending:
                path = pending.pop()
                if path in seen or path not in tree:
                    continue
                seen[path] = tree[path]
                if path.endswith(".py") and path != "sg_worker.py" or path == "swarmholler":
                    pending.extend(loaded_names(self.text(tree[path]), service.folders, tree))
            self._loaded[key] = seen
        return self._loaded[key]

    def changed(self, service: Service, old: str, new: str) -> list[str]:
        before, after = self.loaded(old, service) if old else {}, self.loaded(new, service)
        return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))

    def holds(self, old: str, new: str) -> list[Hold]:
        before, after = self.tree(old), self.tree(new)
        found: dict[str, Hold] = {}

        def hold(path: str, reason: str, database: bool = False, manual: bool = False) -> None:
            pair = "%s %s %s" % (path, before.get(path), after.get(path))
            manual = manual or database and not database_of(path)
            found[path] = Hold(hashlib.sha256(pair.encode()).hexdigest()[:12], path, reason, database, manual)

        for path in sorted({path for service in SERVICES for path in self.changed(service, old, new)}):
            if path == "sg_worker.py":
                hold(path, "the remote worker", manual=True)
            elif owner_only.changes_schema(path, *(self.content(side, path).encode() for side in (old, new))):
                hold(path, "the database schema" if path.endswith(".sql") else "code that creates or changes tables", True)
        for path in sorted({service.requirements for service in SERVICES}):
            if before.get(path) != after.get(path):
                hold(path, "Python dependencies", manual=True)
        for page in PAGES:
            for path in ("%s/%s" % (page.app, name) for name in BUILD_SETUP):
                if before.get(path) != after.get(path):
                    hold(path, "the page build setup")
        return list(found.values())

    def parents(self, commit: str) -> list[str]:
        return base.git("rev-list", "--parents", "--max-count=1", commit).split()[1:]

    def content(self, commit: str, path: str) -> str:
        blob = self.tree(commit).get(path)
        return self.text(blob) if blob else ""

    def needs_approval(self, commit: str, path: str) -> bool:
        if not owner_only.reads_database(path):
            return True
        after = self.content(commit, path).encode()
        return all(owner_only.changes_schema(path, self.content(parent, path).encode(), after) for parent in self.parents(commit))

    def owner_approved(self, commit: str) -> bool:
        if len(self.parents(commit)) != 1:
            return False
        for pull in github("commits/%s/pulls" % commit):
            if pull["merged_at"] and pull["merge_commit_sha"] == commit and pull["base"]["ref"] == base.MAIN_BRANCH:
                return owner_reviewed(pull["head"]["sha"])
        return False

    def approved_on_github(self, hold: Hold, old: str, new: str) -> bool:
        if hold.manual:
            return False
        commits = base.git("rev-list", "--full-history", "%s..%s" % (old, new), "--", hold.path).split()
        changing = [commit for commit in commits if self.needs_approval(commit, hold.path)]
        return bool(changing) and all(self.owner_approved(commit) for commit in changing)

    def back_up(self, commit: str, files: list[str]) -> Path:
        folder = self.home / "backups" / ("%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), short(commit)))
        folder.mkdir(parents=True)
        try:
            for name in files:
                source = self.live / name
                if not source.exists() and name in MADE_BY_SERVICES:
                    continue
                if shutil.disk_usage(folder).free < 2 * source.stat().st_size + BACKUP_SPARE_BYTES:
                    raise Failure("there is not enough free space")
                copy_database(source, folder / source.name)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return folder

    def page_key(self, commit: str, page: Page) -> str:
        wanted = {page.app + "/" + name for name in PAGE_FILES}
        files = [(p, b) for p, b in sorted(self.tree(commit).items()) if p in wanted or p.startswith(page.app + "/src/")]
        return hashlib.sha256(json.dumps(files).encode()).hexdigest()[:16]

    def newer_green(self, current: str, known: list[str]) -> Iterator[str]:
        span = "refs/remotes/origin/" + base.MAIN_BRANCH
        commits = base.git("rev-list", "--first-parent", "--max-count=%d" % LOOK_BACK, span, *(["^" + current] if current else [])).split()
        for commit in commits:
            if current and not base.is_ancestor(current, commit):
                continue
            if commit in known or base.ci_state(commit) == "success":
                yield commit

    def release(self, commit: str) -> Path:
        return self.home / "releases" / commit

    def export(self, commit: str) -> Path:
        target = self.release(commit)
        if launcher.read_json(target / launcher.MARKER).get("commit") == commit:
            return target
        staged = self.home / "releases" / (".%s.new" % commit[:12])
        for leftover in (staged, target):
            if leftover.exists():
                shutil.rmtree(leftover)
        staged.mkdir(parents=True)
        archive = base.run([base.GIT, "archive", "--format=tar", commit], timeout=300).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(staged, filter="data")
        wrong = self.altered(staged, commit)
        if wrong:
            raise Failure("the release copy of %s does not match git: %s" % (short(commit), ", ".join(wrong[:5])))
        launcher.write_json(staged / launcher.MARKER, {"commit": commit})
        os.replace(staged, target)
        return target

    def altered(self, folder: Path, commit: str) -> list[str]:
        wrong = []
        for path, blob in sorted({item for service in SERVICES for item in self.loaded(commit, service).items()}):
            try:
                if blob_id((folder / path).read_bytes()) != blob:
                    wrong.append(path)
            except OSError:
                wrong.append(path)
        return wrong

    def stray_data(self, commit: str) -> list[str]:
        folder, tracked = self.release(commit), self.tree(commit)
        found = {p.relative_to(folder).as_posix() for pattern in STRAY_DATA for p in (folder.rglob(pattern) if "*" in pattern else [folder / pattern]) if p.exists()}
        return sorted(p for p in found if p not in tracked and not any(name.startswith(p + "/") for name in tracked))

    def prune(self, state: dict[str, Any]) -> None:
        folder = self.home / "releases"
        kept = {self.pin, str(state.get("verified") or "")} | {str(self.run_record(s).get("commit")) for s in SERVICES if self.running(s)}
        old = [p for p in folder.iterdir() if re.fullmatch(r"[0-9a-f]{40}", p.name) and p.name not in kept]
        for path in sorted(old, key=lambda p: p.stat().st_mtime, reverse=True)[KEEP_RELEASES:]:
            shutil.rmtree(path, ignore_errors=True)

    def running(self, service: Service) -> bool:
        lock = launcher.hold_lock(launcher.lock_path(self.home, service.name))
        if lock is None:
            return True
        lock.close()
        return False

    def run_record(self, service: Service) -> dict[str, Any]:
        return launcher.read_json(launcher.run_path(self.home, service.name))

    def busy(self, names: set[str] | None = None, answers: bool = True) -> list[str]:
        reasons = []

        def matters(*owners: str) -> bool:
            return names is None or not names.isdisjoint(owners)

        library = self.live / "babel" / "data" / "user-library.sqlite3"
        checks = (
            ("library", "downloads", self.live / "swarmholler-jobs.db", "SELECT count(*) FROM jobs WHERE status IN (%s)" % ",".join("?" * len(JOB_STATES)), JOB_STATES),
            ("worker", "enrichment jobs", library, "SELECT count(*) FROM enrichment_jobs WHERE status IN ('queued','running')", ()),
            ("babel", "upload sessions", library, "SELECT count(*) FROM upload_sessions WHERE state IN ('initiated','uploading','completing')", ()),
            ("mail", "unsent mails", library, "SELECT count(*) FROM email_outbox WHERE status IN ('queued','sending')", ()),
        )
        for owner, label, path, query, values in checks:
            if not matters(owner):
                continue
            try:
                count = rows(path, query, values)[0][0]
            except (sqlite3.Error, OSError) as exc:
                reasons.append("%s could not be read (%s)" % (label, exc))
                continue
            if count:
                reasons.append("%d %s" % (count, label))
        uploads = self.live / "babel" / "data" / "vault" / "uploads"
        fresh = 0
        for path in uploads.glob("*/.incoming-*"):
            with contextlib.suppress(OSError):
                fresh += time.time() - path.stat().st_mtime < UPLOAD_FRESH_SECONDS
        if fresh and matters("babel"):
            reasons.append("%d uploads" % fresh)
        for service in SERVICES:
            if service.name in HEALTH and matters(*CALLED_BY[service.name]) and self.installed and self.running(service):
                health = self.health(service)
                if health.get("ok") is not True:
                    reasons += ["an answer from %s" % service.name] if answers else []
                elif health.get("active"):
                    reasons.append("%d open %s requests" % (health["active"], service.name))
        return reasons

    def disabled(self, name: str) -> bool:
        return any(s.name == name and self.tasks.state(self.task(s)) == "disabled" for s in SERVICES)

    def health(self, service: Service) -> dict[str, Any]:
        return fetch_json(self.url(service.name) + HEALTH[service.name])

    def unhealthy(self, service: Service, commit: str, since: float) -> str:
        record = self.run_record(service)
        if record.get("commit") != commit or float(record.get("started") or 0) < since - 1:
            return "%s has not started from %s" % (service.name, short(commit))
        if not self.running(service):
            return "%s stopped again (exit %s)" % (service.name, record.get("exit"))
        if service.name in HEALTH:
            health = self.health(service)
            if health.get("ok") is not True or health.get("release") != commit:
                return "%s does not answer its health check" % service.name
            if fetch(self.url(service.name) + "/")[0] != 200:
                return "%s does not serve its page" % service.name
        elif service.name == "worker":
            started = float(record["started"])
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(started)) + ".%03dZ" % (started % 1 * 1000)
            query = "SELECT count(*) FROM worker_heartbeats WHERE last_seen > ? AND state IN ('idle','running')"
            try:
                beating = rows(self.live / "babel" / "data" / "user-library.sqlite3", query, (stamp,))[0][0]
            except (sqlite3.Error, OSError):
                beating = 0
            if not beating:
                return "worker sends no heartbeat"
        return ""

    def restart(self, service: Service, commit: str) -> float:
        name, since, last = self.task(service), time.time(), self.run_record(service).get("started")

        def new_run() -> dict[str, Any]:
            record = self.run_record(service)
            fresh = record.get("started") != last and float(record.get("started") or 0) >= since - 1
            return record if fresh and record.get("commit") == commit else {}

        def replaced() -> bool:
            record = new_run()
            return bool(record) and not record.get("ended")

        def gave_up() -> bool:
            return bool(new_run().get("ended"))

        self.tasks.stop(name)
        ended = wait_until(lambda: replaced() or not self.running(service) and self.tasks.state(name) != "running", STOP_SECONDS)
        if not replaced():
            self.tasks.start(name)
        if not ended:
            raise Disturbance("%s did not stop in time" % service.name)
        if not wait_until(lambda: gave_up() or bool(new_run()) and not self.unhealthy(service, commit, since), START_SECONDS) or gave_up():
            raise Failure(self.unhealthy(service, commit, since) or "%s started too slowly" % service.name)
        return since

    def confirm(self, started: dict[Service, float], commit: str) -> None:
        if not started:
            return
        pids = {service: self.run_record(service).get("pid") for service in started}
        time.sleep(STEADY_SECONDS)
        for service, since in started.items():
            problem = self.unhealthy(service, commit, since)
            if problem or self.run_record(service).get("pid") != pids[service]:
                failure = Failure(problem or "%s restarted by itself" % service.name)
                failure.part = service.name
                raise failure
        stray = self.stray_data(commit)
        if stray:
            raise Failure("data appeared inside the release copy: " + ", ".join(stray[:5]))

    def build(self, page: Page, commit: str) -> Path:
        source = self.export(commit) / page.app
        work = self.home / "build" / page.name
        work.mkdir(parents=True, exist_ok=True)
        for item in work.iterdir():
            if item.name in ("node_modules", ".installed"):
                continue
            shutil.rmtree(item) if item.is_dir() else item.unlink()
        shutil.copytree(source, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns("node_modules", "dist-live", "dist-proto", "releases"))
        npm, node = shutil.which("npm"), shutil.which("node")
        if not npm or not node:
            raise Disturbance("npm was not found")
        packages = "".join(blob_id((work / name).read_bytes()) for name in ("package.json", "package-lock.json"))
        marker = work / ".installed"
        with few_cores(BUILD_CORES):
            if not marker.is_file() or marker.read_text() != packages or not (work / "node_modules").is_dir():
                marker.unlink(missing_ok=True)
                try:
                    self.build_step([npm, "ci", "--no-audit", "--no-fund"], work, "npm ci")
                except Failure as exc:
                    raise base.Pause(str(exc)) from exc
                marker.write_text(packages)
            self.build_step([npm, "run", "typecheck"], work, "typecheck")
            self.build_step([node, str(work / "node_modules/vite/bin/vite.js"), "build", "--mode", "live", "--outDir", "dist-live", "--emptyOutDir"], work, "build")
        built = work / "dist-live" / "index.html"
        problems = page.gate(built.read_bytes()) if built.is_file() else ["no page was built"]
        if problems:
            raise Failure("the %s page was refused: %s" % (page.name, "; ".join(problems)))
        return built

    def build_step(self, args: list[str], cwd: Path, label: str) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        try:
            proc = subprocess.run(
                args, cwd=cwd, env=base.BASE_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=BUILD_SECONDS, creationflags=flags,
            )
        except subprocess.TimeoutExpired as exc:
            raise Failure("%s in %s took too long" % (label, cwd.name)) from exc
        if proc.returncode:
            raise Failure("%s failed for the %s page: %s" % (label, cwd.name, proc.stdout.decode("utf-8", "replace").strip()[-400:]))

    def served(self, page: Page) -> str:
        status, body = fetch(self.url(page.name) + "/", timeout=30)
        return deploy_ui.sha256_bytes(body) if status == 200 else ""

    def deploy(self, page: Page, built: Path) -> str:
        folder = self.home / "pages" / page.name
        target, releases, record = folder / "index.html", folder / "releases", self.home / "pages" / "deployments.md"
        wanted = deploy_ui.sha256_file(built)
        if target.is_file() and deploy_ui.sha256_file(target) == wanted:
            return "unchanged"
        deploy_ui.deploy(built, target, releases, record, gate=page.gate)
        shown = self.served(page)
        if shown != wanted:
            deploy_ui.rollback(target, releases, record)
            raise (Failure if shown else Disturbance)("the %s page was not served as built; the previous page is back" % page.name)
        return "deployed"


def busy_twice(site: Site, names: set[str] | None = None, answers: bool = True) -> list[str]:
    reasons = site.busy(names, answers)
    if not reasons:
        time.sleep(IDLE_GAP_SECONDS)
        reasons = site.busy(names, answers)
    return reasons


@dataclass
class Plan:
    origin: str
    target: str
    newest: str
    affected: dict[str, list[str]]
    pages: list[Page]
    held: list[Hold]
    database: bool
    files: list[str] = field(default_factory=list)
    trying: list[str] = field(default_factory=list)
    stuck: bool = False
    exits: dict[str, int] = field(default_factory=dict)
    disturbed: bool = False

    @property
    def empty(self) -> bool:
        return self.origin == self.target and not self.pages


def repaired(site: Site, failed: dict[str, Any], commit: str) -> bool:
    before, parts = failed["commit"], failed["parts"]
    return commit != before and (
        any(s.name in parts and site.changed(s, before, commit) for s in SERVICES)
        or any(p.name + " page" in parts and site.page_key(before, p) != site.page_key(commit, p) for p in PAGES)
    )


def cleared(site: Site, state: dict[str, Any], hold: Hold, old: str, new: str) -> bool:
    if hold.key in (state.get("approved") or []):
        return True
    unproven = state.setdefault("unproven", {})
    if hold.manual or time.time() < unproven.get(hold.key, 0):
        return False
    if site.approved_on_github(hold, old, new):
        state["approved"] = [*(state.get("approved") or []), hold.key][-200:]
        unproven.pop(hold.key, None)
        return True
    unproven[hold.key] = time.time() + UNPROVEN_SECONDS
    return False


def make_plan(site: Site, state: dict[str, Any]) -> Plan:
    origin = str(state.get("verified") or site.pin)
    if origin and not base.is_ancestor(origin, base.remote_tip(base.MAIN_BRANCH)):
        raise base.Review("main no longer contains the running version %s" % short(origin))
    known = list(state.get("green") or [])
    failed = state.get("failed") or {}
    target, held, green = origin, [], []
    for commit in site.newer_green(origin, known):
        green.append(commit)
        if commit == failed.get("commit"):
            break
        if failed and not repaired(site, failed, commit):
            continue
        waiting = [hold for hold in site.holds(origin, commit) if not cleared(site, state, hold, origin, commit)]
        if not waiting:
            target = commit
            break
        held = held or waiting
    affected = {
        s.name: files for s in SERVICES
        if (files := site.changed(s, origin, target) or (site.changed(s, site.pin, target) if origin != target else []))
    }
    state["green"] = list(dict.fromkeys(green + known))[:LOOK_BACK]
    deployed = state.get("pages") or {}
    broken = failed.get("parts") or [] if failed and not repaired(site, failed, target) else []
    pages = [
        page for page in PAGES
        if deployed.get(page.name) != site.page_key(target, page) and page.name + " page" not in broken and not site.disabled(page.name)
    ]
    changes = [hold.path for hold in site.holds(origin, target) if hold.database] if origin != target else []
    files = sorted({database_of(path) for path in changes} - {""})
    return Plan(origin, target, green[0] if green else origin, affected, pages, held, bool(changes), files)


def roll_back(site: Site, plan: Plan, services: list[Service], cause: Exception) -> str:
    if plan.database:
        return "%s. This version changes the database, so it was not rolled back; the services stay on %s" % (cause, short(plan.target))
    site.set_pin(plan.origin)
    started: dict[Service, float] = {}
    problems = []
    for service in services:
        if site.running(service) and site.run_record(service).get("commit") != plan.target:
            continue
        try:
            started[service] = site.restart(service, plan.origin)
        except Exception as exc:
            problems.append(str(exc))
    try:
        site.confirm(started, plan.origin)
    except Exception as exc:
        problems.append(str(exc))
    if problems:
        plan.stuck = True
        return "%s. Rolling back to %s failed too: %s" % (cause, short(plan.origin), "; ".join(problems))
    return "%s. Rolled back to %s" % (cause, short(plan.origin))


def exit_codes(site: Site, plan: Plan) -> dict[str, int]:
    records = {s.name: site.run_record(s) for s in SERVICES if s.name in plan.trying}
    return {
        name: record["exit"] for name, record in records.items()
        if record.get("commit") == plan.target and record.get("ended") and isinstance(record.get("exit"), int)
    }


def issue_about(site: Site, plan: Plan) -> dict[str, Any]:
    before, after = site.tree(plan.origin), site.tree(plan.target)
    apps = tuple(page.app + "/" for page in PAGES if page.name + " page" in plan.trying)
    files = {path for name in plan.trying for path in plan.affected.get(name, [])}
    files |= {path for path in before.keys() | after.keys() if path.startswith(apps) and before.get(path) != after.get(path)}
    listed = sorted(files)
    lines = [
        "The go-live tool could not take `%s` live, although CI passed on it. The last good version is `%s`." % (plan.target, plan.origin),
        "", "| Part that failed | Exit code |", "|---|---|",
        *("| %s | %s |" % (name, plan.exits.get(name, "none")) for name in plan.trying),
    ]
    if listed:
        lines += ["", "Files of these parts that changed between the two versions:", "", *("- `%s`" % path for path in listed[:ISSUE_FILES])]
        lines += ["- and %d more" % (len(listed) - ISSUE_FILES)] if len(listed) > ISSUE_FILES else []
    lines += [
        "", "The error text stays on the workstation, because this repository is public.",
        "", "Find what stops these parts on a Windows workstation while CI passes. A service must start, answer its health check "
        "within %d seconds and keep running. A page must build and pass its checks. Correct the cause and add a test. "
        "If the code is not the cause, change nothing and say so." % START_SECONDS,
    ]
    return {"title": "Going live fails for %s" % ", ".join(plan.trying), "body": "\n".join(lines), "until": time.time() + ISSUE_RETRY_SECONDS}


def back_up_first(site: Site, state: dict[str, Any], plan: Plan) -> str:
    try:
        folder = site.back_up(plan.target, plan.files)
    except (Failure, OSError, sqlite3.Error) as exc:
        reason = "%s changes a database and waits, because the backup failed: %s" % (short(plan.target), exc)
        state["backupFailed"] = {"commit": plan.target, "until": time.time() + BACKUP_RETRY_SECONDS, "reason": reason}
        tell(state, "backup-" + short(plan.target), reason)
        raise base.Pause(reason) from exc
    state.pop("backupFailed", None)
    return "backed up %s to %s" % (", ".join(Path(name).name for name in plan.files), folder.name)


def forget_failures(state: dict[str, Any]) -> None:
    for key in ("failed", "issue", "disturbed"):
        state.pop(key, None)


def carry_out(site: Site, state: dict[str, Any], plan: Plan, even_if_busy: bool = False) -> str:
    disturbed = state.get("disturbed") or {}
    if time.time() < float(disturbed.get("until") or 0):
        raise base.Pause(disturbed["reason"])
    services = [s for s in SERVICES if s.name in plan.affected and not s.periodic and not site.disabled(s.name)]

    def hold_while(look: Callable[[], list[str]]) -> None:
        reasons = [] if even_if_busy or not services else look()
        if reasons:
            raise base.Pause("%s is ready; waiting for %s" % (short(plan.target), ", ".join(reasons)))

    names, answers = {service.name for service in services}, site.pin == plan.origin
    failed = state.get("backupFailed") or {}
    if failed.get("commit") == plan.target and time.time() < failed["until"]:
        raise base.Pause(failed["reason"])
    if services and launcher.read_json(site.home / "tool.json").get("launcher"):
        raise base.Pause("%s is ready; waiting until the new service launcher has started a job" % short(plan.target))
    hold_while(lambda: site.busy(names, answers))
    site.export(plan.target)
    built = {}
    for page in plan.pages:
        plan.trying = [page.name + " page"]
        built[page] = site.build(page, plan.target)
    done = []
    if plan.origin != plan.target:
        hold_while(lambda: busy_twice(site, names, answers))
        if plan.files:
            done.append(back_up_first(site, state, plan))
        site.set_pin(plan.target)
        started: dict[Service, float] = {}
        try:
            for service in services:
                plan.trying = [service.name]
                started[service] = site.restart(service, plan.target)
            plan.trying = [service.name for service in services]
            site.confirm(started, plan.target)
        except Exception as exc:
            plan.disturbed = not isinstance(exc, Failure) or isinstance(exc, Disturbance)
            if isinstance(exc, Failure) and exc.part:
                plan.trying = [exc.part]
            plan.exits = exit_codes(site, plan)
            raise Failure(roll_back(site, plan, services, exc)) from exc
        state["verified"] = plan.target
        forget_failures(state)
        done.append("Took %s live" % short(plan.target))
        if services:
            done.append("restarted " + ", ".join(s.name for s in services))
    for page, path in built.items():
        plan.trying = [page.name + " page"]
        if site.deploy(page, path) == "deployed":
            done.append("deployed the %s page" % page.name)
        state.setdefault("pages", {})[page.name] = site.page_key(plan.target, page)
    site.prune(state)
    return "; ".join(done) or "Current"


def standing_problems(site: Site) -> list[str]:
    problems = []
    for service in SERVICES:
        if "launch_service.py" not in site.tasks.command(site.task(service)):
            problems.append("the task '%s' no longer starts through the release folder" % site.task(service))
    wrong = site.altered(site.release(site.pin), site.pin)
    if wrong:
        problems.append("the release copy was edited: " + ", ".join(wrong[:5]))
    return problems


def describe(site: Site, plan: Plan) -> list[str]:
    lines = []
    if plan.origin == plan.target:
        lines.append("Services: nothing to take live, %s is current" % short(plan.origin))
    else:
        lines.append("Version: %s -> %s" % (short(plan.origin), short(plan.target)))
        for service in SERVICES:
            files = plan.affected.get(service.name)
            if not files:
                lines.append("  %s: not affected" % service.name)
            else:
                action = "uses it at its next run" if service.periodic else "restart"
                lines.append("  %s: %s (%s)" % (service.name, action, ", ".join(files[:6]) + (" and %d more" % (len(files) - 6) if len(files) > 6 else "")))
    lines += ["  %s page: build and deploy" % page.name for page in plan.pages]
    lines += ["  backup first: %s" % name for name in plan.files]
    lines += ["  held for the owner: %s (%s)" % (hold.path, hold.reason) for hold in plan.held]
    return lines


def switch_blockers(site: Site, target: str) -> list[str]:
    problems = []
    differing: dict[str, None] = {}
    for service in SERVICES:
        entry, needed = launcher.ENTRIES[service.name]
        if entry not in site.tree(target):
            problems.append("%s is not on main yet" % entry)
            continue
        if site.tasks.state(site.task(service)) == "missing":
            problems.append("the task '%s' does not exist" % site.task(service))
        problems += ["%s is missing in the live folder" % name for name in needed if not (site.live / name).is_file()]
        for path, blob in site.loaded(target, service).items():
            file = site.live / path
            if not file.is_file() or base.git("hash-object", "--", path) != blob:
                differing[path] = None
    if differing:
        problems.append("these live files differ from main %s: %s" % (short(target), ", ".join(sorted(differing))))
    return list(dict.fromkeys(problems))


def preview(site: Site, state: dict[str, Any], build: bool) -> list[str]:
    lines = ["DRY RUN: nothing is restarted, deployed or changed."]
    if site.installed:
        plan = make_plan(site, state)
        lines += describe(site, plan)
        target, pages = plan.target, plan.pages
        lines += ["Problem: " + problem for problem in standing_problems(site)]
    else:
        target, pages = next(site.newer_green("", []), ""), list(PAGES)
        if not target:
            return lines + ["No commit on main has passed CI yet."]
        lines.append("The services still run from the live folder. Switching over would pin all of them to main %s." % short(target))
        for service in SERVICES:
            files = site.loaded(target, service)
            lines.append("  %s: loads %d files; task '%s' is %s" % (service.name, len(files), site.task(service), site.tasks.state(site.task(service))))
        blockers = switch_blockers(site, target)
        lines += ["Blocks the switch: " + problem for problem in blockers] or ["Nothing blocks the switch."]
    reasons = site.busy()
    lines.append("Would wait for: " + ", ".join(reasons) if reasons else "Idle: no downloads, uploads, enrichment jobs or unsent mail.")
    if build:
        for page in pages:
            with tempfile.TemporaryDirectory(prefix="go-live-", ignore_cleanup_errors=True) as folder:
                trial = Site(site.live, Path(folder), site.tasks)
                trial.config = site.config
                digest = deploy_ui.sha256_file(trial.build(page, target))
            same = digest == site.served(page)
            lines.append("%s page: builds and passes its checks; %s" % (page.name, "identical to the page being served" if same else "differs from the page being served"))
    return lines


def prepare(site: Site, state: dict[str, Any]) -> list[str]:
    target = next(site.newer_green("", []), "")
    if not target:
        raise Failure("no commit on main has passed CI yet")
    first = not site.pin or not (site.home / SAVED_TASKS).is_file()
    if first:
        blockers = switch_blockers(site, target)
        if blockers:
            raise Failure("not ready to switch:\n  " + "\n  ".join(blockers))
    release = site.export(target)
    copies = [(name, site.home / name) for name in TOOL_FILES]
    copies += [("tools/" + name, site.home / "guard" / name) for name in tool_guard.GUARD_FILES]
    for name, copy in copies:
        copy.parent.mkdir(parents=True, exist_ok=True)
        staged = copy.with_name(copy.name + ".new")
        shutil.copyfile(release / name, staged)
        os.replace(staged, copy)
    port = re.search(r"--port\s+(\d+)", site.tasks.command(site.task(SERVICES[0])))
    settings = site.live / "babel" / ".env"
    babel_port = re.search(r"^BABEL_BIND_PORT=(\d+)", settings.read_text(encoding="utf-8"), re.M)
    site.config = {
        **site.config, "live": str(site.live), "toolCommit": target, "installer": tool_guard.installer_id(release),
        "library_url": "http://127.0.0.1:%s" % (port.group(1) if port else site.config.get("library_url", ":8743").rsplit(":", 1)[1]),
        "babel_url": "http://127.0.0.1:%s" % (babel_port.group(1) if babel_port else "8750"),
    }
    (site.home / "tool.json").unlink(missing_ok=True)
    launcher.write_json(site.home / "config.json", site.config)
    lines = ["Installed the tool from main %s in %s" % (short(target), site.home)]
    if first:
        site.set_pin(target)
        state.pop("pages", None)
        state.pop("verified", None)
        forget_failures(state)
        state["mode"] = "dry-run"
        for page in PAGES:
            copy = site.home / "pages" / page.name / "index.html"
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(site.live / page.served_copy, copy)
        lines.append("Pinned the services to main %s and copied the pages being served" % short(target))
    return lines


def wait_idle(site: Site, wait_minutes: float) -> list[str]:
    reasons: list[str] = []

    def idle() -> bool:
        reasons[:] = busy_twice(site)
        return not reasons

    if not wait_until(idle, wait_minutes * 60, pause=15):
        raise Failure("still waiting for " + ", ".join(reasons))
    return ["Nothing is in progress"]


def switch_over(site: Site, state: dict[str, Any], wait_minutes: float) -> list[str]:
    services = [s for s in SERVICES if not s.periodic]
    wait_idle(site, wait_minutes)
    started = {service: site.restart(service, site.pin) for service in services}
    site.confirm(started, site.pin)
    state["verified"] = site.pin
    return ["All services run from main %s" % short(site.pin)]


def hand_back(site: Site, wait_minutes: float, even_if_busy: bool = False) -> list[str]:
    if not even_if_busy:
        wait_idle(site, wait_minutes)
    problems = []
    for service in SERVICES:
        name = site.task(service)
        if service.periodic or not site.running(service) and site.tasks.state(name) == "running":
            continue
        try:
            site.tasks.stop(name)
            wait_until(lambda: not site.running(service) and site.tasks.state(name) != "running", STOP_SECONDS)
            site.tasks.start(name)
        except Failure as exc:
            problems.append(str(exc))
    answered = wait_until(lambda: all(fetch(site.url(n) + "/")[0] == 200 for n in ("library", "babel")), START_SECONDS)
    if problems or not answered:
        raise Failure("the services were restarted from the live folder: " + ("; ".join(problems) or "a page does not answer"))
    lines = ["The services run from the live folder again"]
    for page in PAGES:
        shown, target = site.home / "pages" / page.name / "index.html", site.live / page.served_copy
        if shown.is_file() and deploy_ui.sha256_file(shown) != deploy_ui.sha256_file(target):
            deploy_ui.deploy(shown, target, shown.parent / "live-folder", site.home / "pages" / "deployments.md", gate=page.gate)
            lines.append("Copied the %s page being served to the live folder" % page.name)
    return lines


def tell(state: dict[str, Any], key: str, text: str) -> None:
    told = state.setdefault("told", [])
    if key not in told:
        base.alert("swarmholler-live-" + key, "Swarmholler go-live\n" + text)
        state["told"] = (told + [key])[-50:]


def try_again_later(state: dict[str, Any], reason: str) -> str:
    count = int((state.get("disturbed") or {}).get("count") or 0) + 1
    seconds = min(DISTURBED_SECONDS * 2 ** (count - 1), WAIT_ALERT_SECONDS)
    reason = "%s. The cause is this PC, not the version; the next try is in %d minutes" % (reason, seconds // 60)
    state["disturbed"] = {"count": count, "until": time.time() + seconds, "reason": reason}
    if count == FAILED_LIMIT:
        tell(state, "disturbed-%d" % time.time(), "This went wrong %d times in a row.\n%s" % (count, reason))
    return "WAITING: " + reason


def bring_back(site: Site, state: dict[str, Any]) -> list[str]:
    before, down, lines = state.pop("down", None) or {}, {}, []
    for service in SERVICES:
        if service.periodic or site.running(service):
            continue
        tries = int(before.get(service.name) or 0)
        try:
            if site.tasks.state(site.task(service)) == "ready":
                site.tasks.start(site.task(service))
                tries += 1
                lines.append("%s was not running; started it again (%d)" % (service.name, tries))
                if tries == FAILED_LIMIT:
                    tell(state, "down-%s-%d" % (service.name, time.time()), "%s does not keep running: started again %d times.\nEach run starts it again. launch.log tells why it ends." % (service.name, tries))
        except Disturbance as exc:
            lines.append(str(exc))
        if tries:
            down[service.name] = tries
    if down:
        state["down"] = down
    return lines


def count_trouble(state: dict[str, Any], result: str) -> None:
    kind = result.split(":")[0]
    limit = {"REVIEW": base.ALERT_AFTER, "ERROR": TROUBLE_RUNS, "PAUSED": TROUBLE_RUNS}.get(kind)
    if limit is None:
        state.pop("troubleRuns", None)
        return
    state["troubleRuns"] = int(state.get("troubleRuns") or 0) + 1
    if state["troubleRuns"] >= limit:
        about = hashlib.sha256(result.encode()).hexdigest()[:10] if kind == "REVIEW" else kind.lower()
        tell(state, "trouble-%s-%s" % (base.utc_now()[:10], about), "Nothing goes live until this is solved.\n" + result)


def file_issue(state: dict[str, Any]) -> str:
    waiting = state["issue"]
    try:
        line = issues.new_issue(waiting["title"], waiting["body"], "bug", True)
    except (Exception, SystemExit) as exc:
        line = "No issue '%s': %s" % (waiting["title"], str(exc)[:300])
        if not isinstance(exc, SystemExit) and time.time() < waiting["until"]:
            return line + " (tries again)"
        tell(state, "issue-%d" % waiting["until"], "The fixing agent does not know about a failed version.\n" + line)
    state.pop("issue")
    return line


def take_lock(home: Path, seconds: float):
    deadline = time.monotonic() + seconds
    lock = launcher.hold_lock(home / "go-live.lock")
    while lock is None and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        lock = launcher.hold_lock(home / "go-live.lock")
    return lock


def scheduled_run(site: Site, state: dict[str, Any], even_if_busy: bool = False) -> tuple[str, list[str]]:
    back = bring_back(site, state) if state.get("mode") in ("on", "stopped") and state.get("verified") else []
    result, lines = next_version(site, state, even_if_busy)
    return result, back + lines


def next_version(site: Site, state: dict[str, Any], even_if_busy: bool) -> tuple[str, list[str]]:
    mode = state.get("mode")
    if mode == "off":
        return "OFF", []
    if mode == "stopped":
        return "STOPPED: " + str(state.get("reason")), []
    if mode != "on":
        return "DRY RUN", preview(site, state, False)[1:]
    if not state.get("verified"):
        return "PAUSED: the services have not been switched over yet", []
    problems = standing_problems(site)
    if problems:
        return "REVIEW: " + "; ".join(problems), []
    plan = make_plan(site, state)
    lines = describe(site, plan)
    if plan.held:
        details = "\n".join("%s: %s" % (hold.path, hold.reason) for hold in plan.held)
        tell(state, "held-" + plan.held[0].key, "%s waits for you:\n%s" % (short(plan.newest), details))
    if plan.empty:
        failed = state.get("failed")
        if plan.held:
            return "HELD: %s waits for the owner" % short(plan.newest), lines
        return "FAILED: %s. Waiting for a version that changes %s" % (failed["reason"], ", ".join(failed["parts"])) if failed else "Current", lines
    try:
        result = carry_out(site, state, plan, even_if_busy)
    except base.Review:
        raise
    except base.Pause as exc:
        since = state.setdefault("waitingSince", time.time())
        if time.time() - since > WAIT_ALERT_SECONDS:
            tell(state, "waiting-" + short(plan.target), str(exc))
        return "WAITING: %s" % exc, lines
    except (Failure, deploy_ui.GateError, deploy_ui.DeployError) as exc:
        state.pop("waitingSince", None)
        if not plan.stuck and (plan.disturbed or not plan.trying or isinstance(exc, Disturbance)):
            return try_again_later(state, str(exc)), lines
        if plan.stuck and int((state.get("disturbed") or {}).get("count") or 0) + 1 < FAILED_LIMIT:
            result = try_again_later(state, str(exc))
            tell(state, "stuck-%s-%d" % (short(plan.target), time.time()), result)
            return result, lines
        count = int((state.pop("failed", None) or {}).get("count") or 0) + 1
        if plan.stuck or count >= FAILED_LIMIT:
            state.update(mode="stopped", reason=str(exc))
            result, advice = "STOPPED", "Automatic go-live is stopped until you switch it on again."
        else:
            state["failed"] = {"commit": plan.target, "parts": plan.trying, "reason": str(exc), "count": count}
            result, advice = "FAILED", "The next tested version that changes %s goes live by itself." % ", ".join(plan.trying)
        tell(state, "failed-%s-%d" % (short(plan.target), int(time.time())), "%s\n%s" % (exc, advice))
        if not plan.stuck:
            state["issue"] = issue_about(site, plan)
        return "%s: %s" % (result, exc), lines
    state.pop("waitingSince", None)
    state.pop("disturbed", None)
    return result, lines


def log(site: Site, message: str) -> None:
    path = site.home / "go-live.log"
    with contextlib.suppress(OSError):
        if path.exists() and path.stat().st_size > base.LOG_ROTATE_BYTES:
            os.replace(path, path.with_name("go-live.log.1"))
        with path.open("a", encoding="utf-8") as stream:
            stream.write("%s %s\n" % (base.utc_now(), message))


def status(site: Site, state: dict[str, Any]) -> list[str]:
    lines = ["Mode: %s" % state.get("mode", "not installed"), "Last run: %s %s" % (state.get("checkedUTC", "never"), state.get("result", ""))]
    for service in SERVICES:
        record = site.run_record(service)
        running = site.installed and site.running(service)
        lines.append("  %s: %s %s" % (service.name, "running" if running else "not running", short(str(record.get("commit") or ""))))
    lines += ["Last issue: " + state["issueResult"]] if state.get("issueResult") else []
    tool = launcher.read_json(site.home / "tool.json")
    lines += ["Tool: " + tool["result"]] if tool.get("result") else []
    return lines + [str(line) for line in state.get("report") or []]


def find_folders(live: Path | None, home: Path | None) -> tuple[Path, Path]:
    home = home or (HERE if (HERE / "config.json").is_file() else None)
    configured = launcher.read_json(home / "config.json").get("live") if home else None
    if live is None and configured:
        live = Path(configured)
    if live is None:
        listing = subprocess.run([base.GIT, "worktree", "list", "--porcelain"], cwd=HERE, env=base.BASE_ENV, stdout=subprocess.PIPE, check=True)
        live = Path(listing.stdout.decode("utf-8", "replace").splitlines()[0].split(" ", 1)[1])
    return live.resolve(), (home or live.resolve().parent / "swarmholler-release").resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Take merged, tested changes live: restart services, deploy pages, roll back on failure")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="show what would happen and change nothing")
    action.add_argument("--status", action="store_true", help="show the mode, the last run and what each service runs")
    action.add_argument("--mode", choices=MODES, help="switch the scheduled run off, to dry run, or on")
    action.add_argument("--approve", action="store_true", help="let the changes that are held for the owner go live")
    action.add_argument("--tasks", action="store_true", help="installer: list the scheduled tasks as JSON")
    action.add_argument("--prepare", action="store_true", help="installer: create or update the release folder; restarts nothing")
    action.add_argument("--wait-idle", action="store_true", help="installer: wait until nothing is in progress")
    action.add_argument("--switch-over", action="store_true", help="installer: restart the services from the release folder")
    action.add_argument("--hand-back", action="store_true", help="installer: restart the services from the live folder")
    parser.add_argument("--build", action="store_true", help="with --dry-run: also build the pages in a temporary folder")
    parser.add_argument("--even-if-busy", action="store_true", help="for one run: do not wait for downloads, uploads or mail")
    parser.add_argument("--wait-minutes", type=float, default=30)
    parser.add_argument("--live", type=Path)
    parser.add_argument("--home", type=Path)
    args = parser.parse_args(argv)
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    live, home = find_folders(args.live, args.home)
    site = Site(live, home)
    state_path = home / "state.json"
    state = launcher.read_json(state_path)
    if args.tasks:
        print(json.dumps([{"service": s.name, "task": site.task(s)} for s in SERVICES]))
        return 0
    if args.status:
        print("\n".join(status(site, state)))
        return 0
    try:
        if args.dry_run:
            print("\n".join(preview(site, state, args.build)))
            return 0
    except (Failure, base.Pause, RuntimeError) as exc:
        print("DRY RUN failed: %s" % exc)
        return 1
    if not site.installed and not args.prepare:
        print("Not installed. Run ops\\windows\\install-go-live.ps1 first.")
        return 1
    asked = bool(args.prepare or args.wait_idle or args.switch_over or args.hand_back or args.mode or args.approve)
    lock = take_lock(home, args.wait_minutes * 60 if asked else 0)
    if lock is None:
        print("already running")
        return int(asked)
    code, lines = 0, []
    with lock:
        state = launcher.read_json(state_path)
        try:
            if args.mode:
                state["mode"] = args.mode
                state.pop("reason", None)
                forget_failures(state)
                result = "Mode: " + args.mode
            elif args.approve:
                held = make_plan(site, state).held
                state["approved"] = [*(state.get("approved") or []), *(hold.key for hold in held)][-200:]
                result = "Approved: " + (", ".join(hold.path for hold in held) or "nothing is held")
            elif args.prepare:
                result = "\n".join(prepare(site, state))
            elif args.wait_idle:
                result = "\n".join(wait_idle(site, args.wait_minutes))
            elif args.switch_over:
                result = "\n".join(switch_over(site, state, args.wait_minutes))
            elif args.hand_back:
                result = "\n".join(hand_back(site, args.wait_minutes, args.even_if_busy))
                state["mode"] = "off"
                state.pop("verified", None)
            else:
                result, lines = scheduled_run(site, state, args.even_if_busy)
        except base.Pause as exc:
            result = "%s: %s" % ("REVIEW" if isinstance(exc, base.Review) else "PAUSED", exc)
        except Exception as exc:
            result, code = "ERROR: %s: %s" % (type(exc).__name__, str(exc)[:600]), 1
        if not asked:
            count_trouble(state, result)
        if [result, lines] != [state.get("result"), state.get("report")]:
            log(site, " | ".join([result, *lines]))
        state.update(checkedUTC=base.utc_now(), result=result, report=lines)
        launcher.write_json(state_path, state)
        if state.get("issue") and not asked:
            filed = file_issue(state)
            if filed != state.get("issueResult"):
                log(site, filed)
            state["issueResult"] = filed
            launcher.write_json(state_path, state)
    print("\n".join([result, *lines]))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
