from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple

import fsutil
import library_files
import reading_shelf

LOG = logging.getLogger("vault")

SECOND_COPY = "the library has this edition in another file"
CUT_APART = "a set that became its single books"
MADE_ELSEWHERE = "made into a file for reading"
INCOMING = ".incoming-"
STORED = "original"
BLOCK_BYTES = 1024 * 1024
HUE_STEP = 1.4
IN_USE_SECONDS = 5.0
SETTLED = ("review", "ready", "failed")
OF_THE_OWNER = frozenset((
    "id", "owner_id", "visibility", "published_at", "created_at", "updated_at",
    "deleted_at", "deleted_by", "moderated_at", "moderation_note", "purge_after",
))
OF_THE_STORE = frozenset(("storage_key", "sha256", "extension", "size_bytes"))
OF_THE_FILE = (
    "page_count", "cover_key", "cover_mime_type", "cover_size_bytes",
    "cover_sha256", "cover_width", "cover_height", "cover_created_at",
)
PUBLIC = "i.visibility='public' AND i.deleted_at IS NULL"
SHARED = (
    "SELECT i.id, f.storage_key FROM items i JOIN item_files f ON f.item_id=i.id LEFT JOIN kept_books k ON k.item_id=i.id AND k.user_id=:user "
    f"WHERE f.sha256=:sha256 AND {PUBLIC} AND i.owner_id<>:user AND i.id<>:but ORDER BY k.item_id IS NULL, i.id<>:first, i.created_at, i.id"
)
LEFT_ALONE = f"SELECT DISTINCT k.item_id FROM kept_books k JOIN items i ON i.id=k.item_id WHERE NOT ({PUBLIC})"
DOUBLES = (
    "SELECT own.id AS own_id, own.owner_id, own.created_at, i.id AS shared_id, mine.storage_key AS own_key, f.storage_key, f.size_bytes, f.sha256 "
    "FROM items own JOIN item_files mine ON mine.item_id=own.id JOIN item_files f ON f.sha256=mine.sha256 JOIN items i ON i.id=f.item_id "
    f"WHERE own.visibility='private' AND own.deleted_at IS NULL AND own.metadata_state IN {SETTLED} AND {PUBLIC} AND i.owner_id<>own.owner_id "
    "AND mine.storage_key LIKE 'uploads/%' AND (:own IS NULL OR own.id=:own AND i.id=:shared) ORDER BY own.id, i.created_at, i.id"
)
WITHOUT_A_SUM = "SELECT f.sha256, MIN(f.storage_key) AS storage_key FROM item_files f LEFT JOIN file_sums s USING (sha256) WHERE s.sha256 IS NULL GROUP BY f.sha256"
MADE_BY_THE_LIBRARY = (
    "SELECT 1 FROM audit_log WHERE target_id=:item AND action='item.upload' AND json_extract(detail_json,'$.by')='arrival' "
    "AND NOT EXISTS (SELECT 1 FROM audit_log WHERE target_id=:item AND action IN ('item.update','item.suggestion.accept'))"
)
CHANGED_BY_THE_OWNER = "SELECT detail_json FROM audit_log WHERE target_id=? AND actor_user_id=? AND action='item.update' AND json_extract(detail_json,'$.renamed') IS NULL"


class Refused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class File(NamedTuple):
    path: Path
    size: int
    sha256: str
    md5: str | None = None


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
    digest, sum_, size = hashlib.sha256(), hashlib.md5(), 0
    with path.open("wb") as out:
        for block in blocks:
            out.write(block)
            digest.update(block)
            sum_.update(block)
            size += len(block)
        out.flush()
        os.fsync(out.fileno())
    return File(path, size, digest.hexdigest(), sum_.hexdigest())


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


def _said_at_the_end(conn: sqlite3.Connection, item_id: str) -> dict:
    gone = conn.execute("SELECT detail_json FROM audit_log WHERE action='item.delete' AND target_id=? ORDER BY id DESC LIMIT 1", (item_id,)).fetchone()
    return json.loads(gone["detail_json"] or "{}") if gone else {}


def kept_instead(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    said = _said_at_the_end(conn, item_id)
    if said.get("reason") != SECOND_COPY:
        return None
    return conn.execute("SELECT k.* FROM items k JOIN items i ON i.id=? WHERE k.id=? AND k.deleted_at IS NULL AND k.owner_id=i.owner_id", (item_id, said.get("kept"))).fetchone()


def _own_item(api, conn: sqlite3.Connection, user, sha256: str, from_trash: bool, but: str) -> str | None:
    for item in conn.execute(
        "SELECT i.* FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.owner_id=? AND f.sha256=? AND i.id<>? "
        "ORDER BY i.deleted_at IS NOT NULL, i.created_at, i.id", (user["id"], sha256, but),
    ).fetchall():
        if item["deleted_at"] is None:
            return item["id"]
        if from_trash and _said_at_the_end(conn, item["id"]).get("reason") == CUT_APART:
            continue
        if from_trash and (kept := kept_instead(conn, item["id"])):
            return kept["id"]
        if from_trash and restorable(api, user, item):
            restore(api, conn, user["id"], item["id"])
            return item["id"]
    return None


def is_there(api, storage_key: str) -> bool:
    return os.path.isfile(api._long_path(api.resolve_storage_path(storage_key)))


def refer(api, conn: sqlite3.Connection, user_id: int, item_id: str, details: str = "{}", kept_at: str | None = None) -> bool:
    return conn.execute(
        "INSERT OR IGNORE INTO kept_books(user_id,item_id,details,kept_at) VALUES(?,?,?,?)", (user_id, item_id, details, kept_at or api.now_iso()),
    ).rowcount > 0


def reference(conn: sqlite3.Connection, user_id: int, item_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM kept_books WHERE user_id=? AND item_id=?", (user_id, item_id)).fetchone()


def _shared(api, conn: sqlite3.Connection, user_id: int, sha256: str, *, first: str = "", but: str = "") -> str | None:
    rows = conn.execute(SHARED, {"user": user_id, "sha256": sha256, "first": first, "but": but})
    return next((row["id"] for row in rows.fetchall() if is_there(api, row["storage_key"])), None)


def after_the_cut(conn: sqlite3.Connection, sha256: str) -> str:
    row = conn.execute("SELECT made FROM page_cuts WHERE sha256=? AND made IS NOT NULL AND EXISTS (SELECT 1 FROM item_files WHERE sha256=made)", (sha256,)).fetchone()
    return row["made"] if row else sha256


def note_origin(conn: sqlite3.Connection, sha256: str, md5: str, item_id: str) -> None:
    stored = conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (item_id,)).fetchone()
    if not stored or stored["sha256"] == sha256:
        return
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    conn.execute(
        "INSERT INTO page_cuts(sha256,status,made,reason,available_at,created_at,finished_at) VALUES(?1,'cut',?2,?3,?4,?4,?4) "
        "ON CONFLICT(sha256) DO UPDATE SET status='cut', made=excluded.made, reason=excluded.reason, finished_at=excluded.finished_at", (sha256, stored["sha256"], MADE_ELSEWHERE, stamp))
    conn.execute("INSERT OR IGNORE INTO file_sums(sha256,md5) VALUES(?,?)", (sha256, md5))


def _in_the_vault(api, conn: sqlite3.Connection, user, sha256: str, from_trash: bool, *, first: str = "", leaving: str = "") -> Kept | None:
    sha256 = after_the_cut(conn, sha256)
    own_id = _own_item(api, conn, user, sha256, from_trash, leaving)
    if own_id or leaving:
        return Kept(own_id, False) if own_id else None
    shared_id = _shared(api, conn, user["id"], sha256, first=first)
    return Kept(shared_id, refer(api, conn, user["id"], shared_id)) if shared_id else None


def keep(api, conn: sqlite3.Connection, user, item_id: str, done: Done | None = None) -> Kept:
    stored = conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (item_id,)).fetchone()
    with writing(conn):
        kept = stored and _in_the_vault(api, conn, user, stored["sha256"], True, first=item_id)
        if not kept:
            raise FileNotFoundError(item_id)
        if done:
            done(conn, kept.item_id)
    return kept


def store(
    api, conn: sqlite3.Connection, user, item_id: str, file: File, name: str, item: dict[str, Any], *,
    original: sqlite3.Row | None = None, leaving: str = "", from_trash: bool = True, by: str | None = None, done: Done | None = None,
) -> Kept:
    extension = original["extension"] if original else api.ext_of(name)
    if not original and (extension not in api.ALLOWED_EXT.get(item["kind"], ()) or not api.sniff_file(file.path, extension)):
        raise Refused("unreadable")
    ending = re.sub(r"[^a-z0-9.]", "", extension.lower()).strip(".")
    target = file.path.with_name(f"{STORED}.{ending}" if ending else STORED)
    twin = _same_bytes(api, conn, file)
    try:
        with writing(conn):
            kept = _in_the_vault(api, conn, user, file.sha256, from_trash, leaving=leaving)
            if not kept:
                if not leaving:
                    check_room(api, conn, user["id"], file.size)
                if not (twin and _linked(twin, target)):
                    os.replace(file.path, target)
                _add(api, conn, user, item_id, file, target.name, name, extension, item, original, by)
                kept = Kept(item_id, True)
            if done:
                done(conn, kept.item_id)
    except BaseException:
        with contextlib.suppress(OSError):
            target.unlink(missing_ok=True)
        raise
    return kept


def _add(api, conn, user, item_id, file, stored_name, name, extension, item, original, by) -> None:
    stamp = api.now_iso()
    public = item.get("visibility") == "public"
    state = item.get("metadata_state", "queued")
    reading_shelf.keep_name(conn, user["id"], file.sha256)
    if file.md5:
        conn.execute("INSERT OR IGNORE INTO file_sums(sha256,md5) VALUES(?,?)", (file.sha256, file.md5))
    put(conn, "items", {
        "created_at": stamp, **item, "id": item_id, "owner_id": user["id"], "visibility": "public" if public else "private",
        "metadata_state": state, "published_at": stamp if public else None, "updated_at": stamp,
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


def _linked(source: str, target: Path) -> bool:
    try:
        os.link(source, target)
    except OSError:
        return False
    return True


def _same_bytes(api, conn: sqlite3.Connection, file: File) -> str | None:
    for row in conn.execute(
        "SELECT storage_key, sha256 FROM item_files WHERE sha256=? AND substr(storage_key,1,?)=?", (file.sha256, len(api.UPLOAD_KEY_PREFIX), api.UPLOAD_KEY_PREFIX),
    ).fetchall():
        path = api._long_path(api.resolve_storage_path(row["storage_key"]))
        with contextlib.suppress(OSError):
            if os.path.samefile(path, file.path):
                return None
        if _is_whole(api, row):
            return path
    return None


def is_as_the_library_made_it(conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
    return item["metadata_state"] in SETTLED and conn.execute(MADE_BY_THE_LIBRARY, {"item": item["id"]}).fetchone() is not None


def share(api, conn: sqlite3.Connection, user, item_id: str, held: sqlite3.Row, name: str, values: dict[str, Any], done: Done) -> Kept:
    original = conn.execute("SELECT * FROM item_files WHERE item_id=?", (held["id"],)).fetchone()
    is_ours = is_as_the_library_made_it(conn, held)
    if not _is_whole(api, original):
        raise OSError("The stored file is damaged.")
    with arriving(api, item_id) as path:
        file = _link_or_copy(api, conn, original, path)
        details = _same_details(api, held, None) if is_ours else values
        return store(api, conn, user, item_id, file, name, details, original=original if is_ours else None, by="arrival", done=done)


def _same_details(api, item: sqlite3.Row, kept: sqlite3.Row | None) -> dict[str, Any]:
    changed = json.loads(kept["details"]) if kept else {}
    return {
        **{column: item[column] for column in item.keys() if column not in OF_THE_OWNER | OF_THE_STORE},
        **{api.META_FIELDS[name][0]: json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value for name, value in changed.items()},
        "metadata_state": item["metadata_state"] if item["metadata_state"] in SETTLED else "queued",
        **({"created_at": kept["kept_at"]} if kept else {}),
    }


def _link_or_copy(api, conn: sqlite3.Connection, original: sqlite3.Row, path: Path) -> File:
    for same in conn.execute(
        "SELECT storage_key FROM item_files WHERE sha256=? AND substr(storage_key,1,?)=? ORDER BY item_id<>?",
        (original["sha256"], len(api.UPLOAD_KEY_PREFIX), api.UPLOAD_KEY_PREFIX, original["item_id"]),
    ).fetchall():
        with contextlib.suppress(OSError):
            os.link(api._long_path(api.resolve_storage_path(same["storage_key"])), path)
            return File(path, original["size_bytes"], original["sha256"])
    with open(api._long_path(api.resolve_storage_path(original["storage_key"])), "rb") as stream:
        return write(path, iter(lambda: stream.read(BLOCK_BYTES), b""))


def _move_reference(conn: sqlite3.Connection, user_id: int, item_id: str, to: str) -> None:
    conn.execute("DELETE FROM kept_books WHERE user_id=? AND item_id=?", (user_id, item_id))
    conn.execute("UPDATE arrivals SET item_id=? WHERE user_id=? AND item_id=?", (to, user_id, item_id))


def _take_names(api, conn: sqlite3.Connection, user_id: int, source_id: str, item_id: str) -> None:
    for row in conn.execute("SELECT found, result, details FROM arrivals WHERE item_id=? AND user_id<>?", (source_id, user_id)).fetchall():
        conn.execute(
            "INSERT OR IGNORE INTO arrivals(id,user_id,found,result,details,state,item_id,created_at) VALUES(?,?,?,?,?,'ready',?,?)",
            (str(uuid.uuid4()), user_id, row["found"], row["result"], row["details"], item_id, api.now_iso()),
        )


def part(api, conn: sqlite3.Connection, user, item: sqlite3.Row) -> None:
    original = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item["id"],)).fetchone()
    kept = reference(conn, user["id"], item["id"])
    twin = _shared(api, conn, user["id"], original["sha256"], but=item["id"])
    if twin:
        with writing(conn):
            if kept:
                refer(api, conn, user["id"], twin, kept["details"], kept["kept_at"])
            _move_reference(conn, user["id"], item["id"], twin)
        return

    def done(held: sqlite3.Connection, own_id: str) -> None:
        if kept and kept["details"] != "{}":
            api.audit(held, user["id"], "item.update", "item", own_id, {"fields": [*json.loads(kept["details"])]})
        _move_reference(held, user["id"], item["id"], own_id)
        _take_names(api, held, user["id"], item["id"], own_id)

    item_id = str(uuid.uuid4())
    with arriving(api, item_id) as path:
        file = _link_or_copy(api, conn, original, path)
        store(api, conn, user, item_id, file, original["original_filename"], _same_details(api, item, kept), original=original, leaving=item["id"], by="copy", done=done)


def let_go(api, conn: sqlite3.Connection, item_id: str) -> None:
    item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    for user in conn.execute("SELECT u.* FROM kept_books k JOIN users u ON u.id=k.user_id WHERE k.item_id=? ORDER BY k.kept_at", (item_id,)).fetchall():
        try:
            part(api, conn, user, item)
        except OSError as problem:
            LOG.warning("A kept book could not go to its member: %s, %s", item_id, type(problem).__name__)


def discard(api, item_id: str, storage_key: str) -> bool:
    if not storage_key.startswith(f"{api.UPLOAD_KEY_PREFIX}{item_id}/"):
        return True
    target = api._long_path(api.resolve_storage_path(storage_key))
    try:
        fsutil.remove_with_retry(target, total_seconds=IN_USE_SECONDS, interval=0.05)
        os.rmdir(os.path.dirname(target))
    except OSError:
        return False
    return True


def _is_whole(api, row: sqlite3.Row) -> bool:
    digest = hashlib.sha256()
    try:
        with open(api._long_path(api.resolve_storage_path(row["storage_key"])), "rb") as stream:
            while block := stream.read(BLOCK_BYTES):
                digest.update(block)
    except OSError:
        return False
    return digest.hexdigest() == row["sha256"]


def _own_words(api, conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    edits = [json.loads(edit["detail_json"]).get("fields", api.META_FIELDS) for edit in conn.execute(CHANGED_BY_THE_OWNER, (row["own_id"], row["owner_id"]))]
    own, shared = (api.meta_of(conn.execute("SELECT * FROM items WHERE id=?", (row[name],)).fetchone()) for name in ("own_id", "shared_id"))
    return json.dumps({name: own[name] for name in api.META_FIELDS if any(name in fields for fields in edits) and own[name] and own[name] != shared[name]}, ensure_ascii=False)


def _fold(api, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    with writing(conn):
        if not conn.execute(DOUBLES, {"own": row["own_id"], "shared": row["shared_id"]}).fetchone():
            return
        refer(api, conn, row["owner_id"], row["shared_id"], _own_words(api, conn, row), row["created_at"])
        conn.execute("UPDATE arrivals SET item_id=? WHERE user_id=? AND item_id=?", (row["shared_id"], row["owner_id"], row["own_id"]))
        conn.execute("DELETE FROM items WHERE id=?", (row["own_id"],))
        api.audit(conn, None, "item.delete", "item", row["own_id"], {"same_as": row["shared_id"]})
    discard(api, row["own_id"], row["own_key"])


def note_sums(api, conn: sqlite3.Connection, unreadable: set[str], is_over: Callable[[], bool]) -> bool:
    sums = []
    rows = [row for row in conn.execute(WITHOUT_A_SUM).fetchall() if row["storage_key"] not in unreadable]
    for row in rows:
        if is_over():
            break
        md5 = hashlib.md5()
        try:
            with open(api._long_path(api.resolve_storage_path(row["storage_key"])), "rb") as stream:
                while block := stream.read(BLOCK_BYTES):
                    md5.update(block)
            sums.append((row["sha256"], md5.hexdigest()))
        except OSError:
            unreadable.add(row["storage_key"])
    with writing(conn):
        conn.executemany("INSERT OR IGNORE INTO file_sums(sha256,md5) SELECT ?1, ?2 WHERE EXISTS (SELECT 1 FROM item_files WHERE sha256=?1)", sums)
    return len(sums) < len(rows)


def tidy(api, conn: sqlite3.Connection) -> None:
    for row in conn.execute(LEFT_ALONE).fetchall():
        let_go(api, conn, row["item_id"])
    folded: set[str] = set()
    for row in conn.execute(DOUBLES, {"own": None, "shared": None}).fetchall():
        if row["own_id"] not in folded and _is_whole(api, row):
            _fold(api, conn, row)
            folded.add(row["own_id"])
