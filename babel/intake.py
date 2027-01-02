from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import server  # isort: skip
import backlog
import beta
import excerpts
import notices
import original_pages
import published
import remarkable
import traffic
import vault
from remarkable import Reader, Unread
from watchdog import Watched

ARRIVAL, GAPS = "arrival", "gaps"
WAITING, CHECKED = "waiting", "checked"
MARKED, THESIS = "marked_file", published.MARK_OF_THESIS
ASKED, LOOKED = "asked", "looked"
DRIVE_FOLDER = "reading-room/Incoming/"
READABLE = ("pdf", "epub", "txt", "fb2", "mobi", "azw3", "djvu")
LEAST_SHARED = 0.3
MOST_COMPARED = 4
RETRY_SECONDS = 60
TROUBLE_SECONDS, TROUBLE_DAYS = 6 * 3600, 14
ASKED_IN_A_ROW, REST_SECONDS = 15, 150
NOTICE_SECONDS = 600
OF_THE_FILE = "i.*, f.storage_key, f.extension, f.sha256, f.page_count"
IS_EMPTY = "(COALESCE(i.{0},'') IN ('','[]'))"
LACKS_DETAILS = (
    f"({IS_EMPTY.format('authors')} OR {IS_EMPTY.format('year')} OR CASE i.kind WHEN 'book' THEN {IS_EMPTY.format('publisher')} ELSE {IS_EMPTY.format('journal_name')} END)"
)


def is_on() -> bool:
    return os.environ.get("BABEL_INTAKE", "1") != "0"


def queue_details(conn: sqlite3.Connection, item_id: str) -> None:
    now = server.now_iso()
    vault.put(conn, "enrichment_jobs", {"item_id": item_id, "status": "queued", "phase": "extract", "progress": 0, "attempts": 0, "max_attempts": 3, "available_at": now, "created_at": now})


def mark(conn: sqlite3.Connection, item: sqlite3.Row, name: str, value: str, **columns) -> None:
    extra = {**json.loads(conn.execute("SELECT extra FROM items WHERE id=?", (item["id"],)).fetchone()["extra"] or "{}"), name: value}
    columns = {**columns, "extra": json.dumps(extra, ensure_ascii=False), "updated_at": server.now_iso()}
    conn.execute(f"UPDATE items SET {', '.join(f'{column}=?' for column in columns)} WHERE id=?", (*columns.values(), item["id"]))


def arrived(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    has_marks = "AND (f.extension NOT IN ('pdf','epub') OR EXISTS (SELECT 1 FROM text_marks t WHERE t.sha256=f.sha256 AND t.status IN ('done','failed')))" if excerpts.is_on() else ""
    return conn.execute(
        f"SELECT {OF_THE_FILE} FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.deleted_at IS NULL AND i.metadata_state='ready' "
        f"AND json_extract(i.extra,'$.{ARRIVAL}')=? {has_marks} ORDER BY i.created_at, i.id", (WAITING,)).fetchall()


def to_open(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    has_marks = "AND (f.extension NOT IN ('pdf','epub') OR EXISTS (SELECT 1 FROM text_marks t WHERE t.sha256=f.sha256 AND t.status IN ('done','failed')))" if excerpts.is_on() else ""
    return conn.execute(
        f"SELECT {OF_THE_FILE} FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.owner_id=? AND i.kind IN ('book','journal') AND i.visibility='private' AND i.published_at IS NULL AND i.deleted_at IS NULL "
        f"AND i.metadata_state='ready' AND json_extract(i.extra,'$.{ARRIVAL}') IS NOT '{WAITING}' AND json_extract(i.extra,'$.{MARKED}') IS NOT f.sha256 AND json_extract(i.extra,'$.{THESIS}') IS NOT f.sha256 {has_marks} "
        "AND NOT EXISTS (SELECT 1 FROM remarkable_documents r WHERE r.item_id=i.id AND r.status='added') ORDER BY i.created_at, i.id", (beta.owner_id(conn),)).fetchall()


def with_the_same_words(conn: sqlite3.Connection, data: Path, item: sqlite3.Row) -> list[sqlite3.Row]:
    with contextlib.suppress(OSError):
        ours, found = set(excerpts.read_marks(data, item["sha256"])), []
        for row in conn.execute(
            f"SELECT {OF_THE_FILE} FROM items i JOIN item_files f ON f.item_id=i.id JOIN text_marks t ON t.sha256=f.sha256 "
            "WHERE t.status='done' AND i.deleted_at IS NULL AND i.id<>? AND (i.owner_id=? OR i.visibility='public')", (item["id"], item["owner_id"])).fetchall():
            with contextlib.suppress(OSError):
                theirs = set(excerpts.read_marks(data, row["sha256"]))
                small = min(len(ours), len(theirs))
                shared = len(ours & theirs)
                if small >= excerpts.LEAST_MARKS and shared >= max(excerpts.LEAST_SHARED, LEAST_SHARED * small):
                    found.append((shared, row))
        return [row for _, row in sorted(found, key=lambda one: -one[0])[:MOST_COMPARED]]
    return []


def place_of(row: sqlite3.Row) -> Path:
    return Path(server._long_path(server.resolve_storage_path(row["storage_key"])))


def the_same_book(conn: sqlite3.Connection, reader: Reader, item: sqlite3.Row, beat) -> sqlite3.Row | None:
    if item["extension"] not in ("pdf", "epub"):
        return None
    path = place_of(item)
    seen = remarkable.with_words(reader.ask("read", path), "", path)
    for row in with_the_same_words(conn, reader.data, item):
        beat()
        with contextlib.suppress(ValueError, OSError, subprocess.TimeoutExpired):
            if remarkable.is_twin(item, row, seen, reader.ask("share", place_of(row), seen["passages"])):
                return row
    return (remarkable.already_there(conn, reader, item, seen, beat) or (None, False))[0]


def why_private(reader: Reader, item: sqlite3.Row) -> str | None:
    path = place_of(item)
    if published.calls_itself_a_thesis(item["subtitle"], item["description"]) or item["extension"] in ("pdf", "epub") and published.is_thesis(reader.ask("read", path)["front"]):
        return THESIS
    return MARKED if reader.ask("drawn", path)["drawn"] else None


def leave_out(conn: sqlite3.Connection, item: sqlite3.Row, twin: sqlite3.Row) -> None:
    vault.let_go(server, conn, item["id"])
    drive_file = json.loads(item["extra"] or "{}").get("drive_file_id")
    with vault.writing(conn):
        conn.execute("UPDATE reading_room_remote_files SET state='baseline', local_asset_id=NULL, last_error=?, last_synced_at=? WHERE drive_file_id=?", (f"ignored_duplicate_of:{twin['id']}", server.now_iso(), drive_file))
        conn.execute("DELETE FROM items WHERE id=?", (item["id"],))
        server.audit(conn, None, "item.delete", "item", item["id"], {"permanent": True, "reason": "the library has this text", "kept": twin["id"], "drive_file_id": drive_file})
    original_pages.forget(conn, server.DATA_DIR, item["sha256"])
    if item["storage_key"].startswith(DRIVE_FOLDER) and not conn.execute("SELECT 1 FROM item_files WHERE storage_key=?", (item["storage_key"],)).fetchone():
        place_of(item).unlink(missing_ok=True)


def ask_for_gaps(conn: sqlite3.Connection) -> bool:
    for item in conn.execute(f"SELECT * FROM items WHERE json_extract(extra,'$.{GAPS}')=? AND metadata_state IN ('ready','review','failed')", (ASKED,)).fetchall():
        with vault.writing(conn):
            mark(conn, item, GAPS, LOOKED, **({} if item["metadata_state"] == "failed" else {"metadata_state": "ready"}))
            conn.execute("UPDATE enrichment_jobs SET status='succeeded' WHERE item_id=? AND status='needs_review'", (item["id"],))
    if conn.execute("SELECT 1 FROM enrichment_jobs WHERE status IN ('queued','running') LIMIT 1").fetchone():
        return False
    item = conn.execute(
        f"SELECT i.* FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.deleted_at IS NULL AND i.metadata_state='ready' AND i.kind IN ('book','journal') AND {LACKS_DETAILS} AND json_extract(i.extra,'$.{ARRIVAL}') IS NOT '{WAITING}' "
        f"AND f.extension IN ({','.join('?' * len(READABLE))}) AND COALESCE(json_extract(i.extra,'$.{backlog.RECIPE_KEY}'),0)<{backlog.RECIPE} AND json_extract(i.extra,'$.{backlog.COMPLETE}') IS NULL "
        f"ORDER BY {IS_EMPTY.format('authors')}+{IS_EMPTY.format('year')} DESC, i.created_at DESC, i.id LIMIT 1", READABLE).fetchone()
    if not item:
        return False
    with vault.writing(conn):
        mark(conn, item, GAPS, ASKED, metadata_state="queued")
        mark(conn, item, backlog.RECIPE_KEY, backlog.RECIPE)
        queue_details(conn, item["id"])
    return True


def ask_again_after_trouble(conn: sqlite3.Connection) -> bool:
    now = server.now_iso()
    waiting = backlog.with_old_trouble(conn, server.iso_after(seconds=-TROUBLE_SECONDS), server.iso_after(days=-TROUBLE_DAYS))
    for item_id in waiting:
        backlog.queue(conn, item_id, now)
    conn.commit()
    return bool(waiting)


class Lane(Watched):
    def __init__(self, reader: Reader):
        super().__init__("intake")
        self.reader = reader
        self.halt = threading.Event()
        self.waits: dict[str, float] = {}
        self.left_out: list[str] = []
        self.private: dict[str, list[str]] = {MARKED: [], THESIS: []}
        self.tells_at = 0.0
        self.asked = 0
        self.rests_until = 0.0

    def silent_for(self) -> float:
        return 0.0 if self.reader.child else super().silent_for()

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        item = next((row for row in arrived(conn) if self.waits.get(row["id"], 0.0) <= time.monotonic()), None)
        if not item:
            return self.open_one(conn) or self.look_for_gaps(conn)
        if not traffic.may_begin():
            return False
        try:
            twin = the_same_book(conn, self.reader, item, self.beat)
        except (Unread, ValueError, OSError, subprocess.SubprocessError, RuntimeError) as problem:
            conn.rollback()
            if not isinstance(problem, Unread):
                sys.stderr.write(traceback.format_exc())
            self.waits[item["id"]] = time.monotonic() + RETRY_SECONDS
            return True
        if twin and not remarkable.has_notes(conn, item):
            leave_out(conn, item, twin)
            self.tells_at = self.tells_at if self.left_out else time.monotonic() + NOTICE_SECONDS
            self.left_out.append(twin["title"])
            print("a file from Google Drive was left out: the library has the book", flush=True)
            return True
        with vault.writing(conn):
            mark(conn, item, ARRIVAL, CHECKED)
        print("a file from Google Drive is in the library", flush=True)
        return True

    def open_one(self, conn: sqlite3.Connection) -> bool:
        item = next((row for row in to_open(conn) if self.waits.get(row["id"], 0.0) <= time.monotonic()), None)
        if not item or not traffic.may_begin():
            return False
        try:
            reason = why_private(self.reader, item)
        except (ValueError, OSError, subprocess.SubprocessError, RuntimeError):
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            self.waits[item["id"]] = time.monotonic() + TROUBLE_SECONDS
            return True
        with vault.writing(conn):
            if conn.execute("SELECT 1 FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.id=? AND f.sha256=? AND i.visibility='private' AND i.deleted_at IS NULL", (item["id"], item["sha256"])).fetchone():
                if reason:
                    mark(conn, item, reason, item["sha256"])
                    self.tells_at = self.tells_at if self.left_out or any(self.private.values()) else time.monotonic() + NOTICE_SECONDS
                    self.private[reason].append(item["title"])
                else:
                    now = server.now_iso()
                    conn.execute("UPDATE items SET visibility='public', published_at=?, updated_at=? WHERE id=?", (now, now, item["id"]))
                    server.audit(conn, None, "item.publish", "item", item["id"], {"by": "intake"})
        print("an item of the librarian " + (f"stays private: {reason}" if reason else "is public"), flush=True)
        return True

    def look_for_gaps(self, conn: sqlite3.Connection) -> bool:
        if time.monotonic() < self.rests_until or not traffic.may_begin(traffic.GROWS):
            return False
        if not ask_for_gaps(conn):
            return ask_again_after_trouble(conn)
        self.asked += 1
        if self.asked % ASKED_IN_A_ROW == 0:
            self.rests_until = time.monotonic() + REST_SECONDS
        return True

    def tell(self) -> None:
        if time.monotonic() < self.tells_at:
            return
        if self.left_out:
            notices.tell("Not added from Google Drive: you have this book", self.left_out, "The file stays on Google Drive.")
        if self.private[MARKED]:
            notices.tell("Private: the file has highlights or notes in it", self.private[MARKED], "Other members would see them. You can make it public yourself.")
        if self.private[THESIS]:
            notices.tell("Private: this is a thesis", self.private[THESIS], "Theses do not become public.")
        self.left_out, self.private = [], {MARKED: [], THESIS: []}

    def interrupt(self) -> None:
        self.reader.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            while not self.halt.is_set():
                self.beat()
                try:
                    self.tell()
                    if self.step(conn):
                        continue
                except Exception:
                    sys.stderr.write(traceback.format_exc())
                    conn.rollback()
                self.halt.wait(3)
        finally:
            self.reader.interrupt()
            conn.close()


def make_lane() -> Lane:
    return Lane(Reader(server.DATA_DIR))
