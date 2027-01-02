from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

MOST_ANSWERS = 30
LISTED = "SELECT a.id, a.question, a.finds, a.created_at, a.seen_at, k.name AS agent FROM answers a LEFT JOIN agent_keys k ON k.id=a.agent_id WHERE a.user_id=? ORDER BY a.created_at DESC, a.id"
ONE = "SELECT finds FROM answers WHERE id=? AND user_id=?"


def add(conn: sqlite3.Connection, user_id: int, agent_id: str, question: str, finds: list[dict[str, Any]], now: str) -> str:
    made = str(uuid.uuid4())
    conn.execute("INSERT INTO answers(id,user_id,agent_id,question,finds,created_at) VALUES(?,?,?,?,?,?)", (made, user_id, agent_id, question, json.dumps(finds, ensure_ascii=False, separators=(",", ":")), now))
    conn.execute("DELETE FROM answers WHERE user_id=? AND id NOT IN (SELECT id FROM answers WHERE user_id=? ORDER BY created_at DESC, id LIMIT ?)", (user_id, user_id, MOST_ANSWERS))
    conn.commit()
    return made


def listed(conn: sqlite3.Connection, user_id: int) -> list[dict[str, Any]]:
    return [
        {"id": row["id"], "question": row["question"], "agent": row["agent"] or "", "createdAt": row["created_at"], "isNew": row["seen_at"] is None, "finds": json.loads(row["finds"])}
        for row in conn.execute(LISTED, (user_id,))]


def work_named(conn: sqlite3.Connection, user_id: int, name: str) -> dict[str, Any] | None:
    finds = (find for answer in listed(conn, user_id) for find in answer["finds"])
    return next((find["kept"] for find in finds if find.get("work") == name), None)


def see(conn: sqlite3.Connection, user_id: int, now: str) -> None:
    conn.execute("UPDATE answers SET seen_at=? WHERE user_id=? AND seen_at IS NULL", (now, user_id))


def remove(conn: sqlite3.Connection, user_id: int, name: str) -> bool:
    return conn.execute("DELETE FROM answers WHERE id=? AND user_id=?", (name, user_id)).rowcount == 1
