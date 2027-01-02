from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import sys
import threading
import traceback
from collections.abc import Iterator
from pathlib import Path

import server  # isort: skip
import doors
import traffic
from watchdog import Watched

IDLE_SECONDS = 60
PAUSE_SECONDS = 3


def is_on() -> bool:
    return os.environ.get("BABEL_DOORS", "1") != "0"


def load(file: Path) -> dict:
    try:
        said = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


class Lane(Watched):
    def __init__(self, data: Path, known: doors.Known):
        super().__init__("doors")
        self.folder, self.known = Path(data) / "translations", known
        self.halt = threading.Event()
        self.seen: dict[Path, float] = {}

    def works(self, conn: sqlite3.Connection, file: Path) -> Iterator[doors.Work]:
        row = conn.execute("SELECT i.title, i.authors, i.language FROM items i JOIN item_files f ON f.item_id=i.id WHERE f.sha256=? AND i.deleted_at IS NULL LIMIT 1", (file.parent.name,)).fetchone()
        conn.rollback()
        if not row:
            return
        book = doors.Book("", row["title"], tuple(doors.beyond.authors_of(row)))
        items = load(file).get("items") or []
        directions = {None: {}} | {one.name.removesuffix(".xray.json"): load(one).get("names") or {} for one in file.parent.glob("*.xray.json")}
        for to, names in directions.items():
            for work in doors.works_of(items, names, row["language"] or "", to).values():
                if not any(doors.is_open(one, book) for one in work):
                    yield from (one for one in work if doors.is_askable(one))

    def round(self, conn: sqlite3.Connection) -> int:
        count = 0
        for file in sorted(self.folder.glob("*/*/xray.json"), key=lambda file: -file.stat().st_mtime):
            changed = max(one.stat().st_mtime for one in file.parent.glob("*xray.json"))
            if self.seen.get(file) == changed:
                continue
            for work in self.works(conn, file):
                if self.halt.is_set():
                    return count
                self.beat()
                if self.known.rows(work) is None and self.wait_for_a_ticket(self.halt, traffic.GROWS):
                    try:
                        self.known.look(work)
                    finally:
                        traffic.give_back()
                    count += 1
                    self.halt.wait(PAUSE_SECONDS)
            self.seen[file] = changed
        return count

    def run(self) -> None:
        self.known.start(server.DATA_DIR)
        while not self.halt.is_set():
            try:
                with contextlib.closing(server.db()) as conn:
                    while not self.halt.is_set():
                        if count := self.round(conn):
                            print(f"doors: {count} works looked up", flush=True)
                        self.rest(self.halt, IDLE_SECONDS)
            except (OSError, ValueError) as trouble:
                print(f"doors: the catalogue did not answer: {type(trouble).__name__}", flush=True)
                self.rest(self.halt, IDLE_SECONDS)
            except Exception:
                sys.stderr.write(traceback.format_exc())
                self.rest(self.halt, IDLE_SECONDS)
        self.finished = True


def make_lane() -> Lane:
    return Lane(server.DATA_DIR, server.DOORS)
