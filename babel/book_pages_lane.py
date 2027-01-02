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
import book_pages
import page_texts
import traffic
import xray
from watchdog import Watched

IDLE_SECONDS = 20
WAIT_SECONDS = 2
PAUSE_SECONDS = 0.05
MOST_IN_A_ROUND = 25
AGAIN_SECONDS = 24 * 3600
MAX_TRIES = 3
FREE_BYTES = 8 * 1024 ** 3
KINDS = ",".join(f"'{kind}'" for kind in book_pages.KINDS)


def is_on() -> bool:
    return os.environ.get("BABEL_BOOK_PAGES", "1") != "0"


def wanted(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    rows = conn.execute(
        "SELECT f.sha256, MIN(f.storage_key) AS storage_key, f.extension, MAX(i.created_at) AS since FROM item_files f JOIN items i ON i.id=f.item_id "
        f"WHERE f.extension IN ({KINDS}) GROUP BY f.sha256 ORDER BY {traffic.WANTED_FIRST.format('f.sha256')}, since DESC").fetchall()
    return {row["sha256"]: (row["storage_key"], row["extension"]) for row in rows}


def waiting(index: sqlite3.Connection, here: dict[str, tuple[str, str]], now: float) -> list[str]:
    known = {row["sha256"] for row in index.execute("SELECT sha256 FROM books WHERE state<>'failed' OR tries>=? OR read_at>?", (MAX_TRIES, now - AGAIN_SECONDS))}
    return [sha256 for sha256 in here if sha256 not in known]


class Lane(Watched):
    def __init__(self, data: Path, read=xray.pages_of):
        super().__init__("book pages")
        self.data, self.read = data, read
        self.halt = threading.Event()
        self.is_done = True

    def sweep(self, index: sqlite3.Connection, here: dict[str, tuple[str, str]]) -> None:
        for row in index.execute("SELECT sha256 FROM books").fetchall():
            if row["sha256"] not in here:
                with book_pages.writing(index):
                    book_pages.forget(index, row["sha256"])
                self.beat()
        page_texts.sweep(self.data, here)

    def take(self, index: sqlite3.Connection, sha256: str, storage_key: str, extension: str) -> None:
        try:
            pages = self.read(xray.Stored(sha256, Path(server._long_path(server.resolve_storage_path(storage_key))), extension), self.data)
        except Exception as trouble:
            print(f"book pages: {sha256[:12]} could not be read: {type(trouble).__name__}", flush=True)
            book_pages.fail(index, sha256, time.time())
            return
        book_pages.add(index, sha256, pages, time.time())

    def round(self, conn: sqlite3.Connection, index: sqlite3.Connection) -> int:
        here = wanted(conn)
        conn.rollback()
        self.sweep(index, here)
        count, left = 0, waiting(index, here, time.time())
        for sha256 in left[:MOST_IN_A_ROUND]:
            if self.halt.is_set() or server.shutil.disk_usage(self.data).free < FREE_BYTES:
                break
            self.beat()
            if not traffic.may_begin(traffic.rank_of(conn, sha256)):
                break
            try:
                self.take(index, sha256, *here[sha256])
            finally:
                traffic.give_back()
            count += 1
            self.halt.wait(PAUSE_SECONDS)
        self.is_done = count == len(left)
        if count:
            print(f"book pages: {count} books read", flush=True)
        return count

    def run(self) -> None:
        book_pages.create(self.data)
        while not self.halt.is_set():
            try:
                with contextlib.closing(server.db()) as conn, contextlib.closing(book_pages.connect(self.data)) as index:
                    index.execute("PRAGMA synchronous=NORMAL")
                    while not self.halt.is_set():
                        self.round(conn, index)
                        self.rest(self.halt, IDLE_SECONDS if self.is_done else WAIT_SECONDS)
            except Exception:
                sys.stderr.write(traceback.format_exc())
                self.rest(self.halt, IDLE_SECONDS)
        self.finished = True


def make_lane() -> Lane:
    return Lane(server.DATA_DIR)
