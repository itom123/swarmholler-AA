from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from array import array
from pathlib import Path

import server  # isort: skip
import beta
import book_text
import box_lane
import catalogue
import cut_lane
import doubles
import full_text
import noted_files
import notices
import ocr_engine
import paper_index
import traffic
import vault
from imprint import imprint
from remarkable import Reader
from watchdog import Watched

FOLDER = "text-marks"
REASON = "excerpt of a book in the library"
RECIPE = "recipe 2: "
MAX_ATTEMPTS = 3
RETRY_SECONDS = 300
AGAIN_SECONDS = 3600
FILL_SECONDS = 30
NOTICE_SECONDS = 600
LEAST_MARKS = 4
LEAST_SHARED = 3
LEAST_SHARE = 0.12
LONGER = 1.2
MOST_PART = 0.6
FRAGMENT = 0.3
INSIDE = 0.8
SAME_PAGES = 0.7
SAME_PAGES_OF_THE_NAME = 0.5
INSIDE_ITS_SOURCE = 0.6
MOST_TESTED = 6
MOST_LEAF, MOST_LEAF_WORDS, LEAST_WHOLE = 2, 120, 40
LEAVES = (
    "SELECT i.*, f.sha256, f.extension, f.storage_key, f.page_count FROM items i JOIN item_files f ON f.item_id=i.id JOIN text_marks t ON t.sha256=f.sha256 "
    "WHERE i.owner_id=? AND i.kind='book' AND f.extension='pdf' AND t.status='done' AND t.pages BETWEEN 1 AND ? AND t.words<=?"
)
WHOLES = "SELECT i.*, f.sha256 FROM items i JOIN item_files f ON f.item_id=i.id JOIN text_marks t ON t.sha256=f.sha256 WHERE i.owner_id=? AND i.kind='book' AND i.id<>? AND t.status='done' AND t.pages>=?"
CATALOGUED = re.compile(r"(?i)cataloging[- ]in[- ]publication|cataloguing[- ]in[- ]publication|图书在版编目|圖書在版編目")
OF_ITEM = "SELECT i.*, f.sha256, f.extension, f.storage_key, f.page_count FROM items i JOIN item_files f ON f.item_id=i.id"
IS_READY = (
    f"i.deleted_at IS NULL AND {cut_lane.SETTLED} "
    "AND NOT EXISTS (SELECT 1 FROM remarkable_documents r WHERE r.item_id=i.id AND r.status='added')"
)


def is_on() -> bool:
    return os.environ.get("BABEL_EXCERPTS", "1") != "0" and ocr_engine.supported()


def fill(conn: sqlite3.Connection) -> None:
    now = server.now_iso()
    has_text = "AND EXISTS (SELECT 1 FROM full_texts t WHERE t.made=f.sha256 OR t.sha256=f.sha256 AND t.status IN ('has_text','failed'))" if full_text.is_on() else ""
    is_no_set = "AND EXISTS (SELECT 1 FROM box_sets b WHERE b.sha256=f.sha256 AND b.status IN ('whole','cut','failed'))" if box_lane.is_on() else ""
    conn.execute(
        "INSERT OR IGNORE INTO text_marks(sha256,available_at,created_at) SELECT f.sha256, ?, ? FROM item_files f JOIN items i ON i.id=f.item_id "
        f"WHERE f.extension IN ('pdf','epub') AND {IS_READY} AND (f.extension='epub' OR 1=1 {has_text}) {is_no_set} GROUP BY f.sha256", (now, now))
    conn.commit()


def try_again(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE text_marks SET status='queued', attempts=0, available_at=? WHERE status='failed' AND substr(COALESCE(reason,''),1,?)<>?", (server.now_iso(), len(RECIPE), RECIPE))
    conn.commit()


def file_of(data: Path, sha256: str) -> Path:
    return data / FOLDER / f"{sha256}.bin"


def read_marks(data: Path, sha256: str) -> array:
    marks = array("I")
    with contextlib.suppress(OSError):
        marks.frombytes(file_of(data, sha256).read_bytes())
    return marks


def settle(conn: sqlite3.Connection, sha256: str, status: str, words: int = 0, pages: int = 0, reason: str | None = None) -> None:
    conn.execute("UPDATE text_marks SET status=?, words=?, pages=?, reason=?, finished_at=? WHERE sha256=?", (status, words, pages, reason and reason[:300], server.now_iso(), sha256))
    conn.commit()


def item_with(conn: sqlite3.Connection, sha256: str, owner: int) -> list[sqlite3.Row]:
    return conn.execute(f"{OF_ITEM} WHERE f.sha256=? AND (i.owner_id=? OR i.visibility='public') AND {IS_READY}", (sha256, owner)).fetchall()


def was_moved(conn: sqlite3.Connection, item_id: str) -> bool:
    rows = conn.execute("SELECT detail_json FROM audit_log WHERE action='item.delete' AND target_id=?", (item_id,))
    return any(json.loads(row["detail_json"] or "{}").get("reason") == REASON for row in rows)


def names(item: sqlite3.Row) -> dict:
    return {"title": item["title"], "subtitle": item["subtitle"], "authors": json.loads(item["authors"] or "[]"), "year": item["year"], "publisher": item["publisher"]}


def is_own_publication(part: sqlite3.Row, whole: sqlite3.Row, said: dict) -> bool:
    front = said["front"]
    text, theirs = imprint(front), imprint(said["front_of_the_whole"])
    known = {isbn[-10:-1] for isbn in [*catalogue.printed_isbns(theirs), re.sub(r"[^\dX]", "", str(whole["isbn"] or ""))] if isbn}
    if any(isbn[-10:-1] not in known for isbn in catalogue.printed_isbns(text)):
        return True
    if CATALOGUED.search(text) and not CATALOGUED.search(theirs) or doubles.PREPRINT.search(" ".join(front[:2])) or part["doi"]:
        return True
    is_fragment = said["pages"] <= FRAGMENT * said["pages_of_the_whole"] and catalogue.same_work(names(part), names(whole))
    return not is_fragment and bool(part["publisher"] and whole["publisher"]) and not catalogue.same_house(part["publisher"], whole["publisher"])


def names_its_source(part: sqlite3.Row, whole: sqlite3.Row) -> bool:
    return bool(part["journal_name"]) and catalogue.same_title({"title": part["journal_name"]}, names(whole))


def is_excerpt(part: sqlite3.Row, whole: sqlite3.Row, said: dict) -> bool:
    if whole["extension"] != "pdf" or not said["pages"] or said["pages"] > MOST_PART * said["pages_of_the_whole"]:
        return False
    if names_its_source(part, whole) and "excerpt" in json.loads(part["keywords"] or "[]") and said["inside"] >= INSIDE_ITS_SOURCE:
        return True
    least = SAME_PAGES_OF_THE_NAME if catalogue.same_work(names(part), names(whole)) else SAME_PAGES
    return said["inside"] >= INSIDE and said["same"] >= least


def move_to_trash(conn: sqlite3.Connection, part: sqlite3.Row, whole: sqlite3.Row) -> bool:
    now = server.now_iso()
    with vault.writing(conn):
        moved = conn.execute(
            "UPDATE items SET deleted_at=?, deleted_by=owner_id, visibility='private', purge_after=?, updated_at=? WHERE id=? AND deleted_at IS NULL", (now, server.purge_moment(conn), now, part["id"])).rowcount
        if moved:
            server.audit(conn, None, "item.delete", "item", part["id"], {"reason": REASON, "kept": whole["id"], "was": part["visibility"]})
    return bool(moved)


class Lane(Watched):
    def __init__(self, reader: Reader):
        super().__init__("excerpt-lane")
        self.reader = reader
        self.data = reader.data
        self.halt = threading.Event()
        self.known: dict[str, tuple[int, array]] = {}
        self.fills_at = 0.0
        self.moved: list[str] = []
        self.doubled: list[str] = []
        self.tells_at = 0.0

    def silent_for(self) -> float:
        return 0.0 if self.reader.child else super().silent_for()

    def load(self, conn: sqlite3.Connection) -> None:
        rows = {row["sha256"]: row["words"] for row in conn.execute("SELECT sha256, words FROM text_marks WHERE status='done' AND EXISTS (SELECT 1 FROM item_files f WHERE f.sha256=text_marks.sha256)")}
        for sha256 in self.known.keys() - rows.keys():
            del self.known[sha256]
        for sha256 in rows.keys() - self.known.keys():
            self.known[sha256] = rows[sha256], read_marks(self.data, sha256)

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT t.* FROM text_marks t WHERE t.status='queued' AND t.available_at<=? AND EXISTS (SELECT 1 FROM item_files f JOIN items i ON i.id=f.item_id WHERE f.sha256=t.sha256 AND i.deleted_at IS NULL) "
            f"ORDER BY {traffic.WANTED_FIRST.format('t.sha256')}, t.created_at, t.sha256 LIMIT 1", (server.now_iso(),)).fetchone()
        if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"])):
            return False
        sha256 = row["sha256"]
        try:
            said = self.reader.ask("marks", full_text.place_of(conn, sha256))
            target = file_of(self.data, sha256)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(array("I", said["marks"]).tobytes())
            settle(conn, sha256, "done", said["words"], said["pages"])
            self.compare(conn, sha256)
        except paper_index.Unreadable as trouble:
            conn.rollback()
            conn.execute("UPDATE text_marks SET status='queued', reason=?, available_at=? WHERE sha256=?", (f"{noted_files.UNKNOWN}: {trouble}", server.iso_after(seconds=AGAIN_SECONDS), sha256))
            conn.commit()
        except (ValueError, OSError, subprocess.SubprocessError, RuntimeError) as problem:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            if row["attempts"] + 1 >= MAX_ATTEMPTS:
                settle(conn, sha256, "failed", reason=f"{RECIPE}{type(problem).__name__}: {problem}")
            else:
                conn.execute("UPDATE text_marks SET status='queued', attempts=attempts+1, available_at=? WHERE sha256=?", (server.iso_after(seconds=RETRY_SECONDS), sha256))
                conn.commit()
        return True

    def pairs(self, sha256: str) -> list[tuple[str, str]]:
        words, marks = self.known.get(sha256, (0, array("I")))
        ours, found = set(marks), []
        for other, (count, theirs) in self.known.items():
            if other == sha256 or not (words * LONGER <= count or count * LONGER <= words):
                continue
            shared, small = len(ours.intersection(theirs)), min(len(marks), len(theirs))
            if small >= LEAST_MARKS and shared >= LEAST_SHARED and shared >= LEAST_SHARE * small:
                found.append((shared / small, *((sha256, other) if words < count else (other, sha256))))
        return [(part, whole) for _, part, whole in sorted(found, reverse=True)]

    def has_drawings(self, item: sqlite3.Row) -> bool:
        return self.reader.ask("drawn", cut_lane.place_of(item["storage_key"]))["drawn"] > 0

    def leave_one(self, conn: sqlite3.Connection, sha256: str, owner: int) -> None:
        words, ours = self.known.get(sha256, (0, array("I")))
        near = [(doubles.closeness(ours, theirs), other) for other, (_, theirs) in self.known.items() if other != sha256]
        for share, other in sorted((one for one in near if one[0] >= doubles.NEAR), reverse=True)[:MOST_TESTED]:
            self.beat()
            mine, theirs = ([item for item in item_with(conn, one, owner) if item["owner_id"] == owner] for one in (sha256, other))
            if not mine or not theirs or mine[0]["extension"] != theirs[0]["extension"]:
                continue
            said = self.reader.ask("same", cut_lane.place_of(mine[0]["storage_key"]), [str(cut_lane.place_of(theirs[0]["storage_key"]))])
            pair = doubles.is_same_text(share, said) and not doubles.is_variation(mine[0], theirs[0], said) and doubles.choose(conn, mine[0], theirs[0], (words, self.known[other][0]), self.has_drawings)
            if pair and doubles.merge(conn, *pair):
                print("a second copy of a book in the library went to the trash", flush=True)
                self.tells_at = self.tells_at if self.moved or self.doubled else time.monotonic() + NOTICE_SECONDS
                self.doubled.append(pair[0]["title"])

    def leave_no_leaf(self, conn: sqlite3.Connection) -> None:
        owner = beta.owner_id(conn)
        for leaf in conn.execute(f"{LEAVES} AND {IS_READY}", (owner, MOST_LEAF, MOST_LEAF_WORDS)).fetchall() if owner else ():
            if leaf["isbn"] or leaf["doi"] or was_moved(conn, leaf["id"]):
                continue
            wholes = [whole for whole in conn.execute(f"{WHOLES} AND {IS_READY}", (owner, leaf["id"], LEAST_WHOLE)) if not doubles.is_closed(whole) and json.loads(leaf["authors"] or "[]") and catalogue.same_work(names(leaf), names(whole))]
            if wholes and not doubles.has_reader(conn, leaf) and move_to_trash(conn, leaf, wholes[0]):
                print("a loose page of a book in the library went to the trash", flush=True)
                self.tells_at = self.tells_at if self.moved or self.doubled else time.monotonic() + NOTICE_SECONDS
                self.moved.append(leaf["title"])

    def compare(self, conn: sqlite3.Connection, sha256: str) -> None:
        self.load(conn)
        owner = beta.owner_id(conn)
        if not owner:
            return
        self.leave_one(conn, sha256, owner)
        tested = 0
        for part_file, whole_file in self.pairs(sha256):
            self.beat()
            parts = [item for item in item_with(conn, part_file, owner) if item["owner_id"] == owner and not was_moved(conn, item["id"]) and not doubles.has_reader(conn, item)]
            wholes = [item for item in item_with(conn, whole_file, owner) if item["kind"] == "book" and json.loads(item["extra"] or "{}").get("route") != "wifi"]
            if not parts or not wholes or tested >= MOST_TESTED:
                continue
            tested += 1
            places = [cut_lane.place_of(item["storage_key"]) for item in (parts[0], wholes[0])]
            said = self.reader.ask("same", places[0], [str(places[1])])
            for part in parts:
                if is_excerpt(part, wholes[0], said) and not is_own_publication(part, wholes[0], said) and move_to_trash(conn, part, wholes[0]):
                    print("an excerpt of a book in the library went to the trash", flush=True)
                    self.tells_at = self.tells_at if self.moved or self.doubled else time.monotonic() + NOTICE_SECONDS
                    self.moved.append(part["title"])

    def tell(self) -> None:
        if time.monotonic() < self.tells_at:
            return
        for heading, titles in (("Moved to the trash: you have the whole book", self.moved), ("Second copies moved to the trash", self.doubled)):
            if titles:
                notices.tell(heading, titles, "You can restore each one from the trash. It then stays.")
        self.moved, self.doubled = [], []

    def interrupt(self) -> None:
        self.reader.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            while not self.halt.is_set():
                self.beat()
                try:
                    self.tell()
                    if time.monotonic() >= self.fills_at:
                        self.fills_at = time.monotonic() + FILL_SECONDS
                        fill(conn)
                        with contextlib.suppress(paper_index.Unreadable):
                            self.leave_no_leaf(conn)
                    if self.step(conn):
                        continue
                except Exception:
                    sys.stderr.write(traceback.format_exc())
                    conn.rollback()
                self.halt.wait(2)
        finally:
            self.reader.interrupt()
            conn.close()


def make_lane() -> Lane:
    conn = server.db()
    try:
        try_again(conn)
    finally:
        conn.close()
    return Lane(Reader(server.DATA_DIR))
