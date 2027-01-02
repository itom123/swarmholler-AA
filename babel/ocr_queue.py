from __future__ import annotations

import sqlite3
import sys
import threading
import time
import traceback
from pathlib import Path

import ocr_engine
import server
import traffic
from watchdog import Watched

PARKED = "9999-12-31T23:59:59.000Z"
MAX_ATTEMPTS = 3
RETRY_SECONDS = 60
IDLE_SECONDS = 60
PAUSE_SECONDS = (60, 120, 300, 900)
GIVE_UP_SECONDS = 4 * 3600
SPARSE_CHARS_PER_PAGE = 50
LETTERS_IN_TEXT = 0.4


def is_garbled(text: str) -> bool:
    marks = [mark for mark in text[:20000] if not mark.isspace()]
    return len(marks) >= 200 and sum(mark.isalpha() for mark in marks) < len(marks) * LETTERS_IN_TEXT


def needs_reading(extension: str, extracted: dict, scanned_pages: int) -> bool:
    pages = min(extracted.get("page_count") or 0, scanned_pages)
    text = (extracted.get("text") or "").strip()
    return extension == "pdf" and (len(text) < pages * SPARSE_CHARS_PER_PAGE or is_garbled(text))


def entry(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM ocr_jobs WHERE item_id=?", (item_id,)).fetchone()


def clear(conn: sqlite3.Connection, item_id: str) -> None:
    conn.execute("DELETE FROM ocr_jobs WHERE item_id=?", (item_id,))


def park(conn: sqlite3.Connection, job_id: int, item_id: str) -> None:
    now = server.now_iso()
    conn.execute("INSERT INTO ocr_jobs(item_id,available_at,created_at) VALUES(?,?,?) ON CONFLICT(item_id) DO NOTHING", (item_id, now, now))
    conn.execute(
        "UPDATE enrichment_jobs SET status='queued', phase='extract', progress=0, attempts=MAX(attempts-1,0), worker_id=NULL, lease_expires_at=NULL, available_at=? "
        "WHERE id=? AND status='running'", (PARKED, job_id))
    conn.execute("UPDATE items SET metadata_state='queued', updated_at=? WHERE id=?", (now, item_id))
    conn.commit()


def settle(conn: sqlite3.Connection, item_id: str, status: str, text: str = "", error: str = "") -> None:
    now = server.now_iso()
    conn.execute("UPDATE ocr_jobs SET status=?, text=?, last_error=?, finished_at=? WHERE item_id=?", (status, text, error[:300] or None, now, item_id))
    conn.execute("UPDATE enrichment_jobs SET available_at=? WHERE item_id=? AND status='queued' AND available_at=?", (now, item_id, PARKED))
    conn.commit()


def settle_waiting(conn: sqlite3.Connection, error: str) -> None:
    for row in conn.execute("SELECT item_id FROM ocr_jobs WHERE status='queued'").fetchall():
        settle(conn, row["item_id"], "failed", error=error)


def claim(conn: sqlite3.Connection) -> sqlite3.Row | None:
    now = server.now_iso()
    row = conn.execute(
        f"{server.LAST_SERVED} SELECT o.item_id, o.attempts, f.sha256 FROM ocr_jobs o JOIN items i ON i.id=o.item_id LEFT JOIN item_files f ON f.item_id=i.id LEFT JOIN served ON served.owner_id=i.owner_id "
        f"WHERE o.status='queued' AND o.available_at<=? ORDER BY {traffic.WANTED_FIRST.format('f.sha256')}, served.at, o.created_at LIMIT 1", (now,)).fetchone()
    if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
        return None
    conn.execute("UPDATE ocr_jobs SET status='running', attempts=attempts+1, started_at=? WHERE item_id=? AND status='queued'", (now, row["item_id"]))
    conn.commit()
    return conn.execute("SELECT o.*, f.storage_key FROM ocr_jobs o JOIN item_files f ON f.item_id=o.item_id WHERE o.item_id=?", (row["item_id"],)).fetchone()


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, error: str, counted: bool) -> None:
    if counted and row["attempts"] >= MAX_ATTEMPTS:
        settle(conn, row["item_id"], "failed", error=error)
        return
    conn.execute(
        "UPDATE ocr_jobs SET status='queued', attempts=?, available_at=?, last_error=? WHERE item_id=?",
        (row["attempts"] - (not counted), server.iso_after(seconds=RETRY_SECONDS * row["attempts"] if counted else 0), error[:300], row["item_id"]))
    conn.commit()


def recover(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM ocr_jobs WHERE status='running'").fetchall():
        try_later(conn, row, "the worker stopped", counted=True)


class Lane(Watched):
    def __init__(self, engine: ocr_engine.Engine, background=None):
        super().__init__("ocr-lane")
        self.engine = engine
        self.engine.beat = self.beat
        self.background = background
        self.halt = threading.Event()
        self.pauses = 0
        self.down_since: float | None = None

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = claim(conn)
        if not row:
            return bool(self.background and self.background.step(conn, self.engine))
        started = time.monotonic()
        try:
            text = self.engine.read(Path(server.resolve_storage_path(row["storage_key"])))
        except ocr_engine.Unavailable as exc:
            self.wait_for_engine(conn, row, str(exc))
            return True
        except Exception as exc:
            sys.stderr.write(traceback.format_exc())
            self.engine.stop()
            try_later(conn, row, type(exc).__name__, counted=True)
            return True
        self.pauses, self.down_since = 0, None
        settle(conn, row["item_id"], "done", text=text)
        print(f"read a scan in {time.monotonic() - started:.1f}s, {len(text)} characters", flush=True)
        return True

    def wait_for_engine(self, conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
        self.down_since = self.down_since or time.monotonic()
        try_later(conn, row, reason, counted=False)
        if time.monotonic() - self.down_since >= GIVE_UP_SECONDS:
            settle_waiting(conn, reason)
            return
        pause = PAUSE_SECONDS[min(self.pauses, len(PAUSE_SECONDS) - 1)]
        self.pauses += 1
        print(f"scan reading waits {pause}s: {reason}", flush=True)
        self.rest(self.halt, pause)

    def interrupt(self) -> None:
        self.engine.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
            self.engine.stop()
            conn.close()

    def serve(self, conn: sqlite3.Connection) -> None:
        while not self.halt.is_set():
            self.beat()
            try:
                if self.engine.running and time.monotonic() - self.engine.last_used > IDLE_SECONDS:
                    self.engine.stop()
                if self.step(conn):
                    continue
            except Exception:
                sys.stderr.write(traceback.format_exc())
                conn.rollback()
            self.halt.wait(1)


def is_on(conn: sqlite3.Connection) -> bool:
    if ocr_engine.supported():
        return True
    recover(conn)
    settle_waiting(conn, "scan reading is off")
    return False


def make_lane(background=None) -> Lane:
    conn = server.db()
    try:
        recover(conn)
    finally:
        conn.close()
    return Lane(ocr_engine.Engine(server.DATA_DIR / "ocr"), background)
