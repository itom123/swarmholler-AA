from __future__ import annotations

import secrets
import sqlite3
import threading
from collections import defaultdict
from operator import itemgetter
from typing import Callable, NamedTuple

import original_pages

OF_ITEMS = (
    "SELECT * FROM items",
    "SELECT * FROM item_files",
    "SELECT * FROM enrichment_jobs WHERE id IN (SELECT MAX(id) FROM enrichment_jobs GROUP BY item_id)",
    "SELECT * FROM enrichment_suggestions",
    original_pages.OF_ITEMS,
)
NAMES = "SELECT user_id, sha256, book_id FROM reading_names"
FOUND = "SELECT user_id, item_id, found FROM arrivals WHERE state='ready' AND item_id IS NOT NULL ORDER BY found"
HAS_ARRIVALS = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='arrivals'"


class Entry(NamedTuple):
    id: str
    owner: int
    public: bool
    trashed: bool
    added: str
    sha256: str | None
    shown_from: int
    version: int
    item: dict


class Shown(NamedTuple):
    id: str
    owner: int
    public: bool
    start: int
    end: int


class View(NamedTuple):
    version: int
    extras: dict[str, dict]
    changed: dict[str, int]


class Changes(NamedTuple):
    version: int
    items: list[dict]
    gone: list[str]


def sees(viewer, one: Entry | Shown) -> bool:
    return one.public or viewer["role"] == "admin" or viewer["id"] == one.owner


class LibraryFeed:
    def __init__(self, connection: sqlite3.Connection, build: Callable[..., dict]):
        self.epoch = secrets.token_hex(4)
        self._connection = connection
        self._build = build
        self._lock = threading.Lock()
        self._seen: int | None = None
        self._tables: list[list] = []
        self._version = 0
        self._rows: dict[str, tuple] = {}
        self._entries: dict[str, Entry] = {}
        self._before: list[Shown] = []
        self._files: dict[str, list[Entry]] = {}
        self._twice: set[str] = set()
        self._names: dict[int, dict[str, str]] = {}
        self._found: dict[int, dict[str, list[str]]] = {}
        self._views: dict[tuple[int, str], View] = {}

    def changes(self, viewer, since: int | None = None) -> Changes:
        with self._lock:
            self._sync()
            if viewer is None or since == self._version:
                return Changes(self._version, [], [])
            _, extras, changed = self._view(viewer)
            items = [
                {**entry.item, **extras[item_id]} if item_id in extras else entry.item
                for item_id, entry in self._entries.items()
                if (since is None or entry.version > since or changed.get(item_id, 0) > since) and sees(viewer, entry)
            ]
            gone = [] if since is None else [
                shown.id for shown in self._before
                if shown.start <= since < shown.end and sees(viewer, shown) and not self._visible(viewer, shown.id)
            ]
            return Changes(self._version, items, gone)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _visible(self, viewer, item_id: str) -> bool:
        entry = self._entries.get(item_id)
        return entry is not None and sees(viewer, entry)

    def _view(self, viewer) -> View:
        key = (viewer["id"], viewer["role"])
        known = self._views.get(key, View(0, {}, {}))
        if known.version != self._version:
            extras = self._extras(viewer)
            changed = {item_id: self._version for item_id in known.extras.keys() | extras.keys() if known.extras.get(item_id) != extras.get(item_id)}
            known = self._views[key] = View(self._version, extras, {**known.changed, **changed})
        return known

    def _extras(self, viewer) -> dict[str, dict]:
        me = viewer["id"]
        names, extras = self._names.get(me, {}), defaultdict(dict)
        for sha256 in names.keys() | self._twice:
            entries = [entry for entry in self._files.get(sha256, ()) if sees(viewer, entry)]
            listed = [entry for entry in entries if entry.public or entry.owner == me and not entry.trashed]
            first = min(listed, key=lambda entry: (entry.owner != me, not entry.public, entry.added, entry.id), default=None)
            for entry in listed:
                if entry is not first:
                    extras[entry.id]["shownAs"] = first.id
            for entry in entries:
                if names.get(sha256, entry.id) != entry.id:
                    extras[entry.id]["readsAs"] = names[sha256]
        for item_id, found in self._found.get(me, {}).items():
            entry = self._entries.get(item_id)
            if entry and entry.owner == me and not entry.trashed:
                extras[item_id]["found"] = found
        return dict(extras)

    def _sync(self) -> None:
        seen = self._connection.execute("PRAGMA data_version").fetchone()[0]
        if seen == self._seen:
            return
        tables = self._read()
        if tables != self._tables:
            self._take(*tables)
            self._tables = tables
        self._seen = seen

    def _read(self) -> list[list]:
        connection = self._connection
        nested = connection.in_transaction
        if not nested:
            connection.execute("BEGIN")
        try:
            has_arrivals = connection.execute(HAS_ARRIVALS).fetchone()
            tables = [connection.execute(query).fetchall() for query in (NAMES, *OF_ITEMS)]
            return [connection.execute(FOUND).fetchall() if has_arrivals else [], *tables]
        finally:
            if not nested:
                connection.rollback()

    def _take(self, arrived: list, named: list, items: list, *related: list) -> None:
        version = self._version + 1
        by_item = [{row["item_id"]: row for row in rows} for rows in related]
        all_rows, entries, files = {}, {}, defaultdict(list)
        for row in sorted(sorted(items, key=itemgetter("id")), key=itemgetter("created_at"), reverse=True):
            item_id = row["id"]
            rows = all_rows[item_id] = (row, *(rows.get(item_id) for rows in by_item))
            entry = self._entries.get(item_id)
            if not entry or self._rows[item_id] != rows:
                entry = self._entry(rows, entry, version)
            entries[item_id] = entry
            if entry.sha256:
                files[entry.sha256].append(entry)
        for item_id, entry in self._entries.items():
            if item_id not in entries or entries[item_id].shown_from == version:
                self._before.append(Shown(item_id, entry.owner, entry.public, entry.shown_from, version))
        names, found = defaultdict(dict), defaultdict(lambda: defaultdict(list))
        for row in named:
            names[row["user_id"]][row["sha256"]] = row["book_id"]
        for row in arrived:
            found[row["user_id"]][row["item_id"]].append(row["found"])
        self._rows, self._entries, self._files, self._names, self._found = all_rows, entries, files, names, found
        self._twice = {sha256 for sha256, same in files.items() if len(same) > 1}
        self._version = version

    def _entry(self, rows: tuple, known: Entry | None, version: int) -> Entry:
        row, stored = rows[:2]
        owner, trashed = row["owner_id"], row["deleted_at"] is not None
        public = row["visibility"] == "public" and not trashed
        stays = known is not None and (known.owner, known.public) == (owner, public)
        return Entry(row["id"], owner, public, trashed, row["created_at"], stored and stored["sha256"], known.shown_from if stays else version, version, self._build(*rows))
