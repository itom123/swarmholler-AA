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
import editions
import noted_files
import ocr_engine
import paper_index
import traffic
import vault
from watchdog import Watched

CUTTER = server.ROOT / "page_cut.py"
KEPT = "uncut-originals"
WORK = ".cutting"
REASON = "two-page sheets cut into single pages"
NOTED = "two-page sheets stay: the file has notes or is on the tablet"
MAX_ATTEMPTS = 3
RETRY_SECONDS = 300
AGAIN_SECONDS = 3600
CUT_SECONDS = 1800
FILL_SECONDS = 5
FREE_DISK_BYTES = 4 * 1024 ** 3
RIGHT_TO_LEFT = ("ar", "fa", "he", "ja", "ur", "yi")
SETTLED = "i.metadata_state NOT IN ('queued', 'enriching')"
IS_KNOWN = "(EXISTS (SELECT 1 FROM page_cuts c WHERE c.sha256=f.sha256) OR EXISTS (SELECT 1 FROM page_cuts c WHERE c.made=f.sha256))"
HOLDERS = "SELECT f.*, i.language, i.extra FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=? AND i.deleted_at IS NULL"


class Changed(Exception):
    pass


def is_on() -> bool:
    return os.environ.get("BABEL_PAGE_CUT", "1") != "0" and ocr_engine.supported()


def fill(conn: sqlite3.Connection) -> None:
    now = server.now_iso()
    conn.execute(
        "INSERT OR IGNORE INTO page_cuts(sha256,available_at,created_at) "
        "SELECT f.sha256, ?, ? FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.extension='pdf' AND i.deleted_at IS NULL "
        f"AND NOT {IS_KNOWN} GROUP BY f.sha256", (now, now))
    conn.commit()


def claim(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT c.sha256, c.attempts FROM page_cuts c WHERE c.status='queued' AND c.available_at<=? "
        "AND EXISTS (SELECT 1 FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=c.sha256 AND f.extension='pdf' AND i.deleted_at IS NULL) "
        f"AND NOT EXISTS (SELECT 1 FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=c.sha256 AND NOT ({SETTLED})) "
        "AND NOT EXISTS (SELECT 1 FROM item_files f JOIN remarkable_documents r ON r.item_id=f.item_id WHERE f.sha256=c.sha256 AND r.status='added') "
        f"ORDER BY {traffic.WANTED_FIRST.format('c.sha256')}, c.created_at LIMIT 1", (server.now_iso(),)).fetchone()
    if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"]), is_heavy=True, is_alone=row["attempts"] > 0):
        return None
    conn.execute("UPDATE page_cuts SET status='running', attempts=attempts+1 WHERE sha256=?", (row["sha256"],))
    conn.commit()
    return conn.execute("SELECT * FROM page_cuts WHERE sha256=?", (row["sha256"],)).fetchone()


def settle(conn: sqlite3.Connection, sha256: str, status: str, reason: str | None = None, made: str | None = None) -> None:
    conn.execute("UPDATE page_cuts SET status=?, reason=?, made=?, finished_at=? WHERE sha256=?", (status, reason and reason[:300], made, server.now_iso(), sha256))


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
    if row["attempts"] >= MAX_ATTEMPTS:
        settle(conn, row["sha256"], "failed", reason)
    else:
        conn.execute("UPDATE page_cuts SET status='queued', reason=?, available_at=? WHERE sha256=?", (reason[:300], server.iso_after(seconds=RETRY_SECONDS * row["attempts"]), row["sha256"]))
    conn.commit()


def put_off(conn: sqlite3.Connection, sha256: str, reason: str) -> None:
    conn.execute("UPDATE page_cuts SET status='queued', attempts=0, reason=?, available_at=? WHERE sha256=?", (reason[:300], server.iso_after(seconds=AGAIN_SECONDS), sha256))
    conn.commit()


def recover(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM page_cuts c WHERE status='running' AND NOT EXISTS (SELECT 1 FROM item_files f WHERE f.sha256=c.sha256 AND f.extension<>'pdf')").fetchall():
        try_later(conn, row, "the work was broken off")


def place_of(storage_key: str) -> Path:
    return Path(server._long_path(server.resolve_storage_path(storage_key)))


def kept_copy(data: Path, sha256: str) -> Path:
    return data / KEPT / f"{sha256}.pdf"


def digest(path: Path) -> str:
    return ocr_engine.digest(path)


def keep_original(data: Path, source: Path, sha256: str) -> None:
    kept = kept_copy(data, sha256)
    if kept.is_file() and digest(kept) == sha256:
        return
    kept.parent.mkdir(parents=True, exist_ok=True)
    part = kept.with_suffix(".part")
    shutil.copyfile(source, part)
    if digest(part) != sha256:
        part.unlink()
        raise Changed("the original could not be kept")
    os.replace(part, kept)


def exchange(conn: sqlite3.Connection, data: Path, held: sqlite3.Row, made: Path, made_sha256: str, pages: int, reason: str = REASON, replaced: dict | None = None) -> None:
    place, now = place_of(held["storage_key"]), server.now_iso()
    fresh = place.with_name(place.name + ".incoming")
    shutil.copyfile(made, fresh)
    try:
        if digest(fresh) != made_sha256 or digest(place) != held["sha256"]:
            raise Changed("the file changed during the work")
        with vault.writing(conn):
            editions.make_room_for(server, conn, held["item_id"], made, made_sha256)
            size = made.stat().st_size
            changed = conn.execute(
                "UPDATE item_files SET size_bytes=?, sha256=?, page_count=? WHERE item_id=? AND sha256=?",
                (size, made_sha256, pages, held["item_id"], held["sha256"])).rowcount
            if changed != 1:
                raise Changed("the item has another file now")
            conn.execute("UPDATE reading_room_assets SET bytes=?, sha256=?, updated_at=? WHERE item_id=?", (size, made_sha256, now, held["item_id"]))
            extra = {name: value for name, value in json.loads(held["extra"] or "{}").items() if name != backlog.EXPORT_MARKS}
            extra["replaced_file"] = replaced or {
                "kept_as": f"{KEPT}/{held['sha256']}.pdf", "size_bytes": held["size_bytes"], "page_count": held["page_count"],
                "sha256": held["sha256"], "reason": reason, "replaced_at": now,
            }
            conn.execute("UPDATE items SET extra=?, updated_at=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), now, held["item_id"]))
            server.audit(conn, None, "database.write", "item", held["item_id"], {"reason": reason, "old_sha256": held["sha256"], "new_sha256": made_sha256})
            os.replace(fresh, place)
    finally:
        fresh.unlink(missing_ok=True)


class Cutter:
    def __init__(self, data: Path, folder: str = WORK):
        self.data = data
        self.folder = data / folder
        self.child: subprocess.Popen | None = None

    def cut(self, source: Path, target: Path) -> dict:
        return self.ask(CUTTER, str(source), str(target))

    def look(self, source: Path) -> dict:
        return self.ask(CUTTER, str(source))

    def ask(self, script: Path, *words: str) -> dict:
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True)
        if shutil.disk_usage(self.folder).free < FREE_DISK_BYTES:
            raise OSError("not enough free disk space")
        library = ocr_engine.install(self.data / "ocr") / "pdfium"
        exe = Path(sys.executable)
        console = exe.with_name("python.exe")
        environment = {**ocr_engine.bare_environment(), "PYTHONIOENCODING": "utf-8"}
        with (self.folder / "trouble.log").open("w+b") as trouble:
            child = self.child = subprocess.Popen(
                [str(console if console.is_file() else exe), "-I", "-B", str(script), str(library), *words], cwd=self.folder, env=environment,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=trouble, creationflags=ocr_engine.hidden())
            job = 0
            try:
                job = ocr_engine.end_with_this_process(child, stay_low=True) if os.name == "nt" else 0
                said, _ = child.communicate(timeout=CUT_SECONDS)
            finally:
                self.interrupt()
                child.wait(20)
                if job:
                    ocr_engine.close_job(job)
                self.child = None
            trouble.seek(0)
            tail = trouble.read()[-300:].decode("utf-8", "replace")
        if child.returncode or not said.strip():
            raise RuntimeError(f"{script.stem} stopped with {child.returncode}: {tail}")
        return json.loads(said)

    def interrupt(self) -> None:
        if child := self.child:
            with contextlib.suppress(OSError):
                child.kill()


class Lane(Watched):
    def __init__(self, cutter: Cutter):
        super().__init__("cut-lane")
        self.cutter = cutter
        self.halt = threading.Event()
        self.fills_at = 0.0

    def silent_for(self) -> float:
        return 0.0 if self.cutter.child else super().silent_for()

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = claim(conn)
        if not row:
            return False
        try:
            self.work(conn, row["sha256"])
        except paper_index.Unreadable as trouble:
            conn.rollback()
            put_off(conn, row["sha256"], f"{noted_files.UNKNOWN}: {trouble}")
        except Exception as exc:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            try_later(conn, row, f"{type(exc).__name__}: {exc}")
        finally:
            shutil.rmtree(self.cutter.folder, ignore_errors=True)
        return True

    def work(self, conn: sqlite3.Connection, sha256: str) -> None:
        holders = conn.execute(HOLDERS, (sha256,)).fetchall()
        if any((held["language"] or "").lower().split("-")[0] in RIGHT_TO_LEFT for held in holders):
            settle(conn, sha256, "whole", "the pages may run from right to left")
            conn.commit()
            return
        source, made = place_of(holders[0]["storage_key"]), self.cutter.folder / "made.pdf"
        started, is_noted = time.monotonic(), noted_files.is_noted(conn, sha256)
        answer = self.cutter.look(source) if is_noted else self.cutter.cut(source, made)
        if "whole" in answer:
            settle(conn, sha256, "whole", answer["whole"])
            if answer.get("marks"):
                for held in holders:
                    backlog.set_export_marks(conn, held["item_id"])
            conn.commit()
            return
        if is_noted or noted_files.is_noted(conn, sha256):
            settle(conn, sha256, "whole", NOTED)
            conn.commit()
            return
        keep_original(self.cutter.data, source, sha256)
        made_sha256 = digest(made)
        for held in holders:
            exchange(conn, self.cutter.data, held, made, made_sha256, answer["pages"])
        conn.execute("UPDATE page_cuts SET made=? WHERE made=?", (made_sha256, sha256))
        kept = answer["whole_sheets"]
        settle(conn, sha256, "cut", f"kept whole: {kept}" if kept else None, made_sha256)
        conn.commit()
        print(f"cut {answer['cut']} two-page sheets in {time.monotonic() - started:.1f}s", flush=True)

    def interrupt(self) -> None:
        self.cutter.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
            self.cutter.interrupt()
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
    return Lane(Cutter(server.DATA_DIR))
