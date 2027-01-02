from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import deque
from datetime import date, datetime, timedelta, timezone
from typing import Any, NamedTuple

KEY = re.compile(r"ba_[A-Za-z0-9_-]{43}")
BEARER = re.compile(rf"Bearer ({KEY.pattern})", re.I)
NAME = re.compile(r"[^\x00-\x1f\x7f]{1,60}")
UNPRINTED = re.compile(r"[\x00-\x1f\x7f]+")
MOST_KEYS = 8
SEEN_EVERY = timedelta(minutes=1)
CALLS_A_MINUTE = 90
LETTERS_A_DAY = 600_000
LEAVES = {"mayLookBeyond": "may_look_beyond", "mayOrder": "may_order"}
HOLDER = (
    "SELECT k.id AS key_id, k.name AS agent, k.last_used_at, k.may_look_beyond, k.may_order, u.* FROM agent_keys k JOIN users u ON u.id=k.user_id "
    "WHERE k.key_hash=? AND k.revoked_at IS NULL AND u.status='active'"
)
LISTED = "SELECT id, name, client, may_look_beyond, may_order, created_at, last_used_at FROM agent_keys WHERE user_id=? AND revoked_at IS NULL ORDER BY created_at, id"


class TooMany(Exception):
    pass


def hash_of(key: str) -> str:
    return hashlib.sha256(key.encode("ascii", "replace")).hexdigest()


def add(conn: sqlite3.Connection, user_id: int, name: str, may_look_beyond: bool, now: str, may_order: bool = False) -> tuple[str, str]:
    if not NAME.fullmatch(name) or not name.strip():
        raise ValueError("The name must have 1 to 60 characters.")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT count(*) FROM agent_keys WHERE user_id=? AND revoked_at IS NULL", (user_id,)).fetchone()[0] >= MOST_KEYS:
            raise TooMany
        key, key_id = f"ba_{secrets.token_urlsafe(32)}", str(uuid.uuid4())
        conn.execute("INSERT INTO agent_keys(id,user_id,name,key_hash,may_look_beyond,may_order,created_at) VALUES(?,?,?,?,?,?,?)", (key_id, user_id, name.strip(), hash_of(key), int(may_look_beyond), int(may_order), now))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return key_id, key


def listed(conn: sqlite3.Connection, user_id: int) -> list[dict[str, Any]]:
    return [{"id": row["id"], "name": row["name"], "client": row["client"], "mayLookBeyond": bool(row["may_look_beyond"]), "mayOrder": bool(row["may_order"]), "createdAt": row["created_at"], "lastUsedAt": row["last_used_at"]} for row in conn.execute(LISTED, (user_id,))]


def change(conn: sqlite3.Connection, user_id: int, key_id: str, may: dict[str, bool]) -> bool:
    sets = ", ".join(f"{LEAVES[name]}=?" for name in may)
    return conn.execute(f"UPDATE agent_keys SET {sets} WHERE id=? AND user_id=? AND revoked_at IS NULL", (*map(int, may.values()), key_id, user_id)).rowcount == 1


def revoke(conn: sqlite3.Connection, user_id: int, key_id: str, now: str) -> bool:
    return conn.execute("UPDATE agent_keys SET revoked_at=? WHERE id=? AND user_id=? AND revoked_at IS NULL", (now, key_id, user_id)).rowcount == 1


def revoke_all(conn: sqlite3.Connection, user_id: int, now: str) -> None:
    conn.execute("UPDATE agent_keys SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (now, user_id))


def holder(conn: sqlite3.Connection, authorization: str | None) -> sqlite3.Row | None:
    given = BEARER.fullmatch((authorization or "").strip())
    return conn.execute(HOLDER, (hash_of(given[1]),)).fetchone() if given else None


def note_use(conn: sqlite3.Connection, row: sqlite3.Row, client: str | None = None) -> None:
    now = datetime.now(timezone.utc)
    is_known = row["last_used_at"] and datetime.fromisoformat(row["last_used_at"]) > now - SEEN_EVERY
    if is_known and client is None:
        return
    try:
        conn.execute("UPDATE agent_keys SET last_used_at=?, client=COALESCE(?, client) WHERE id=?", (now.isoformat(timespec="seconds"), client and UNPRINTED.sub(" ", client).strip()[:60] or None, row["key_id"]))
        conn.commit()
    except sqlite3.OperationalError:
        conn.rollback()


class Spent(NamedTuple):
    day: date
    letters: int


class Gate:
    def __init__(self) -> None:
        self._calls: dict[str, deque[float]] = {}
        self._letters: dict[int, Spent] = {}
        self._lock = threading.Lock()

    def may_call(self, key_id: str) -> bool:
        now = time.monotonic()
        with self._lock:
            calls = self._calls.setdefault(key_id, deque())
            while calls and calls[0] < now - 60:
                calls.popleft()
            if len(calls) >= CALLS_A_MINUTE:
                return False
            calls.append(now)
            return True

    def left(self, user_id: int) -> int:
        with self._lock:
            spent = self._letters.get(user_id)
            return LETTERS_A_DAY - (spent.letters if spent and spent.day == date.today() else 0)

    def spend(self, user_id: int, letters: int) -> None:
        with self._lock:
            spent = self._letters.get(user_id)
            self._letters[user_id] = Spent(date.today(), letters + (spent.letters if spent and spent.day == date.today() else 0))
