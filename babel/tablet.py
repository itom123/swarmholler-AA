from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paper_index
import tablet_inbox

VERSION = 1
KEY = re.compile(r"bt_[A-Za-z0-9_-]{43}")
BEARER = re.compile(rf"Bearer ({KEY.pattern})")
ITEM = re.compile(r"/items/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/(file|sum)")
INBOX = "/inbox"
LISTS = ("/catalogue", "/handwriting")
NAME = re.compile(r"[^\x00-\x1f\x7f]{1,60}")
WIDE = re.compile(r"[\u2e80-\u2fdf\u3040-\u30fa\u30fc-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U0003ffff]{2,}")
WORD = re.compile(r"[^\W_]+")
UNSEEN = dict.fromkeys((0xAD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, *range(0x300, 0x370), *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)))
SEEN_EVERY = timedelta(hours=1)
HOLDER = (
    "SELECT k.id AS key_id, k.last_used_at, k.can_send, u.* FROM tablet_keys k JOIN users u ON u.id=k.user_id "
    "WHERE k.key_hash=? AND k.revoked_at IS NULL AND u.status='active'"
)
MINE = "FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.owner_id=? AND i.deleted_at IS NULL AND lower(f.extension) IN ('pdf','epub')"


def hash_of(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def add_key(conn: sqlite3.Connection, user_id: int, name: str, now: str, can_send: bool = False) -> tuple[str, str]:
    if not NAME.fullmatch(name) or not name.strip():
        raise ValueError("The name must have 1 to 60 characters.")
    key, key_id = f"bt_{secrets.token_urlsafe(32)}", str(uuid.uuid4())
    conn.execute("INSERT INTO tablet_keys(id,user_id,name,key_hash,created_at,can_send) VALUES(?,?,?,?,?,?)", (key_id, user_id, name.strip(), hash_of(key), now, can_send))
    return key_id, key


def revoke(conn: sqlite3.Connection, key_id: str, now: str) -> bool:
    return conn.execute("UPDATE tablet_keys SET revoked_at=? WHERE id=? AND revoked_at IS NULL", (now, key_id)).rowcount == 1


def revoke_all(conn: sqlite3.Connection, user_id: int, now: str) -> None:
    conn.execute("UPDATE tablet_keys SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (now, user_id))


def is_open_place(path: Path, kept_apart: tuple[Path, ...]) -> bool:
    folder = path.resolve().parent
    return any(folder.is_relative_to(root.resolve()) for root in kept_apart) or any((place / ".git").exists() for place in (folder, *folder.parents))


def write_alone(path: Path, text: str) -> None:
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "w", encoding="ascii", newline="") as out:
            if os.name == "nt":
                owner = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
                subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{owner}:F"], check=True, capture_output=True)
            out.write(text)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).casefold().translate(UNSEEN)
    return WORD.findall(unicodedata.normalize("NFKC", plain))


def listed(value: str | None) -> list[str]:
    try:
        said = json.loads(value or "[]")
    except ValueError:
        return []
    return [str(one).strip() for one in said if str(one).strip()] if isinstance(said, list) else []


def catalogue(conn: sqlite3.Connection, user_id: int) -> bytes:
    on_tablet = paper_index.tablet_files(user_id)
    rows, seen = [], set()
    for row in conn.execute(f"SELECT i.id, i.title, i.subtitle, i.authors, i.year, f.sha256, lower(f.extension) AS kind {MINE} ORDER BY i.created_at, i.id", (user_id,)):
        if row["sha256"] in seen:
            continue
        seen.add(row["sha256"])
        title, authors = (row["title"] or "").strip() or "Untitled", listed(row["authors"])
        key = " ".join(word for text in (title, row["subtitle"] or "", *authors) for word in words(text))
        rows.append([title, ", ".join(authors), str(row["year"] or ""), on_tablet.get(row["sha256"], []), f" {key} ", row["id"], row["kind"]])
    rows.sort(key=lambda one: (words(one[0]), one[5]))
    return json.dumps({"version": VERSION, "books": rows}, ensure_ascii=False, separators=(",", ":")).encode()


def handwriting(user_id: int) -> bytes:
    pages: dict[tuple[str, int], tuple[str, list[str]]] = {}
    with contextlib.suppress(paper_index.Unreadable), paper_index.reading(user_id) as index:
        for row in index.wide_ink():
            if runs := WIDE.findall("".join(words(row["text"]))):
                known = pages.setdefault((row["document"], row["number"]), (row["title"], []))[1]
                known += [run for run in runs if run not in known]
    rows = [[document, title, number, " ".join(runs)] for (document, number), (title, runs) in pages.items()]
    return json.dumps({"version": VERSION, "pages": rows}, ensure_ascii=False, separators=(",", ":")).encode()


def holder(handler, conn: sqlite3.Connection, context):
    given = BEARER.fullmatch(handler.headers.get("Authorization") or "")
    row = conn.execute(HOLDER, (hash_of(given[1]),)).fetchone() if given else None
    if not row or context.library_access(conn, row) != "granted":
        raise context.ApiError(401, "unauthenticated", "This tablet is not connected to an account.")
    now = datetime.now(timezone.utc)
    if not row["last_used_at"] or datetime.fromisoformat(row["last_used_at"]) < now - SEEN_EVERY:
        try:
            conn.execute("PRAGMA busy_timeout=250")
            conn.execute("UPDATE tablet_keys SET last_used_at=? WHERE id=?", (now.isoformat(timespec="seconds"), row["key_id"]))
            conn.commit()
        except sqlite3.OperationalError:
            conn.rollback()
        finally:
            conn.execute("PRAGMA busy_timeout=5000")
    return row


def send(handler, data: bytes, kind: str, kept: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", kind)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", kept)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(data)


def handle(handler, conn: sqlite3.Connection, method: str, path: str, context) -> None:
    user = holder(handler, conn, context)
    if user["can_send"]:
        if method != "POST" or not path.startswith(INBOX):
            raise context.ApiError(404, "not_found", "Nothing here.")
        said = tablet_inbox.Inbox(handler, conn, user["id"], context).answer(path.removeprefix(INBOX))
        send(handler, said.encode(), "text/plain; charset=utf-8", "private, no-store")
        return
    wanted = ITEM.fullmatch(path)
    if method != "GET" or path not in LISTS and not wanted:
        raise context.ApiError(404, "not_found", "Nothing here.")
    if wanted:
        file = conn.execute(f"SELECT f.* {MINE} AND i.id=?", (user["id"], wanted[1])).fetchone()
        if not file:
            raise context.ApiError(404, "not_found", "Nothing here.")
        if wanted[2] == "sum":
            send(handler, f"{file['sha256']} {file['extension'].lower()}\n".encode(), "text/plain; charset=utf-8", "private, no-store")
            return
        handler.send_stored_file(context.resolve_storage_path(file["storage_key"]), file["mime_type"], file["original_filename"], file["extension"], False)
        return
    data = catalogue(conn, user["id"]) if path == "/catalogue" else handwriting(user["id"])
    tag = f'"{hashlib.sha256(data).hexdigest()[:32]}"'
    is_known = tag in (handler.headers.get("If-None-Match") or "")
    handler.send_response(304 if is_known else 200)
    handler.send_header("ETag", tag)
    handler.send_header("Cache-Control", "private, no-cache")
    handler.send_header("X-Content-Type-Options", "nosniff")
    if not is_known:
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    if not is_known and handler.command != "HEAD":
        handler.wfile.write(data)
