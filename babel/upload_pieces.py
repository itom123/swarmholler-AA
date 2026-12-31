from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Iterable, Iterator

import vault

PIECE_BYTES = 16 * 1024 * 1024
KEPT_HOURS = 24
FOLDER = "pieces"
OPEN = "state IN ('initiated','uploading')"

_finishing: set[str] = set()
_guard = threading.Lock()


class Unknown(Exception):
    pass


class Unfinished(Exception):
    pass


class Busy(Exception):
    pass


def folder_of(api) -> Path:
    return api.VAULT / FOLDER


def file_of(api, upload_id: str) -> Path:
    return folder_of(api) / f"{upload_id}.part"


def begin(api, conn: sqlite3.Connection, user_id: int, kind: str, name: str, title: str, visibility: str, size: int) -> str:
    sweep(api, conn)
    upload_id, stamp = str(uuid.uuid4()), api.now_iso()
    with vault.writing(conn):
        before = conn.execute(f"SELECT id FROM upload_sessions WHERE owner_id=? AND original_filename=? AND declared_size_bytes=? AND {OPEN}", (user_id, name, size)).fetchall()
        for row in before:
            close(api, conn, row["id"], "aborted")
        waiting = conn.execute(f"SELECT COALESCE(SUM(declared_size_bytes),0) FROM upload_sessions WHERE owner_id=? AND {OPEN}", (user_id,)).fetchone()[0]
        vault.check_room(api, conn, user_id, size, waiting)
        vault.put(conn, "upload_sessions", {
            "id": upload_id, "owner_id": user_id, "kind": kind, "original_filename": name, "declared_size_bytes": size, "chunk_size_bytes": PIECE_BYTES,
            "temp_storage_key": f"{FOLDER}/{upload_id}.part", "metadata_json": json.dumps({"title": title}, ensure_ascii=False), "visibility": visibility,
            "expires_at": api.iso_after(hours=KEPT_HOURS), "created_at": stamp, "updated_at": stamp,
        })
    for row in before:
        remove(api, row["id"])
    folder_of(api).mkdir(parents=True, exist_ok=True)
    file_of(api, upload_id).touch()
    return upload_id


def find(conn: sqlite3.Connection, user_id: int, upload_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM upload_sessions WHERE id=? AND owner_id=? AND state IN ('initiated','uploading','completed')", (upload_id, user_id)).fetchone()
    if not row:
        raise Unknown(upload_id)
    return row


def add(api, conn: sqlite3.Connection, user_id: int, upload_id: str, at: int, length: int, blocks: Iterable[bytes]) -> int:
    row = find(conn, user_id, upload_id)
    if row["state"] == "completed" or at != row["received_bytes"] or not 0 < length <= min(PIECE_BYTES, row["declared_size_bytes"] - at):
        for _ in blocks:
            pass
        return row["received_bytes"]
    written = 0
    try:
        with file_of(api, upload_id).open("r+b") as out:
            out.seek(at)
            for block in blocks:
                out.write(block)
                written += len(block)
            out.flush()
            os.fsync(out.fileno())
    except FileNotFoundError:
        raise Unknown(upload_id) from None
    if written != length:
        raise Unfinished(upload_id)
    with vault.writing(conn):
        conn.execute(
            f"UPDATE upload_sessions SET received_bytes=?, state='uploading', updated_at=?, expires_at=? WHERE id=? AND received_bytes=? AND {OPEN}",
            (at + length, api.now_iso(), api.iso_after(hours=KEPT_HOURS), upload_id, at))
    return find(conn, user_id, upload_id)["received_bytes"]


@contextlib.contextmanager
def alone(upload_id: str) -> Iterator[None]:
    with _guard:
        if upload_id in _finishing:
            raise Busy(upload_id)
        _finishing.add(upload_id)
    try:
        yield
    finally:
        with _guard:
            _finishing.discard(upload_id)


def finish(api, conn: sqlite3.Connection, user, upload_id: str) -> tuple[vault.Kept, str]:
    with alone(upload_id):
        row = find(conn, user["id"], upload_id)
        if row["state"] == "completed":
            item = conn.execute("SELECT id, owner_id FROM items WHERE id=?", (row["item_id"],)).fetchone()
            if not item:
                raise Unknown(upload_id)
            return vault.Kept(item["id"], item["id"] == upload_id or item["owner_id"] != user["id"]), row["visibility"]
        if row["received_bytes"] != row["declared_size_bytes"]:
            raise Unfinished(upload_id)

        def done(conn: sqlite3.Connection, item_id: str) -> None:
            stamp = api.now_iso()
            conn.execute("UPDATE upload_sessions SET state='completed', item_id=?, updated_at=?, completed_at=? WHERE id=?", (item_id, stamp, stamp, upload_id))

        try:
            with vault.arriving(api, upload_id) as incoming:
                with file_of(api, upload_id).open("rb") as source:
                    file = vault.write(incoming, iter(lambda: source.read(vault.BLOCK_BYTES), b""))
                kept = vault.store(
                    api, conn, user, upload_id, file, row["original_filename"],
                    {"kind": row["kind"], "title": json.loads(row["metadata_json"])["title"], "visibility": row["visibility"]}, from_trash=False, done=done)
        except FileNotFoundError:
            raise Unknown(upload_id) from None
        except vault.Refused:
            with vault.writing(conn):
                close(api, conn, upload_id, "failed")
            remove(api, upload_id)
            raise
        remove(api, upload_id)
        return kept, row["visibility"]


def close(api, conn: sqlite3.Connection, upload_id: str, state: str) -> None:
    conn.execute("UPDATE upload_sessions SET state=?, updated_at=? WHERE id=?", (state, api.now_iso(), upload_id))


def remove(api, upload_id: str) -> None:
    with contextlib.suppress(OSError):
        file_of(api, upload_id).unlink(missing_ok=True)


def sweep(api, conn: sqlite3.Connection) -> None:
    there = list(folder_of(api).glob("*.part"))
    now = api.now_iso()
    with vault.writing(conn):
        conn.execute(f"UPDATE upload_sessions SET state='expired', updated_at=? WHERE {OPEN} AND expires_at<=?", (now, now))
        conn.execute(f"DELETE FROM upload_sessions WHERE NOT {OPEN} AND expires_at<=?", (now,))
    wanted = {row["id"] for row in conn.execute(f"SELECT id FROM upload_sessions WHERE {OPEN}")}
    for path in there:
        if path.stem not in wanted:
            remove(api, path.stem)
