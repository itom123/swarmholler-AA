from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
from pathlib import Path

import closed_browser

FOLDER = "covers"
MIME = "image/webp"
FOUND = "found: "
WIDTHS = (160, 320, 640, 1200)
RECIPE = 1
OF_ITEMS = "SELECT f.item_id, c.sha256, c.width, c.height, c.tint, c.recipe FROM covers c JOIN item_files f ON f.sha256=c.sha256 WHERE c.width IS NOT NULL AND c.hidden=0"


def is_on() -> bool:
    return os.environ.get("BABEL_COVERS", "1") != "0" and closed_browser.program() is not None


def file_of(data: Path, sha256: str, width: int) -> Path:
    return data / FOLDER / f"{sha256}-{width}.webp"


def part_of(target: Path, width: int) -> Path:
    return target.with_name(f"{target.name}-{width}")


def version_of(row: sqlite3.Row) -> str:
    return f"{row['sha256'][:10]}-{row['recipe']}"


def shown(row: sqlite3.Row | None) -> dict | None:
    return {"width": row["width"], "height": row["height"], "tint": row["tint"], "version": version_of(row)} if row else None


def read(conn: sqlite3.Connection, data: Path, item_id: str, width: int) -> tuple[bytes, str] | None:
    row = conn.execute(f"{OF_ITEMS} AND f.item_id=?", (item_id,)).fetchone()
    if not row or width not in WIDTHS:
        return None
    for one in sorted((one for one in WIDTHS if one <= width), reverse=True):
        with contextlib.suppress(OSError):
            return file_of(data, row["sha256"], one).read_bytes(), version_of(row)
    return None


def choose(conn: sqlite3.Connection, item_id: str, is_shown: bool) -> bool:
    changed = conn.execute(
        "UPDATE covers SET hidden=? WHERE width IS NOT NULL AND sha256=(SELECT sha256 FROM item_files WHERE item_id=?)", (not is_shown, item_id)).rowcount
    conn.commit()
    return changed > 0


def follow(conn: sqlite3.Connection, data: Path, old: str, new: str) -> None:
    row = conn.execute("SELECT * FROM covers WHERE sha256=? AND status IN ('made','none')", (old,)).fetchone()
    if not row:
        return
    for width in WIDTHS:
        if file_of(data, old, width).is_file():
            shutil.copyfile(file_of(data, old, width), file_of(data, new, width))
    values = {**dict(row), "sha256": new}
    conn.execute(f"INSERT OR REPLACE INTO covers({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
    conn.commit()


def remove(data: Path, sha256: str) -> None:
    for width in WIDTHS:
        with contextlib.suppress(OSError):
            file_of(data, sha256, width).unlink(missing_ok=True)


def forget(conn: sqlite3.Connection, data: Path, sha256: str) -> None:
    if conn.execute("SELECT 1 FROM item_files WHERE sha256=?", (sha256,)).fetchone():
        return
    conn.execute("DELETE FROM covers WHERE sha256=?", (sha256,))
    conn.commit()
    remove(data, sha256)
