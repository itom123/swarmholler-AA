from __future__ import annotations

import base64
import binascii
import gzip
import json
import re
import secrets
import sqlite3
import time
import zlib
from collections import defaultdict
from datetime import datetime

import jackets

BOOK_BYTES = 64 * 1024
MARKS_BYTES = 6 * 1024 * 1024
BODY_BYTES = BOOK_BYTES + MARKS_BYTES * 4 // 3 + 4096
FORMS = {None: "book", ".pages": "pages"}
ENDINGS = {"book": "", "pages": ".pages"}
MOST_BROWSERS = 64
KEPT = ("revision", "writes", "removed", "book", "marks", "marks_tag", "updated_at")
PLACE = ("spread", "side", "near", "placeAt")
DAMAGED = (OSError, EOFError, ValueError, TypeError, zlib.error)
NOT_KNOWN = {0}
OF_ITEMS = "reading_shelf_of_items r JOIN item_files f ON f.item_id=r.item_id JOIN items i ON i.id=r.item_id JOIN users u ON u.id=r.user_id"
LATEST_FIRST = "r.removed, r.updated_at DESC, r.item_id"
STORED = "item_files f JOIN items i ON i.id=f.item_id"
VISIBLE = "i.deleted_at IS NULL AND (i.owner_id=:user OR i.visibility='public' OR :admin)"
NAMED = (
    "SELECT sha256 FROM reading_names WHERE user_id=:user AND book_id=:name UNION "
    f"SELECT f.sha256 FROM {STORED} WHERE i.id=:name AND (i.owner_id=:user OR i.visibility='public' OR i.published_at IS NOT NULL OR :admin)"
)
OWN_FIRST = "i.owner_id<>:user, i.visibility<>'public', i.created_at, i.id"
MOST_EDITIONS = 100
READ_AS = (
    "WITH RECURSIVE line(sha256, step) AS (SELECT :read, 0 UNION SELECT e.next, step+1 FROM line JOIN file_editions e USING (sha256) WHERE step<:most) "
    f"SELECT f.sha256 FROM line JOIN reading_names n ON n.sha256=line.sha256 AND n.user_id=:user JOIN {STORED} WHERE f.sha256=line.sha256 AND {VISIBLE} ORDER BY step LIMIT 1"
)
TABLES = re.compile(r"CREATE TABLE IF NOT EXISTS reading_(?:names|shelf) \(.*?\n\);", re.S)


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


def _layout(kept: dict) -> list:
    text = kept.get("text") or {}
    return [kept.get("pages"), kept.get("turned"), kept.get("from") or 1, text.get("style"), text.get("choice") or {}]


def _writes(kept: dict) -> dict:
    return json.loads(kept.get("writes") or "{}")


def _pages(marks: bytes) -> dict:
    return dict(json.loads(gzip.decompress(marks)))


def _joined(later: dict, earlier: dict) -> dict | None:
    ours, theirs = json.loads(later["book"]), json.loads(earlier["book"])
    if _layout(ours) != _layout(theirs):
        return None
    read = max(ours, theirs, key=lambda side: side.get("placeAt") or 0)
    both = {key: value for key, value in ours.items() if key not in PLACE} | {key: read[key] for key in PLACE if key in read}
    if theirs.get("bookmarks"):
        both["bookmarks"] = sorted({*ours.get("bookmarks", []), *theirs["bookmarks"]})
    if theirs.get("flagNames"):
        both["flagNames"] = theirs["flagNames"] | ours.get("flagNames", {})
    marks, tag = ((later if later["marks"] else earlier)[name] for name in ("marks", "marks_tag"))
    if later["marks"] and earlier["marks"] and later["marks"] != earlier["marks"]:
        try:
            pages = _pages(later["marks"])
            for page, strokes in _pages(earlier["marks"]).items():
                here = pages.setdefault(page, [])
                here.extend([stroke for stroke in strokes if stroke not in here])
        except DAMAGED:
            return None
        marks, tag = gzip.compress(json.dumps(sorted(pages.items()), ensure_ascii=False, separators=(",", ":")).encode("utf-8")), secrets.token_hex(8)
        if len(marks) > MARKS_BYTES:
            return None
    known, more = _writes(later), _writes(earlier)
    writes = {by: max(known.get(by, 0), more.get(by, 0)) for by in {**more, **known}}
    writes = dict(sorted(writes.items(), key=lambda one: one[1])[-MOST_BROWSERS:])
    return {"book": json.dumps(both, ensure_ascii=False, separators=(",", ":")), "writes": json.dumps(writes), "marks": marks, "marks_tag": tag}


def _noted_pages(book: dict, marks: bytes | None) -> set[int]:
    count, first = book.get("turned") or book.get("pages") or 0, book.get("from") or 1
    try:
        marked = {int(page) for page, strokes in _pages(marks).items() if strokes} if marks else set()
    except DAMAGED:
        return NOT_KNOWN
    flagged = {2 * spread + first - 1 + side for spread in book.get("bookmarks") or [] for side in (0, 1)}
    pages = marked | {page for page in flagged if 1 <= page <= count}
    return {count + 1 - page for page in pages} if book.get("rtl") else pages


def noted(conn: sqlite3.Connection, item, sha256: str) -> dict[int, set[int]]:
    readers: dict[int, set[int]] = defaultdict(set)
    for row in conn.execute("SELECT user_id, book, marks FROM reading_shelf WHERE sha256=? AND removed=0 ORDER BY user_id", (sha256,)):
        book = json.loads(row["book"])
        if (row["marks"] or book.get("bookmarks")) and (row["user_id"] == item["owner_id"] or item["visibility"] == "public" and not item["deleted_at"]):
            readers[row["user_id"]] |= _noted_pages(book, row["marks"])
    return readers


def _join_doubles(conn: sqlite3.Connection, form: str) -> bool:
    are_joined = True
    for key in conn.execute(f"SELECT r.user_id, f.sha256, {form} FROM {OF_ITEMS} GROUP BY 1, 2, 3 HAVING COUNT(*)>1").fetchall():
        rows = conn.execute(f"SELECT r.* FROM {OF_ITEMS} WHERE r.user_id=? AND f.sha256=? AND {form}=? ORDER BY {LATEST_FIRST}", tuple(key)).fetchall()
        kept = {"writes": "{}", **dict(rows[0])}
        for row in rows[1:]:
            if not row["removed"]:
                both = _joined(kept, dict(row))
                are_joined = are_joined and both is not None
                kept |= both or {}
        kept["revision"] = max(*(row["revision"] + 1 for row in rows), _clock())
        conn.execute("UPDATE reading_shelf SET revision=?, writes=?, book=?, marks=?, marks_tag=? WHERE user_id=? AND sha256=? AND form=?", (*(kept[name] for name in ("revision", "writes", "book", "marks", "marks_tag")), *key))
    return are_joined


def move_to_files(conn: sqlite3.Connection, schema: str) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reading_shelf)")}
        if "item_id" in columns:
            conn.execute("ALTER TABLE reading_shelf RENAME TO reading_shelf_of_items")
            for table in TABLES.findall(schema):
                conn.execute(table)
            form = "r.form" if "form" in columns else "'book'"
            known = [name for name in KEPT if name in columns]
            conn.execute(f"INSERT OR IGNORE INTO reading_names(user_id,sha256,book_id) SELECT r.user_id, f.sha256, r.item_id FROM {OF_ITEMS} ORDER BY {LATEST_FIRST}")
            conn.execute(f"INSERT OR IGNORE INTO reading_shelf(user_id,sha256,form,{','.join(known)}) SELECT r.user_id, f.sha256, {form}, r.{', r.'.join(known)} FROM {OF_ITEMS} ORDER BY {LATEST_FIRST}")
            if _join_doubles(conn, form):
                conn.execute("DROP TABLE reading_shelf_of_items")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _clock() -> int:
    return time.time_ns() // 1_000_000


def _who(user, name: str | None = None) -> dict:
    return {"user": user["id"], "admin": user["role"] == "admin", "name": name}


def file_named(conn: sqlite3.Connection, user, name: str) -> sqlite3.Row | None:
    return conn.execute(
        f"SELECT f.* FROM {STORED} WHERE f.sha256 IN ({NAMED}) AND {VISIBLE} ORDER BY i.id<>:name, {OWN_FIRST} LIMIT 1",
        _who(user, name),
    ).fetchone()


def keep_name(conn: sqlite3.Connection, user_id: int, sha256: str) -> None:
    conn.execute(
        f"INSERT OR IGNORE INTO reading_names(user_id,sha256,book_id) SELECT :user, f.sha256, i.id FROM {STORED} "
        f"WHERE f.sha256=:sha256 AND (i.owner_id=:user OR i.visibility='public' AND i.deleted_at IS NULL) ORDER BY {OWN_FIRST} LIMIT 1",
        {"user": user_id, "sha256": sha256},
    )


def _file(conn: sqlite3.Connection, user, name: str, read: str | None) -> str | None:
    stored = file_named(conn, user, name)
    if read and (not stored or stored["sha256"] != read):
        stored = conn.execute(READ_AS, {**_who(user), "read": read, "most": MOST_EDITIONS}).fetchone() or stored
    return stored and stored["sha256"]


def _key(conn: sqlite3.Connection, user, name: str, read: str | None) -> tuple[int, str]:
    sha256 = _file(conn, user, name, read)
    if not sha256:
        raise Refused(404, "no_item", "This book is not in the library.")
    return user["id"], sha256


def _record(name: str, row) -> dict:
    at = int(datetime.fromisoformat(row["updated_at"]).timestamp() * 1000)
    return {"id": name + ENDINGS[row["form"]], "revision": row["revision"], "writes": json.loads(row["writes"]), "removed": bool(row["removed"]), "at": at, "book": json.loads(row["book"]), "marksTag": row["marks_tag"], "file": row["sha256"]}


def books(conn: sqlite3.Connection, user, name: str | None = None, read: str | None = None) -> list[dict]:
    sha256 = _file(conn, user, name, read) if name else None
    if name and not sha256:
        return []
    rows = conn.execute(
        "SELECT n.book_id, r.sha256, r.form, r.revision, r.writes, r.removed, r.updated_at, r.book, r.marks_tag FROM reading_shelf r JOIN reading_names n USING (user_id, sha256) "
        f"WHERE r.user_id=:user AND (:sha256 IS NULL OR r.sha256=:sha256) AND EXISTS (SELECT 1 FROM {STORED} WHERE f.sha256=r.sha256 AND {VISIBLE}) ORDER BY n.book_id, r.form",
        {**_who(user), "sha256": sha256},
    )
    return [_record(name or row["book_id"], row) for row in rows]


def book(conn: sqlite3.Connection, user, name: str, form: str, read: str | None = None) -> dict:
    row = conn.execute("SELECT * FROM reading_shelf WHERE user_id=? AND sha256=? AND form=?", (*_key(conn, user, name, read), form)).fetchone()
    if not row:
        raise Refused(404, "not_found", "Nothing here.")
    return {**_record(name, row), "marks": None if row["marks"] is None else base64.b64encode(row["marks"]).decode("ascii")}


def _marks(sent) -> tuple[str | None, bytes | None]:
    if sent is None:
        return None, None
    if not isinstance(sent, dict) or not isinstance(sent.get("tag"), str) or not isinstance(sent.get("data"), str) or not 0 < len(sent["tag"]) <= 64:
        raise Refused(400, "invalid_request", "The marks are not valid.")
    try:
        data = base64.b64decode(sent["data"], validate=True)
    except (binascii.Error, ValueError):
        raise Refused(400, "invalid_request", "The marks are not valid.") from None
    if len(data) > MARKS_BYTES:
        raise Refused(413, "too_large", "There are too many marks in this book.")
    return sent["tag"], data


def save(conn: sqlite3.Connection, user, name: str, form: str, body: dict, stamp: str, read: str | None = None) -> dict:
    added = body.get("adding") is True
    if added and not read:
        raise Refused(400, "invalid_request", "Specify the edition to add.")
    kept = body.get("book")
    base = body.get("base", 0)
    by = body.get("by", "")
    if not isinstance(kept, dict) or type(base) is not int or not isinstance(by, str) or len(by) > 32:
        raise Refused(400, "invalid_request", "Expected a book.")
    data = json.dumps(kept, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
    if len(data) > BOOK_BYTES:
        raise Refused(413, "too_large", "There is too much to keep about this book.")
    text = data.decode("utf-8")
    with_marks = "marks" in body
    tag, marks = _marks(body.get("marks"))
    conn.execute("BEGIN IMMEDIATE")
    try:
        file = _key(conn, user, name, read)
        key = (*file, form)
        if added:
            stored = file_named(conn, user, name)
            if not stored or stored["sha256"] != read or file[1] != read:
                raise Refused(409, "wrong_edition", "This edition has changed.")
            if type(kept.get("pages")) is not int or kept["pages"] < 1 or not isinstance(kept.get("look"), dict):
                raise Refused(400, "invalid_request", "Expected a complete book.")
            if conn.execute("SELECT 1 FROM reading_shelf WHERE user_id=? AND sha256=? AND removed=0", file).fetchone():
                raise Refused(409, "on_shelf", "This book is already in Reading.")
        row = conn.execute("SELECT revision, writes FROM reading_shelf WHERE user_id=? AND sha256=? AND form=?", key).fetchone()
        if base != (row["revision"] if row else 0):
            raise Refused(409, "changed", "This book was read elsewhere.", {"record": book(conn, user, name, form, read)})
        revision = max(base + 1, _clock())
        writes = json.loads(row["writes"]) if row else {}
        if by:
            writes.pop(by, None)
            writes = dict([*writes.items(), (by, revision)][-MOST_BROWSERS:])
        conn.execute("INSERT OR IGNORE INTO reading_names(user_id,sha256,book_id) VALUES(?,?,?)", (*file, name))
        conn.execute(
            "INSERT INTO reading_shelf(user_id,sha256,form,revision,writes,book,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,sha256,form) "
            "DO UPDATE SET revision=excluded.revision, writes=excluded.writes, removed=0, book=excluded.book, updated_at=excluded.updated_at",
            (*key, revision, json.dumps(writes), text, stamp),
        )
        if with_marks:
            conn.execute("UPDATE reading_shelf SET marks=?, marks_tag=? WHERE user_id=? AND sha256=? AND form=?", (marks, tag, *key))
        if added:
            jackets.request(conn, user["id"], stored)
        known_as = conn.execute("SELECT book_id FROM reading_names WHERE user_id=? AND sha256=?", file).fetchone()["book_id"]
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"id": known_as + ENDINGS[form], "revision": revision, "file": file[1]}


def remove(conn: sqlite3.Connection, user, name: str, decided: str, read: str | None = None) -> bool:
    known = read and _file(conn, user, name, read)
    selection = f"user_id=:user AND sha256 {'=:known' if known else f'IN ({NAMED})'}"
    files = f"removed=0 AND {selection}"
    asked = {**_who(user, name), "decided": decided, "now": _clock(), "known": known}
    conn.execute("BEGIN IMMEDIATE")
    try:
        read_since = conn.execute(f"SELECT 1 FROM reading_shelf WHERE updated_at>:decided AND {files}", asked).fetchone()
        if not read_since:
            conn.execute(f"DELETE FROM jacket_requests WHERE {selection}", asked)
            conn.execute(f"UPDATE reading_shelf SET revision=max(revision+1,:now), removed=1, book='{{}}', marks=NULL, marks_tag=NULL, updated_at=:decided WHERE {files}", asked)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return not read_since
