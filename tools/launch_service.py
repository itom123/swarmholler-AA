#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import runpy
import sys
import time
import traceback
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
BABEL_DATA = ("babel/data/user-library.sqlite3", "babel/.env", "babel/secrets.env")
ENTRIES = {
    "library": ("swarmholler_headless.py", ("swarmholler.db", "swarmholler-jobs.db")),
    "babel": ("babel/server.py", BABEL_DATA),
    "worker": ("babel/worker.py", BABEL_DATA),
    "mail": ("babel/mail_connector.py", BABEL_DATA),
    "reading-room": ("babel/reading_room_sync.py", BABEL_DATA),
}
MARKER = "RELEASE.json"
LOCK_WAIT_SECONDS = 10
LOG_LIMIT_BYTES = 512 * 1024


class Refused(Exception):
    pass


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + ".%d.new" % os.getpid())
    staged.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(staged, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def hold_lock(path: Path):
    import msvcrt

    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b")
    try:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        stream.close()
        return None
    return stream


def lock_path(home: Path, service: str) -> Path:
    return home / "locks" / (service + ".lock")


def run_path(home: Path, service: str) -> Path:
    return home / "runs" / (service + ".json")


def note(home: Path, message: str) -> None:
    path = home / "launch.log"
    try:
        if path.exists() and path.stat().st_size > LOG_LIMIT_BYTES:
            os.replace(path, path.with_name("launch.log.1"))
        with path.open("a", encoding="utf-8") as stream:
            stream.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message))
    except OSError:
        pass


def resolve(home: Path, service: str) -> tuple[Path, Path, Path, str]:
    if service not in ENTRIES:
        raise Refused("unknown service %s" % service)
    entry, needed = ENTRIES[service]
    configured = read_json(home / "config.json").get("live")
    if not configured:
        raise Refused("config.json names no data folder")
    live = Path(configured)
    missing = [name for name in needed if not (live / name).is_file()]
    if missing:
        raise Refused("data is missing: " + ", ".join(missing))
    commit = str(read_json(home / "pin.json").get("commit") or "")
    release = home / "releases" / commit
    if not commit or read_json(release / MARKER).get("commit") != commit:
        raise Refused("no complete release for %s" % (commit[:7] or "an empty pin"))
    script = release / entry
    if not script.is_file():
        raise Refused("%s is not in release %s" % (entry, commit[:7]))
    return live, release, script, commit


def environment(home: Path, live: Path, commit: str) -> dict[str, str]:
    return {
        "SWARMHOLLER_DATA_ROOT": str(live),
        "SWARMHOLLER_RELEASE": commit,
        "SWARMHOLLER_PAGE": str(home / "pages" / "library" / "index.html"),
        "BABEL_PAGE": str(home / "pages" / "babel" / "index.html"),
        "BABEL_LOG_DIR": str(live / "babel" / "logs"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def launch(home: Path, service: str, arguments: list[str]) -> int:
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    lock = hold_lock(lock_path(home, service))
    while lock is None and time.monotonic() < deadline:
        time.sleep(0.5)
        lock = hold_lock(lock_path(home, service))
    if lock is None:
        raise Refused("%s is already running" % service)
    live, _, script, commit = resolve(home, service)
    record = {"commit": commit, "pid": os.getpid(), "started": time.time()}
    write_json(run_path(home, service), record)
    note(home, "%s started from %s" % (service, commit[:7]))
    os.environ.update(environment(home, live, commit))
    for name in ("SWARMHOLLER_GH_TOKEN", "SCRY_API_KEY"):
        os.environ.pop(name, None)
    os.chdir(live)
    sys.argv = [str(script), *arguments]
    sys.path.insert(0, str(script.parent))
    code = 1
    try:
        runpy.run_path(str(script), run_name="__main__")
        code = 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0 if exc.code is None else 1
        if isinstance(exc.code, str):
            note(home, "%s: %s" % (service, exc.code))
    except BaseException:
        note(home, "%s failed: %s" % (service, traceback.format_exc()))
    finally:
        write_json(run_path(home, service), {**record, "ended": time.time(), "exit": code})
        note(home, "%s ended with %s" % (service, code))
        lock.close()
    return code


def main(argv: list[str]) -> int:
    if not argv:
        raise SystemExit("usage: launch_service.py SERVICE [ARGUMENTS]")
    try:
        return launch(HOME, argv[0], argv[1:])
    except Refused as exc:
        note(HOME, "%s refused: %s" % (argv[0], exc))
        return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
