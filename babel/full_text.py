from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import sys
import threading
import time
import traceback
from pathlib import Path

import server  # isort: skip
import book_pages
import covers
import cut_lane
import noted_files
import ocr_engine
import page_texts
import paper_index
import recognise
import text_layer
import traffic
from watchdog import Watched

WRITER = server.ROOT / "text_layer.py"
WORK = ".full-text"
ANSWERS = "full-text-answers"
REASON = "text added to a scan"
FOR_THE_SEARCH = "the file has notes: its text is for the search only"
RECIPE = "recipe 5: "
RULE = 2
PAGES_AT_ONCE = 12
MAX_ATTEMPTS = 3
RETRY_SECONDS = 60
PAUSE_SECONDS = 300
LEDGER_SECONDS = 3600
CROWDED_GPU_MIB = 700
FILL_SECONDS = 30
LOOKED_AT_BEFORE = (
    "SELECT t.sha256, t.made, f.sha256 AS now FROM full_texts t JOIN item_files f ON f.sha256=COALESCE(t.made,t.sha256) JOIN items i ON i.id=f.item_id "
    "WHERE t.rule<? AND t.status IN ('has_text','done') AND i.deleted_at IS NULL GROUP BY t.sha256"
)
OF_BOOKS = "FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=t.sha256 AND i.deleted_at IS NULL"
IS_SETTLED = (
    f"EXISTS (SELECT 1 {OF_BOOKS}) AND NOT EXISTS (SELECT 1 {OF_BOOKS} AND NOT ({cut_lane.SETTLED})) "
    "AND NOT EXISTS (SELECT 1 FROM page_cuts c WHERE c.sha256=t.sha256 AND c.status IN ('queued','running')) "
    "AND NOT EXISTS (SELECT 1 FROM item_files f JOIN remarkable_documents r ON r.item_id=f.item_id WHERE f.sha256=t.sha256 AND r.status='added')"
)
IN_USE_FIRST = f"EXISTS (SELECT 1 FROM reading_shelf r JOIN item_files f ON f.sha256=r.sha256 WHERE f.sha256=t.sha256 AND r.removed=0) DESC, t.answered>0 DESC, t.wanted, t.sha256"


def is_on() -> bool:
    return os.environ.get("BABEL_FULL_TEXT", "1") != "0" and ocr_engine.supported()


def fill(conn: sqlite3.Connection) -> None:
    now = server.now_iso()
    conn.execute(
        "INSERT OR IGNORE INTO full_texts(sha256,available_at,created_at,rule) "
        "SELECT f.sha256, ?, ?, ? FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.extension='pdf' AND i.deleted_at IS NULL "
        f"{'AND ' + cut_lane.IS_KNOWN if cut_lane.is_on() else ''} "
        "AND NOT EXISTS (SELECT 1 FROM full_texts t WHERE t.sha256=f.sha256) AND NOT EXISTS (SELECT 1 FROM full_texts t WHERE t.made=f.sha256) GROUP BY f.sha256", (now, now, RULE))
    conn.commit()


def next_row(conn: sqlite3.Connection, *states: str) -> sqlite3.Row | None:
    return conn.execute(
        f"SELECT t.* FROM full_texts t WHERE t.status IN ({','.join('?' * len(states))}) AND t.available_at<=? AND {IS_SETTLED} "
        f"ORDER BY t.status<>'read', {traffic.WANTED_FIRST.format('t.sha256')}, {IN_USE_FIRST} LIMIT 1", (*states, server.now_iso())).fetchone()


def folder_of(data: Path) -> Path:
    return data / ANSWERS


def wanted_file(data: Path, sha256: str) -> Path:
    return folder_of(data) / f"{sha256}.json"


def answers_file(data: Path, sha256: str) -> Path:
    return folder_of(data) / f"{sha256}.jsonl"


def answered(data: Path, sha256: str) -> dict[int, str]:
    return text_layer.said_in(answers_file(data, sha256))


def keep_answer(data: Path, sha256: str, number: int, answer: str) -> None:
    with answers_file(data, sha256).open("a", encoding="utf-8", newline="\n") as out:
        out.write("\n" * (out.tell() > 0) + json.dumps([number, answer], ensure_ascii=False))


def clear(data: Path, sha256: str) -> None:
    for path in (wanted_file(data, sha256), answers_file(data, sha256)):
        path.unlink(missing_ok=True)


def settle(conn: sqlite3.Connection, sha256: str, status: str, reason: str | None = None, made: str | None = None) -> None:
    conn.execute(
        "UPDATE full_texts SET status=?, reason=?, made=?, attempts=0, finished_at=? WHERE sha256=?", (status, reason and reason[:300], made, server.now_iso(), sha256))
    conn.commit()


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> bool:
    if row["attempts"] + 1 >= MAX_ATTEMPTS:
        return False
    conn.execute("UPDATE full_texts SET attempts=attempts+1, reason=?, available_at=? WHERE sha256=?", (reason[:300], server.iso_after(seconds=RETRY_SECONDS * (row["attempts"] + 1)), row["sha256"]))
    conn.commit()
    return True


def place_of(conn: sqlite3.Connection, sha256: str) -> Path:
    row = conn.execute("SELECT f.storage_key FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=? AND i.deleted_at IS NULL LIMIT 1", (sha256,)).fetchone()
    return cut_lane.place_of(row["storage_key"])


class Reading:
    def __init__(self, other=None, data: Path | None = None):
        self.other = other
        self.data = data or server.DATA_DIR
        self.resume_at = 0.0

    def later(self, reason: str) -> None:
        self.resume_at = time.monotonic() + PAUSE_SECONDS
        print(f"full text waits {PAUSE_SECONDS}s: {reason}", flush=True)

    def step(self, conn: sqlite3.Connection, engine) -> bool:
        if self.other and self.other.step(conn, engine):
            return True
        if not is_on() or time.monotonic() < self.resume_at:
            return False
        row = next_row(conn, "scan")
        if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
            return False
        sha256 = row["sha256"]
        try:
            wanted = json.loads(wanted_file(self.data, sha256).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            clear(self.data, sha256)
            conn.execute("UPDATE full_texts SET status='queued', answered=0 WHERE sha256=?", (sha256,))
            conn.commit()
            return True
        known = answered(self.data, sha256)
        missing = [number for number in wanted if number not in known]
        try:
            for number, answer in engine.answers(place_of(conn, sha256), missing[:PAGES_AT_ONCE]) if missing else ():
                keep_answer(self.data, sha256, number, answer)
                known[number] = answer
        except ocr_engine.Unavailable as exc:
            self.later(str(exc))
            return False
        except Exception as exc:
            sys.stderr.write(traceback.format_exc())
            engine.stop()
            if not try_later(conn, row, type(exc).__name__):
                number = next(number for number in missing if number not in known)
                keep_answer(self.data, sha256, number, "")
                known[number] = ""
        is_done = all(number in known for number in wanted)
        progress = sum(number in known for number in wanted)
        conn.execute(
            "UPDATE full_texts SET answered=?, status=?, attempts=CASE WHEN ?>answered THEN 0 ELSE attempts END WHERE sha256=?", (progress, "read" if is_done else "scan", progress, sha256))
        conn.commit()
        free = ocr_engine.free_gpu_mib() if engine.running else None
        if free is not None and free < CROWDED_GPU_MIB:
            engine.stop()
            self.later("the graphics card is in use")
        return True


class Lane(Watched):
    def __init__(self, writer: cut_lane.Cutter):
        super().__init__("full-text-lane")
        self.writer = writer
        self.data = writer.data
        self.halt = threading.Event()
        self.fills_at = 0.0
        self.before: list[sqlite3.Row] = []

    def silent_for(self) -> float:
        return 0.0 if self.writer.child else super().silent_for()

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = next_row(conn, "read", "queued")
        if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
            return False
        try:
            (self.write if row["status"] == "read" else self.look)(conn, row["sha256"])
        except paper_index.Unreadable as trouble:
            conn.rollback()
            conn.execute("UPDATE full_texts SET reason=?, available_at=? WHERE sha256=?", (f"the index of the tablet cannot be read: {trouble}", server.iso_after(seconds=LEDGER_SECONDS), row["sha256"]))
            conn.commit()
        except Exception as exc:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            reason = f"{type(exc).__name__}: {exc}"
            if not try_later(conn, row, reason):
                settle(conn, row["sha256"], "failed", RECIPE + reason)
        finally:
            shutil.rmtree(self.writer.folder, ignore_errors=True)
        return True

    def look(self, conn: sqlite3.Connection, sha256: str) -> None:
        is_read = conn.execute("SELECT 1 FROM full_texts WHERE made=?1 AND sha256<>?1", (sha256,)).fetchone()
        said = self.writer.ask(WRITER, "look again" if is_read else "look", str(place_of(conn, sha256)))
        if not said["wanted"]:
            conn.execute("UPDATE full_texts SET pages=? WHERE sha256=?", (said["pages"], sha256))
            settle(conn, sha256, "has_text")
            return
        folder_of(self.data).mkdir(parents=True, exist_ok=True)
        target = wanted_file(self.data, sha256)
        part = target.with_suffix(".part")
        part.write_text(json.dumps(said["wanted"]), encoding="utf-8")
        os.replace(part, target)
        known = answered(self.data, sha256)
        conn.execute(
            "UPDATE full_texts SET status='scan', pages=?, wanted=?, answered=?, attempts=0 WHERE sha256=?",
            (said["pages"], len(said["wanted"]), sum(number in known for number in said["wanted"]), sha256))
        conn.commit()

    @traffic.one_piece
    def look_again(self, conn: sqlite3.Connection) -> bool:
        if not self.before or not book_pages.is_made(self.data) or not traffic.may_begin():
            return False
        row, pages = self.before.pop(), {}
        with contextlib.closing(book_pages.connect(self.data, True)) as index:
            if not recognise.is_read(index, row["now"]):
                return True
            for number, text in recognise.pages_of(index, row["now"]):
                pages[number - 1] = f"{pages.get(number - 1, '')} {text}"
        now = server.now_iso()
        conn.execute("UPDATE full_texts SET rule=? WHERE sha256=?", (RULE, row["sha256"]))
        known = max(pages, default=-1) + 1, lambda number: pages.get(number, "")
        if text_layer.garbled_pages(*known) or not row["made"] and text_layer.has_only_a_line(*known):
            conn.execute(
                "INSERT INTO full_texts(sha256,available_at,created_at,rule) VALUES(?1,?2,?2,?3) "
                "ON CONFLICT(sha256) DO UPDATE SET status='queued', made=NULL, reason=NULL, attempts=0, wanted=0, answered=0, available_at=excluded.available_at", (row["now"], now, RULE))
        conn.commit()
        return True

    def stays(self, conn: sqlite3.Connection, sha256: str) -> bool:
        if not noted_files.is_noted(conn, sha256):
            return False
        texts = {number: text for number, answer in answered(self.data, sha256).items() if (text := ocr_engine.plain_text(answer)) and not text_layer.is_garbled(text, text_layer.FEW_SIGNS)}
        if texts:
            page_texts.keep(self.data, sha256, texts)
            if book_pages.is_made(self.data):
                with contextlib.closing(book_pages.connect(self.data)) as index, book_pages.writing(index):
                    book_pages.forget(index, sha256)
        settle(conn, sha256, "done", FOR_THE_SEARCH, sha256)
        clear(self.data, sha256)
        return True

    def write(self, conn: sqlite3.Connection, sha256: str) -> None:
        if self.stays(conn, sha256):
            return
        source, made, started = place_of(conn, sha256), self.writer.folder / "made.pdf", time.monotonic()
        said = self.writer.ask(WRITER, "write", str(source), str(made), str(answers_file(self.data, sha256)))
        if not said["written"]:
            settle(conn, sha256, "has_text", "no words on the pages")
            clear(self.data, sha256)
            return
        if self.stays(conn, sha256):
            return
        holders = conn.execute(cut_lane.HOLDERS, (sha256,)).fetchall()
        known = {held["item_id"]: json.loads(held["extra"] or "{}").get("replaced_file") for held in holders}
        if not all(known.values()):
            cut_lane.keep_original(self.data, source, sha256)
        made_sha256 = cut_lane.digest(made)
        covers.follow(conn, self.data, sha256, made_sha256)
        for held in holders:
            cut_lane.exchange(conn, self.data, held, made, made_sha256, said["pages"], REASON, known[held["item_id"]])
        now = server.now_iso()
        conn.execute("INSERT OR IGNORE INTO page_cuts(sha256,status,reason,available_at,created_at,finished_at) VALUES(?1,'whole',?2,?3,?3,?3)", (sha256, REASON, now))
        conn.execute("UPDATE page_cuts SET made=?1 WHERE made=?2 OR sha256=?2", (made_sha256, sha256))
        settle(conn, sha256, "done", f"pages without text: {said['left']}" if said["left"] else None, made_sha256)
        clear(self.data, sha256)
        print(f"added text to {said['written']} pages of a scan in {time.monotonic() - started:.0f}s", flush=True)

    def interrupt(self) -> None:
        self.writer.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
            self.writer.interrupt()
            conn.close()

    def serve(self, conn: sqlite3.Connection) -> None:
        while not self.halt.is_set():
            self.beat()
            try:
                if time.monotonic() >= self.fills_at:
                    self.fills_at = time.monotonic() + FILL_SECONDS
                    fill(conn)
                    self.before = self.before or conn.execute(LOOKED_AT_BEFORE, (RULE,)).fetchall()
                if self.step(conn) or self.look_again(conn):
                    continue
            except Exception:
                sys.stderr.write(traceback.format_exc())
                conn.rollback()
            self.halt.wait(1)


def try_again(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE full_texts SET status='queued', attempts=0, available_at=? WHERE status='failed' AND substr(COALESCE(reason,''),1,?)<>?", (server.now_iso(), len(RECIPE), RECIPE))
    conn.commit()


def make_lane() -> Lane:
    conn = server.db()
    try:
        try_again(conn)
    finally:
        conn.close()
    return Lane(cut_lane.Cutter(server.DATA_DIR, WORK))
