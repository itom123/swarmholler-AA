from __future__ import annotations

import contextlib
import os
import sqlite3
from pathlib import Path

import closed_browser

FOLDER = "covers"
MIME = "image/jpeg"
OF_ITEMS = "SELECT f.item_id, c.width, c.height FROM covers c JOIN item_files f ON f.sha256=c.sha256 WHERE c.status='made'"


def is_on() -> bool:
    return os.environ.get("BABEL_COVERS", "1") != "0" and closed_browser.program() is not None


def file_of(data: Path, sha256: str) -> Path:
    return data / FOLDER / f"{sha256}.jpg"


def shown(row: sqlite3.Row | None) -> dict | None:
    return {"width": row["width"], "height": row["height"]} if row else None


def read(conn: sqlite3.Connection, data: Path, sha256: str) -> bytes | None:
    if not conn.execute("SELECT 1 FROM covers WHERE sha256=? AND status='made'", (sha256,)).fetchone():
        return None
    with contextlib.suppress(OSError):
        return file_of(data, sha256).read_bytes()
    return None


def forget(conn: sqlite3.Connection, data: Path, sha256: str) -> None:
    if conn.execute("SELECT 1 FROM item_files WHERE sha256=?", (sha256,)).fetchone():
        return
    conn.execute("DELETE FROM covers WHERE sha256=?", (sha256,))
    conn.commit()
    with contextlib.suppress(OSError):
        file_of(data, sha256).unlink(missing_ok=True)
