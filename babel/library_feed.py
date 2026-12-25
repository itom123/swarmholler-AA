from __future__ import annotations

import secrets
import sqlite3
import threading
from typing import Callable, NamedTuple

import original_pages

ITEMS = "SELECT * FROM items ORDER BY created_at DESC, id"
RELATED = (
    "SELECT * FROM item_files",
    "SELECT * FROM enrichment_jobs WHERE id IN (SELECT MAX(id) FROM enrichment_jobs GROUP BY item_id)",
    "SELECT * FROM enrichment_suggestions",
    original_pages.OF_ITEMS,
)


class Entry(NamedTuple):
    rows: tuple
    owner: int
    public: bool
    version: int
    item: dict


class Lost(NamedTuple):
    version: int
    owner: int
    public: bool


class Changes(NamedTuple):
    version: int
    items: list[dict]
    gone: list[str]


def sees(viewer, owner: int, public: bool) -> bool:
    return viewer is not None and (public or viewer["role"] == "admin" or viewer["id"] == owner)


class LibraryFeed:
    def __init__(self, connection: sqlite3.Connection, build: Callable[..., dict]):
        self.epoch = secrets.token_hex(4)
        self._connection = connection
        self._build = build
        self._lock = threading.Lock()
        self._seen: int | None = None
        self._version = 0
        self._entries: dict[str, Entry] = {}
        self._lost: dict[str, Lost] = {}

    def changes(self, viewer, since: int | None = None) -> Changes:
        with self._lock:
            self._sync()
            items = [
                entry.item for entry in self._entries.values()
                if (since is None or entry.version > since) and sees(viewer, entry.owner, entry.public)
            ]
            gone = [] if since is None else [
                item_id for item_id, lost in self._lost.items()
                if lost.version > since and sees(viewer, lost.owner, lost.public) and not self._visible(viewer, item_id)
            ]
            return Changes(self._version, items, gone)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _visible(self, viewer, item_id: str) -> bool:
        entry = self._entries.get(item_id)
        return entry is not None and sees(viewer, entry.owner, entry.public)

    def _read(self) -> dict[str, tuple]:
        connection = self._connection
        nested = connection.in_transaction
        if not nested:
            connection.execute("BEGIN")
        try:
            items = connection.execute(ITEMS).fetchall()
            related = [{row["item_id"]: row for row in connection.execute(query)} for query in RELATED]
        finally:
            if not nested:
                connection.rollback()
        return {row["id"]: (row, *(rows.get(row["id"]) for rows in related)) for row in items}

    def _sync(self) -> None:
        seen = self._connection.execute("PRAGMA data_version").fetchone()[0]
        if seen == self._seen:
            return
        before, version, changed = self._entries, self._version + 1, False
        entries: dict[str, Entry] = {}
        for item_id, rows in self._read().items():
            known = before.get(item_id)
            if known and known.rows == rows:
                entries[item_id] = known
                continue
            row = rows[0]
            entries[item_id] = Entry(rows, row["owner_id"], row["visibility"] == "public" and row["deleted_at"] is None, version, self._build(*rows))
            changed = True
        for item_id, known in before.items():
            now = entries.get(item_id)
            if now is None or (known.public and not now.public) or known.owner != now.owner:
                self._lost[item_id] = Lost(version, known.owner, known.public)
                changed = True
        self._entries = entries
        self._seen = seen
        if changed:
            self._version = version
