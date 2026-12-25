from __future__ import annotations

import base64
import binascii
import json
import sqlite3
from datetime import datetime

BOOK_BYTES = 64 * 1024
MARKS_BYTES = 6 * 1024 * 1024
BODY_BYTES = BOOK_BYTES + MARKS_BYTES * 4 // 3 + 4096
VISIBLE = "i.deleted_at IS NULL AND (i.owner_id=:user OR i.visibility='public' OR :admin)"


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


def _who(user) -> dict:
    return {"user": user["id"], "admin": user["role"] == "admin"}


def _may_read(conn: sqlite3.Connection, user, item_id: str) -> None:
    if not conn.execute(f"SELECT 1 FROM items i WHERE i.id=:item AND {VISIBLE}", {**_who(user), "item": item_id}).fetchone():
        raise Refused(404, "no_item", "This book is not in the library.")


def _record(row) -> dict:
    at = int(datetime.fromisoformat(row["updated_at"]).timestamp() * 1000)
    return {"id": row["item_id"], "revision": row["revision"], "removed": bool(row["removed"]), "at": at, "book": json.loads(row["book"]), "marksTag": row["marks_tag"]}


def books(conn: sqlite3.Connection, user) -> list[dict]:
    rows = conn.execute(
        f"SELECT r.item_id, r.revision, r.removed, r.updated_at, r.book, r.marks_tag FROM reading_shelf r JOIN items i ON i.id=r.item_id WHERE r.user_id=:user AND {VISIBLE} ORDER BY r.item_id",
        _who(user),
    )
    return [_record(row) for row in rows]


def book(conn: sqlite3.Connection, user, item_id: str) -> dict:
    _may_read(conn, user, item_id)
    row = conn.execute("SELECT * FROM reading_shelf WHERE user_id=? AND item_id=?", (user["id"], item_id)).fetchone()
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


def save(conn: sqlite3.Connection, user, item_id: str, body: dict, stamp: str) -> int:
    kept = body.get("book")
    base = body.get("base", 0)
    if not isinstance(kept, dict) or type(base) is not int:
        raise Refused(400, "invalid_request", "Expected a book.")
    data = json.dumps(kept, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
    if len(data) > BOOK_BYTES:
        raise Refused(413, "too_large", "There is too much to keep about this book.")
    text = data.decode("utf-8")
    with_marks = "marks" in body
    tag, marks = _marks(body.get("marks"))
    _may_read(conn, user, item_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT revision FROM reading_shelf WHERE user_id=? AND item_id=?", (user["id"], item_id)).fetchone()
        now = row["revision"] if row else 0
        if now > base:
            raise Refused(409, "changed", "This book was read elsewhere.", {"record": book(conn, user, item_id)})
        revision = max(now, base) + 1
        if row:
            conn.execute("UPDATE reading_shelf SET revision=?, removed=0, book=?, updated_at=? WHERE user_id=? AND item_id=?", (revision, text, stamp, user["id"], item_id))
        else:
            conn.execute("INSERT INTO reading_shelf(user_id,item_id,revision,book,updated_at) VALUES(?,?,?,?,?)", (user["id"], item_id, revision, text, stamp))
        if with_marks:
            conn.execute("UPDATE reading_shelf SET marks=?, marks_tag=? WHERE user_id=? AND item_id=?", (marks, tag, user["id"], item_id))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return revision


def remove(conn: sqlite3.Connection, user, item_id: str, stamp: str) -> None:
    conn.execute(
        "UPDATE reading_shelf SET revision=revision+1, removed=1, book='{}', marks=NULL, marks_tag=NULL, updated_at=? WHERE user_id=? AND item_id=? AND removed=0",
        (stamp, user["id"], item_id),
    )
    conn.commit()
