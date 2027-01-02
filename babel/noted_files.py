from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable

import paper_index
import paper_sheets

FROM_THE_TABLET = ("remarkable_id", "remarkable_parts")
FILES_BEFORE = ("replaced_file", "replaced_file_before", "source_sha256", "marked_file")
MARKED = (
    "SELECT 1 FROM reading_shelf WHERE sha256 IN (SELECT value FROM json_each(?)) "
    "AND (marks IS NOT NULL OR json_array_length(book,'$.bookmarks')>0) LIMIT 1"
)
ITEMS = "SELECT i.id, i.extra FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=?"
OF_THE_TABLET = "SELECT 1 FROM remarkable_documents WHERE item_id IN (SELECT value FROM json_each(?)) LIMIT 1"


def named_in(said) -> set[str]:
    if isinstance(said, dict):
        said = said.get("sha256")
    return {one for one in (said if isinstance(said, list) else [said]) if isinstance(one, str)}


def line_of(conn: sqlite3.Connection, sha256: str, extras: Iterable[dict]) -> set[str]:
    found = {sha256, *(name for extra in extras for key in FILES_BEFORE for name in named_in(extra.get(key)))}
    return found.union(*({row[0] for row in conn.execute(paper_sheets.BEFORE, (one,))} for one in found))


def is_noted(conn: sqlite3.Connection, sha256: str) -> bool:
    items = conn.execute(ITEMS, (sha256,)).fetchall()
    extras = [json.loads(row["extra"] or "{}") for row in items]
    line = line_of(conn, sha256, extras)
    if any(extra.get(key) for extra in extras for key in FROM_THE_TABLET) or conn.execute(OF_THE_TABLET, (json.dumps([row["id"] for row in items]),)).fetchone():
        return True
    if conn.execute(MARKED, (json.dumps(sorted(line)),)).fetchone():
        return True
    has_a_tablet = paper_index.path() is not None or conn.execute("SELECT 1 FROM remarkable_documents LIMIT 1").fetchone()
    return bool(has_a_tablet and line & paper_index.files_ever())
