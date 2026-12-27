from __future__ import annotations

import sqlite3

FEATURES = {"repositories": "owner"}


def owner_id(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT target_id FROM audit_log WHERE action='user.bootstrap_admin' ORDER BY id LIMIT 1").fetchone()
    return int(row[0]) if row and str(row[0]).isdigit() else None


def sees(conn: sqlite3.Connection, user, feature: str) -> bool:
    audience = FEATURES.get(feature)
    if not user or user["status"] != "active" or audience is None:
        return False
    if audience == "owner":
        return user["role"] == "admin" and user["id"] == owner_id(conn)
    return audience == "members" or (audience == "admins" and user["role"] == "admin")


def features_of(conn: sqlite3.Connection, user) -> list[str]:
    return [feature for feature in sorted(FEATURES) if sees(conn, user, feature)]
