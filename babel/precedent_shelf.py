from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import book_pages
import doors

LEAST_TEXT = 20_000
MOST_EDITIONS = 3
Edition = tuple[dict[str, Any], Callable[[list[str]], dict[str, int]]]


def counter(whole: str) -> Callable[[list[str]], dict[str, int]]:
    return lambda forms: {form: whole.count(form) for form in forms}


def near(data: Path, titles: list[str], authors: list[str], own: str) -> list[Edition]:
    if not titles or not book_pages.is_made(data):
        return []
    with contextlib.closing(sqlite3.connect((Path(data) / "user-library.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
        conn.row_factory = sqlite3.Row
        rows = {row["id"]: row for row in conn.execute(
            "SELECT i.id, i.title, i.authors, i.year, f.sha256 FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.deleted_at IS NULL AND i.visibility='public' AND f.sha256<>?", (own,))}
    shelf = doors.Shelf(doors.Book(row["id"], row["title"], tuple(json.loads(row["authors"] or "[]"))) for row in rows.values())
    found: list[Edition] = []
    with contextlib.closing(book_pages.connect(data, True)) as index:
        for item in shelf.work(doors.Work(tuple(titles), tuple(authors), "", "")):
            row = rows[item]
            pages = index.execute("SELECT p.text FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=? ORDER BY p.key", (row["sha256"],)).fetchall()
            whole = "\n".join(map(book_pages.text_of, pages))
            if len(whole) >= LEAST_TEXT:
                found.append(({"item": item, "title": row["title"], "author": ", ".join(json.loads(row["authors"] or "[]")), "year": row["year"]}, counter(whole)))
            if len(found) == MOST_EDITIONS:
                break
    return found
