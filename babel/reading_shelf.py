from __future__ import annotations

import base64
import binascii
import json
import re
import sqlite3
import time
from datetime import datetime

BOOK_BYTES = 64 * 1024
MARKS_BYTES = 6 * 1024 * 1024
BODY_BYTES = BOOK_BYTES + MARKS_BYTES * 4 // 3 + 4096
VISIBLE = "i.deleted_at IS NULL AND (i.owner_id=:user OR i.visibility='public' OR :admin)"
FORMS = {None: "book", ".pages": "pages"}
ENDINGS = {"book": "", "pages": ".pages"}
MOST_BROWSERS = 64


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


def add_forms(conn: sqlite3.Connection, schema: str) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(reading_shelf)")]
        if columns and not {"form", "writes"} <= set(columns):
            known = ",".join(columns)
            conn.execute("ALTER TABLE reading_shelf RENAME TO reading_shelf_before")
            conn.execute(re.search(r"CREATE TABLE IF NOT EXISTS reading_shelf \(.*?\n\)", schema, re.S)[0])
            conn.execute(f"INSERT INTO reading_shelf({known}) SELECT {known} FROM reading_shelf_before WHERE user_id IN (SELECT id FROM users) AND item_id IN (SELECT id FROM items)")
            conn.execute("DROP TABLE reading_shelf_before")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _clock() -> int:
    return time.time_ns() // 1_000_000


def _who(user) -> dict:
    return {"user": user["id"], "admin": user["role"] == "admin"}


def _may_read(conn: sqlite3.Connection, user, item_id: str) -> None:
    if not conn.execute(f"SELECT 1 FROM items i WHERE i.id=:item AND {VISIBLE}", {**_who(user), "item": item_id}).fetchone():
        raise Refused(404, "no_item", "This book is not in the library.")


def _record(row) -> dict:
    at = int(datetime.fromisoformat(row["updated_at"]).timestamp() * 1000)
    return {"id": row["item_id"] + ENDINGS[row["form"]], "revision": row["revision"], "writes": json.loads(row["writes"]), "removed": bool(row["removed"]), "at": at, "book": json.loads(row["book"]), "marksTag": row["marks_tag"]}


def books(conn: sqlite3.Connection, user, item_id: str | None = None) -> list[dict]:
    rows = conn.execute(
        "SELECT r.item_id, r.form, r.revision, r.writes, r.removed, r.updated_at, r.book, r.marks_tag FROM reading_shelf r JOIN items i ON i.id=r.item_id "
        f"WHERE r.user_id=:user AND (:item IS NULL OR r.item_id=:item) AND {VISIBLE} ORDER BY r.item_id, r.form",
        {**_who(user), "item": item_id},
    )
    return [_record(row) for row in rows]


def book(conn: sqlite3.Connection, user, item_id: str, form: str) -> dict:
    _may_read(conn, user, item_id)
    row = conn.execute("SELECT * FROM reading_shelf WHERE user_id=? AND item_id=? AND form=?", (user["id"], item_id, form)).fetchone()
    if not row:
        raise Refused(404, "not_found", "Nothing here.")
    return {**_record(row), "marks": None if row["marks"] is None else base64.b64encode(row["marks"]).decode("ascii")}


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


def save(conn: sqlite3.Connection, user, item_id: str, form: str, body: dict, stamp: str) -> int:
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
    _may_read(conn, user, item_id)
    key = (user["id"], item_id, form)
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT revision, writes FROM reading_shelf WHERE user_id=? AND item_id=? AND form=?", key).fetchone()
        if base != (row["revision"] if row else 0):
            raise Refused(409, "changed", "This book was read elsewhere.", {"record": book(conn, user, item_id, form)})
        revision = max(base + 1, _clock())
        writes = json.loads(row["writes"]) if row else {}
        if by:
            writes.pop(by, None)
            writes = dict([*writes.items(), (by, revision)][-MOST_BROWSERS:])
        conn.execute(
            "INSERT INTO reading_shelf(user_id,item_id,form,revision,writes,book,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,item_id,form) "
            "DO UPDATE SET revision=excluded.revision, writes=excluded.writes, removed=0, book=excluded.book, updated_at=excluded.updated_at",
            (*key, revision, json.dumps(writes), text, stamp),
        )
        if with_marks:
            conn.execute("UPDATE reading_shelf SET marks=?, marks_tag=? WHERE user_id=? AND item_id=? AND form=?", (marks, tag, *key))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return revision


def remove(conn: sqlite3.Connection, user, item_id: str, decided: str) -> bool:
    key = (user["id"], item_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        read_since = conn.execute("SELECT 1 FROM reading_shelf WHERE user_id=? AND item_id=? AND removed=0 AND updated_at>?", (*key, decided)).fetchone()
        if not read_since:
            conn.execute("UPDATE reading_shelf SET revision=max(revision+1,?), removed=1, book='{}', marks=NULL, marks_tag=NULL, updated_at=? WHERE user_id=? AND item_id=? AND removed=0", (_clock(), decided, *key))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return not read_since
