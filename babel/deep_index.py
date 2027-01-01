from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

NANO = 1_000_000_000
RESERVED = 40_000_000
MOST_DOLLARS = 100
KEPT_DAYS = 90
EVENTS = 12
GUIDE = "deep-index"
COST_HEADER = "X-Deep-Index-Cost"


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def stamp(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def day(now: datetime | None = None) -> tuple[datetime, datetime]:
    here = (now or datetime.now(timezone.utc)).astimezone()
    start = datetime(here.year, here.month, here.day).astimezone()
    after = here.date() + timedelta(days=1)
    return start, datetime(after.year, after.month, after.day).astimezone()


def dollars(nanodollars: int) -> float:
    return round(nanodollars / NANO, 4)


def rules(conn: sqlite3.Connection) -> tuple[bool, int]:
    row = conn.execute("SELECT search_enabled, daily_nanodollars FROM deep_rules WHERE id=1").fetchone()
    return (bool(row[0]), int(row[1])) if row else (False, 0)


def spent_today(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(nanodollars),0) FROM deep_searches WHERE user_id=? AND at>=?", (user_id, stamp(day(now)[0]))).fetchone()[0])


def budget(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> dict:
    enabled, limit = rules(conn)
    return {
        "enabled": enabled,
        "limit": dollars(limit),
        "left": dollars(max(0, limit - spent_today(conn, user_id, now))),
        "resetAt": int(day(now)[1].timestamp() * 1000),
        "taught": conn.execute("SELECT 1 FROM guides_seen WHERE user_id=? AND guide=?", (user_id, GUIDE)).fetchone() is not None,
    }


def begin(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> int:
    at = now or datetime.now(timezone.utc)
    conn.execute("BEGIN IMMEDIATE")
    try:
        enabled, limit = rules(conn)
        if not enabled:
            raise Refused(403, "deep_off", "The Deep Index is off.")
        if spent_today(conn, user_id, at) >= limit:
            raise Refused(402, "deep_budget", f"Your Deep Index budget for today is used up. It starts again at {day(at)[1]:%H:%M}.")
        conn.execute("DELETE FROM deep_searches WHERE at<?", (stamp(at - timedelta(days=KEPT_DAYS)),))
        made = conn.execute("INSERT INTO deep_searches(user_id, at, nanodollars) VALUES(?,?,?)", (user_id, stamp(at), RESERVED)).lastrowid
        conn.commit()
        return int(made)
    except BaseException:
        conn.rollback()
        raise


def settle(conn: sqlite3.Connection, search_id: int, outcome: str, cost: str | None = None, results: int | None = None, duration_ms: int | None = None) -> None:
    spent = int(cost) if cost and cost.isascii() and cost.isdigit() else 0
    conn.execute("UPDATE deep_searches SET nanodollars=?, results=?, duration_ms=?, outcome=? WHERE id=?", (spent, results, duration_ms, outcome, search_id))
    conn.commit()


def change(conn: sqlite3.Connection, actor: int, asked: dict) -> list[str]:
    sets, values = [], []
    if "search_enabled" in asked:
        if not isinstance(asked["search_enabled"], bool):
            raise Refused(400, "invalid_request", "Search is on or off.")
        sets.append("search_enabled")
        values.append(int(asked["search_enabled"]))
    if "daily_dollars" in asked:
        amount = asked["daily_dollars"]
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 <= amount <= MOST_DOLLARS:
            raise Refused(400, "invalid_request", f"A budget is between $0 and ${MOST_DOLLARS} a day.")
        sets.append("daily_nanodollars")
        values.append(round(amount * NANO))
    if not sets:
        raise Refused(400, "invalid_request", "No settings were supplied.")
    conn.execute(f"UPDATE deep_rules SET {', '.join(name + '=?' for name in sets)}, updated_at=?, updated_by=? WHERE id=1", (*values, stamp(datetime.now(timezone.utc)), actor))
    return sets


def overview(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    enabled, limit = rules(conn)
    start, end = day(now)
    members = [
        {"id": row[0], "name": row[1], "username": row[2], "searches": row[3], "spent": dollars(row[4]), "left": dollars(max(0, limit - row[4])), "lastAt": row[5]}
        for row in conn.execute(
            "SELECT u.id, u.display_name, u.username, COUNT(*), SUM(s.nanodollars), MAX(s.at) FROM deep_searches s JOIN users u ON u.id=s.user_id "
            "WHERE s.at>=? GROUP BY u.id ORDER BY SUM(s.nanodollars) DESC, u.id", (stamp(start),))
    ]
    events = [
        {"at": row[0], "outcome": row[1], "results": row[2], "duration_ms": row[3]}
        for row in conn.execute("SELECT at, outcome, results, duration_ms FROM deep_searches WHERE outcome<>'running' ORDER BY id DESC LIMIT ?", (EVENTS,))
    ]
    return {
        "flags": {"search_enabled": enabled, "daily_dollars": dollars(limit)},
        "spent": round(sum(member["spent"] for member in members), 4),
        "searches": sum(member["searches"] for member in members),
        "reset_at": int(end.timestamp() * 1000),
        "members": members,
        "events": events,
    }


def taught(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("INSERT OR IGNORE INTO guides_seen(user_id, guide, seen_at) VALUES(?,?,?)", (user_id, GUIDE, stamp(datetime.now(timezone.utc))))
    conn.commit()
