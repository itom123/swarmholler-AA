from __future__ import annotations

import contextlib
import functools
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import closed_browser

FOLDER = "original-pages"
WAITING = ("queued", "running")
SOON_SECONDS = 150
OF_ITEMS = (
    "SELECT f.item_id, o.needed, o.status='failed' AS failed, o.task='print' AND o.status='done' AS ready "
    "FROM original_pages o JOIN item_files f ON f.sha256=o.sha256"
)


@functools.cache
def is_on() -> bool:
    chosen = all(os.environ.get(name, "1") != "0" for name in ("BABEL_ORIGINAL_PAGES", "BABEL_READER"))
    return chosen and closed_browser.program() is not None


def file_of(data: Path, sha256: str) -> Path:
    return data / FOLDER / f"{sha256}.pdf"


def designed(extension: str, row: sqlite3.Row | None) -> bool | None:
    if extension != "epub" or row is not None and row["failed"]:
        return False
    if not is_on():
        return bool(row and row["needed"] and row["ready"])
    return None if row is None or row["needed"] is None else bool(row["needed"])


def comes_soon(row: sqlite3.Row) -> bool:
    limit = datetime.now(timezone.utc) + timedelta(seconds=SOON_SECONDS)
    return row["status"] in WAITING and datetime.fromisoformat(row["available_at"]) < limit


def state(conn: sqlite3.Connection, data: Path, sha256: str) -> dict:
    row = conn.execute("SELECT * FROM original_pages WHERE sha256=?", (sha256,)).fetchone()
    if row and row["task"] == "print" and row["status"] == "done" and file_of(data, sha256).is_file():
        return {"state": "ready", "size": row["size_bytes"], "pages": row["page_count"], "rightToLeft": bool(row["right_to_left"])}
    if not is_on():
        return {"state": "off"}
    if row is None or comes_soon(row) and row["task"] == "look" and not row["asked"]:
        return {"state": "unknown"}
    if comes_soon(row):
        return {"state": "coming", "share": row["share"]}
    return {"state": "text" if row["task"] == "look" else "failed"}


def want(conn: sqlite3.Connection, data: Path, sha256: str, member: int, ask: bool, stamp: str) -> None:
    if not is_on():
        return
    conn.execute("INSERT INTO original_pages(sha256,available_at,created_at) VALUES(?,?,?) ON CONFLICT(sha256) DO NOTHING", (sha256, stamp, stamp))
    lost = not file_of(data, sha256).is_file()
    if ask:
        conn.execute("UPDATE original_pages SET asked=1 WHERE sha256=?", (sha256,))
        conn.execute(
            "UPDATE original_pages SET task='print', status='queued', needed=COALESCE(needed,0), share=0, attempts=0, available_at=?, last_error=NULL, finished_at=NULL "
            "WHERE sha256=? AND (status='failed' OR status='done' AND (task='look' OR ?))", (stamp, sha256, lost))
    conn.execute("UPDATE original_pages SET wanted_at=?, wanted_by=? WHERE sha256=? AND status IN ('queued','running') AND wanted_at IS NULL", (stamp, member, sha256))
    conn.commit()


def forget(conn: sqlite3.Connection, data: Path, sha256: str) -> None:
    if conn.execute("SELECT 1 FROM item_files WHERE sha256=?", (sha256,)).fetchone():
        return
    conn.execute("DELETE FROM original_pages WHERE sha256=?", (sha256,))
    conn.commit()
    with contextlib.suppress(OSError):
        file_of(data, sha256).unlink(missing_ok=True)
