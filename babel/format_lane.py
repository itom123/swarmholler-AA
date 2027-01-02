from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import server  # isort: skip
import backlog
import cut_lane
import ebook_convert
import editions
import traffic
import vault
from watchdog import Watched

FORMATS = tuple(sorted(ebook_convert.CONVERT_TO_EPUB | ebook_convert.CONVERT_TO_PDF))
KEPT = "converted-originals"
WORK = ".converting"
REASON = "made into a file for reading"
AGAIN_SECONDS = 3600
FILL_SECONDS = 5
BOOK_SECONDS = 900
FREE_DISK_BYTES = 4 * 1024 ** 3
_LISTED = ",".join(f"'{one}'" for one in FORMATS)
HOLDERS = "SELECT f.*, i.extra, i.title, i.authors, i.metadata_state FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=? AND i.deleted_at IS NULL"
WAITS_FOR_A_FORM = (
    f"EXISTS (SELECT 1 FROM item_files f LEFT JOIN page_cuts c ON c.sha256=f.sha256 WHERE f.item_id=j.item_id AND f.extension IN ({_LISTED}) "
    "AND (c.sha256 IS NULL OR c.status='running' OR c.status='queued' AND c.attempts=0 AND c.reason IS NULL))"
)


def is_on() -> bool:
    return os.environ.get("BABEL_CONVERT", "1") != "0"


def fill(conn: sqlite3.Connection) -> None:
    now = server.now_iso()
    conn.execute(
        "INSERT OR IGNORE INTO page_cuts(sha256,available_at,created_at) SELECT f.sha256, ?1, ?1 FROM item_files f JOIN items i ON i.id=f.item_id "
        f"WHERE f.extension IN ({_LISTED}) AND i.deleted_at IS NULL GROUP BY f.sha256", (now,))
    conn.commit()


def claim(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT c.sha256, c.attempts FROM page_cuts c JOIN item_files f ON f.sha256=c.sha256 JOIN items i ON i.id=f.item_id WHERE c.status='queued' AND c.available_at<=? "
        f"AND f.extension IN ({_LISTED}) AND i.deleted_at IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM item_files o JOIN items h ON h.id=o.item_id WHERE o.sha256=c.sha256 AND h.metadata_state='enriching') "
        f"ORDER BY {traffic.WANTED_FIRST.format('c.sha256')}, c.created_at LIMIT 1", (server.now_iso(),)).fetchone()
    if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
        return None
    conn.execute("UPDATE page_cuts SET status='running', attempts=attempts+1 WHERE sha256=?", (row["sha256"],))
    conn.commit()
    return conn.execute("SELECT * FROM page_cuts WHERE sha256=?", (row["sha256"],)).fetchone()


def recover(conn: sqlite3.Connection) -> None:
    rows = conn.execute(f"SELECT c.* FROM page_cuts c WHERE c.status='running' AND EXISTS (SELECT 1 FROM item_files f WHERE f.sha256=c.sha256 AND f.extension IN ({_LISTED}))").fetchall()
    for row in rows:
        cut_lane.try_later(conn, row, "the work was broken off")


def put_off(conn: sqlite3.Connection, sha256: str, reason: str) -> None:
    conn.execute("UPDATE page_cuts SET status='queued', attempts=0, reason=?, available_at=? WHERE sha256=?", (reason[:300], server.iso_after(seconds=AGAIN_SECONDS), sha256))
    conn.commit()


def keep_original(data: Path, source: Path, sha256: str, extension: str) -> str:
    name = f"{KEPT}/{sha256}.{extension}"
    kept = data / name
    if kept.is_file() and cut_lane.digest(kept) == sha256:
        return name
    kept.parent.mkdir(parents=True, exist_ok=True)
    part = kept.with_suffix(".part")
    shutil.copyfile(source, part)
    if cut_lane.digest(part) != sha256:
        part.unlink()
        raise cut_lane.Changed("the original could not be kept")
    os.replace(part, kept)
    return name


def new_place(held: sqlite3.Row, form: str, sha256: str) -> tuple[str, Path]:
    folder, _, name = held["storage_key"].rpartition("/")
    stem = name[:-len(held["extension"]) - 1] if name.lower().endswith("." + held["extension"].lower()) else name
    for fresh in (f"{stem}.{form}", f"{stem} ({sha256[:8]}).{form}"):
        key = f"{folder}/{fresh}"
        place = cut_lane.place_of(key)
        if not place.exists() or cut_lane.digest(place) == sha256:
            return key, place
    raise FileExistsError(held["storage_key"])


def exchange(conn: sqlite3.Connection, held: sqlite3.Row, made: Path, made_sha256: str, form: str, pages: int | None, kept: str) -> None:
    before, now = cut_lane.place_of(held["storage_key"]), server.now_iso()
    key, place = new_place(held, form, made_sha256)
    was_there = place.exists()
    fresh = place.with_name(place.name + ".incoming")
    try:
        if not was_there:
            shutil.copyfile(made, fresh)
            if cut_lane.digest(fresh) != made_sha256:
                raise cut_lane.Changed("the file changed during the work")
            os.replace(fresh, place)
        name = held["original_filename"]
        ending = "." + held["extension"].lower()
        name = (name[:-len(ending)] if name.lower().endswith(ending) else name) + f".{form}"
        with vault.writing(conn):
            changed = conn.execute(
                "UPDATE item_files SET storage_key=?, original_filename=?, extension=?, mime_type=?, size_bytes=?, sha256=?, page_count=? WHERE item_id=? AND sha256=?",
                (key, name, form, server.MIME_BY_EXT[form], made.stat().st_size, made_sha256, pages, held["item_id"], held["sha256"])).rowcount
            if changed != 1:
                raise cut_lane.Changed("the item has another file now")
            extra = json.loads(held["extra"] or "{}")
            extra["replaced_file"] = {
                "kept_as": kept, "extension": held["extension"], "size_bytes": held["size_bytes"], "sha256": held["sha256"], "reason": REASON, "replaced_at": now,
            }
            conn.execute("UPDATE items SET extra=?, updated_at=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), now, held["item_id"]))
            if held["metadata_state"] == "failed":
                backlog.queue(conn, held["item_id"], now)
            server.audit(conn, None, "database.write", "item", held["item_id"], {"reason": REASON, "old_sha256": held["sha256"], "new_sha256": made_sha256})
    except BaseException:
        if not was_there:
            place.unlink(missing_ok=True)
        raise
    finally:
        fresh.unlink(missing_ok=True)
    if key.startswith(server.UPLOAD_KEY_PREFIX) and before != place:
        with contextlib.suppress(OSError):
            before.unlink(missing_ok=True)


class Lane(Watched):
    def __init__(self, data: Path):
        super().__init__("format-lane")
        self.data = data
        self.folder = data / WORK
        self.halt = threading.Event()
        self.fills_at = 0.0
        self.is_at_work = False

    def silent_for(self) -> float:
        return 0.0 if self.is_at_work else super().silent_for()

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = claim(conn)
        if not row:
            return False
        self.is_at_work = True
        try:
            self.work(conn, row["sha256"])
        except ebook_convert.ConverterMissing as exc:
            conn.rollback()
            put_off(conn, row["sha256"], str(exc))
        except ebook_convert.EbookConversionError as exc:
            conn.rollback()
            cut_lane.settle(conn, row["sha256"], "failed", str(exc))
            conn.commit()
        except (OSError, subprocess.TimeoutExpired, cut_lane.Changed, sqlite3.Error) as exc:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            cut_lane.try_later(conn, row, f"{type(exc).__name__}: {exc}")
        finally:
            self.is_at_work = False
            self.beat()
            shutil.rmtree(self.folder, ignore_errors=True)
        return True

    def work(self, conn: sqlite3.Connection, sha256: str) -> None:
        holders = conn.execute(HOLDERS, (sha256,)).fetchall()
        first, started = holders[0], time.monotonic()
        extension = first["extension"].lower()
        source, form = cut_lane.place_of(first["storage_key"]), ebook_convert.becomes(extension)
        if not source.is_file():
            raise FileNotFoundError("the file is not there")
        if cut_lane.digest(source) != sha256:
            raise cut_lane.Changed("the file is not the one that the library knows")
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True)
        if shutil.disk_usage(self.folder).free < FREE_DISK_BYTES:
            raise ebook_convert.ConverterMissing("not enough free disk space")
        book = self.folder / f"book.{extension}"
        shutil.copyfile(source, book)
        made = ebook_convert.convert(book, self.folder / f"made.{form}", self.folder, timeout=BOOK_SECONDS)
        made_sha256 = cut_lane.digest(made)
        pages = editions.page_count(made, form)
        kept = keep_original(self.data, source, sha256, extension)
        for held in holders:
            exchange(conn, held, made, made_sha256, form, pages, kept)
        cut_lane.settle(conn, sha256, "cut", REASON, made_sha256)
        if form == "pdf":
            now = server.now_iso()
            conn.execute("INSERT OR IGNORE INTO page_cuts(sha256,available_at,created_at) VALUES(?,?,?)", (made_sha256, now, now))
        conn.commit()
        print(f"made a {form} from a {extension} in {time.monotonic() - started:.1f}s", flush=True)

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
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
    return Lane(server.DATA_DIR)
