from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from difflib import SequenceMatcher
from pathlib import Path

import server  # isort: skip
import catalogue
import cover_find
import cover_lane
import covers
import full_text
import ocr_engine
import traffic
from pages_lane import Later
from remarkable import Reader
from watchdog import Watched

FOLDER = "cover-search"
RECIPE = 2
MAX_ATTEMPTS = 3
RETRY_SECONDS = 600
AWAY_SECONDS = 900
WORDS_ON_COVER = 0.6
LIKE_WORD = 0.8
LEAST_NAME = 4
LEAST_PAGES = 20
STAND_IN = re.compile(r"(?i)cover\s+coming\s+soon|not\s+the\s+actual\s+(?:book\s+)?cover|(?:image|cover|picture)\s+(?:is\s+)?(?:not|un)\s*available|no\s+(?:image|cover|picture)\b")
EDITION_NAMED = re.compile(r"(?i)\b(second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d{1,2}(?:nd|rd|th)|revised|expanded|enlarged|updated|anniversary|centenary)\b(?=(?:\W+\w+){0,3}?\W+edition\b)")
WAITS_FOR_TEXT = "EXISTS (SELECT 1 FROM full_texts t WHERE t.sha256=f.sha256 AND t.status IN ('queued','scan','read'))"
ASKED = "i.title||'|'||COALESCE(i.authors,'')||'|'||COALESCE(i.isbn,'')||'|'||COALESCE(i.year,'')||'|'||COALESCE(i.publisher,'')"
OUTDATED = f"s.asked<>'{RECIPE}|'||{ASKED}"
BARE = (
    "SELECT i.*, f.sha256, f.extension, f.storage_key, s.status AS search, s.asked, s.attempts AS tries, s.source, s.is_agreed, s.is_named, s.said FROM items i JOIN item_files f ON f.item_id=i.id JOIN covers c ON c.sha256=f.sha256 "
    f"LEFT JOIN cover_searches s ON s.item_id=i.id WHERE i.deleted_at IS NULL AND i.kind='book' AND i.metadata_state NOT IN ('queued','enriching') AND (c.status='none' OR substr(COALESCE(c.reason,''),1,7)='found: ' AND c.status='made' AND ({OUTDATED} OR s.status IN ('queued','read')))"
)


def is_on() -> bool:
    return covers.is_on() and ocr_engine.supported() and os.environ.get("BABEL_COVER_SEARCH", "1") != "0" and os.environ.get("BABEL_CATALOGUES_ENABLED", "1") != "0"


def asked_for(item: sqlite3.Row) -> str:
    return "|".join([str(RECIPE), *(str(item[name] or "") for name in ("title", "authors", "isbn", "year", "publisher"))])


def picture_of(data: Path, item_id: str) -> Path:
    return data / FOLDER / f"{item_id}.picture"


def next_item(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        f"{BARE} AND (s.status IN ('found','read') AND NOT {OUTDATED} OR (s.item_id IS NULL OR {OUTDATED} OR s.status='queued' AND s.available_at<=?) AND (i.isbn IS NOT NULL OR NOT {WAITS_FOR_TEXT})) "
        "ORDER BY s.status IS NOT 'found', s.status IS NOT 'read', i.created_at DESC, i.id LIMIT 1", (server.now_iso(),)).fetchone()


def take_down(conn: sqlite3.Connection, data: Path, item: sqlite3.Row) -> None:
    taken = conn.execute("UPDATE covers SET status='none', width=NULL, height=NULL, tint=NULL, reason='the cover from outside is not sure' WHERE sha256=? AND substr(COALESCE(reason,''),1,?)=?", (item["sha256"], len(covers.FOUND), covers.FOUND)).rowcount
    conn.commit()
    if taken:
        covers.remove(data, item["sha256"])


def note(conn: sqlite3.Connection, item: sqlite3.Row, status: str, reason: str | None = None, source: str | None = None, wait: float = 0.0, attempts: int = 0, is_agreed: bool | None = None, is_named: bool | None = None) -> None:
    now = server.now_iso()
    conn.execute(
        "INSERT INTO cover_searches(item_id,status,asked,source,reason,attempts,available_at,created_at,finished_at,is_agreed,is_named) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?8,COALESCE(?9,0),COALESCE(?10,0)) "
        "ON CONFLICT(item_id) DO UPDATE SET status=?2, asked=?3, source=COALESCE(?4,source), reason=?5, attempts=?6, available_at=?7, finished_at=?8, is_agreed=COALESCE(?9,is_agreed), is_named=COALESCE(?10,is_named)",
        (item["id"], status, asked_for(item), source, reason and reason[:300], attempts, server.iso_after(seconds=wait), now, is_agreed, is_named))
    conn.commit()


def is_read(word: str, said: str) -> bool:
    seen = catalogue.folded(said)
    if word in seen.split() or len(word) >= 4 and word in seen.replace(" ", ""):
        return True
    return len(word) >= 6 and any(SequenceMatcher(None, word, one).ratio() >= LIKE_WORD for one in seen.split() if abs(len(one) - len(word)) <= 2)


def shows_title(title: str, said: str) -> bool:
    wanted = cover_find.title_words(title.split(":")[0]) or cover_find.title_words(title)
    return bool(wanted) and sum(is_read(word, said) for word in wanted) >= WORDS_ON_COVER * len(wanted)


def shows_author(authors: list[str], said: str) -> bool:
    return any(len(name) >= LEAST_NAME and is_read(name, said) for name in catalogue.surnames(authors))


def shows_volume(title: str, said: str) -> bool:
    ours, theirs = catalogue.volumes(title), catalogue.named_volumes(said)
    return not ours or not theirs or bool(ours & theirs)


def named_editions(said: str) -> set[str]:
    return {name.lower() for name in EDITION_NAMED.findall(said)}


class Words:
    def __init__(self, other=None, data: Path | None = None):
        self.other = other
        self.data = data or server.DATA_DIR

    def step(self, conn: sqlite3.Connection, engine) -> bool:
        row = conn.execute("SELECT s.item_id FROM cover_searches s JOIN items i ON i.id=s.item_id WHERE s.status='unread' AND s.available_at<=? AND i.deleted_at IS NULL LIMIT 1", (server.now_iso(),)).fetchone()
        if not row or not traffic.may_begin(traffic.GROWS, is_heavy=True):
            return bool(self.other and self.other.step(conn, engine))
        try:
            engine.start()
            said = engine.read_page(picture_of(self.data, row["item_id"]).read_bytes())
            engine.last_used = time.monotonic()
        except ocr_engine.Unavailable:
            conn.execute("UPDATE cover_searches SET available_at=? WHERE item_id=?", (server.iso_after(seconds=AWAY_SECONDS), row["item_id"]))
            conn.commit()
            return bool(self.other and self.other.step(conn, engine))
        except Exception:
            sys.stderr.write(traceback.format_exc())
            engine.stop()
            said = ""
        conn.execute("UPDATE cover_searches SET status='read', said=? WHERE item_id=? AND status='unread'", (said[:3000], row["item_id"]))
        conn.commit()
        return True


class Lane(Watched):
    def __init__(self, maker: cover_lane.Maker, reader: Reader):
        super().__init__("cover-search")
        self.maker, self.reader, self.data = maker, reader, maker.data
        self.maker.beat = self.beat
        self.halt = threading.Event()

    def silent_for(self) -> float:
        return 0.0 if self.reader.child else super().silent_for()

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection) -> bool:
        item = next_item(conn)
        if not item or not traffic.may_begin(traffic.rank_of(conn, item["sha256"], traffic.GROWS)):
            return False
        try:
            if item["search"] == "found" and picture_of(self.data, item["id"]).is_file() and item["asked"] == asked_for(item):
                self.hang(conn, item)
            elif item["search"] == "read" and item["asked"] == asked_for(item):
                self.judge(conn, item)
            else:
                self.look(conn, item)
            if self.is_refused(conn, item):
                take_down(conn, self.data, item)
        except (Later, catalogue.Unreachable) as reason:
            note(conn, item, "queued", str(reason), wait=AWAY_SECONDS, attempts=item["tries"] or 0)
        except Exception as problem:
            conn.rollback()
            sys.stderr.write(traceback.format_exc())
            tries = (item["tries"] or 0) + 1
            note(conn, item, "queued" if tries < MAX_ATTEMPTS else "none", f"{type(problem).__name__}: {problem}", wait=RETRY_SECONDS, attempts=tries)
        return True

    def is_refused(self, conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
        return conn.execute("SELECT status FROM cover_searches WHERE item_id=?", (item["id"],)).fetchone()["status"] == "none"

    def read(self, item: sqlite3.Row) -> dict:
        if item["extension"] not in ("pdf", "epub"):
            return {}
        try:
            return self.reader.ask("read", Path(server._long_path(server.resolve_storage_path(item["storage_key"]))))
        except (ValueError, OSError, subprocess.SubprocessError):
            return {}

    def look(self, conn: sqlite3.Connection, item: sqlite3.Row) -> None:
        known = {"title": item["title"], "subtitle": item["subtitle"], "authors": json.loads(item["authors"] or "[]"), "isbn": item["isbn"], "year": item["year"], "publisher": item["publisher"]}
        said = self.read(item)
        if item["extension"] == "pdf" and 0 < said.get("pages", 0) < LEAST_PAGES:
            note(conn, item, "none", "the file is too short for a book")
            return
        editions = cover_find.editions(known, said.get("front", []))
        if not editions:
            note(conn, item, "none", "the edition is not known")
            return
        folder = self.data / FOLDER / "work"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        listed = []
        for edition in editions:
            self.beat()
            for picture in cover_find.pictures_of(edition):
                name = f"{len(listed)}.picture"
                (folder / name).write_bytes(picture.data)
                listed.append({"name": name, "source": picture.source, "isbn": picture.isbn, "is_named": edition.is_named})
        if not listed:
            note(conn, item, "none", "no source has a picture")
            return
        (folder / "list.json").write_text(json.dumps(listed), encoding="utf-8")
        said = self.maker.run(cover_lane.MAKE_SECONDS, str(folder), "pictures", "")
        chosen = said.get("sure") or said.get("alone")
        if not chosen:
            note(conn, item, "none", said.get("none"))
            return
        one = next(one for one in listed if one["name"] == chosen)
        os.replace(folder / chosen, picture_of(self.data, item["id"]))
        note(conn, item, "unread", source=f"{one['source']} {one['isbn']}".strip(), is_agreed="sure" in said and one["is_named"], is_named=one["is_named"])

    def judge(self, conn: sqlite3.Connection, item: sqlite3.Row) -> None:
        said = item["said"] or ""
        is_real = not STAND_IN.search(" ".join(said.split()))
        wrong = self.is_wrong_version(item, said) if is_real else None
        if wrong:
            picture_of(self.data, item["id"]).unlink(missing_ok=True)
            note(conn, item, "none", wrong)
        elif is_real and (item["is_agreed"] or shows_title(item["title"], said) or item["is_named"] and shows_author(json.loads(item["authors"] or "[]"), said)):
            note(conn, item, "found")
            self.hang(conn, item)
        else:
            picture_of(self.data, item["id"]).unlink(missing_ok=True)
            note(conn, item, "none", "the picture does not show the title" if is_real else "the picture is a stand-in")

    def is_wrong_version(self, item: sqlite3.Row, said: str) -> str | None:
        if not shows_volume(catalogue.full_title(dict(item)), said):
            return "the picture shows another volume"
        named = named_editions(said)
        if not named:
            return None
        front = "\n".join(self.read(item).get("front", []))
        printed = {cover_find.isbn13(isbn) for isbn in catalogue.printed_isbns(front)}
        is_ours = (item["source"] or "").split(" ")[-1] in printed or named <= named_editions(front)
        return None if is_ours else "the picture shows another edition"

    def hang(self, conn: sqlite3.Connection, item: sqlite3.Row) -> None:
        sha256 = item["sha256"]
        if not cover_lane.make(conn, self.maker, sha256, picture_of(self.data, item["id"]), "picture", f"{covers.FOUND}{item['source'] or ''}"):
            picture_of(self.data, item["id"]).unlink(missing_ok=True)
            note(conn, item, "none", "the picture is not a cover")

    def interrupt(self) -> None:
        self.maker.interrupt()
        self.reader.interrupt()

    def sweep(self, conn: sqlite3.Connection) -> None:
        known = {row["item_id"] for row in conn.execute("SELECT item_id FROM cover_searches")}
        for path in (self.data / FOLDER).glob("*.picture"):
            if path.stem not in known:
                path.unlink(missing_ok=True)

    def run(self) -> None:
        conn = server.db()
        try:
            self.sweep(conn)
            while not self.halt.is_set():
                self.beat()
                try:
                    if self.step(conn):
                        continue
                except Exception:
                    sys.stderr.write(traceback.format_exc())
                    conn.rollback()
                self.halt.wait(5)
        finally:
            self.interrupt()
            conn.close()


class Maker(cover_lane.Maker):
    kept_in = FOLDER


def make_lane() -> Lane:
    (server.DATA_DIR / FOLDER).mkdir(parents=True, exist_ok=True)
    return Lane(Maker(server.DATA_DIR), Reader(server.DATA_DIR))
