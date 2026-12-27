from __future__ import annotations

import contextlib
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import server  # isort: skip
import ocr_engine
import repositories
import repository_commands
from watchdog import Watched

KEEPER = server.ROOT / "repository_sync.py"
PASSED_ON = ("BABEL_REPOSITORIES_ROOT", "BABEL_LOG_DIR", "SWARMHOLLER_DATA_ROOT", repository_commands.OWN_LOGIN)
START_AGAIN_SECONDS = (5, 30, 120, 600)
STEADY_SECONDS = 600
LOOK_SECONDS = 5


def is_on() -> bool:
    return os.environ.get("BABEL_REPOSITORIES", "1") != "0" and sys.platform == "win32" and all(repository_commands.program(name) for name in ("git", "gh")) and bool(repository_commands.login())


class Lane(Watched):
    def __init__(self):
        super().__init__("repository-lane")
        self.halt = threading.Event()
        self.child: subprocess.Popen | None = None
        self.job = 0

    def start_child(self) -> None:
        exe = Path(sys.executable)
        environment = {**ocr_engine.bare_environment(), **{name: os.environ[name] for name in PASSED_ON if name in os.environ}, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        self.child = subprocess.Popen(
            [str(exe), "-B", str(KEEPER), str(server.DATA_DIR)], cwd=server.DATA_DIR, env=environment,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=ocr_engine.hidden())
        if os.name == "nt":
            self.job = ocr_engine.end_with_this_process(self.child)
            ocr_engine.give_normal_disk_access(self.child)

    def end_child(self) -> None:
        if self.child:
            with contextlib.suppress(OSError):
                self.child.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.child.wait(20)
        if self.job:
            ocr_engine.close_job(self.job)
        self.child, self.job = None, 0

    def seen_at(self) -> int:
        if not repositories.is_made(server.DATA_DIR):
            return 0
        with contextlib.closing(repositories.connect(server.DATA_DIR)) as conn:
            return conn.execute("SELECT seen_at FROM keeper").fetchone()["seen_at"]

    def interrupt(self) -> None:
        if child := self.child:
            with contextlib.suppress(OSError):
                child.kill()

    def run(self) -> None:
        failures = 0
        while not self.halt.is_set():
            started, seen = time.monotonic(), 0
            try:
                self.start_child()
                while not self.halt.wait(LOOK_SECONDS) and self.child.poll() is None:
                    with contextlib.suppress(sqlite3.Error):
                        if (now := self.seen_at()) != seen:
                            seen = now
                            self.beat()
            except OSError as failure:
                print(f"the backup of the repositories did not start: {type(failure).__name__}", flush=True)
            finally:
                self.end_child()
            failures = 0 if time.monotonic() - started > STEADY_SECONDS else failures + 1
            if not self.halt.is_set():
                print("the backup of the repositories had stopped and starts again", flush=True)
                self.rest(self.halt, START_AGAIN_SECONDS[min(failures, len(START_AGAIN_SECONDS)) - 1])
