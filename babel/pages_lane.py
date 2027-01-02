from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Callable

import closed_browser
import ocr_engine
import original_pages
import reader_engine
import server
import traffic
from watchdog import Watched

PRINTER = server.ROOT / "epub_print.py"
WORK = ".work"
MAX_ATTEMPTS = 3
RETRY_SECONDS = 60
MISSING_SECONDS = 3600
LOOK_SECONDS = 300
PRINT_SECONDS = 1200
PAUSE_SECONDS = (60, 120, 300, 900)
FILL_SECONDS = 5
SWEEP_SECONDS = 3600
FREE_DISK_BYTES = 4 * 1024 ** 3
END_SECONDS = 20
LAST_SERVED = "WITH served AS (SELECT wanted_by AS member, MAX(finished_at) AS at FROM original_pages GROUP BY wanted_by)"
IN_LIBRARY = "SELECT f.storage_key FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=o.sha256 AND i.deleted_at IS NULL"


class Later(Exception):
    pass


def fill(conn: sqlite3.Connection) -> None:
    new = conn.execute(
        "SELECT f.sha256, MAX(f.created_at) AS created_at FROM item_files f JOIN items i ON i.id=f.item_id "
        "WHERE f.extension='epub' AND i.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM original_pages o WHERE o.sha256=f.sha256) GROUP BY f.sha256").fetchall()
    if new:
        now = server.now_iso()
        conn.executemany(
            "INSERT INTO original_pages(sha256,available_at,created_at) VALUES(?,?,?) ON CONFLICT(sha256) DO NOTHING",
            [(row["sha256"], now, row["created_at"]) for row in new])
        conn.commit()


def claim(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row = conn.execute(
        f"{LAST_SERVED} SELECT o.sha256, o.attempts, o.wanted_at FROM original_pages o LEFT JOIN served ON served.member=o.wanted_by AND o.wanted_at IS NOT NULL "
        f"WHERE o.status='queued' AND o.available_at<=? AND EXISTS ({IN_LIBRARY}) "
        f"ORDER BY o.wanted_at IS NULL, served.at, o.wanted_at, {traffic.WANTED_FIRST.format('o.sha256')}, o.task='look', o.created_at DESC LIMIT 1", (server.now_iso(),)).fetchone()
    if not row or not traffic.may_begin(traffic.WAITED_FOR if row["wanted_at"] else traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
        return None
    conn.execute("UPDATE original_pages SET status='running', attempts=attempts+1 WHERE sha256=? AND status='queued'", (row["sha256"],))
    conn.commit()
    return conn.execute(f"SELECT o.*, ({IN_LIBRARY} LIMIT 1) AS storage_key FROM original_pages o WHERE o.sha256=?", (row["sha256"],)).fetchone()


def looked(conn: sqlite3.Connection, sha256: str, reason: str | None) -> None:
    now = server.now_iso()
    conn.execute(
        "UPDATE original_pages SET needed=?, reason=?, attempts=0, available_at=?, last_error=NULL, finished_at=?, task=CASE WHEN ? OR asked THEN 'print' ELSE 'look' END, "
        "status=CASE WHEN ? OR asked THEN 'queued' ELSE 'done' END, wanted_at=CASE WHEN ? OR asked THEN wanted_at END WHERE sha256=?",
        (bool(reason), reason, now, now, *[bool(reason)] * 3, sha256))
    conn.commit()


def printed(conn: sqlite3.Connection, sha256: str, made: dict) -> bool:
    changed = conn.execute(
        "UPDATE original_pages SET status='done', share=1, page_count=?, size_bytes=?, right_to_left=?, wanted_at=NULL, last_error=NULL, finished_at=? WHERE sha256=?",
        (made["pages"], made["size"], made["right_to_left"], server.now_iso(), sha256)).rowcount
    conn.commit()
    return changed > 0


def give_up(conn: sqlite3.Connection, sha256: str, error: str) -> None:
    conn.execute("UPDATE original_pages SET status='failed', wanted_at=NULL, last_error=?, finished_at=? WHERE sha256=?", (error[:300], server.now_iso(), sha256))
    conn.commit()


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, error: str, seconds: float | None = None) -> None:
    if seconds is None and row["attempts"] >= MAX_ATTEMPTS:
        give_up(conn, row["sha256"], error)
        return
    conn.execute(
        "UPDATE original_pages SET status='queued', share=0, attempts=?, available_at=?, last_error=? WHERE sha256=?",
        (row["attempts"] - (seconds is not None), server.iso_after(seconds=RETRY_SECONDS * row["attempts"] if seconds is None else seconds), error[:300], row["sha256"]))
    conn.commit()


def put_off(conn: sqlite3.Connection, seconds: float) -> None:
    until = server.iso_after(seconds=seconds)
    conn.execute("UPDATE original_pages SET available_at=? WHERE status='queued' AND available_at<?", (until, until))
    conn.commit()


def recover(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM original_pages WHERE status='running'").fetchall():
        try_later(conn, row, "the work was broken off")


def sweep(conn: sqlite3.Connection, folder: Path) -> None:
    conn.execute("DELETE FROM original_pages WHERE sha256 NOT IN (SELECT sha256 FROM item_files)")
    kept = {f"{row['sha256']}.pdf" for row in conn.execute("SELECT sha256 FROM original_pages WHERE task='print' AND status='done'")}
    here = {path.name: path for path in folder.iterdir() if path.is_file()} if folder.is_dir() else {}
    now = server.now_iso()
    for name in kept - here.keys():
        conn.execute("UPDATE original_pages SET status='queued', share=0, attempts=0, available_at=?, finished_at=NULL WHERE sha256=?", (now, name.removesuffix(".pdf")))
    conn.commit()
    for name in here.keys() - kept:
        with contextlib.suppress(OSError):
            here[name].unlink()


class Press:
    program = PRINTER
    kept_in = original_pages.FOLDER

    def __init__(self, data: Path):
        self.data = data
        self.folder = data / self.kept_in
        self.beat: Callable[[], None] = lambda: None
        self.child: subprocess.Popen | None = None

    def engine(self) -> Path:
        try:
            return reader_engine.install(self.data / "reader")
        except Exception as exc:
            raise Later(f"the engine is not there: {type(exc).__name__}") from exc

    def look(self, source: Path) -> dict:
        return self.run(LOOK_SECONDS, "look", str(source), str(self.engine()))

    def make(self, source: Path, target: Path, tell: Callable[[float], None]) -> dict:
        return self.run(PRINT_SECONDS, "make", str(source), str(target), tell=tell)

    def run(self, seconds: float, *task: str, tell: Callable[[float], None] = lambda share: None) -> dict:
        work = self.folder / WORK
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(work).free < FREE_DISK_BYTES:
            raise Later("not enough free disk space")
        exe = Path(sys.executable)
        console = exe.with_name("python.exe")
        environment = {**ocr_engine.bare_environment(), **dict.fromkeys(("TEMP", "TMP", "TMPDIR", "HOME"), str(work)), "BABEL_CHROME": closed_browser.program() or ""}
        answer: dict | None = None
        job = 0
        with (work / "trouble.log").open("w+b") as trouble:
            child = self.child = subprocess.Popen(
                [str(console if console.is_file() else exe), "-B", str(self.program), *task], cwd=work, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=trouble, creationflags=ocr_engine.hidden(), start_new_session=os.name != "nt")
            limit = threading.Timer(seconds, self.interrupt)
            limit.start()
            try:
                job = ocr_engine.end_with_this_process(child, stay_low=True) if os.name == "nt" else 0
                for line in child.stdout:
                    self.beat()
                    said = json.loads(line)
                    if "share" in said:
                        tell(said["share"])
                    else:
                        answer = said
                with contextlib.suppress(subprocess.TimeoutExpired):
                    child.wait(END_SECONDS)
            finally:
                limit.cancel()
                self.interrupt()
                if job:
                    ocr_engine.close_job(job)
                child.stdout.close()
                child.wait(END_SECONDS)
                self.child = None
            trouble.seek(0)
            tail = trouble.read()[-2000:].decode("utf-8", "replace")
        shutil.rmtree(work, ignore_errors=True)
        if answer is None:
            raise RuntimeError(f"the print stopped with {child.returncode}: {tail}")
        if "later" in answer:
            raise Later(answer["later"])
        return answer

    def interrupt(self) -> None:
        if child := self.child:
            with contextlib.suppress(OSError):
                if os.name == "nt":
                    child.kill()
                else:
                    os.killpg(child.pid, signal.SIGKILL)


class Lane(Watched):
    def __init__(self, press: Press):
        super().__init__("pages-lane")
        self.press = press
        self.press.beat = self.beat
        self.halt = threading.Event()
        self.pauses = 0
        self.fills_at = 0.0
        self.sweeps_at = time.monotonic() + SWEEP_SECONDS

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = claim(conn)
        if not row:
            return False
        source = Path(server._long_path(server.resolve_storage_path(row["storage_key"])))
        if not source.is_file():
            try_later(conn, row, "the file is not there", seconds=MISSING_SECONDS)
            return True
        try:
            (self.look if row["task"] == "look" else self.print)(conn, row["sha256"], source)
        except Later as exc:
            self.pause(conn, row, str(exc))
        except Exception as exc:
            sys.stderr.write(traceback.format_exc())
            try_later(conn, row, f"{type(exc).__name__}: {exc}")
        else:
            self.pauses = 0
        return True

    def look(self, conn: sqlite3.Connection, sha256: str, source: Path) -> None:
        said = self.press.look(source)
        if "unreadable" in said:
            give_up(conn, sha256, said["unreadable"])
        else:
            looked(conn, sha256, said["done"]["reason"])

    def print(self, conn: sqlite3.Connection, sha256: str, source: Path) -> None:
        started = told = time.monotonic()

        def tell(share: float) -> None:
            nonlocal told
            if time.monotonic() - told >= 1:
                told = time.monotonic()
                try:
                    conn.execute("UPDATE original_pages SET share=? WHERE sha256=?", (share, sha256))
                    conn.commit()
                except sqlite3.OperationalError:
                    conn.rollback()

        part = self.press.folder / f"{sha256}.part"
        said = self.press.make(source, part, tell)
        if "unreadable" in said:
            give_up(conn, sha256, said["unreadable"])
            return
        target = original_pages.file_of(self.press.data, sha256)
        os.replace(part, target)
        if not printed(conn, sha256, said["done"]):
            target.unlink(missing_ok=True)
        print(f"printed the pages of a book in {time.monotonic() - started:.1f}s, {said['done']['pages']} pages, {said['done']['size'] / 1e6:.1f} MB", flush=True)

    def pause(self, conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
        seconds = PAUSE_SECONDS[min(self.pauses, len(PAUSE_SECONDS) - 1)]
        self.pauses += 1
        try_later(conn, row, reason, seconds=seconds)
        put_off(conn, seconds)
        print(f"original pages wait {seconds}s: {reason}", flush=True)
        self.rest(self.halt, seconds)

    def interrupt(self) -> None:
        self.press.interrupt()

    def keep_up(self, conn: sqlite3.Connection) -> None:
        recover(conn)
        now = time.monotonic()
        if now >= self.fills_at:
            self.fills_at = now + FILL_SECONDS
            fill(conn)
        if now >= self.sweeps_at:
            self.sweeps_at = now + SWEEP_SECONDS
            sweep(conn, self.press.folder)

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
            self.press.interrupt()
            conn.close()

    def serve(self, conn: sqlite3.Connection) -> None:
        while not self.halt.is_set():
            self.beat()
            try:
                self.keep_up(conn)
                if self.step(conn):
                    continue
            except Exception:
                sys.stderr.write(traceback.format_exc())
                conn.rollback()
            self.halt.wait(1)


def make_lane() -> Lane:
    press = Press(server.DATA_DIR)
    conn = server.db()
    try:
        recover(conn)
        sweep(conn, press.folder)
    finally:
        conn.close()
    return Lane(press)
