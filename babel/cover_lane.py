from __future__ import annotations

import contextlib
import os
import sqlite3
import sys
import threading
import time
import traceback
from pathlib import Path

import server  # isort: skip
import covers
import ocr_engine
import pages_lane
import traffic
from pages_lane import Later
from watchdog import Watched

KINDS = ("epub", "fb2", "mobi", "azw3")
WITH_PDF = (*KINDS, "pdf")
MAKE_SECONDS = 180
MAX_ATTEMPTS = 3
RETRY_SECONDS = 60
MISSING_SECONDS = 3600
PAUSE_SECONDS = 300
FILL_SECONDS = 5
SWEEP_SECONDS = 3600


def among(kinds: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{kind}'" for kind in kinds) + ")"


def fill(conn: sqlite3.Connection) -> None:
    new = conn.execute(
        "SELECT f.sha256, MAX(f.created_at) AS created_at FROM item_files f JOIN items i ON i.id=f.item_id "
        f"WHERE f.extension IN {among(WITH_PDF)} AND i.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM covers c WHERE c.sha256=f.sha256) GROUP BY f.sha256").fetchall()
    if new:
        now = server.now_iso()
        conn.executemany(
            "INSERT INTO covers(sha256,available_at,created_at) VALUES(?,?,?) ON CONFLICT(sha256) DO NOTHING", [(row["sha256"], now, row["created_at"]) for row in new])
        conn.commit()


def claim(conn: sqlite3.Connection, kinds: tuple[str, ...]) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT c.sha256, CASE c.status WHEN 'queued' THEN c.attempts+1 ELSE 1 END AS attempts, f.storage_key, f.extension FROM covers c JOIN item_files f ON f.sha256=c.sha256 JOIN items i ON i.id=f.item_id "
        f"WHERE (c.status='queued' AND c.available_at<=? OR c.status IN ('made','none','failed') AND c.recipe<?) AND f.extension IN {among(kinds)} AND i.deleted_at IS NULL "
        f"ORDER BY c.status<>'queued', {traffic.WANTED_FIRST.format('c.sha256')}, c.created_at DESC, c.sha256 LIMIT 1", (server.now_iso(), covers.RECIPE)).fetchone()
    if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"])):
        return None
    conn.execute("UPDATE covers SET status='running', attempts=? WHERE sha256=?", (row["attempts"], row["sha256"]))
    conn.commit()
    return row


def settle(conn: sqlite3.Connection, sha256: str, status: str, reason: str | None = None, made: dict | None = None) -> bool:
    made = made or {}
    changed = conn.execute(
        "UPDATE covers SET status=?, reason=?, width=?, height=?, tint=?, recipe=?, finished_at=? WHERE sha256=?",
        (status, reason and reason[:300], made.get("width"), made.get("height"), made.get("tint"), covers.RECIPE, server.now_iso(), sha256)).rowcount
    conn.commit()
    return changed > 0


def give_up(conn: sqlite3.Connection, sha256: str, reason: str) -> None:
    conn.execute(
        "UPDATE covers SET status=CASE WHEN width IS NULL THEN 'failed' ELSE 'made' END, reason=?, recipe=?, finished_at=? WHERE sha256=?",
        (reason[:300], covers.RECIPE, server.now_iso(), sha256))
    conn.commit()


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, reason: str, seconds: float | None = None) -> None:
    if seconds is None and row["attempts"] >= MAX_ATTEMPTS:
        give_up(conn, row["sha256"], reason)
        return
    conn.execute(
        "UPDATE covers SET status='queued', attempts=?, available_at=?, reason=? WHERE sha256=?",
        (row["attempts"] - (seconds is not None), server.iso_after(seconds=RETRY_SECONDS * row["attempts"] if seconds is None else seconds), reason[:300], row["sha256"]))
    conn.commit()


def recover(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM covers WHERE status='running'").fetchall():
        try_later(conn, row, "the work was broken off")


def sweep(conn: sqlite3.Connection, folder: Path) -> None:
    conn.execute("DELETE FROM covers WHERE sha256 NOT IN (SELECT sha256 FROM item_files)")
    made = {row["sha256"] for row in conn.execute("SELECT sha256 FROM covers WHERE width IS NOT NULL")}
    here = {path.name: path for path in folder.iterdir() if path.is_file()} if folder.is_dir() else {}
    for sha256 in made - {name.partition("-")[0] for name in here if name.endswith(f"-{covers.WIDTHS[0]}.webp")}:
        conn.execute("UPDATE covers SET status='queued', attempts=0, width=NULL, height=NULL, tint=NULL, available_at=?, finished_at=NULL WHERE sha256=?", (server.now_iso(), sha256))
    conn.commit()
    for name in here.keys() - {f"{sha256}-{width}.webp" for sha256 in made for width in covers.WIDTHS}:
        with contextlib.suppress(OSError):
            here[name].unlink()


class Maker(pages_lane.Press):
    program = server.ROOT / "cover_make.py"
    kept_in = covers.FOLDER

    def pdf_library(self) -> Path | None:
        library = self.data / "ocr" / ocr_engine.RELEASE / "pdfium"
        return library if library.is_dir() else None

    def cover(self, source: Path, extension: str, target: Path) -> dict:
        return self.run(MAKE_SECONDS, str(source), extension, str(target), str(self.pdf_library() or ""))


def keep_found(conn: sqlite3.Connection, sha256: str) -> bool:
    kept = conn.execute(
        "UPDATE covers SET status='made', recipe=?, finished_at=? WHERE sha256=? AND width IS NOT NULL AND substr(COALESCE(reason,''),1,?)=?",
        (covers.RECIPE, server.now_iso(), sha256, len(covers.FOUND), covers.FOUND)).rowcount
    conn.commit()
    return bool(kept)


def make(conn: sqlite3.Connection, maker: Maker, sha256: str, source: Path, extension: str, reason: str | None = None) -> bool:
    part = maker.folder / f"{sha256}.part"
    said = maker.cover(source, extension, part)
    if "none" in said:
        if reason is None and not keep_found(conn, sha256):
            settle(conn, sha256, "none", said["none"])
        return False
    folder = maker.data / covers.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for width in covers.WIDTHS:
        made, target = covers.part_of(part, width), covers.file_of(maker.data, sha256, width)
        if made.is_file():
            os.replace(made, target)
        else:
            target.unlink(missing_ok=True)
    if not settle(conn, sha256, "made", reason, said["done"]):
        covers.remove(maker.data, sha256)
    return True


class Lane(Watched):
    def __init__(self, maker: Maker):
        super().__init__("cover-lane")
        self.maker = maker
        self.maker.beat = self.beat
        self.halt = threading.Event()
        self.fills_at = 0.0
        self.sweeps_at = time.monotonic() + SWEEP_SECONDS

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = claim(conn, WITH_PDF if self.maker.pdf_library() else KINDS)
        if not row:
            return False
        source = Path(server._long_path(server.resolve_storage_path(row["storage_key"])))
        if not source.is_file():
            try_later(conn, row, "the file is not there", seconds=MISSING_SECONDS)
            return True
        try:
            self.make(conn, row, source)
        except Later as reason:
            try_later(conn, row, str(reason), seconds=PAUSE_SECONDS)
            print(f"covers wait {PAUSE_SECONDS}s: {reason}", flush=True)
            self.rest(self.halt, PAUSE_SECONDS)
        except Exception as problem:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            try_later(conn, row, f"{type(problem).__name__}: {problem}")
        return True

    def make(self, conn: sqlite3.Connection, row: sqlite3.Row, source: Path) -> None:
        make(conn, self.maker, row["sha256"], source, row["extension"])

    def interrupt(self) -> None:
        self.maker.interrupt()

    def keep_up(self, conn: sqlite3.Connection) -> None:
        recover(conn)
        now = time.monotonic()
        if now >= self.fills_at:
            self.fills_at = now + FILL_SECONDS
            fill(conn)
        if now >= self.sweeps_at:
            self.sweeps_at = now + SWEEP_SECONDS
            sweep(conn, self.maker.folder)

    def run(self) -> None:
        conn = server.db()
        try:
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
        finally:
            self.maker.interrupt()
            conn.close()


def make_lane() -> Lane:
    maker = Maker(server.DATA_DIR)
    conn = server.db()
    try:
        recover(conn)
        sweep(conn, maker.folder)
    finally:
        conn.close()
    return Lane(maker)
