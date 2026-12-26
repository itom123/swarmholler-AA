from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple

import reading_shelf

INCOMING = ".incoming-"
STORED = "original"
BLOCK_BYTES = 1024 * 1024
HUE_STEP = 1.4
SETTLED = ("review", "ready", "failed")
OF_THE_OWNER = frozenset((
    "id", "owner_id", "visibility", "published_at", "created_at", "updated_at",
    "deleted_at", "deleted_by", "moderated_at", "moderation_note", "purge_after",
))
OF_THE_FILE = (
    "page_count", "cover_key", "cover_mime_type", "cover_size_bytes",
    "cover_sha256", "cover_width", "cover_height", "cover_created_at",
)


class Refused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class File(NamedTuple):
    path: Path
    size: int
    sha256: str


class Kept(NamedTuple):
    item_id: str
    fresh: bool


Done = Callable[[sqlite3.Connection, str], None]


@contextlib.contextmanager
def writing(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def put(conn: sqlite3.Connection, table: str, values: dict[str, Any]) -> None:
    conn.execute(f"INSERT INTO {table}({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))


def colour(sha256: str) -> float:
    return int(sha256[:2], 16) * HUE_STEP


def cover_hue(extra: dict, sha256: str) -> float:
    kept = extra.get("hue")
    return kept if isinstance(kept, (int, float)) and not isinstance(kept, bool) else colour(sha256)


@contextlib.contextmanager
def arriving(api, item_id: str) -> Iterator[Path]:
    folder = api.UPLOADS / item_id
    folder.mkdir(parents=True, exist_ok=True)
    mark, path = (folder / f"{INCOMING}{secrets.token_hex(8)}" for _ in range(2))
    mark.touch()
    try:
        yield path
    finally:
        for left in (path, mark):
            with contextlib.suppress(OSError):
                left.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            folder.rmdir()


def write(path: Path, blocks: Iterable[bytes]) -> File:
    digest, size = hashlib.sha256(), 0
    with path.open("wb") as out:
        for block in blocks:
            out.write(block)
            digest.update(block)
            size += len(block)
        out.flush()
        os.fsync(out.fileno())
    return File(path, size, digest.hexdigest())


def sweep(api, conn: sqlite3.Connection, before: float) -> None:
    for folder in list(api.UPLOADS.iterdir()):
        with contextlib.suppress(OSError):
            files = list(folder.iterdir())
            marks = [file for file in files if file.name.startswith(INCOMING)]
            if files and not marks or any(entry.stat().st_mtime >= before for entry in marks or [folder]):
                continue
            stored = conn.execute("SELECT 1 FROM items WHERE id=?", (folder.name,)).fetchone()
            for file in marks if stored else [file for file in files if file.name.startswith((INCOMING, STORED))]:
                file.unlink()
            folder.rmdir()


def check_room(api, conn: sqlite3.Connection, user_id: int, size: int, waiting: int = 0) -> None:
    if size > int(api.setting(conn, "upload_max_bytes", api.GiB) or api.GiB):
        raise Refused("too_large")
    if api.uploaded_bytes(conn, user_id) + waiting + size > int(api.setting(conn, "user_quota_bytes", 20 * api.GiB) or 20 * api.GiB):
        raise Refused("no_space")


def restorable(api, user, item) -> bool:
    return not api.removed_by_other(user, item) and (not item["purge_after"] or (api.ms(item["purge_after"]) or 0) >= time.time() * 1000)


def restore(api, conn: sqlite3.Connection, user_id: int, item_id: str) -> None:
    conn.execute("UPDATE items SET deleted_at=NULL, deleted_by=NULL, purge_after=NULL, updated_at=? WHERE id=?", (api.now_iso(), item_id))
    api.audit(conn, user_id, "item.restore", "item", item_id)


def _own_item(api, conn: sqlite3.Connection, user, sha256: str, from_trash: bool) -> str | None:
    for item in conn.execute(
        "SELECT i.* FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.owner_id=? AND f.sha256=? "
        "ORDER BY i.deleted_at IS NOT NULL, i.created_at, i.id", (user["id"], sha256),
    ).fetchall():
        if item["deleted_at"] is None:
            return item["id"]
        if from_trash and restorable(api, user, item):
            restore(api, conn, user["id"], item["id"])
            return item["id"]
    return None


def store(
    api, conn: sqlite3.Connection, user, item_id: str, file: File, name: str, item: dict[str, Any], *,
    original: sqlite3.Row | None = None, from_trash: bool = True, by: str | None = None, done: Done | None = None,
) -> Kept:
    extension = original["extension"] if original else api.ext_of(name)
    if not original and (extension not in api.ALLOWED_EXT.get(item["kind"], ()) or not api.sniff_file(file.path, extension)):
        raise Refused("unreadable")
    ending = re.sub(r"[^a-z0-9.]", "", extension.lower()).strip(".")
    target = file.path.with_name(f"{STORED}.{ending}" if ending else STORED)
    try:
        with writing(conn):
            known = _own_item(api, conn, user, file.sha256, from_trash)
            if not known:
                check_room(api, conn, user["id"], file.size)
                os.replace(file.path, target)
                _add(api, conn, user, item_id, file, target.name, name, extension, item, original, by)
            if done:
                done(conn, known or item_id)
    except BaseException:
        with contextlib.suppress(OSError):
            target.unlink(missing_ok=True)
        raise
    return Kept(known or item_id, not known)


def _add(api, conn, user, item_id, file, stored_name, name, extension, item, original, by) -> None:
    stamp = api.now_iso()
    public = item.get("visibility") == "public"
    state = item.get("metadata_state", "queued")
    reading_shelf.keep_name(conn, user["id"], file.sha256)
    put(conn, "items", {
        **item, "id": item_id, "owner_id": user["id"], "visibility": "public" if public else "private",
        "metadata_state": state, "published_at": stamp if public else None, "created_at": stamp, "updated_at": stamp,
    })
    put(conn, "item_files", {
        "id": str(uuid.uuid4()), "item_id": item_id, "storage_key": f"{api.UPLOAD_KEY_PREFIX}{item_id}/{stored_name}",
        "original_filename": name, "extension": extension, "mime_type": original["mime_type"] if original else api.MIME_BY_EXT[extension],
        "size_bytes": file.size, "sha256": file.sha256, "created_at": stamp,
        **({column: original[column] for column in OF_THE_FILE} if original else {}),
    })
    suggestion = original and conn.execute("SELECT * FROM enrichment_suggestions WHERE item_id=?", (original["item_id"],)).fetchone()
    if suggestion:
        put(conn, "enrichment_suggestions", {**dict(suggestion), "item_id": item_id, "job_id": None})
    if state not in SETTLED:
        put(conn, "enrichment_jobs", {
            "item_id": item_id, "status": "queued", "phase": "extract", "progress": 0,
            "attempts": 0, "max_attempts": 3, "available_at": stamp, "created_at": stamp,
        })
    api.audit(conn, user["id"], "item.upload", "item", item_id, {"by": by} if by else None)
    if public:
        api.audit(conn, user["id"], "item.publish", "item", item_id)


def _same_details(item: sqlite3.Row) -> dict[str, Any]:
    return {
        **{column: item[column] for column in item.keys() if column not in OF_THE_OWNER},
        "metadata_state": item["metadata_state"] if item["metadata_state"] in SETTLED else "queued",
    }


def _link_or_copy(api, original: sqlite3.Row, path: Path) -> File:
    source = api._long_path(api.resolve_storage_path(original["storage_key"]))
    if original["storage_key"].startswith(api.UPLOAD_KEY_PREFIX):
        with contextlib.suppress(OSError):
            os.link(source, path)
            return File(path, original["size_bytes"], original["sha256"])
    with open(source, "rb") as stream:
        return write(path, iter(lambda: stream.read(BLOCK_BYTES), b""))


def copy(api, conn: sqlite3.Connection, user, item: sqlite3.Row, *, item_id: str | None = None, done: Done | None = None) -> Kept:
    original = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item["id"],)).fetchone()
    if original is None:
        raise FileNotFoundError(item["id"])
    with writing(conn):
        known = _own_item(api, conn, user, original["sha256"], True)
        if known and done:
            done(conn, known)
    if known:
        return Kept(known, False)
    check_room(api, conn, user["id"], original["size_bytes"])
    item_id = item_id or str(uuid.uuid4())
    with arriving(api, item_id) as path:
        file = _link_or_copy(api, original, path)
        return store(api, conn, user, item_id, file, original["original_filename"], _same_details(item), original=original, by="copy", done=done)
