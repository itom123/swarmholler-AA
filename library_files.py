from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Iterable, NamedTuple

from data_home import data_root

UPLOADS = "uploads/"
READING_ROOM = "reading-room/"
BLOCK_BYTES = 1024 * 1024
INDEXED = re.compile(r"manycopies:book:libgenrs:(fiction|nonfiction):([0-9]{1,12})")
HOLDERS = """
SELECT i.*, f.storage_key, f.sha256, f.extension, f.size_bytes FROM items i JOIN item_files f ON f.item_id=i.id
WHERE i.deleted_at IS NULL AND (i.visibility='public' OR i.moderated_at IS NULL) AND i.id IN (
  SELECT item_id FROM arrivals WHERE found=:found
  UNION SELECT item_id FROM item_files WHERE sha256=:sha256
  UNION SELECT s.item_id FROM item_files s JOIN file_sums USING (sha256) WHERE md5 IN (SELECT value FROM json_each(:md5s))
  UNION SELECT s.item_id FROM item_files s JOIN page_cuts c ON c.made=s.sha256 LEFT JOIN file_sums o ON o.sha256=c.sha256
    WHERE c.sha256=:sha256 OR o.md5 IN (SELECT value FROM json_each(:md5s))
) ORDER BY i.visibility<>'public', substr(f.storage_key,1,8)<>'uploads/', i.created_at, i.id
"""


class Held(NamedTuple):
    path: str
    extension: str
    size: int
    sha256: str


def md5_of(found: str | None) -> str | None:
    named = INDEXED.fullmatch(found or "")
    if not named:
        return None
    with contextlib.suppress(sqlite3.Error, RuntimeError):
        with contextlib.closing(sqlite3.connect(f"{(data_root() / 'libgen.db').as_uri()}?mode=ro&immutable=1", uri=True)) as index:
            row = index.execute("SELECT lower(hex(md5)) FROM books WHERE id=? AND family=? AND md5 IS NOT NULL", (int(named[2]), named[1])).fetchone()
            return row[0] if row else None
    return None


def holders(conn: sqlite3.Connection, *, found: str | None = None, sha256: str | None = None, md5s: Iterable[str | None] = ()) -> list[sqlite3.Row]:
    sums = [md5.lower() for md5 in (*md5s, md5_of(found)) if md5]
    return conn.execute(HOLDERS, {"found": found, "sha256": sha256, "md5s": json.dumps(sums)}).fetchall()


def on_disk(path: Path) -> str:
    raw = os.path.abspath(path)
    return "\\\\?\\" + raw if os.name == "nt" and len(raw) >= 240 and not raw.startswith("\\\\?\\") else raw


def copy_whole(held: Held, target: Path) -> None:
    digest = hashlib.sha256()
    with open(held.path, "rb") as source, open(target, "wb") as out:
        while block := source.read(BLOCK_BYTES):
            digest.update(block)
            out.write(block)
    if digest.hexdigest() != held.sha256:
        raise OSError("The file of the library is damaged.")


def of_this_computer() -> Library:
    home = os.environ.get("BABEL_DATA_DIR") or data_root() / "babel" / "data"
    return Library(Path(home).resolve(), Path(os.environ.get("BABEL_READING_ROOM_ROOT", r"I:\The Reading Room")))


class Library:
    def __init__(self, home: Path, reading_room: Path):
        self.database = home / "user-library.sqlite3"
        self.folders = {UPLOADS: home / "vault" / "uploads", READING_ROOM: reading_room}

    def find(self, **known) -> Held | None:
        with contextlib.suppress(sqlite3.Error):
            with contextlib.closing(sqlite3.connect(f"{self.database.as_uri()}?mode=ro", uri=True, timeout=1)) as conn:
                conn.row_factory = sqlite3.Row
                return next(filter(None, map(self._held, holders(conn, **known))), None)
        return None

    def _held(self, row: sqlite3.Row) -> Held | None:
        for start, folder in self.folders.items():
            if row["storage_key"].startswith(start):
                path = on_disk(folder / row["storage_key"][len(start):])
                if os.path.isfile(path) and os.path.getsize(path) == row["size_bytes"]:
                    return Held(path, row["extension"].lower(), row["size_bytes"], row["sha256"])
        return None
