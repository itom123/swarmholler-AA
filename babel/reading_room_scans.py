from __future__ import annotations

import json
import re
import sqlite3
import sys
import threading
import time
import traceback
import unicodedata
from pathlib import Path

import httpx

import chicago_style
import metadata_quality
import ocr_engine
import ocr_queue
import reading_room
import server
import traffic
from watchdog import Watched

MAX_ATTEMPTS = 3
PAUSE_SECONDS = 300
CROWDED_GPU_MIB = 700
SURE = 0.6
SAME_TITLE = 0.5
MODEL_AWAY = ("llm_timeout", "llm_rate_limited", "llm_unavailable", "llm_auth")
FILLED = {
    "authors": "authors", "language": "language", "year": "year", "publisher": "title", "isbn": "identifiers", "doi": "identifiers",
    "journal_name": "title", "issn": "identifiers", "volume": "title", "issue": "title", "keywords": "subjects", "subjects": "subjects",
}
LISTS = ("authors", "keywords", "subjects")
_SMALL_WORDS = {"the", "and", "for", "from", "with", "vol", "volume", "book", "books"}


class ModelAway(Exception):
    pass


def folded(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).lower()
    return "".join(mark for mark in text if not unicodedata.combining(mark))


def title_words(value) -> set[str]:
    return {word for word in re.findall(r"\w{3,}", folded(value)) if word not in _SMALL_WORDS}


def same_work(known: str, read: str) -> bool:
    ours, theirs = title_words(known), title_words(read)
    return bool(ours and theirs) and len(ours & theirs) >= SAME_TITLE * min(len(ours), len(theirs))


def valid_isbn(value: str) -> bool:
    if re.fullmatch(r"\d{13}", value):
        return sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(value)) % 10 == 0
    if re.fullmatch(r"\d{9}[\dX]", value):
        return sum((10 if digit == "X" else int(digit)) * (10 - index) for index, digit in enumerate(value)) % 11 == 0
    return False


def printed(field: str, value, text: str) -> bool:
    if field == "isbn":
        return valid_isbn(value) and value in re.sub(r"[^0-9X]", "", text.upper())
    if field in ("year", "doi", "issn", "volume", "issue"):
        return re.search(rf"(?<!\w){re.escape(str(value).lower())}(?!\w)", text.lower()) is not None
    if field in ("publisher", "journal_name"):
        return bool(title_words(value) & title_words(text))
    if field == "authors":
        return all(title_words(name) & title_words(text) for name in value)
    return True


def new_details(item: sqlite3.Row, answer: dict, text: str) -> dict | None:
    confidence = answer.get("confidence") or {}
    read_title = f"{answer.get('title') or ''} {answer.get('subtitle') or ''}"
    if (confidence.get("title") or 0) < SURE or not same_work(f"{item['title'] or ''} {item['subtitle'] or ''}", read_title):
        return None
    details = metadata_quality.normalise_kind_fields(chicago_style.apply(answer), item["kind"])
    found = {}
    for field, judged_by in FILLED.items():
        value = details.get(field)
        empty = item[field] in (None, "", "[]")
        if value and empty and (confidence.get(judged_by) or 0) >= SURE and printed(field, value, text):
            found[field] = value
    return found


def untouched(item: sqlite3.Row | None) -> bool:
    if not item or item["deleted_at"] or item["metadata_state"] != "ready" or item["accepted_at"] or item["source"] != "local":
        return False
    return reading_room._unchanged_since_import(item, json.loads(item["payload"]))


def stored_item(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT i.*, s.payload, s.source, s.accepted_at FROM items i JOIN enrichment_suggestions s ON s.item_id=i.id WHERE i.id=?", (item_id,)).fetchone()


def save(conn: sqlite3.Connection, item_id: str, answer: dict, text: str) -> str:
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    item = stored_item(conn, item_id)
    if not untouched(item):
        return "skipped"
    found = new_details(item, answer, text)
    if found is None:
        return "unsure"
    if found:
        extra = {**json.loads(item["extra"] or "{}"), reading_room.SCAN_DETAILS: found}
        columns = ", ".join(f"{field}=?" for field in found)
        values = [json.dumps(value, ensure_ascii=False) if field in LISTS else value for field, value in found.items()]
        conn.execute(f"UPDATE items SET {columns}, extra=?, updated_at=? WHERE id=?", (*values, json.dumps(extra, ensure_ascii=False), server.now_iso(), item_id))
    return "done"


def book_path(row: sqlite3.Row) -> Path:
    return Path(server._long_path(server.resolve_storage_path(row["storage_key"])))


class Pass:
    def __init__(self, extract, ask, model_on, scanned_pages: int):
        self.extract, self.ask, self.model_on, self.scanned_pages = extract, ask, model_on, scanned_pages
        self.resume_at = 0.0
        self.listing = threading.Lock()
        self.listed = False

    def later(self, reason: str) -> None:
        self.resume_at = time.monotonic() + PAUSE_SECONDS
        print(f"Reading Room scans wait {PAUSE_SECONDS}s: {reason}", flush=True)

    def make_list(self, conn: sqlite3.Connection) -> None:
        with self.listing:
            if not self.listed:
                self.write_list(conn)

    def write_list(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO reading_room_scans(item_id) SELECT i.id FROM items i JOIN item_files f ON f.item_id=i.id "
            "WHERE f.extension='pdf' AND f.storage_key LIKE 'reading-room/%' AND i.deleted_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM reading_room_scans)")
        conn.commit()
        self.listed = True

    def settle(self, conn: sqlite3.Connection, item_id: str, status: str, error: str | None = None) -> None:
        conn.execute("UPDATE reading_room_scans SET status=?, text='', last_error=?, finished_at=? WHERE item_id=?", (status, error, server.now_iso(), item_id))
        conn.commit()

    def sort_one(self, conn: sqlite3.Connection) -> bool:
        self.make_list(conn)
        row = conn.execute(
            "SELECT r.item_id, f.storage_key FROM reading_room_scans r JOIN item_files f ON f.item_id=r.item_id "
            "WHERE r.status='queued' AND r.is_scan IS NULL ORDER BY r.rowid LIMIT 1").fetchone()
        if not row:
            return False
        status = "failed"
        if not untouched(stored_item(conn, row["item_id"])):
            status = "skipped"
        else:
            try:
                extracted = self.extract(book_path(row), "pdf")
                status = "scan" if ocr_queue.needs_reading("pdf", extracted, self.scanned_pages) else "has_text"
            except (TimeoutError, ValueError):
                pass
        if status == "scan":
            conn.execute("UPDATE reading_room_scans SET is_scan=1 WHERE item_id=?", (row["item_id"],))
            conn.commit()
        else:
            self.settle(conn, row["item_id"], status, "the file cannot be opened" if status == "failed" else None)
        return True

    def step(self, conn: sqlite3.Connection, engine) -> bool:
        if time.monotonic() < self.resume_at:
            return False
        row = conn.execute(
            "SELECT r.*, f.storage_key FROM reading_room_scans r JOIN item_files f ON f.item_id=r.item_id "
            "WHERE r.status='queued' AND r.is_scan=1 ORDER BY r.attempts, r.rowid LIMIT 1").fetchone()
        if not row:
            return False
        if not server.READING_ROOM_ROOT.is_dir():
            self.later("the folder is not available")
            return False
        if not self.model_on(conn):
            self.later("the model service is off")
            return False
        if row["attempts"] >= MAX_ATTEMPTS:
            self.settle(conn, row["item_id"], "failed", row["last_error"] or "the worker stopped")
            return True
        if not traffic.may_begin(is_heavy=True, is_alone=row["attempts"] > 0):
            return False
        conn.execute("UPDATE reading_room_scans SET attempts=attempts+1 WHERE item_id=?", (row["item_id"],))
        conn.commit()
        try:
            self.settle(conn, row["item_id"], self.read(conn, engine, row))
        except (ocr_engine.Unavailable, ModelAway) as exc:
            conn.rollback()
            conn.execute("UPDATE reading_room_scans SET attempts=? WHERE item_id=?", (row["attempts"], row["item_id"]))
            conn.commit()
            self.later(str(exc))
        except Exception as exc:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            engine.stop()
            conn.execute("UPDATE reading_room_scans SET last_error=? WHERE item_id=?", (type(exc).__name__, row["item_id"]))
            conn.commit()
        return True

    def read(self, conn: sqlite3.Connection, engine, row: sqlite3.Row) -> str:
        item = stored_item(conn, row["item_id"])
        if not untouched(item):
            return "skipped"
        path = book_path(row)
        if not path.is_file():
            return "failed"
        text = row["text"]
        if not text:
            text = engine.read(path)
            if not text:
                return "unsure"
            conn.execute("UPDATE reading_room_scans SET text=? WHERE item_id=?", (text, row["item_id"]))
            conn.commit()
            free = ocr_engine.free_gpu_mib()
            if free is not None and free < CROWDED_GPU_MIB:
                engine.stop()
                self.later("the graphics card is in use")
        known = {"title": item["title"], "authors": json.loads(item["authors"] or "[]"), "language": None, "year": None, "page_count": None, "text": text}
        try:
            answer = self.ask(conn, item["kind"], Path(row["storage_key"]).name, known)
        except httpx.TransportError as exc:
            raise ModelAway("the model service does not answer") from exc
        except RuntimeError as exc:
            if str(exc) in MODEL_AWAY:
                raise ModelAway(str(exc)) from exc
            raise
        return save(conn, row["item_id"], answer, text)


class Sorter(Watched):
    def __init__(self, background: Pass):
        super().__init__("reading-room-sorter")
        self.background = background
        self.halt = threading.Event()

    def run(self) -> None:
        conn = server.db()
        while not self.halt.is_set():
            self.beat()
            try:
                if not server.READING_ROOM_ROOT.is_dir():
                    self.rest(self.halt, PAUSE_SECONDS)
                elif self.wait_for_a_ticket(self.halt) and not self.background.sort_one(conn):
                    self.finished = True
                    break
            except Exception:
                sys.stderr.write(traceback.format_exc())
                conn.rollback()
                self.rest(self.halt, 5)
            finally:
                traffic.give_back()
        conn.close()
