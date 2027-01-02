from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

import server  # isort: skip
import cover_lane
import cut_lane
import doubles
import full_text
import noted_files
import notices
import ocr_engine
import pages_lane
import paper_index
import remarkable
import traffic
import vault
from watchdog import Watched

REASON = vault.CUT_APART
OF_A_SET = "a book of a set"
KEPT = "set-originals"
BOOKS = "books"
FORMATS = ("epub", "pdf")
MAX_ATTEMPTS = 3
RETRY_SECONDS = 300
AGAIN_SECONDS = 3600
FILL_SECONDS = 5
CUT_SECONDS = 1800
IS_WITH_THE_TABLET = "EXISTS (SELECT 1 FROM remarkable_documents r WHERE r.item_id=f.item_id AND r.status='added')"
IS_KNOWN = "EXISTS (SELECT 1 FROM box_sets b WHERE b.sha256=f.sha256 AND NOT (b.status='running' OR b.status='queued' AND b.attempts=0 AND b.reason IS NULL))"
WAITS_FOR_ITS_BOOKS = f"EXISTS (SELECT 1 FROM item_files f WHERE f.item_id=j.item_id AND f.extension='epub' AND NOT {IS_WITH_THE_TABLET} AND NOT {IS_KNOWN})"
CAME_BACK = (
    "SELECT 1 FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=box_sets.sha256 AND i.deleted_at IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM audit_log a WHERE a.action='item.delete' AND a.target_id=i.id AND json_extract(a.detail_json,'$.reason')=?)"
)
HOLDERS = "SELECT i.*, f.sha256, f.extension, f.storage_key, f.original_filename FROM items i JOIN item_files f ON f.item_id=i.id WHERE f.sha256=? AND i.deleted_at IS NULL ORDER BY i.created_at, i.id"


def is_on() -> bool:
    return os.environ.get("BABEL_BOX_SETS", "1") != "0"


def fill(conn: sqlite3.Connection) -> None:
    now = server.now_iso()
    has_text = "EXISTS (SELECT 1 FROM full_texts t WHERE t.made=f.sha256 OR t.sha256=f.sha256 AND t.status IN ('has_text','failed'))" if full_text.is_on() else "1=1"
    conn.execute(
        "INSERT OR IGNORE INTO box_sets(sha256,available_at,created_at) SELECT f.sha256, ?1, ?1 FROM item_files f JOIN items i ON i.id=f.item_id "
        f"WHERE i.deleted_at IS NULL AND NOT {IS_WITH_THE_TABLET} AND (f.extension='epub' OR f.extension='pdf' AND {cut_lane.SETTLED} AND {has_text}) "
        "AND NOT EXISTS (SELECT 1 FROM box_sets b WHERE b.sha256=f.sha256) GROUP BY f.sha256", (now,))
    conn.execute(f"UPDATE box_sets SET status='queued', attempts=0, reason=NULL, available_at=? WHERE status='cut' AND EXISTS ({CAME_BACK})", (now, REASON))
    conn.commit()


def claim(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT b.sha256, b.attempts FROM box_sets b JOIN item_files f ON f.sha256=b.sha256 JOIN items i ON i.id=f.item_id WHERE b.status='queued' AND b.available_at<=? AND i.deleted_at IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM item_files o JOIN items h ON h.id=o.item_id WHERE o.sha256=b.sha256 AND h.metadata_state='enriching') "
        f"ORDER BY {traffic.WANTED_FIRST.format('b.sha256')}, i.metadata_state<>'queued', i.created_at DESC, b.sha256 LIMIT 1", (server.now_iso(),)).fetchone()
    if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
        return None
    conn.execute("UPDATE box_sets SET status='running', attempts=attempts+1 WHERE sha256=?", (row["sha256"],))
    conn.commit()
    return conn.execute("SELECT * FROM box_sets WHERE sha256=?", (row["sha256"],)).fetchone()


def settle(conn: sqlite3.Connection, sha256: str, status: str, reason: str | None = None) -> None:
    conn.execute("UPDATE box_sets SET status=?, reason=?, finished_at=? WHERE sha256=?", (status, reason and reason[:300], server.now_iso(), sha256))


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
    if row["attempts"] >= MAX_ATTEMPTS:
        settle(conn, row["sha256"], "failed", reason)
    else:
        conn.execute("UPDATE box_sets SET status='queued', reason=?, available_at=? WHERE sha256=?", (reason[:300], server.iso_after(seconds=RETRY_SECONDS * row["attempts"]), row["sha256"]))
    conn.commit()


def put_off(conn: sqlite3.Connection, sha256: str, reason: str) -> None:
    conn.execute("UPDATE box_sets SET status='queued', attempts=0, reason=?, available_at=? WHERE sha256=?", (reason[:300], server.iso_after(seconds=AGAIN_SECONDS), sha256))
    conn.commit()


def recover(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM box_sets WHERE status='running'").fetchall():
        try_later(conn, row, "the work was broken off")


def keep_original(folder: Path, source: Path, sha256: str, extension: str) -> None:
    kept = folder / f"{sha256}.{extension}"
    if kept.is_file() and cut_lane.digest(kept) == sha256:
        return
    part = kept.with_suffix(".part")
    shutil.copyfile(source, part)
    if cut_lane.digest(part) != sha256:
        part.unlink()
        raise cut_lane.Changed("the original could not be kept")
    os.replace(part, kept)


class Maker(cover_lane.Maker):
    program = server.ROOT / "box_make.py"
    kept_in = KEPT

    def books(self, source: Path, extension: str, target: Path, names: list[str]) -> dict:
        if extension == "pdf":
            ocr_engine.install(self.data / "ocr")
        return self.run(CUT_SECONDS, str(source), extension, str(target), json.dumps(names), str(self.pdf_library() or ""))


def store(conn: sqlite3.Connection, held: sqlite3.Row, made: Path, title: str, number: int, count: int) -> str:
    user = conn.execute("SELECT * FROM users WHERE id=?", (held["owner_id"],)).fetchone()
    name, item_id = remarkable.file_name(title, held["extension"]), str(uuid.uuid4())
    extra = {"from_set": {"title": held["title"], "sha256": held["sha256"], "number": number, "count": count}}
    values = {"kind": "book", "title": server.title_from_filename(name), "visibility": held["visibility"], "extra": json.dumps(extra, ensure_ascii=False)}
    with vault.arriving(server, item_id) as path, made.open("rb") as stream:
        file = vault.write(path, iter(lambda: stream.read(vault.BLOCK_BYTES), b""))

        def done(held_open: sqlite3.Connection, _: str) -> None:
            now = server.now_iso()
            held_open.execute("INSERT OR IGNORE INTO box_sets(sha256,status,reason,available_at,created_at,finished_at) VALUES(?1,'whole',?2,?3,?3,?3)", (file.sha256, OF_A_SET, now))

        return vault.store(server, conn, user, item_id, file, name, values, leaving=held["id"], by="set", done=done).item_id


def let_go(conn: sqlite3.Connection, held: sqlite3.Row, books: list[str]) -> None:
    now = server.now_iso()
    with vault.writing(conn):
        moved = conn.execute(
            "UPDATE items SET deleted_at=?, deleted_by=owner_id, visibility='private', purge_after=?, updated_at=? WHERE id=? AND deleted_at IS NULL", (now, server.purge_moment(conn), now, held["id"])).rowcount
        if moved:
            conn.execute("DELETE FROM enrichment_jobs WHERE item_id=? AND status='queued'", (held["id"],))
            conn.execute("UPDATE arrivals SET item_id=? WHERE item_id=?", (books[0], held["id"]))
            server.audit(conn, None, "item.delete", "item", held["id"], {"reason": REASON, "books": books, "was": held["visibility"]})


class Lane(Watched):
    def __init__(self, maker: Maker):
        super().__init__("box-lane")
        self.maker = maker
        self.maker.beat = self.beat
        self.halt = threading.Event()
        self.fills_at = 0.0

    def silent_for(self) -> float:
        return 0.0 if self.maker.child else super().silent_for()

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = claim(conn)
        if not row:
            return False
        try:
            self.work(conn, row["sha256"])
        except pages_lane.Later as exc:
            conn.rollback()
            put_off(conn, row["sha256"], str(exc))
        except paper_index.Unreadable as trouble:
            conn.rollback()
            put_off(conn, row["sha256"], f"{noted_files.UNKNOWN}: {trouble}")
        except Exception as exc:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            try_later(conn, row, f"{type(exc).__name__}: {exc}")
        finally:
            shutil.rmtree(self.maker.folder / BOOKS, ignore_errors=True)
            self.beat()
        return True

    def stays(self, conn: sqlite3.Connection, sha256: str, holders: list[sqlite3.Row]) -> bool:
        if not noted_files.is_noted(conn, sha256) and not any(doubles.has_reader(conn, held) for held in holders):
            return False
        settle(conn, sha256, "whole", "a reader has it, it has notes, or it is on the tablet")
        conn.commit()
        return True

    def work(self, conn: sqlite3.Connection, sha256: str) -> None:
        holders, started = conn.execute(HOLDERS, (sha256,)).fetchall(), time.monotonic()
        if self.stays(conn, sha256, holders):
            return
        first, folder = holders[0], self.maker.folder / BOOKS
        source = cut_lane.place_of(first["storage_key"])
        if cut_lane.digest(source) != sha256:
            raise cut_lane.Changed("the file is not the one that the library knows")
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        said = self.maker.books(source, first["extension"], folder, [first["title"], first["original_filename"]])
        if "whole" in said:
            settle(conn, sha256, "whole", said["whole"])
            conn.commit()
            return
        if self.stays(conn, sha256, holders):
            return
        keep_original(self.maker.folder, source, sha256, first["extension"])
        books = said["books"]
        for held in holders:
            stored = [store(conn, held, folder / book["file"], book["title"], number, len(books)) for number, book in enumerate(books, 1)]
            let_go(conn, held, stored)
        settle(conn, sha256, "cut", f"{len(books)} books")
        conn.commit()
        notices.tell(f"A set became {len(books)} books", [book["title"] for book in books], "The set is in the trash. Its file is kept.")
        print(f"cut a set into {len(books)} books in {time.monotonic() - started:.1f}s", flush=True)

    def interrupt(self) -> None:
        self.maker.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
            self.maker.interrupt()
            conn.close()

    def serve(self, conn: sqlite3.Connection) -> None:
        while not self.halt.is_set():
            self.beat()
            try:
                if time.monotonic() >= self.fills_at:
                    self.fills_at = time.monotonic() + FILL_SECONDS
                    fill(conn)
                if self.step(conn):
                    continue
            except Exception:
                sys.stderr.write(traceback.format_exc())
                conn.rollback()
            self.halt.wait(1)


def make_lane() -> Lane:
    conn = server.db()
    try:
        recover(conn)
    finally:
        conn.close()
    return Lane(Maker(server.DATA_DIR))
