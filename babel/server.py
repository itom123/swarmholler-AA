from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import logging
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

ROOT = Path(__file__).resolve().parent
if str(ROOT.parent) not in sys.path:
    sys.path.append(str(ROOT.parent))

if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

import admin_settings  # noqa: E402
import arrivals  # noqa: E402
import backlog  # noqa: E402
import beta  # noqa: E402
import beyond  # noqa: E402
import book_pages  # noqa: E402
import desk  # noqa: E402
import desk_keys  # noqa: E402
import doors  # noqa: E402
import covers  # noqa: E402
import instance_lock  # noqa: E402
from data_home import data_root  # noqa: E402
import deep_index  # noqa: E402
from library_feed import OF_FILES, LibraryFeed, as_kept  # noqa: E402
import jackets
import metadata_quality  # noqa: E402
import original_pages  # noqa: E402
import paper_api  # noqa: E402
import paper_index  # noqa: E402
import page_reports  # noqa: E402
import precedent_shelf  # noqa: E402
import reading_shelf  # noqa: E402
import recognise  # noqa: E402
import shared_accounts
import site_icons  # noqa: E402
import tablet  # noqa: E402
import traffic  # noqa: E402
import upload_pieces  # noqa: E402
import translation_api  # noqa: E402
from translator import Translator  # noqa: E402
from typefaces import Typefaces  # noqa: E402
from xray import Xrays  # noqa: E402
from reader_engine import ReaderEngine  # noqa: E402
import repository_api  # noqa: E402
from request_activity import RequestActivity  # noqa: E402
from served_page import ServedPage, pack  # noqa: E402
import vault  # noqa: E402

HOME = data_root() / "babel"
DATA_DIR = Path(os.environ.get("BABEL_DATA_DIR", str(HOME / "data"))).resolve()
DB_PATH = DATA_DIR / "user-library.sqlite3"
VAULT = DATA_DIR / "vault"
UPLOADS = VAULT / "uploads"
READING_ROOM_ROOT = Path(os.environ.get("BABEL_READING_ROOM_ROOT", r"I:\The Reading Room")).resolve()
BACKUPS = DATA_DIR / "backups"
MAIL_PREVIEW = DATA_DIR / "mail-preview"
SCHEMA_PATH = ROOT / "schema.sql"
DIST = Path(os.environ.get("BABEL_PAGE") or ROOT / "frontend" / "dist-live" / "index.html")
ACTIVITY = RequestActivity()
PAGE = ServedPage()
READER = ReaderEngine()
FACES = Typefaces()
TRANSLATOR = Translator()
XRAYS = Xrays(TRANSLATOR)
SERVICE_LOCK_WAIT_SECONDS = 20
LEGACY_ORIGIN = os.environ.get("BABEL_LEGACY_ORIGIN", "http://127.0.0.1:8743")
DOORS = doors.Known(functools.partial(doors.ask_catalogues, origin=LEGACY_ORIGIN))
PUBLIC_ORIGIN = os.environ.get("BABEL_PUBLIC_ORIGIN", "").rstrip("/")
MAIL_FROM = os.environ.get("BABEL_MAIL_FROM", "The Library of Babel <noreply@a-v-a-n-t-g-a-r-d-e.com>")
MAIL_REPLY_TO = os.environ.get("BABEL_MAIL_REPLY_TO", "hello@a-v-a-n-t-g-a-r-d-e.com")
ADMIN_EMAIL = os.environ.get("BABEL_ADMIN_NOTIFY_EMAIL", MAIL_REPLY_TO)
SESSION_COOKIE = "babel_session"
CSRF_COOKIE = "babel_csrf"
SESSION_IDLE_HOURS = int(os.environ.get("BABEL_SESSION_IDLE_HOURS", "168"))
SESSION_ABS_HOURS = int(os.environ.get("BABEL_SESSION_ABSOLUTE_HOURS", "720"))
HASHING_AT_ONCE = 2


class QueuedHasher(PasswordHasher):
    _turn = threading.BoundedSemaphore(HASHING_AT_ONCE)

    def hash(self, *args, **options):
        with self._turn:
            return super().hash(*args, **options)

    def verify(self, *args, **options):
        with self._turn:
            return super().verify(*args, **options)


ARGON = QueuedHasher(time_cost=2, memory_cost=65536, parallelism=1, hash_len=32, salt_len=16)
MiB = 1024 * 1024
GiB = 1024 * MiB
RESERVED_USERNAMES = {"admin", "administrator", "api", "me", "login", "logout", "register", "waitlist", "library", "root", "support", "u", "item", "items", "static", "assets", "favicon.ico"}
ALLOWED_EXT = {"book": {"pdf", "epub", "mobi", "azw", "azw3", "fb2", "djvu", "txt"}, "journal": {"pdf", "epub", "djvu"}}
MIME_BY_EXT = {"pdf": "application/pdf", "epub": "application/epub+zip", "mobi": "application/x-mobipocket-ebook", "azw": "application/vnd.amazon.ebook", "azw3": "application/vnd.amazon.ebook", "fb2": "application/x-fictionbook+xml", "djvu": "image/vnd.djvu", "txt": "text/plain; charset=utf-8"}
INLINE_TYPES = frozenset(("application/pdf", "text/plain", "image/png", "image/jpeg", "image/gif", "image/webp", "audio/mpeg", "audio/mp4", "audio/wav", "video/mp4", "video/webm", "video/quicktime"))
ALL_ITEM_KINDS = ("book", "journal", "document", "media", "image")
MAX_JSON = 2 * MiB
RELAYED_HEADERS = frozenset(("content-type", "content-disposition", "accept-ranges", "content-range", "last-modified", "etag", "cache-control", "x-client-token"))
META_FIELDS = {
    "title": ("title", "str"), "subtitle": ("subtitle", "str"), "authors": ("authors", "list"), "language": ("language", "str"),
    "year": ("year", "year"), "publisher": ("publisher", "str"), "isbn": ("isbn", "str"), "journalName": ("journal_name", "str"),
    "issn": ("issn", "str"), "volume": ("volume", "str"), "issue": ("issue", "str"), "pages": ("pages", "str"),
    "doi": ("doi", "str"), "abstract": ("abstract", "str"), "keywords": ("keywords", "list"), "subjects": ("subjects", "list"),
    "description": ("description", "str"),
}
META_REVERSE = {v[0]: k for k, v in META_FIELDS.items()}


def now_iso() -> str:
    return moment()


def moment(milliseconds: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(milliseconds=milliseconds)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def iso_after(seconds: float = 0, minutes: float = 0, hours: float = 0, days: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds, minutes=minutes, hours=hours, days=days)).strftime("%Y-%m-%dT%H:%M:%S.") + "000Z"


def ms(value) -> int | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        d = datetime.fromisoformat(text)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp() * 1000)
    except Exception:
        return None


def sha256_hex(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def legacy_client_id(user) -> str:
    key_path = DATA_DIR / ".legacy-client.key"
    try:
        raw = key_path.read_bytes().strip()
    except OSError:
        raw = b""
    if not raw:
        raw = secrets.token_hex(32).encode("ascii")
        try:
            fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
        except FileExistsError:
            raw = key_path.read_bytes().strip()
    digest = hmac.new(raw, ("babel-legacy-client-v1:" + str(user["id"])).encode("utf-8"), hashlib.sha256).hexdigest()
    return "babel-" + digest[:40]


def legacy_admin_call(method: str, path: str, payload: dict | None = None, timeout: float = 120.0):
    headers = {
        "Host": urllib.parse.urlsplit(LEGACY_ORIGIN).netloc,
        "Origin": LEGACY_ORIGIN,
        "Accept": "application/json",
        "X-Swarmholler-Admin": "1",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(LEGACY_ORIGIN.rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        code, message = "legacy_error", "The live lookup service refused that request."
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
            err = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(err, dict):
                code = str(err.get("code") or code)[:60]
                message = str(err.get("message") or message)[:300]
            elif isinstance(err, str):
                message = err[:300]
        except Exception:
            pass
        raise ApiError(exc.code or 502, code, message)
    except Exception:
        raise ApiError(502, "legacy_unavailable", "The live lookup service is not answering right now.")
    try:
        return json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:
        raise ApiError(502, "legacy_unavailable", "The live lookup service gave an unexpected answer.")


_LIVE_USAGE_LOCK = threading.Lock()
_LIVE_USAGE_CACHE = {"at": 0.0, "usage": {}, "default": 10}


def live_usage_snapshot(max_age: float = 3.0) -> dict:
    now = time.monotonic()
    with _LIVE_USAGE_LOCK:
        if _LIVE_USAGE_CACHE["at"] and now - _LIVE_USAGE_CACHE["at"] < max_age:
            return {"usage": dict(_LIVE_USAGE_CACHE["usage"]), "default": _LIVE_USAGE_CACHE["default"]}
    try:
        payload = legacy_admin_call("GET", "/api/admin/live", timeout=10.0)
        if isinstance(payload, dict):
            usage: dict[str, dict[str, int]] = {}
            raw_usage = payload.get("client_usage")
            if isinstance(raw_usage, dict):
                for key, value in raw_usage.items():
                    try:
                        used = int(value.get("used") if isinstance(value, dict) else value)
                    except (TypeError, ValueError, AttributeError):
                        continue
                    if str(key) and used > 0:
                        entry: dict[str, int | float] = {"used": used}
                        if isinstance(value, dict):
                            try:
                                reset_at = float(value.get("reset_at"))
                                if reset_at > 0:
                                    entry["reset_at"] = reset_at
                            except (TypeError, ValueError):
                                pass
                        usage[str(key)] = entry
            flags = payload.get("flags") if isinstance(payload.get("flags"), dict) else {}
            try:
                default = max(0, min(1000, int(flags.get("per_client_daily_downloads", 10))))
            except (TypeError, ValueError):
                default = 10
            with _LIVE_USAGE_LOCK:
                _LIVE_USAGE_CACHE.update({"at": now, "usage": usage, "default": default})
            return {"usage": usage, "default": default}
    except Exception:
        pass
    with _LIVE_USAGE_LOCK:
        return {"usage": dict(_LIVE_USAGE_CACHE["usage"]), "default": _LIVE_USAGE_CACHE["default"]}


def user_live_limit(conn: sqlite3.Connection, uid: int) -> int | None:
    try:
        row = conn.execute("SELECT daily_limit FROM user_live_limits WHERE user_id=?", (uid,)).fetchone()
        return int(row["daily_limit"]) if row else None
    except sqlite3.Error:
        return None


def live_limit_of(conn: sqlite3.Connection, user) -> int | None:
    return -1 if user["role"] == "admin" else user_live_limit(conn, user["id"])


LIVE_MODES = ("zlive", "manycopies", "proquest")


def rows_in(data: bytes) -> int | None:
    try:
        found = json.loads(data)
    except ValueError:
        return None
    return len(found) if isinstance(found, list) else None


def job_request(client: str, live_limit: int | None, asked: dict) -> dict:
    request = {**asked, "client": client}
    request.pop("client_limit", None)
    if request.get("mode") == "zlive" and live_limit is not None:
        request["client_limit"] = live_limit
    return request


def token_raw(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def load_env_file() -> None:
    for name in (".env", ".env.local", "secrets.env"):
        p = HOME / name
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ and v and not v.startswith("<"):
                os.environ[k] = v


def db(shared: bool = False) -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10, check_same_thread=not shared)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    global DATA_DIR, DB_PATH, VAULT, UPLOADS, READING_ROOM_ROOT, BACKUPS, MAIL_PREVIEW, PUBLIC_ORIGIN, MAIL_FROM, MAIL_REPLY_TO, ADMIN_EMAIL
    DATA_DIR = Path(os.environ.get("BABEL_DATA_DIR", str(HOME / "data"))).resolve()
    DB_PATH = DATA_DIR / "user-library.sqlite3"
    VAULT = DATA_DIR / "vault"
    UPLOADS = VAULT / "uploads"
    READING_ROOM_ROOT = Path(os.environ.get("BABEL_READING_ROOM_ROOT", r"I:\The Reading Room")).resolve()
    BACKUPS = DATA_DIR / "backups"
    MAIL_PREVIEW = DATA_DIR / "mail-preview"
    PUBLIC_ORIGIN = os.environ.get("BABEL_PUBLIC_ORIGIN", "https://library.a-v-a-n-t-g-a-r-d-e.com").rstrip("/")
    MAIL_FROM = os.environ.get("BABEL_MAIL_FROM", MAIL_FROM)
    MAIL_REPLY_TO = os.environ.get("BABEL_MAIL_REPLY_TO", MAIL_REPLY_TO)
    ADMIN_EMAIL = os.environ.get("BABEL_ADMIN_NOTIFY_EMAIL", MAIL_REPLY_TO)
    for d in (DATA_DIR, VAULT, UPLOADS, BACKUPS, MAIL_PREVIEW):
        d.mkdir(parents=True, exist_ok=True)
    conn = db()
    try:
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='audit_log'").fetchone()
        if row and "'live.fetch.request'" not in (row["sql"] or ""):
            conn.executescript(
                """
                PRAGMA foreign_keys=OFF;
                BEGIN IMMEDIATE;
                ALTER TABLE audit_log RENAME TO audit_log_pre_live;
                CREATE TABLE audit_log (
                  id             INTEGER PRIMARY KEY,
                  actor_user_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
                  action         TEXT NOT NULL CHECK (action IN (
                                   'waitlist.submit', 'waitlist.verify', 'waitlist.approve',
                                   'waitlist.reject', 'waitlist.reopen',
                                   'invitation.create', 'invitation.resend', 'invitation.revoke',
                                   'invitation.use', 'registration.complete',
                                   'session.login', 'session.logout', 'password.change',
                                   'password.reset.request', 'password.reset.complete',
                                   'profile.update', 'email.change.request',
                                   'email.change.verify', 'email.change.apply',
                                   'item.upload', 'item.update', 'item.publish',
                                   'item.unpublish', 'item.delete', 'item.restore',
                                   'item.suggestion.accept', 'worker.retry',
                                   'user.bootstrap_admin', 'user.suspend', 'user.reactivate', 'user.grant_admin',
                                   'user.revoke_admin', 'user.send_reset',
                                   'item.moderate.unpublish', 'item.moderate.restore_public',
                                   'item.moderate.remove', 'settings.update',
                                   'outbox.retry', 'outbox.cancel', 'database.backup',
                                   'database.write',
                                   'live.fetch.request', 'live.fetch.ready', 'live.fetch.failed',
                                   'live.settings.update', 'live.cache.clear'
                                 )),
                  target_type    TEXT,
                  target_id      TEXT,
                  detail_json    TEXT NOT NULL DEFAULT '{}'
                                 CHECK (json_valid(detail_json) AND json_type(detail_json) = 'object'),
                  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                INSERT INTO audit_log(id, actor_user_id, action, target_type, target_id, detail_json, created_at)
                  SELECT id, actor_user_id, action, target_type, target_id, detail_json, created_at FROM audit_log_pre_live;
                DROP TABLE audit_log_pre_live;
                COMMIT;
                PRAGMA foreign_keys=ON;
                """
            )
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        reading_shelf.move_to_files(conn, schema)
        is_new = not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='page_cuts'").fetchone()
        conn.executescript(schema)
        conn.commit()
        if is_new:
            _leave_known_pages(conn)
        _add_column(conn, "users", "account_scope", "TEXT NOT NULL DEFAULT 'library' CHECK (account_scope IN ('library','shared'))")
        shared_accounts.init_schema(conn)
        _add_scan_mark(conn)
        _add_column(conn, "cover_searches", "is_named", "INTEGER NOT NULL DEFAULT 0 CHECK (is_named IN (0, 1))")
        _add_column(conn, "reading_room_remote_files", "resource_key", "TEXT")
        _add_column(conn, "tablet_keys", "can_send", "INTEGER NOT NULL DEFAULT 0 CHECK (can_send IN (0, 1))")
        _migrate_reading_room_schema(conn)
        conn.executescript(schema)
        _migrate_items_fts_trigger(conn)
        reconcile_enrichment_status(conn)
        _refresh_reading_room_metadata(conn)
    finally:
        conn.close()


def _migrate_reading_room_schema(conn: sqlite3.Connection) -> None:
    items_sql = (conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='items'").fetchone() or [""])[0] or ""
    files_sql = (conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='item_files'").fetchone() or [""])[0] or ""
    need_items = "'document'" not in items_sql
    need_files = "CHECK (extension" in files_sql or "CHECK(extension" in files_sql
    if not need_items and not need_files:
        return
    conn.commit()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        conn.execute("BEGIN IMMEDIATE")
        if need_items:
            for trigger in ("items_fts_after_insert", "items_fts_after_delete", "items_fts_after_update", "items_touch_updated_at"):
                conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            conn.execute("ALTER TABLE items RENAME TO items_old_reading_room")
            conn.execute(
                """
                CREATE TABLE items (
                  id                TEXT PRIMARY KEY,
                  owner_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                  kind              TEXT NOT NULL CHECK (kind IN ('book', 'journal', 'document', 'media', 'image')),
                  title             TEXT,
                  subtitle          TEXT,
                  authors           TEXT NOT NULL DEFAULT '[]'
                                    CHECK (json_valid(authors) AND json_type(authors) = 'array'),
                  language          TEXT,
                  year              INTEGER CHECK (year IS NULL OR (year BETWEEN 1000 AND 2100)),
                  publisher         TEXT,
                  isbn              TEXT,
                  journal_name      TEXT,
                  issn              TEXT,
                  volume            TEXT,
                  issue             TEXT,
                  pages             TEXT,
                  doi               TEXT,
                  abstract          TEXT,
                  keywords          TEXT NOT NULL DEFAULT '[]'
                                    CHECK (json_valid(keywords) AND json_type(keywords) = 'array'),
                  subjects          TEXT NOT NULL DEFAULT '[]'
                                    CHECK (json_valid(subjects) AND json_type(subjects) = 'array'),
                  description       TEXT,
                  extra             TEXT NOT NULL DEFAULT '{}'
                                    CHECK (json_valid(extra) AND json_type(extra) = 'object'),
                  visibility        TEXT NOT NULL DEFAULT 'private'
                                    CHECK (visibility IN ('private', 'public')),
                  metadata_state    TEXT NOT NULL DEFAULT 'draft'
                                    CHECK (metadata_state IN ('draft', 'queued', 'enriching', 'review', 'ready', 'failed')),
                  published_at      TEXT,
                  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                  updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                  deleted_at        TEXT,
                  deleted_by        INTEGER REFERENCES users(id) ON DELETE SET NULL,
                  moderated_at      TEXT,
                  moderation_note   TEXT,
                  purge_after       TEXT
                )
                """
            )
            cols = ("rowid,id,owner_id,kind,title,subtitle,authors,language,year,publisher,isbn,journal_name,issn,volume,issue,pages,doi,abstract,keywords,subjects,description,extra,visibility,metadata_state,published_at,created_at,updated_at,deleted_at,deleted_by,moderated_at,moderation_note,purge_after")
            conn.execute(f"INSERT INTO items({cols}) SELECT {cols} FROM items_old_reading_room")
            conn.execute("DROP TABLE items_old_reading_room")
            for statement in (
                "CREATE INDEX IF NOT EXISTS items_owner_created ON items(owner_id, created_at DESC)",
                "CREATE INDEX IF NOT EXISTS items_public_published ON items(visibility, published_at DESC) WHERE deleted_at IS NULL",
                "CREATE INDEX IF NOT EXISTS items_metadata_state ON items(metadata_state, updated_at DESC) WHERE deleted_at IS NULL",
                "CREATE INDEX IF NOT EXISTS items_purge_after ON items(purge_after) WHERE deleted_at IS NOT NULL AND purge_after IS NOT NULL",
                "CREATE INDEX IF NOT EXISTS items_moderated ON items(moderated_at DESC) WHERE moderated_at IS NOT NULL",
                "CREATE TRIGGER IF NOT EXISTS items_fts_after_insert AFTER INSERT ON items BEGIN INSERT INTO items_fts(rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description) VALUES (new.rowid, new.title, new.subtitle, new.authors, new.journal_name, new.abstract, new.keywords, new.subjects, new.description); END",
                "CREATE TRIGGER IF NOT EXISTS items_fts_after_delete AFTER DELETE ON items BEGIN INSERT INTO items_fts(items_fts, rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description) VALUES ('delete', old.rowid, old.title, old.subtitle, old.authors, old.journal_name, old.abstract, old.keywords, old.subjects, old.description); END",
                "CREATE TRIGGER IF NOT EXISTS items_fts_after_update AFTER UPDATE OF title, subtitle, authors, journal_name, abstract, keywords, subjects, description ON items BEGIN INSERT INTO items_fts(items_fts, rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description) VALUES ('delete', old.rowid, old.title, old.subtitle, old.authors, old.journal_name, old.abstract, old.keywords, old.subjects, old.description); INSERT INTO items_fts(rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description) VALUES (new.rowid, new.title, new.subtitle, new.authors, new.journal_name, new.abstract, new.keywords, new.subjects, new.description); END",
                "CREATE TRIGGER IF NOT EXISTS items_touch_updated_at AFTER UPDATE ON items WHEN NEW.updated_at = OLD.updated_at BEGIN UPDATE items SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id; END",
            ):
                conn.execute(statement)
        if need_files:
            conn.execute("ALTER TABLE item_files RENAME TO item_files_old_reading_room")
            conn.execute(
                """
                CREATE TABLE item_files (
                  id                 TEXT PRIMARY KEY,
                  item_id            TEXT NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE,
                  storage_key        TEXT NOT NULL UNIQUE,
                  original_filename  TEXT NOT NULL,
                  extension          TEXT NOT NULL,
                  mime_type          TEXT NOT NULL,
                  size_bytes         INTEGER NOT NULL CHECK (size_bytes > 0),
                  sha256             TEXT NOT NULL CHECK (length(sha256) = 64),
                  page_count         INTEGER CHECK (page_count IS NULL OR page_count >= 0),
                  cover_key          TEXT,
                  cover_mime_type    TEXT,
                  cover_size_bytes   INTEGER CHECK (cover_size_bytes IS NULL OR cover_size_bytes > 0),
                  cover_sha256       TEXT CHECK (cover_sha256 IS NULL OR length(cover_sha256) = 64),
                  cover_width        INTEGER CHECK (cover_width IS NULL OR cover_width > 0),
                  cover_height       INTEGER CHECK (cover_height IS NULL OR cover_height > 0),
                  cover_created_at   TEXT,
                  created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                )
                """
            )
            cols = "id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,page_count,cover_key,cover_mime_type,cover_size_bytes,cover_sha256,cover_width,cover_height,cover_created_at,created_at"
            conn.execute(f"INSERT INTO item_files({cols}) SELECT {cols} FROM item_files_old_reading_room")
            conn.execute("DROP TABLE item_files_old_reading_room")
            conn.execute("CREATE INDEX IF NOT EXISTS item_files_sha256 ON item_files(sha256)")
            conn.execute("CREATE INDEX IF NOT EXISTS item_files_item ON item_files(item_id)")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")
    if need_items:
        conn.execute("INSERT INTO items_fts(items_fts) VALUES('rebuild')")
        conn.commit()


def _leave_known_pages(conn: sqlite3.Connection) -> None:
    now = now_iso()
    old = "json_extract(i.extra, '$.replaced_file.sha256')"
    conn.execute(
        f"INSERT OR IGNORE INTO page_cuts(sha256,status,made,reason,available_at,created_at,finished_at) SELECT {old},'cut',f.sha256,'replaced by hand',?1,?1,?1 "
        f"FROM item_files f JOIN items i ON i.id=f.item_id WHERE length({old})=64 AND {old}<>f.sha256", (now,))
    conn.execute(
        "INSERT OR IGNORE INTO page_cuts(sha256,status,reason,available_at,created_at,finished_at) "
        "SELECT DISTINCT sha256,'whole','looked at by hand',?1,?1,?1 FROM item_files WHERE extension='pdf'", (now,))
    conn.commit()


def _add_scan_mark(conn: sqlite3.Connection) -> None:
    _add_column(conn, "reading_room_scans", "is_scan", "INTEGER CHECK (is_scan IN (0, 1))")


def _add_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    if any(present["name"] == column for present in conn.execute(f"PRAGMA table_info({table})")):
        return
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        conn.commit()
    except sqlite3.OperationalError as exc:
        if "duplicate column" not in str(exc):
            raise


def _migrate_items_fts_trigger(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='items_fts_after_update'").fetchone()
    if not row or "UPDATE OF" in (row[0] or "").upper():
        return
    cols = "title, subtitle, authors, journal_name, abstract, keywords, subjects, description"
    conn.executescript(
        f"""
        BEGIN IMMEDIATE;
        DROP TRIGGER items_fts_after_update;
        CREATE TRIGGER items_fts_after_update AFTER UPDATE OF {cols} ON items BEGIN
          INSERT INTO items_fts(items_fts, rowid, {cols})
          VALUES ('delete', old.rowid, old.title, old.subtitle, old.authors, old.journal_name, old.abstract, old.keywords, old.subjects, old.description);
          INSERT INTO items_fts(rowid, {cols})
          VALUES (new.rowid, new.title, new.subtitle, new.authors, new.journal_name, new.abstract, new.keywords, new.subjects, new.description);
        END;
        INSERT INTO items_fts(items_fts) VALUES('rebuild');
        COMMIT;
        """
    )


def _refresh_reading_room_metadata(conn: sqlite3.Connection) -> dict[str, int]:
    present = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reading_room_assets'").fetchone()
    if not present:
        return {"seen": 0, "updated": 0, "unchanged": 0, "skipped_edited": 0}
    import reading_room
    stats = reading_room.refresh_derived_metadata(conn)
    if stats["updated"]:
        conn.commit()
    return stats


LAST_SERVED = (
    "WITH served AS (SELECT i.owner_id, MAX(j.finished_at) AS at FROM enrichment_jobs j JOIN items i ON i.id=j.item_id GROUP BY i.owner_id)"
)


def reconcile_enrichment_status(conn: sqlite3.Connection, item_id: str | None = None) -> int:
    sql = """
        SELECT j.id AS job_id, j.item_id, j.status, i.kind, i.metadata_state, s.source, s.payload
        FROM enrichment_jobs j
        JOIN items i ON i.id=j.item_id
        JOIN enrichment_suggestions s ON s.item_id=j.item_id
        WHERE j.id=(SELECT MAX(j2.id) FROM enrichment_jobs j2 WHERE j2.item_id=j.item_id)
          AND j.status IN ('succeeded','needs_review')
          AND i.metadata_state IN ('ready','review')
          AND s.source='model'
          AND json_extract(i.extra,'$.gaps') IS NULL
    """
    params: tuple = ()
    if item_id is not None:
        sql += " AND j.item_id=?"
        params = (item_id,)
    changed = conn.execute(
        "UPDATE enrichment_jobs SET status='succeeded' WHERE status='needs_review' AND item_id IN (SELECT id FROM items WHERE metadata_state='ready')" + (" AND item_id=?" if item_id else ""), params).rowcount
    for row in conn.execute(sql, params).fetchall():
        try:
            payload = json.loads(row["payload"])
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        status = metadata_quality.job_status(payload, row["source"])
        if status == row["status"] or status != "succeeded":
            continue
        state = "ready" if status == "succeeded" else "review"
        now = now_iso()
        conn.execute("UPDATE enrichment_jobs SET status=? WHERE id=?", (status, row["job_id"]))
        conn.execute("UPDATE items SET metadata_state=?, updated_at=? WHERE id=?", (state, now, row["item_id"]))
        changed += 1
    if changed and item_id is None:
        conn.commit()
    return changed


_RAW_INVITES: dict[int, tuple[str, int]] = {}
_RAW_RESETS: dict[int, tuple[str, int]] = {}


def settings(conn: sqlite3.Connection) -> dict:
    out = {}
    for row in conn.execute("SELECT key,value FROM settings"):
        try:
            out[row["key"]] = json.loads(row["value"])
        except Exception:
            out[row["key"]] = None
    return out


def setting(conn: sqlite3.Connection, key: str, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return default


def purge_moment(conn: sqlite3.Connection) -> str | None:
    days = int(setting(conn, "delete_grace_days", 7) or 0)
    return iso_after(days=days) if days > 0 else None


def may_ask_again_at(conn: sqlite3.Connection, email: str) -> str | None:
    days = int(setting(conn, "reject_cooldown_days", 30) or 0)
    row = conn.execute("SELECT status, reviewed_at FROM waitlist_requests WHERE email=? ORDER BY id DESC LIMIT 1", (email,)).fetchone()
    if not days or not row or row["status"] != "rejected" or not row["reviewed_at"]:
        return None
    moment = datetime.fromisoformat(row["reviewed_at"].replace("Z", "+00:00")) + timedelta(days=days)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z") if moment > datetime.now(timezone.utc) else None


def waiting_time(days: int) -> str:
    return "" if days <= 0 else f"{days} day{'' if days == 1 else 's'}"


def set_setting(conn: sqlite3.Connection, key: str, value, actor: int | None = None) -> None:
    conn.execute("UPDATE settings SET value=?, updated_at=?, updated_by=? WHERE key=?", (json.dumps(value), now_iso(), actor, key))


def audit(conn: sqlite3.Connection, actor: int | None, action: str, target_type: str | None = None, target_id: str | None = None, detail: dict | None = None) -> None:
    conn.execute("INSERT INTO audit_log(actor_user_id,action,target_type,target_id,detail_json,created_at) VALUES(?,?,?,?,?,?)", (actor, action, target_type, str(target_id) if target_id is not None else None, json.dumps(detail or {}), now_iso()))


def audit_live_jobs(user_id: int, payload) -> None:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return
    conn = db()
    try:
        for job in jobs:
            if not isinstance(job, dict) or job.get("mode") not in LIVE_MODES:
                continue
            job_id = str(job.get("id") or "")
            status = str(job.get("status") or "")
            if not job_id or status not in ("ready", "failed"):
                continue
            action = "live.fetch.ready" if status == "ready" else "live.fetch.failed"
            exists = conn.execute(
                "SELECT 1 FROM audit_log WHERE action=? AND target_id=? LIMIT 1", (action, job_id)
            ).fetchone()
            if exists:
                continue
            detail = {"status": status}
            audit(conn, user_id, action, "live_job", job_id, detail)
            conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def audit_live_request(user_id: int, request_body: dict, response_payload) -> None:
    job = response_payload.get("job") if isinstance(response_payload, dict) else None
    if not isinstance(job, dict) or not job.get("id"):
        return
    job_id = str(job["id"])
    conn = db()
    try:
        exists = conn.execute(
            "SELECT 1 FROM audit_log WHERE action='live.fetch.request' AND target_id=? AND actor_user_id=? LIMIT 1",
            (job_id, user_id),
        ).fetchone()
        if not exists:
            book_ref = str(request_body.get("id") or f"{request_body.get('kind')}:{request_body.get('key')}")
            audit(conn, user_id, "live.fetch.request", "live_job", job_id, {"book_ref": sha256_hex(book_ref)[:16], "reused": bool(response_payload.get("reused"))})
            conn.commit()
        if job.get("status") == "ready":
            exists = conn.execute("SELECT 1 FROM audit_log WHERE action='live.fetch.ready' AND target_id=? LIMIT 1", (job_id,)).fetchone()
            if not exists:
                audit(conn, user_id, "live.fetch.ready", "live_job", job_id, {"status": "ready", "reused": True})
                conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def mail_configured(conn: sqlite3.Connection) -> bool:
    transport = os.environ.get("BABEL_MAIL_TRANSPORT") or setting(conn, "mail_transport", "console")
    if transport in ("console", "file"):
        return True
    if transport == "cloudflare":
        return bool(os.environ.get("BABEL_MAIL_CONNECTOR_URL"))
    if transport == "smtp":
        return bool(os.environ.get("BABEL_SMTP_HOST"))
    return False


def mail_transport_name(conn: sqlite3.Connection) -> str | None:
    transport = os.environ.get("BABEL_MAIL_TRANSPORT") or setting(conn, "mail_transport", "console")
    return transport if mail_configured(conn) else None


def turnstile_site_key() -> str | None:
    site = (os.environ.get("BABEL_TURNSTILE_SITE_KEY") or "").strip()
    secret = (os.environ.get("BABEL_TURNSTILE_SECRET_KEY") or "").strip()
    if site and secret and not site.startswith("<") and not secret.startswith("<"):
        return site
    return None


def verify_turnstile(token: str, remote_ip: str = "") -> bool:
    secret = (os.environ.get("BABEL_TURNSTILE_SECRET_KEY") or "").strip()
    if not turnstile_site_key():
        return True
    token = str(token or "").strip()
    if not token:
        return False
    data = {"secret": secret, "response": token}
    if remote_ip:
        data["remoteip"] = remote_ip
    try:
        req = urllib.request.Request(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data=urllib.parse.urlencode(data).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return bool(payload.get("success"))
    except Exception:
        return False


MAIL_LINKS = ("code", "verification_url", "invitation_url", "reset_url", "confirm_url")


def mail_details(vars_: dict) -> dict:
    return {key: value for key, value in vars_.items() if key not in MAIL_LINKS}


def shown_mail(row: sqlite3.Row) -> dict:
    vars_ = {"email": row["recipient"], **json.loads(row["vars_json"] or "{}"), **dict.fromkeys(MAIL_LINKS, "[link hidden]")}
    subject, body = render_mail(row["template"], row["recipient"], vars_)
    return {"subject": subject, "body": body}


def day_in_words(value: str) -> str:
    try:
        day = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f"{day.day} {day:%B %Y}"


def render_mail(template: str, recipient: str, vars_: dict) -> tuple[str, str]:
    v = {k: ("" if val is None else str(val)) for k, val in (vars_ or {}).items()}
    name = v.get("display_name") or v.get("name") or "there"
    if template == "email_verification" and v.get("purpose") in ("register", "recover"):
        action = "create your account" if v["purpose"] == "register" else "reset your password"
        return "AG account verification", f"Use this code to {action}: {v.get('code', '[expired]')}\n\nIt expires in 10 minutes. Do not share it. If you did not request it, ignore this email."
    site = "The Library of Babel"
    if template == "email_verification":
        return (f"Confirm your email for {site}", f"Hello {name},\n\nPlease confirm your email address to send your request to the librarian:\n{v.get('verification_url','')}\n\nThe link expires in {v.get('expiry_hours','24')} hours. If you did not ask, ignore this message.\n\n- {site}\n")
    if template == "waitlist_received":
        return (f"We received your request - {site}", f"Hello {name},\n\nYour request to join {site} is with the librarian. Every request is reviewed by hand.\nWe will write to this address when there is a decision.\n\n- {site}\n")
    if template == "admin_new_request":
        return (f"New waiting-list request from {name}", f"{name} (desired username @{v.get('desired_username','')}) has asked to join.\nEmail: {v.get('email','')}\nNote: {v.get('note','') or '-'}\nReview: {v.get('admin_waitlist_url','')}\n")
    if template == "waitlist_approved" and v.get("linked_account"):
        return "Library access approved", f"Hello {name},\n\nSign in to the Library with your existing shared account. You do not need to register again."
    if template == "waitlist_approved":
        last_day = day_in_words(v.get("expires_at", ""))
        return (f"Your invitation to {site}", f"Hello {name},\n\nGood news - your request has been approved. Create your account:\n{v.get('invitation_url','')}\n\nThis invitation is for {v.get('email','')}, can be used once, and expires {f'on {last_day}' if last_day else 'soon'}.\n\n- {site}\n")
    if template == "waitlist_rejected" and v.get("linked_account"):
        return "Library application", f"Hello {name},\n\nYour application was not approved. Your shared account is unchanged.\n{v.get('optional_note', '')}"
    if template == "waitlist_rejected":
        note = v.get("optional_note", "")
        extra = ("\n" + note + "\n") if note else ""
        return (f"About your request - {site}", f"Hello {name},\n\nThank you for your interest in {site}. We are not able to offer an invitation at the moment.\n{extra}\nYou are welcome to ask again {'after ' + wait if (wait := v.get('reapply_after', '30 days')) else 'at any time'}.\n\n- {site}\n")
    if template == "password_reset":
        return (f"Reset your {site} password", f"Hello {name},\n\nWe received a request to reset your Library password.\nChoose a new password:\n{v.get('reset_url','')}\n\nThe link expires in {v.get('expiry_minutes','60')} minutes and can be used once. If you did not ask, ignore this email.\n\n- {site}\n")
    if template == "welcome":
        return (f"Welcome to {site}", f"Hello {name},\n\nYour account is ready. Open your profile: {v.get('profile_url', PUBLIC_ORIGIN + '/me')}\n\n- {site}\n")
    if template == "email_change":
        return (f"Confirm your new email - {site}", f"Hello {name},\n\nConfirm your new email address:\n{v.get('confirm_url','')}\n\nIf you did not ask, ignore this message.\n\n- {site}\n")
    return (f"{site}", f"Hello {name},\n\n{v}\n")


def enqueue_mail(conn: sqlite3.Connection, template: str, recipient: str, vars_: dict, *, invitation_id=None, reset_id=None, email_change_id=None, idem=None) -> tuple[int, str]:
    if template == "account_code":
        template = "email_verification"
    key = idem or f"{template}:{uuid.uuid4()}"
    cur = conn.execute(
        "INSERT INTO email_outbox(idempotency_key,template,recipient,vars_json,status,created_at,updated_at,invitation_id,password_reset_id,email_change_id) VALUES(?,?,?,?, 'queued',?,?,?,?,?)",
        (key, template, recipient, json.dumps(vars_ or {}), now_iso(), now_iso(), invitation_id, reset_id, email_change_id),
    )
    oid = cur.lastrowid
    transport = os.environ.get("BABEL_MAIL_TRANSPORT") or setting(conn, "mail_transport", "console")
    if transport in ("console", "file"):
        subject, body = render_mail(template, recipient, {**vars_, "code": "[hidden]"})
        if "code" in vars_:
            conn.execute("UPDATE email_outbox SET vars_json=? WHERE id=?", (json.dumps(mail_details(vars_)), oid))
        safe_t = re.sub(r"[^a-z0-9_]+", "_", template)
        path = MAIL_PREVIEW / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{oid}-{safe_t}.txt"
        path.write_text(f"To: {recipient}\nFrom: {MAIL_FROM}\nReply-To: {MAIL_REPLY_TO}\nSubject: {subject}\n\n{body}", encoding="utf-8")
        conn.execute("UPDATE email_outbox SET status='sent', attempts=1, sent_at=?, provider_message_id=?, updated_at=? WHERE id=?", (now_iso(), f"local-preview-{oid}", now_iso(), oid))
    return oid, "sent" if transport in ("console", "file") else "queued"


def row_user(row) -> dict:
    return {
        "id": row["id"], "username": row["username"], "email": row["email"], "displayName": row["display_name"], "role": row["role"],
        "status": row["status"], "bio": row["bio"] or "", "showOnPublic": bool(row["show_on_public_items"]), "createdAt": ms(row["created_at"]) or 0,
        "lastLoginAt": ms(row["last_login_at"]),
    }


def parse_cookie(header: str | None) -> dict[str, str]:
    out = {}
    if not header:
        return out
    c = cookies.SimpleCookie()
    try:
        c.load(header)
    except Exception:
        return out
    for k, morsel in c.items():
        out[k] = morsel.value
    return out


def library_access(conn, user):
    if user is None:
        return None
    if user["account_scope"] == "library":
        return "granted"
    row = conn.execute("SELECT status FROM product_access WHERE user_id=? AND product='library'", (user["id"],)).fetchone()
    return row[0] if row else "locked"


def set_access(conn, uid, status):
    conn.execute("INSERT INTO product_access(user_id,product,status) VALUES(?,'library',?) "
                 "ON CONFLICT(user_id,product) DO UPDATE SET status=excluded.status", (uid, status))


def apply_for_library(conn, user, note):
    conn.execute("BEGIN IMMEDIATE")
    status = library_access(conn, user)
    if status != "locked":
        return status
    uid = user["id"]
    request = conn.execute("SELECT * FROM waitlist_requests WHERE email=? AND status IN ('pending','approved')", (user["email"],)).fetchone()
    if request:
        wid = request["id"]
        if request["registered_user_id"] not in (None, uid):
            raise ApiError(409, "invalid_request", "This request belongs to another account.")
        invitation = conn.execute("SELECT id FROM invitations WHERE waitlist_id=? AND used_at IS NULL AND revoked_at IS NULL AND expires_at>?", (wid, now_iso())).fetchone()
        if request["status"] == "approved" and invitation:
            conn.execute("UPDATE invitations SET used_at=? WHERE id=?", (now_iso(), invitation[0]))
            conn.execute("UPDATE waitlist_requests SET registered_user_id=?,status='registered',updated_at=? WHERE id=?", (uid, now_iso(), wid))
            set_access(conn, uid, "granted")
            audit(conn, uid, "invitation.use", "user", uid)
            return "granted"
        conn.execute("UPDATE waitlist_requests SET registered_user_id=?,status='pending',email_verified=1,display_name=?,desired_username=?,note=?,updated_at=? WHERE id=?", (uid, user["display_name"], user["username"], note, now_iso(), wid))
    else:
        if moment := may_ask_again_at(conn, user["email"]):
            raise ApiError(409, "invalid_request", f"You can ask again on {day_in_words(moment)}.")
        wid = conn.execute("INSERT INTO waitlist_requests(registered_user_id,display_name,email,desired_username,note,email_verified) VALUES(?,?,?,?,?,1)", (uid, user["display_name"], user["email"], user["username"], note)).lastrowid
    set_access(conn, uid, "pending")
    audit(conn, uid, "waitlist.submit", "waitlist_request", wid)
    enqueue_mail(conn, "waitlist_received", user["email"], {"display_name": user["display_name"]})
    enqueue_mail(conn, "admin_new_request", ADMIN_EMAIL, {"display_name": user["display_name"], "desired_username": user["username"], "email": user["email"], "note": note, "admin_waitlist_url": f"{PUBLIC_ORIGIN}/admin/waitlist"})
    return "pending"


def session_user(conn: sqlite3.Connection, token: str | None):
    if not token:
        return None
    h = sha256_hex(token)
    row = conn.execute("SELECT s.id AS sid,s.expires_at,s.absolute_expires_at,s.last_seen_at,u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.revoked_at IS NULL", (h,)).fetchone()
    if not row:
        return None
    now = datetime.now(timezone.utc)
    for col in ("expires_at", "absolute_expires_at"):
        try:
            if datetime.fromisoformat(str(row[col]).replace("Z", "+00:00")) <= now:
                return None
        except Exception:
            return None
    if row["status"] != "active":
        return None
    return row


def make_session(conn: sqlite3.Connection, user_id: int, user_agent: str = "") -> str:
    raw = token_raw(32)
    conn.execute("INSERT INTO sessions(user_id,token_hash,created_at,expires_at,absolute_expires_at,last_seen_at,user_agent) VALUES(?,?,?,?,?,?,?)", (user_id, sha256_hex(raw), now_iso(), iso_after(hours=SESSION_IDLE_HOURS), iso_after(hours=SESSION_ABS_HOURS), now_iso(), (user_agent or "")[:200]))
    return raw


def validate_password(pw: str) -> str | None:
    if not isinstance(pw, str) or len(pw) < 12:
        return "Use at least 12 characters for your password."
    if len(pw) > 128:
        return "Use no more than 128 characters."
    common = {"password1234", "123456789012", "qwertyuiop12", "letmein12345", "administrator", "passwordpassword"}
    if pw.lower() in common:
        return "Choose a less common password."
    return None


def clean_filename(name: str) -> str:
    name = Path(str(name or "upload")).name.replace("\x00", "")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return (name or "upload")[:200]


def ext_of(name: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]+)$", name or "")
    return m.group(1).lower() if m else ""


def title_from_filename(name: str) -> str:
    base = re.sub(r"\.[^.]+$", "", name or "").replace("_", " ").replace("-", " ").strip()
    return (base[:1].upper() + base[1:]) if base else "Untitled"


def sniff_file(path: Path, ext: str) -> bool:
    try:
        with path.open("rb") as stream:
            head = stream.read(8192)
    except OSError:
        return False
    if not head:
        return False
    if ext == "pdf":
        return head.lstrip().startswith(b"%PDF-")
    if ext in ("epub", "mobi", "azw", "azw3"):
        if head[:2] != b"PK" and b"BOOKMOBI" not in head[:200]:
            return False
        if ext == "epub":
            try:
                import zipfile
                with zipfile.ZipFile(path) as z:
                    names = z.namelist()
                    if "META-INF/container.xml" not in names and "mimetype" not in names:
                        return False
                    if "mimetype" in names and b"epub" not in z.read("mimetype")[:80]:
                        return False
                return True
            except Exception:
                return False
        return True
    if ext == "fb2":
        return b"<FictionBook" in head
    if ext == "djvu":
        return head.startswith(b"AT&TFORM")
    if ext == "txt":
        if head.lstrip()[:1] == b"<":
            return False
        if b"\x00" in head:
            return False
        try:
            head.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return True
    return False


def checked_details(said: dict) -> dict:
    details = {}
    for name, (_, kind) in META_FIELDS.items():
        if name not in said:
            continue
        value = said[name]
        if kind == "list":
            if not isinstance(value, list):
                raise ApiError(400, "invalid_request", f"{name} must be a list.")
            details[name] = [str(one).strip()[:300] for one in value if str(one).strip()][:100]
        elif kind == "year":
            details[name] = None
            if value not in (None, ""):
                try:
                    details[name] = int(value)
                except (TypeError, ValueError):
                    raise ApiError(400, "invalid_request", "Year must be a number.") from None
                if not 1000 <= details[name] <= 2100:
                    raise ApiError(400, "invalid_request", "Year must be between 1000 and 2100.")
        else:
            details[name] = str("" if value is None else value).strip()[:100000 if name in ("abstract", "description") else 1000] or None
    return details


def removed_by_other(user, row) -> bool:
    return user["role"] != "admin" and row["deleted_by"] not in (None, user["id"])


UPLOAD_KEY_PREFIX = "uploads/"


def uploaded_bytes(conn: sqlite3.Connection, owner_id: int) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(f.size_bytes),0) FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.owner_id=? AND i.deleted_at IS NULL AND f.storage_key LIKE ?",
        (owner_id, UPLOAD_KEY_PREFIX + "%"),
    ).fetchone()[0]


def item_from_row(conn: sqlite3.Connection, row) -> dict:
    return item_object(
        row,
        conn.execute(f"{OF_FILES} WHERE f.item_id=?", (row["id"],)).fetchone(),
        conn.execute("SELECT * FROM enrichment_jobs WHERE item_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone(),
        conn.execute("SELECT * FROM enrichment_suggestions WHERE item_id=?", (row["id"],)).fetchone(),
        conn.execute(f"{original_pages.OF_ITEMS} WHERE f.item_id=?", (row["id"],)).fetchone(),
        conn.execute(f"{covers.OF_ITEMS} AND f.item_id=?", (row["id"],)).fetchone(),
    )


def item_for(conn: sqlite3.Connection, user, row) -> dict:
    item = item_from_row(conn, row)
    kept = vault.reference(conn, user["id"], row["id"]) if user["id"] != row["owner_id"] else None
    item = {**item, **as_kept(item, kept)} if kept else item
    made = jackets.of_item(conn, user["id"], item)
    return {**item, "jacket": jackets.shown(made)} if made else item


def meta_of(row) -> dict:
    meta = {}
    for camel, (col, typ) in META_FIELDS.items():
        val = row[col]
        if typ == "list":
            try:
                val = json.loads(val or "[]")
            except Exception:
                val = []
            if not isinstance(val, list):
                val = []
        elif typ == "year":
            val = int(val) if val is not None else None
        else:
            val = "" if val is None else str(val)
        meta[camel] = val
    return meta


def item_object(row, frow, jobrow, srow, prow, crow) -> dict:
    file_obj = {"name": frow["original_filename"] if frow else "", "ext": frow["extension"] if frow else "", "mime": frow["mime_type"] if frow else "application/octet-stream", "size": frow["size_bytes"] if frow else 0, "sha256": frow["sha256"] if frow else "0" * 64, "md5": frow["md5"] if frow else None, "pages": frow["page_count"] if frow else None, "designed": original_pages.designed(frow["extension"] if frow else "", prow), "cover": covers.shown(crow), "countsTowardQuota": bool(frow and frow["storage_key"].startswith(UPLOAD_KEY_PREFIX))}
    if jobrow:
        state = backlog.state_of(row, jobrow)
        job = {"id": jobrow["id"], "state": state, "progress": int(jobrow["progress"] or 0), "attempts": int(jobrow["attempts"] or 0), "maxAttempts": int(jobrow["max_attempts"] or 3), "errorCode": jobrow["last_error_code"], "startedAt": ms(jobrow["started_at"]), "finishedAt": ms(jobrow["finished_at"])}
    elif row["metadata_state"] == "ready":
        job = {"id": 0, "state": "succeeded", "progress": 100, "attempts": 0, "maxAttempts": 0, "errorCode": None, "startedAt": None, "finishedAt": ms(row["updated_at"])}
    elif row["metadata_state"] == "review":
        job = {"id": 0, "state": "needs_review", "progress": 100, "attempts": 0, "maxAttempts": 0, "errorCode": None, "startedAt": None, "finishedAt": ms(row["updated_at"])}
    elif row["metadata_state"] == "failed":
        job = {"id": 0, "state": "failed", "progress": 100, "attempts": 0, "maxAttempts": 0, "errorCode": None, "startedAt": None, "finishedAt": ms(row["updated_at"])}
    else:
        job = {"id": 0, "state": "queued", "progress": 0, "attempts": 0, "maxAttempts": 3, "errorCode": None, "startedAt": None, "finishedAt": None}
    suggestion = None
    if srow:
        try:
            payload = json.loads(srow["payload"])
            confidence_raw = json.loads(srow["confidence"] or "{}")
        except Exception:
            payload, confidence_raw = {}, {}
        fields, confidence = {}, {}
        for k, val in payload.items():
            if k not in META_REVERSE:
                continue
            camel = META_REVERSE[k]
            if val is None or val == "" or val == []:
                continue
            fields[camel] = val
        for k, val in confidence_raw.items():
            camel = META_REVERSE.get(k, k)
            if camel in META_FIELDS:
                confidence[camel] = val
        suggestion = {"fields": fields, "confidence": confidence, "source": srow["source"], "generatedAt": ms(srow["generated_at"]) or 0, "acceptedAt": ms(srow["accepted_at"])}
    try:
        extra = json.loads(row["extra"] or "{}")
    except Exception:
        extra = {}
    if not isinstance(extra, dict):
        extra = {}
    hue = vault.cover_hue(extra, frow["sha256"] if frow else "aa")
    return {"id": row["id"], "ownerId": row["owner_id"], "kind": row["kind"], "meta": meta_of(row), "visibility": row["visibility"], "file": file_obj, "coverHue": hue, "job": job, "attention": backlog.attention(row, job["state"], job["errorCode"], srow), "suggestion": suggestion, "extra": extra, "createdAt": ms(row["created_at"]) or 0, "updatedAt": ms(row["updated_at"]) or 0, "publishedAt": ms(row["published_at"]), "deletedAt": ms(row["deleted_at"]), "deletedBy": row["deleted_by"], "purgeAfter": ms(row["purge_after"]), "moderatedAt": ms(row["moderated_at"])}


def invitation_obj(row) -> dict | None:
    if not row:
        return None
    raw = _RAW_INVITES.get(row["id"], ("", 0))[0]
    return {"token": raw, "expiresAt": ms(row["expires_at"]) or 0, "usedAt": ms(row["used_at"]), "revokedAt": ms(row["revoked_at"]), "createdAt": ms(row["created_at"]) or 0}


def waitlist_list(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM waitlist_requests ORDER BY created_at DESC, id DESC"):
        inv = conn.execute("SELECT * FROM invitations WHERE waitlist_id=? ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
        out.append({"id": r["id"], "displayName": r["display_name"], "email": r["email"], "desiredUsername": r["desired_username"], "note": r["note"] or "", "emailVerified": bool(r["email_verified"]), "status": r["status"], "createdAt": ms(r["created_at"]) or 0, "reviewedAt": ms(r["reviewed_at"]), "decisionNote": r["decision_note"] or "", "linkedAccount": bool(r["registered_user_id"] and conn.execute("SELECT 1 FROM users WHERE id=? AND account_scope='shared'", (r["registered_user_id"],)).fetchone()), "invitation": invitation_obj(inv)})
    return out


def worker_health(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM worker_heartbeats ORDER BY last_seen DESC LIMIT 1").fetchone()
    now = datetime.now(timezone.utc)
    online = False
    last = 0
    if row:
        try:
            seen = datetime.fromisoformat(str(row["last_seen"]).replace("Z", "+00:00"))
            online = (now - seen).total_seconds() < 35 and row["state"] not in ("offline", "stopping")
            last = ms(row["last_seen"]) or 0
        except Exception:
            pass
    return {"online": online, "lastHeartbeat": 0 if online else last, "model": (row["model_label"] if row else None) or os.environ.get("BABEL_LLM_MODEL", "deepseek-v4.1"), "version": (row["version"] if row else None) or "babel-worker 0.1.0"}


def backups_list() -> list[dict]:
    out = []
    for p in sorted(BACKUPS.glob("library-*.sqlite3"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        out.append({"name": p.name, "size": st.st_size, "trigger": "before_write" if "beforewrite" in p.name else "manual", "at": int(st.st_mtime * 1000)})
    return out


def state_sections(conn: sqlite3.Connection, user) -> dict:
    is_admin = bool(user and user["role"] == "admin")
    uid = user["id"] if user else None
    st = settings(conn)
    smax = st.get("upload_max_bytes", GiB)
    quota = st.get("user_quota_bytes", 20 * GiB)
    state = {
        "viewerId": uid,
        "users": [],
        "waitlist": [],
        "outbox": [],
        "audit": [],
        "settings": {
            "maxFileMiB": smax / MiB, "quotaGiB": quota / GiB,
            "inviteDays": st.get("invite_ttl_hours", 168) / 24, "resetMinutes": st.get("reset_ttl_minutes", 60),
            "softDeleteDays": st.get("delete_grace_days", 7), "rejectCooldownDays": st.get("reject_cooldown_days", 30),
            "registrationOpen": bool(st.get("registration_open", True)), "emailVerification": bool(st.get("email_verification", True)),
            "mailTransport": mail_transport_name(conn), "llmEnabled": bool(st.get("llm_enabled", True)) and bool(os.environ.get("BABEL_LLM_API_KEY")), "hasModel": bool(os.environ.get("BABEL_LLM_API_KEY")), "workerConcurrency": int(st.get("worker_concurrency", 1) or 1), "police": {"enabled": page_reports.enabled()},
            "reader": READER.version if user else None,
            "originalPages": bool(user) and original_pages.is_on(),
        },
        "worker": {**worker_health(conn), "traffic": traffic.shown(conn, now_iso()) if is_admin else None}, "backups": backups_list() if is_admin else [],
        "arrivals": arrivals.section(HERE, conn, uid, FOLLOWER.share_of) if user else [],
        "deepIndex": deep_index.budget(conn, uid) if user else None,
        "turnstileSiteKey": turnstile_site_key(),
    }
    if features := [*beta.features_of(conn, user), *([paper_api.FEATURE] if paper_api.is_shown(HERE, conn, user) else [])]:
        state["beta"] = features
    if user:
        live_limits = {}
        live_usage = {"usage": {}, "default": 10}
        if is_admin:
            live_limits = {int(r["user_id"]): int(r["daily_limit"]) for r in conn.execute("SELECT user_id,daily_limit FROM user_live_limits")}
            live_usage = live_usage_snapshot()
            live_default = int(live_usage.get("default", 10))
        for r in conn.execute("SELECT * FROM users WHERE account_scope='library' OR id IN (SELECT user_id FROM product_access WHERE product='library' AND status='granted') ORDER BY id"):
            u = row_user(r)
            if not is_admin and u["id"] != uid:
                u["email"] = ""
            if is_admin:
                override = live_limits.get(u["id"])
                usage_entry = live_usage.get("usage", {}).get(legacy_client_id({"id": u["id"]}), {}) or {}
                used = int(usage_entry.get("used", 0) or 0)
                try:
                    live_reset_at = int(float(usage_entry.get("reset_at")) * 1000) if usage_entry.get("reset_at") else None
                except (TypeError, ValueError):
                    live_reset_at = None
                if u["role"] == "admin":
                    u.update({
                        "liveLimitOverride": None,
                        "liveLimit": None,
                        "liveDefaultLimit": live_default,
                        "liveUsed": used,
                        "liveRemaining": None,
                        "liveUnlimited": True,
                        "liveResetAt": live_reset_at,
                    })
                else:
                    effective = override if override is not None else live_default
                    u.update({
                        "liveLimitOverride": override,
                        "liveLimit": effective,
                        "liveDefaultLimit": live_default,
                        "liveUsed": used,
                        "liveRemaining": max(0, effective - used),
                        "liveUnlimited": False,
                        "liveResetAt": live_reset_at,
                    })
            state["users"].append(u)
        if is_admin:
            state["waitlist"] = waitlist_list(conn)
            state["outbox"] = [{"id": m["id"], "template": m["template"], "recipient": m["recipient"], "status": m["status"], "createdAt": ms(m["created_at"]) or 0} for m in conn.execute("SELECT * FROM email_outbox ORDER BY created_at DESC, id DESC LIMIT 200")]
            state["audit"] = []
            for a in conn.execute("SELECT a.*, u.display_name FROM audit_log a LEFT JOIN users u ON u.id=a.actor_user_id ORDER BY a.id DESC LIMIT 300"):
                state["audit"].append({"id": a["id"], "actor": a["display_name"] or "System", "action": a["action"], "target": f"{a['target_type'] or ''} {a['target_id'] or ''}".strip(), "at": ms(a["created_at"]) or 0})
    return state


def client_state(conn: sqlite3.Connection, user) -> dict:
    if library_access(conn, user) != "granted":
        user = None
    return {**state_sections(conn, user), "items": LibraryFeed(conn, item_object).changes(user).items}


_FEED: tuple[Path, LibraryFeed] | None = None
_FEED_LOCK = threading.Lock()


def library_feed() -> LibraryFeed:
    global _FEED
    with _FEED_LOCK:
        if _FEED is None or _FEED[0] != DB_PATH:
            _FEED = (DB_PATH, LibraryFeed(db(shared=True), item_object))
        return _FEED[1]


def fingerprint(value) -> str:
    return sha256_hex(json.dumps(value, sort_keys=True, separators=(",", ":")))[:12]


def sync_state(conn: sqlite3.Connection, user, cursor: str = "") -> dict | None:
    feed = library_feed()
    access = library_access(conn, user)
    if access != "granted":
        user = None
    sections = state_sections(conn, user)
    sections["libraryAccess"] = access
    marks = [fingerprint(value) for value in sections.values()]
    who = f"{feed.epoch}.{user['id']}.{user['role']}" if user else f"{feed.epoch}.0.visitor"
    known_who, _, known = cursor.rpartition("/")
    known_version, *known_marks = known.split(".")
    if known_who != who or not known_version.isdigit() or len(known_marks) != len(marks):
        full = feed.changes(user)
        return {"cursor": f"{who}/{'.'.join([str(full.version), *marks])}", "state": {**sections, "items": full.items}}
    fresh = {name: value for (name, value), mark, seen in zip(sections.items(), marks, known_marks) if mark != seen}
    version, items, gone = feed.changes(user, int(known_version))
    if not fresh and not items and not gone:
        return None
    return {"cursor": f"{who}/{'.'.join([str(version), *marks])}", "changes": fresh, "items": items, "gone": gone}


def make_backup(conn: sqlite3.Connection, trigger: str = "manual") -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    suffix = "-beforewrite" if trigger == "before_write" else ""
    name = f"library-{stamp}{suffix}.sqlite3"
    path = BACKUPS / name
    i = 1
    while path.exists():
        name = f"library-{stamp}-{i}{suffix}.sqlite3"
        path = BACKUPS / name
        i += 1
    target = sqlite3.connect(str(path))
    try:
        conn.backup(target)
    finally:
        target.close()
    return {"name": name, "size": path.stat().st_size, "trigger": trigger, "at": int(path.stat().st_mtime * 1000)}


def _long_path(path: str | os.PathLike[str]) -> str:
    raw = os.fspath(path)
    if os.name == "nt" and len(raw) >= 240 and not raw.startswith("\\\\?\\"):
        return "\\\\?\\" + raw
    return raw


def resolve_storage_path(storage_key: str) -> Path:
    key = str(storage_key or "")
    if key.startswith("reading-room/"):
        root = os.path.abspath(str(READING_ROOM_ROOT))
        relative = key[len("reading-room/"):]
    else:
        root = os.path.abspath(str(VAULT))
        relative = key
    parts = Path(relative).parts
    if not relative or os.path.isabs(relative) or ".." in parts:
        raise ApiError(404, "not_found", "Nothing here.")
    full = os.path.abspath(os.path.join(root, relative.replace("/", os.sep)))
    if os.path.commonpath([os.path.normcase(root), os.path.normcase(full)]) != os.path.normcase(root):
        raise ApiError(404, "not_found", "Nothing here.")
    return Path(full)


_BABEL_STUDIO_API = None


class _ModuleContext:
    def __getattr__(self, name):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(name) from None


HERE = _ModuleContext()
FOLLOWER = arrivals.Follower(HERE)
STORING_REFUSALS = {
    "unreadable": (415, "unsupported_type", "That file could not be read as the chosen format.", "bad_type"),
    "too_large": (413, "file_too_large", "That file is larger than the limit.", "too_large"),
    "no_space": (413, "quota_exceeded", "There is not enough space left in this vault.", "quota"),
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, fields: dict | None = None, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}
        self.extra = extra or {}


def storing_refusal(reason: str, of_upload: bool = False) -> ApiError:
    status, code, message, short = STORING_REFUSALS[reason]
    return ApiError(status, code, message, extra={"ok": False, "error": short} if of_upload else None)


def upload_wishes(asked: dict, size: int) -> tuple[str, str, str, str]:
    kind = str(asked.get("kind", "book"))
    if kind not in ("book", "journal"):
        raise ApiError(400, "invalid_request", "Unknown item kind.")
    filename = clean_filename(asked.get("filename", "upload"))
    if ext_of(filename) not in ALLOWED_EXT[kind]:
        raise storing_refusal("unreadable", of_upload=True)
    if size <= 0:
        raise ApiError(400, "invalid_request", "The file is empty.", extra={"ok": False, "error": "bad_type"})
    title = str(asked.get("title") or "").strip()[:1000] or title_from_filename(filename)
    return kind, filename, title, "public" if asked.get("visibility") == "public" else "private"


class Handler(BaseHTTPRequestHandler):
    server_version = "BabelLibrary/1.0"
    protocol_version = "HTTP/1.1"
    _body_unread = 0

    def log_message(self, fmt, *args):
        try:
            line = re.sub(r"(/[^\s?\"']*)\?[^\s\"']*", r"\1?…", fmt % args)
            line = re.sub(r"(/tablet/inbox/\w{1,12})/[^\s\"']*", r"\1/…", line)
            logging.getLogger("access").info("%s - %s", self.address_string(), line)
        except Exception:
            pass

    def send_json(self, status: int, obj=None, extra_headers: dict | None = None):
        data = b"" if obj is None else json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        data, encoding = pack(data, self.headers)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in {**encoding, **(extra_headers or {})}.items():
            for value in v if isinstance(v, list) else [v]:
                self.send_header(k, value)
        self.end_headers()
        if data and self.command != "HEAD":
            self.wfile.write(data)

    def send_error_json(self, err: ApiError):
        body = {"error": {"code": err.code, "message": err.message}}
        if err.fields:
            body["error"]["fields"] = err.fields
        body.update(err.extra)
        self.send_json(err.status, body)

    def send_empty(self, status: int = 204, extra_headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def begin_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        self._body_unread = max(length, 0)
        if length < 0:
            self.close_connection = True

    def receive_body(self, size: int) -> bytes:
        data = self.rfile.read(size)
        self._body_unread -= len(data)
        return data

    def body_blocks(self, length: int):
        while length > 0 and (block := self.receive_body(min(vault.BLOCK_BYTES, length))):
            length -= len(block)
            yield block

    def discard_unread_body(self):
        if self._body_unread > MAX_JSON:
            self.close_connection = True
            return
        try:
            while self._body_unread > 0:
                if not self.receive_body(min(64 * 1024, self._body_unread)):
                    self.close_connection = True
                    return
        except OSError:
            self.close_connection = True

    def read_body(self, limit: int = MAX_JSON) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "invalid_request", "Invalid request length.")
        if length < 0 or length > limit:
            raise ApiError(413, "invalid_request", "Request body is too large.")
        data = self.receive_body(length) if length else b""
        return data

    def read_json(self, limit: int = MAX_JSON) -> dict:
        raw = self.read_body(limit)
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ApiError(400, "invalid_request", "Expected a JSON object.")
        if not isinstance(obj, dict):
            raise ApiError(400, "invalid_request", "Expected a JSON object.")
        return obj

    def cookies_(self) -> dict:
        return parse_cookie(self.headers.get("Cookie"))

    def current_user(self, conn: sqlite3.Connection):
        user = self.identity(conn)
        return user if library_access(conn, user) == "granted" else None

    def identity(self, conn):
        return session_user(conn, self.cookies_().get(SESSION_COOKIE))

    def require_user(self, conn: sqlite3.Connection):
        u = self.current_user(conn)
        if not u:
            raise ApiError(401, "unauthenticated", "Please sign in to continue.")
        traffic.VISITS.note(db, u["id"], self.path.partition("?")[0])
        return u

    def require_admin(self, conn: sqlite3.Connection):
        u = self.require_user(conn)
        if u["role"] != "admin":
            raise ApiError(403, "forbidden", "This area is for the librarian only.")
        return u

    def require_csrf(self):
        if self.command in ("GET", "HEAD", "OPTIONS"):
            return
        cookie = self.cookies_().get(CSRF_COOKIE)
        header = self.headers.get("X-CSRF-Token")
        if not cookie or not header or not hmac.compare_digest(cookie, header):
            raise ApiError(403, "forbidden", "Your session token was missing or out of date. Refresh and try again.")

    def is_direct_local(self) -> bool:
        edge_marker = self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For")
        return not edge_marker and str(self.client_address[0]) in ("127.0.0.1", "::1")

    def require_turnstile(self, body: dict):
        if not turnstile_site_key():
            return
        if self.is_direct_local():
            return
        remote = (self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For") or self.client_address[0] or "").split(",")[0].strip()
        if not verify_turnstile(str(body.get("turnstile_token", "")), remote):
            raise ApiError(400, "invalid_request", "Please complete the Cloudflare verification and try again.")

    def set_cookie(self, name: str, value: str, max_age: int | None = None, http_only: bool = True):
        parts = [f"{name}={value}", "Path=/", "SameSite=Lax"]
        if http_only:
            parts.append("HttpOnly")
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https" or os.environ.get("BABEL_SECURE_COOKIES") == "1":
            parts.append("Secure")
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        return "; ".join(parts)

    def ensure_csrf(self) -> str:
        csrf = self.cookies_().get(CSRF_COOKIE)
        if not csrf or not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", csrf):
            csrf = token_raw(24)
            self._csrf_set = self.set_cookie(CSRF_COOKIE, csrf, max_age=60 * 60 * 24 * 30, http_only=False)
        return csrf

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PATCH(self):
        self.dispatch("PATCH")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    @ACTIVITY.counted
    def dispatch(self, method: str):
        self._csrf_set = None
        self.begin_body()
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        try:
            if path == "/api/v2/health" and method == "GET" and self.is_direct_local():
                self.send_health()
                return
            if path == "/api/v2/mcp":
                self.with_db(lambda conn: desk.speak(self, conn, method, HERE))
                return
            if path.startswith("/api/v2/"):
                self.require_csrf()
                self.handle_api(method, path[len("/api/v2"):], query)
                return
            if path.startswith("/api/") or path in ("/catalogs", "/search", "/archive", "/status"):
                self.handle_legacy(method, path, parsed.query)
                return
            if method == "GET" and path.startswith("/reader/"):
                self.serve_reader(path.removeprefix("/reader/"), parsed.query)
                return
            if method == "GET":
                self.serve_static(path)
                return
            raise ApiError(404, "not_found", "Nothing here.")
        except ApiError as err:
            self.send_error_json(err)
        except reading_shelf.Refused as err:
            self.send_error_json(ApiError(err.status, err.code, err.message, extra=err.extra))
        except deep_index.Refused as err:
            self.send_error_json(ApiError(err.status, err.code, err.message))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.log_message('"%s" ended before the answer', self.requestline)
        except Exception:
            sys.stderr.write(traceback.format_exc())
            try:
                self.send_error_json(ApiError(500, "internal_error", "Something went wrong. Please try again."))
            except Exception:
                pass
        finally:
            self.discard_unread_body()

    def send_health(self):
        conn = db()
        try:
            conn.execute("SELECT id FROM users LIMIT 1").fetchone()
        finally:
            conn.close()
        self.send_json(200, {"ok": True, "release": os.environ.get("SWARMHOLLER_RELEASE", ""), "active": ACTIVITY.others()})

    def serve_static(self, path: str):
        icon = site_icons.find(path)
        if icon:
            self.send_response(200)
            self.send_header("Content-Type", icon.mime)
            self.send_header("Content-Length", str(len(icon.body)))
            self.send_header("Cache-Control", site_icons.CACHE)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(icon.body)
            return
        if not DIST.is_file():
            self.send_json(503, {"error": {"code": "unavailable", "message": "The frontend has not been built yet."}})
            return
        answer = PAGE.answer(DIST, self.headers)
        self.send_response(answer.status)
        for k, v in answer.headers.items():
            self.send_header(k, v)
        self.send_header("Cache-Control", "no-cache")
        if answer.status == 200:
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(answer.body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(answer.body)

    def serve_reader(self, address: str, query: str = ""):
        conn = db()
        try:
            self.require_user(conn)
        finally:
            conn.close()
        answer = FACES.answer(address.removeprefix("faces/"), self.headers) if address.startswith("faces/") else READER.answer(f"{address}?{query}" if query else address, self.headers)
        if answer is None:
            raise ApiError(404, "not_found", "Nothing here.")
        self.send_response(answer.status)
        for k, v in answer.headers.items():
            self.send_header(k, v)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if answer.status == 200:
            self.send_header("Content-Length", str(len(answer.body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(answer.body)

    def handle_legacy(self, method: str, path: str, query: str):
        conn = db()
        try:
            user = self.require_user(conn)
            member_id = user["id"]
            member_live_limit = live_limit_of(conn, user)
            hides_jobs = arrivals.has_hidden_jobs(conn, member_id)
        finally:
            conn.close()
        length = int(self.headers.get("Content-Length") or 0)
        body = self.receive_body(length) if length else None
        if path.startswith("/api/admin/"):
            raise ApiError(403, "forbidden", "This area is for the librarian only.")
        if method not in ("GET", "HEAD", "OPTIONS"):
            self.require_csrf()
        member_client = legacy_client_id(user)
        target_path = path
        target_query = query
        asked: dict | None = None
        deep_search = 0
        details = None
        leaving: list[str] = []
        listed = 25
        is_live_read = path.startswith("/api/live/")
        is_list = path == "/api/jobs" and method == "GET"
        is_jobs = path == "/api/jobs" or re.fullmatch(r"/api/jobs/[0-9a-f]{32}", path) is not None
        named = path.removeprefix("/api/jobs/")
        if is_jobs and method == "DELETE" and named != path and self.with_db(arrivals.cancelled, member_id, named):
            self.send_json(200, {"job": {"id": named, "status": "failed", "error": "Cancelled"}})
            return
        if is_jobs and method in ("GET", "DELETE"):
            pairs = [(k, v) for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True) if k != "client"]
            if is_list and hides_jobs:
                listed = next((int(v) for k, v in pairs if k == "limit" and re.fullmatch(r"[0-9]{1,4}", v)), listed)
                pairs = [(k, v) for k, v in pairs if k != "limit"] + [("limit", str(arrivals.MOST_LISTED))]
            elif method == "DELETE":
                pairs, leaving = self.let_jobs_go(member_id, path, pairs)
            pairs.append(("client", member_client))
            target_query = urllib.parse.urlencode(pairs)
        elif is_jobs and method == "POST" and body:
            try:
                parsed = json.loads(body.decode("utf-8"))
            except Exception:
                parsed = None
            if isinstance(parsed, dict):
                details = parsed.pop("details", None)
                if "client" in parsed or parsed.get("mode") in ("file", "open", "scimag", "zlive", "manycopies", "proquest"):
                    asked = job_request(member_client, member_live_limit, parsed)
                    body = json.dumps(asked, separators=(",", ":")).encode("utf-8")
        target = LEGACY_ORIGIN.rstrip("/") + target_path + (("?" + target_query) if target_query else "")
        headers = {"Host": urllib.parse.urlsplit(LEGACY_ORIGIN).netloc, "Origin": LEGACY_ORIGIN}
        for h in ("Content-Type", "Accept", "Range", "Cookie", "X-Client-Token"):
            if self.headers.get(h):
                headers[h] = self.headers.get(h)
        if is_live_read or is_jobs:
            headers["X-Swarmholler-Client"] = member_client
        if is_live_read and member_live_limit is not None:
            headers["X-Swarmholler-Live-Limit"] = str(member_live_limit)
        if path == "/archive" and method == "POST":
            headers["X-Swarmholler-Client"] = member_client
            deep_search = self.with_db(deep_index.begin, member_id)
        req = urllib.request.Request(target, data=body, headers=headers, method=method)
        unavailable = {"error": {"code": "legacy_unavailable", "message": "The catalogue service is not answering right now."}}
        started = time.monotonic()
        try:
            source = urllib.request.urlopen(req, timeout=300)
        except urllib.error.HTTPError as refused:
            source = refused
        except Exception:
            if deep_search:
                self.with_db(deep_index.settle, deep_search, "failed")
            self.send_json(502, unavailable)
            return
        with source:
            if path.endswith("/file") and source.status < 300 and source.headers.get("Content-Length"):
                self.relay_file(source)
                return
            try:
                data = source.read()
            except Exception:
                self.send_json(502, unavailable)
                return
            status_code = source.status
            resp_headers = source.headers
        if deep_search:
            self.with_db(deep_index.settle, deep_search, "ok" if status_code < 400 else "refused", resp_headers.get(deep_index.COST_HEADER), rows_in(data) if status_code < 400 else None, round((time.monotonic() - started) * 1000))
        if path == "/catalogs" and status_code == 200 and not self.with_db(deep_index.rules)[0]:
            data = json.dumps([name for name in json.loads(data) if name != "archive"]).encode("utf-8")
        if asked is not None and status_code < 400:
            self.note_requested_job(member_id, asked, details, data)
        if leaving and status_code < 400:
            self.with_db(arrivals.cleared, member_id, leaving)
        if is_list and status_code == 200:
            data = self.jobs_of_downloads(member_id, data, listed if hides_jobs else None)
        encoding = {}
        if "json" in (resp_headers.get("Content-Type") or "") and self.command != "HEAD":
            data, encoding = pack(data, self.headers)
        self.send_response(status_code)
        for k, v in resp_headers.items():
            if k.lower() in RELAYED_HEADERS:
                self.send_header(k, v)
        for k, v in encoding.items():
            self.send_header(k, v)
        self.send_header("Content-Length", resp_headers.get("Content-Length") or "0" if self.command == "HEAD" else str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def with_db(self, action, *args):
        conn = db()
        try:
            return action(conn, *args)
        finally:
            conn.close()

    def let_jobs_go(self, user_id: int, path: str, pairs: list) -> tuple[list, list[str]]:
        named = [job_id for k, v in pairs if k == "ids" for job_id in v.split(",") if job_id]
        if path != "/api/jobs" or not named:
            return pairs, []
        leaving = self.with_db(arrivals.clearable, user_id, named)
        return [*((k, v) for k, v in pairs if k != "ids"), ("ids", ",".join(leaving))], leaving

    def note_requested_job(self, user_id: int, asked: dict, details, data: bytes):
        try:
            answer = json.loads(data.decode("utf-8"))
            job = answer["job"]
            if asked.get("mode") in LIVE_MODES:
                audit_live_request(user_id, asked, answer)
            if job["id"]:
                self.with_db(functools.partial(arrivals.offer, HERE), user_id, asked, details, job)
        except (KeyError, TypeError, ValueError, sqlite3.Error) as error:
            logging.getLogger("arrivals").info("A download is not offered to the vault: %s", type(error).__name__)

    def jobs_of_downloads(self, user_id: int, data: bytes, listed: int | None) -> bytes:
        try:
            answer = json.loads(data.decode("utf-8"))
            audit_live_jobs(user_id, answer)
            if listed is None:
                return data
            answer["jobs"] = self.with_db(arrivals.without_hidden, user_id, answer["jobs"])[:max(1, listed)]
            return json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (AttributeError, KeyError, TypeError, ValueError, sqlite3.Error):
            return data

    def relay_file(self, source):
        self.send_response(source.status)
        for k, v in source.headers.items():
            if k.lower() in RELAYED_HEADERS or k.lower() == "content-length":
                self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        remaining = int(source.headers["Content-Length"])
        try:
            while remaining > 0:
                chunk = source.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
        finally:
            if remaining:
                self.close_connection = True

    def account_request(self, conn, start):
        body = self.read_json(8192)
        local = self.is_direct_local()
        if os.environ.get("BABEL_SHARED_ACCOUNTS") != "1" or (not local and (
                not turnstile_site_key() or mail_transport_name(conn) != "cloudflare"
                or not os.environ.get("BABEL_MAIL_CONNECTOR_TOKEN", "").strip())):
            raise ApiError(503, "unavailable", "Account verification is unavailable.")
        address = self.headers.get("CF-Connecting-IP") or self.client_address[0]
        now = int(time.time())
        bucket = sha256_hex(f"{address}:{start}:{now // 600}")
        conn.execute("DELETE FROM account_limits WHERE expires<=?", (now,))
        conn.execute("INSERT INTO account_limits VALUES(?,?,1) ON CONFLICT(bucket) DO UPDATE SET hits=hits+1", (bucket, now + 600))
        hits = conn.execute("SELECT hits FROM account_limits WHERE bucket=?", (bucket,)).fetchone()[0]
        conn.commit()
        if hits > (30 if start else 90):
            raise ApiError(429, "slow_down", "Please wait before trying again.")
        if start:
            self.require_turnstile(body)
        if body.get("purpose") == "register" and not setting(conn, "registration_open", True):
            raise ApiError(403, "forbidden", "Registration is closed.")
        operation = shared_accounts.start if start else shared_accounts.finish
        result = operation(conn, body, HERE)
        conn.commit()
        self.send_json(202 if start else 200, result)

    def take_piece(self, conn: sqlite3.Connection, user, upload_id: str, at: str):
        if not at.isdecimal() or not 0 < self._body_unread <= upload_pieces.PIECE_BYTES:
            raise ApiError(400, "invalid_request", "This piece does not fit.")
        length = self._body_unread
        self.send_json(200, {"received": upload_pieces.add(HERE, conn, user["id"], upload_id, int(at), length, self.body_blocks(length))})

    def answer_upload(self, conn: sqlite3.Connection, user, kept: vault.Kept, visibility: str):
        if not kept.fresh:
            self.send_json(409, {"error": "duplicate", "ok": False, "existing_id": kept.item_id, "existingId": kept.item_id})
            return
        if visibility == "public":
            FOLLOWER.tidy()
        row = conn.execute("SELECT * FROM items WHERE id=?", (kept.item_id,)).fetchone()
        self.send_json(201, {"ok": True, "item": item_for(conn, user, row)})

    def handle_api(self, method: str, path: str, query: dict):
        conn = db()
        try:
            self.route_api(conn, method, path, query)
        finally:
            conn.close()

    def route_api(self, conn: sqlite3.Connection, method: str, path: str, query: dict):
        if method == "GET" and path == "/client-state":
            csrf = self.ensure_csrf()
            extra = {"Set-Cookie": self._csrf_set} if self._csrf_set else {}
            answer = sync_state(conn, self.identity(conn), query.get("since", ""))
            if answer is None:
                self.send_empty(204, extra)
            else:
                self.send_json(200, {**answer, "csrf_token": csrf}, extra)
            return
        if method == "GET" and path == "/auth/csrf":
            csrf = self.ensure_csrf()
            self.send_json(200, {"csrf_token": csrf}, {"Set-Cookie": self._csrf_set} if self._csrf_set else None)
            return

        if path in ("/police/pages", "/police/picture") and method == "POST":
            user = self.require_user(conn)
            if not page_reports.enabled():
                raise ApiError(503, "disabled", "Page checks are switched off.")
            is_picture = path.endswith("/picture")
            try:
                rows = [json.loads(urllib.parse.unquote(self.headers.get("X-Page-Report") or ""))] if is_picture else self.read_json(page_reports.MAX_PAGES_BYTES).get("pages")
                picture = self.read_body(page_reports.MAX_PICTURE_BYTES) if is_picture else b""
                if not isinstance(rows, list) or not 1 <= len(rows) <= page_reports.MAX_PAGES or not all(isinstance(row, dict) and isinstance(row.get("item"), str) for row in rows):
                    raise ValueError("invalid_sighting")
                known = {item: reading_shelf.file_named(conn, user, item) for item in {row["item"] for row in rows}}
                if not all(known.values()):
                    raise ApiError(404, "not_found", "Nothing here.")
                watched = [{**row, "sha256": known[row["item"]]["sha256"]} for row in rows if page_reports.watch_of(conn, known[row["item"]]["item_id"]) == "full"]
                if watched:
                    page_reports.accept_picture(DATA_DIR, user["id"], watched[0], picture) if is_picture else page_reports.accept_pages(DATA_DIR, user["id"], watched)
            except ValueError as error:
                raise ApiError(429 if str(error).endswith("_rate") else 400, "invalid_request", "The page report is not valid.") from None
            self.send_json(202, {"accepted": len(watched)})
            return

        if method == "POST" and path in ("/auth/account/start", "/auth/account/finish"):
            self.account_request(conn, path.endswith("/start"))
            return

        if method == "POST" and path == "/auth/login":
            body = self.read_json()
            self.require_turnstile(body)
            ident = str(body.get("identifier", "")).strip().lower()
            pw = str(body.get("password", ""))
            row = conn.execute("SELECT * FROM users WHERE lower(username)=? OR lower(email)=?", (ident, ident)).fetchone()
            ok = False
            if row and row["status"] == "active":
                try:
                    ok = ARGON.verify(row["password_hash"], pw)
                except (VerifyMismatchError, VerificationError, InvalidHashError):
                    ok = False
            if not ok:
                raise ApiError(401, "invalid_credentials", "That username or password doesn't match.")
            raw = make_session(conn, row["id"], self.headers.get("User-Agent", ""))
            conn.execute("UPDATE users SET last_login_at=? WHERE id=?", (now_iso(), row["id"]))
            audit(conn, row["id"], "session.login", "user", row["id"])
            conn.commit()
            csrf = self.ensure_csrf()
            headers = [self.set_cookie(SESSION_COOKIE, raw, max_age=SESSION_ABS_HOURS * 3600)]
            if self._csrf_set:
                headers.append(self._csrf_set)
            self.send_json(200, {"ok": True, "role": row["role"], "libraryAccess": library_access(conn, row), "user": row_user(row), "csrf_token": csrf}, {"Set-Cookie": headers[0]} if len(headers) == 1 else {"Set-Cookie": headers})
            return
        if method == "POST" and path == "/auth/apply":
            user = self.identity(conn)
            if user is None:
                raise ApiError(401, "unauthenticated", "Please sign in to continue.")
            access = apply_for_library(conn, user, str(self.read_json().get("note", "")).strip()[:500])
            conn.commit()
            self.send_json(200, {"ok": True, "libraryAccess": access})
            return

        if method == "POST" and path == "/auth/logout":
            u = self.identity(conn)
            if u:
                h = sha256_hex(self.cookies_().get(SESSION_COOKIE, ""))
                conn.execute("UPDATE sessions SET revoked_at=? WHERE token_hash=?", (now_iso(), h))
                audit(conn, u["id"], "session.logout", "user", u["id"])
                conn.commit()
            self.send_json(200, {"ok": True}, {"Set-Cookie": self.set_cookie(SESSION_COOKIE, "", max_age=0)})
            return
        if method == "POST" and path == "/auth/register/check":
            body = self.read_json()
            token = str(body.get("token", ""))
            row = conn.execute("SELECT i.*, w.email, w.desired_username, w.display_name, w.status AS wstatus FROM invitations i JOIN waitlist_requests w ON w.id=i.waitlist_id WHERE i.token_hash=?", (sha256_hex(token),)).fetchone()
            valid = bool(row and not row["used_at"] and not row["revoked_at"] and row["wstatus"] == "approved" and (ms(row["expires_at"]) or 0) > int(time.time() * 1000))
            if valid:
                self.send_json(200, {"state": "valid", "email": row["email"], "desired_username": row["desired_username"], "display_name": row["display_name"]})
            else:
                self.send_json(200, {"state": "invalid"})
            return
        if method == "POST" and path == "/auth/register":
            body = self.read_json()
            conn.execute("BEGIN IMMEDIATE")
            token = str(body.get("token", ""))
            row = conn.execute("SELECT i.*, w.email, w.desired_username, w.display_name, w.status AS wstatus, w.id AS wid FROM invitations i JOIN waitlist_requests w ON w.id=i.waitlist_id WHERE i.token_hash=?", (sha256_hex(token),)).fetchone()
            valid = bool(row and not row["used_at"] and not row["revoked_at"] and row["wstatus"] == "approved" and (ms(row["expires_at"]) or 0) > int(time.time() * 1000))
            if not valid:
                raise ApiError(410, "expired_token", "This invitation is no longer valid.", extra={"ok": False, "error": "invalid_token"})
            if conn.execute("SELECT 1 FROM users WHERE email=?", (row["email"],)).fetchone():
                raise ApiError(409, "existing_account", "Sign in with your existing account and request access to use this invitation.")
            username = str(body.get("username", "")).strip().lower()
            display = str(body.get("displayName", body.get("display_name", ""))).strip() or row["display_name"]
            pw = str(body.get("password", ""))
            confirm = body.get("password_confirmation", body.get("confirmPassword"))
            if not re.fullmatch(r"[a-z0-9_]{3,32}", username) or username in RESERVED_USERNAMES:
                raise ApiError(409, "username_taken", "That username is not available.", extra={"ok": False, "error": "username_taken"})
            if conn.execute("SELECT 1 FROM users WHERE lower(username)=?", (username,)).fetchone():
                raise ApiError(409, "username_taken", "That username is not available.", extra={"ok": False, "error": "username_taken"})
            weak = validate_password(pw)
            if weak:
                raise ApiError(400, "weak_password", weak, extra={"ok": False, "error": "weak_password"})
            if confirm is not None and confirm != pw:
                raise ApiError(400, "password_mismatch", "The passwords do not match.", extra={"ok": False, "error": "password_mismatch"})
            if not bool(setting(conn, "registration_open", True)):
                raise ApiError(403, "forbidden", "Registration is closed right now.")
            if not display or len(display) > 80:
                raise ApiError(400, "invalid_request", "Please enter a display name (up to 80 characters).")
            cur = conn.execute("INSERT INTO users(username,email,display_name,password_hash,role,status,bio,show_on_public_items,created_at,updated_at,last_login_at) VALUES(?,?,?,?, 'member','active','',1,?,?,?)", (username, row["email"], display, ARGON.hash(pw), now_iso(), now_iso(), now_iso()))
            uid = cur.lastrowid
            conn.execute("UPDATE invitations SET used_at=? WHERE id=?", (now_iso(), row["id"]))
            conn.execute("UPDATE waitlist_requests SET status='registered', registered_user_id=?, reviewed_at=COALESCE(reviewed_at,?) WHERE id=?", (uid, now_iso(), row["wid"]))
            audit(conn, uid, "invitation.use", "user", uid)
            audit(conn, uid, "registration.complete", "user", uid)
            raw = make_session(conn, uid, self.headers.get("User-Agent", ""))
            enqueue_mail(conn, "welcome", row["email"], {"display_name": display, "profile_url": PUBLIC_ORIGIN + "/me"})
            conn.commit()
            u = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            self.send_json(201, {"ok": True, "role": "member", "user": row_user(u), "csrf_token": self.ensure_csrf()}, {"Set-Cookie": self.set_cookie(SESSION_COOKIE, raw, max_age=SESSION_ABS_HOURS * 3600)})
            return
        if method == "POST" and path == "/auth/forgot-password":
            body = self.read_json()
            self.require_turnstile(body)
            ident = str(body.get("identifier", "")).strip().lower()
            row = conn.execute("SELECT * FROM users WHERE lower(username)=? OR lower(email)=?", (ident, ident)).fetchone()
            if row and row["status"] == "active":
                raw = token_raw(32)
                expires = iso_after(minutes=int(setting(conn, "reset_ttl_minutes", 60) or 60))
                cur = conn.execute("INSERT INTO password_reset_tokens(user_id,token_hash,expires_at,created_at) VALUES(?,?,?,?)", (row["id"], sha256_hex(raw), expires, now_iso()))
                enqueue_mail(conn, "password_reset", row["email"], {"display_name": row["display_name"], "reset_url": f"{PUBLIC_ORIGIN}/reset-password?token={raw}", "expiry_minutes": int(setting(conn, "reset_ttl_minutes", 60) or 60)}, reset_id=cur.lastrowid)
                audit(conn, None, "password.reset.request", "user", row["id"])
                conn.commit()
            self.send_json(202, {"ok": True, "accepted": True})
            return
        if method == "POST" and path == "/auth/reset-password":
            body = self.read_json()
            token = str(body.get("token", ""))
            pw = str(body.get("password", ""))
            confirm = body.get("password_confirmation", body.get("confirmPassword"))
            row = conn.execute("SELECT * FROM password_reset_tokens WHERE token_hash=?", (sha256_hex(token),)).fetchone()
            if not row or row["used_at"] or row["revoked_at"] or (ms(row["expires_at"]) or 0) < int(time.time() * 1000):
                raise ApiError(410, "expired_token", "This reset link is no longer valid.", extra={"ok": False, "error": "invalid_token"})
            weak = validate_password(pw)
            if weak:
                raise ApiError(400, "weak_password", weak, extra={"ok": False, "error": "weak_password"})
            if confirm is not None and confirm != pw:
                raise ApiError(400, "password_mismatch", "The passwords do not match.", extra={"ok": False, "error": "password_mismatch"})
            conn.execute("UPDATE users SET password_hash=?, updated_at=? WHERE id=?", (ARGON.hash(pw), now_iso(), row["user_id"]))
            conn.execute("UPDATE password_reset_tokens SET used_at=? WHERE id=?", (now_iso(), row["id"]))
            conn.execute("UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (now_iso(), row["user_id"]))
            desk_keys.revoke_all(conn, row["user_id"], now_iso())
            audit(conn, row["user_id"], "password.reset.complete", "user", row["user_id"])
            conn.commit()
            self.send_json(200, {"ok": True})
            return

        if method == "POST" and path == "/waitlist":
            body = self.read_json()
            self.require_turnstile(body)
            if str(body.get("website", "")).strip():
                self.send_json(202, {"accepted": True, "ok": True, "verification_sent": False}); return
            display = str(body.get("displayName", body.get("display_name", ""))).strip()
            email = str(body.get("email", "")).strip().lower()
            desired = str(body.get("desiredUsername", body.get("desired_username", ""))).strip().lower()
            note = str(body.get("note", "")).strip()[:500]
            fields = {}
            if len(display) < 2 or len(display) > 80: fields["displayName"] = "Please enter your name (2-80 characters)."
            if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email): fields["email"] = "Please enter a valid email address."
            if not re.fullmatch(r"[a-z0-9_]{3,32}", desired): fields["desiredUsername"] = "Use 3-32 lowercase letters, digits or underscores."
            if fields:
                raise ApiError(400, "invalid_request", "Please check the highlighted fields.", fields)
            verify = bool(setting(conn, "email_verification", True))
            existing = conn.execute("SELECT * FROM waitlist_requests WHERE email=? AND status IN ('pending','approved')", (email,)).fetchone()
            member = conn.execute("SELECT 1 FROM users WHERE lower(email)=?", (email,)).fetchone()
            verification_sent = False
            must_wait = may_ask_again_at(conn, email) is not None
            if not existing and not member and not must_wait:
                cur = conn.execute("INSERT INTO waitlist_requests(display_name,email,desired_username,note,email_verified,status,created_at,updated_at) VALUES(?,?,?,?,?,'pending',?,?)", (display, email, desired, note, 0 if verify else 1, now_iso(), now_iso()))
                wid = cur.lastrowid
                status_raw = token_raw(24)
                conn.execute("INSERT INTO waitlist_tokens(waitlist_id,purpose,token_hash,expires_at,created_at) VALUES(?, 'status', ?, ?, ?)", (wid, sha256_hex(status_raw), iso_after(days=30), now_iso()))
                if verify:
                    vraw = token_raw(32)
                    conn.execute("INSERT INTO waitlist_tokens(waitlist_id,purpose,token_hash,expires_at,created_at) VALUES(?, 'email_verification', ?, ?, ?)", (wid, sha256_hex(vraw), iso_after(hours=48), now_iso()))
                    enqueue_mail(conn, "email_verification", email, {"display_name": display, "verification_url": f"{PUBLIC_ORIGIN}/waitlist/verify?token={vraw}", "expiry_hours": 48})
                    verification_sent = True
                else:
                    enqueue_mail(conn, "waitlist_received", email, {"display_name": display})
                    enqueue_mail(conn, "admin_new_request", ADMIN_EMAIL, {"display_name": display, "desired_username": desired, "email": email, "note": note, "admin_waitlist_url": f"{PUBLIC_ORIGIN}/admin/waitlist"})
                audit(conn, None, "waitlist.submit", "waitlist_request", wid)
                conn.commit()
            self.send_json(202, {"accepted": True, "ok": True, "verification_sent": verification_sent if (not existing and not member and not must_wait) else verify})
            return
        if method == "GET" and path == "/waitlist/verify":
            token = str(query.get("token", ""))
            row = conn.execute("SELECT * FROM waitlist_tokens WHERE token_hash=? AND purpose='email_verification'", (sha256_hex(token),)).fetchone()
            if not row or row["used_at"] or (ms(row["expires_at"]) or 0) < int(time.time() * 1000):
                raise ApiError(410, "expired_token", "This link is expired or no longer valid.")
            if not row["used_at"]:
                conn.execute("UPDATE waitlist_tokens SET used_at=?, last_used_at=? WHERE id=?", (now_iso(), now_iso(), row["id"]))
                conn.execute("UPDATE waitlist_requests SET email_verified=1, updated_at=? WHERE id=?", (now_iso(), row["waitlist_id"]))
                w = conn.execute("SELECT * FROM waitlist_requests WHERE id=?", (row["waitlist_id"],)).fetchone()
                audit(conn, None, "waitlist.verify", "waitlist_request", w["id"])
                enqueue_mail(conn, "waitlist_received", w["email"], {"display_name": w["display_name"]})
                enqueue_mail(conn, "admin_new_request", ADMIN_EMAIL, {"display_name": w["display_name"], "desired_username": w["desired_username"], "email": w["email"], "note": w["note"] or "", "admin_waitlist_url": f"{PUBLIC_ORIGIN}/admin/waitlist"})
                conn.commit()
            self.send_json(200, {"verified": True, "ok": True})
            return
        if method == "GET" and path == "/waitlist/status":
            token = str(query.get("token", ""))
            row = conn.execute("SELECT t.*, w.status, w.email_verified, w.created_at FROM waitlist_tokens t JOIN waitlist_requests w ON w.id=t.waitlist_id WHERE t.token_hash=? AND t.purpose='status'", (sha256_hex(token),)).fetchone()
            if not row:
                raise ApiError(404, "not_found", "Nothing here.")
            self.send_json(200, {"status": row["status"], "email_verified": bool(row["email_verified"]), "created_at": row["created_at"]})
            return

        if method == "GET" and path == "/me":
            u = self.require_user(conn)
            used = uploaded_bytes(conn, u["id"])
            count = conn.execute("SELECT COUNT(*) FROM items WHERE owner_id=? AND deleted_at IS NULL", (u["id"],)).fetchone()[0]
            self.send_json(200, {"user": row_user(u), "usage": {"bytes": used, "quota": setting(conn, "user_quota_bytes", 20 * GiB)}, "item_count": count})
            return
        if method == "PATCH" and path == "/me":
            u = self.require_user(conn)
            body = self.read_json()
            sets, vals = [], []
            if "displayName" in body or "display_name" in body:
                dn = str(body.get("displayName", body.get("display_name"))).strip()
                if not dn or len(dn) > 80: raise ApiError(400, "invalid_request", "Display name must be 1-80 characters.")
                sets.append("display_name=?"); vals.append(dn)
            if "bio" in body:
                bio = str(body.get("bio") or "")[:500]; sets.append("bio=?"); vals.append(bio)
            if "showOnPublic" in body or "show_on_public_items" in body:
                sets.append("show_on_public_items=?"); vals.append(1 if body.get("showOnPublic", body.get("show_on_public_items")) else 0)
            if sets:
                vals.append(u["id"]); conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", vals); audit(conn, u["id"], "profile.update", "user", u["id"]); conn.commit()
            self.send_json(200, {"ok": True})
            return
        if method == "POST" and path == "/me/deep-index/taught":
            u = self.require_user(conn)
            self.read_json()
            deep_index.taught(conn, u["id"])
            self.send_json(200, {"ok": True})
            return
        if method == "POST" and path == "/me/password":
            u = self.require_user(conn)
            body = self.read_json()
            cur = str(body.get("current_password", body.get("current", "")))
            new = str(body.get("new_password", body.get("next", "")))
            try:
                if not ARGON.verify(u["password_hash"], cur):
                    raise ApiError(400, "password_mismatch", "That current password doesn't match.", extra={"ok": False, "error": "mismatch"})
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                raise ApiError(400, "password_mismatch", "That current password doesn't match.", extra={"ok": False, "error": "mismatch"})
            weak = validate_password(new)
            if weak:
                raise ApiError(400, "weak_password", weak, extra={"ok": False, "error": "weak_password"})
            conn.execute("UPDATE users SET password_hash=?, updated_at=? WHERE id=?", (ARGON.hash(new), now_iso(), u["id"]))
            curh = sha256_hex(self.cookies_().get(SESSION_COOKIE, ""))
            conn.execute("UPDATE sessions SET revoked_at=? WHERE user_id=? AND token_hash<>? AND revoked_at IS NULL", (now_iso(), u["id"], curh))
            audit(conn, u["id"], "password.change", "user", u["id"]); conn.commit()
            self.send_json(200, {"ok": True})
            return

        if method == "POST" and path == "/items/upload":
            u = self.require_user(conn)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ApiError(400, "invalid_request", "Invalid length.")
            kind, filename, title, visibility = upload_wishes(query, length)
            item_id = str(uuid.uuid4())
            try:
                vault.check_room(HERE, conn, u["id"], length)
                with vault.arriving(HERE, item_id) as incoming:
                    file = vault.write(incoming, self.body_blocks(length))
                    if file.size != length:
                        raise ApiError(400, "upload_incomplete", "The upload did not finish. Please try again.", extra={"ok": False, "error": "network"})
                    kept = vault.store(HERE, conn, u, item_id, file, filename, {"kind": kind, "title": title, "visibility": visibility}, from_trash=False)
            except vault.Refused as refused:
                self.close_connection = self.close_connection or self._body_unread > 0
                raise storing_refusal(refused.reason, of_upload=True) from None
            self.answer_upload(conn, u, kept, visibility)
            return
        if method == "POST" and path == "/items/uploads":
            u, body = self.require_user(conn), self.read_json()
            size = body.get("size") if type(body.get("size")) is int else 0
            try:
                upload_id = upload_pieces.begin(HERE, conn, u["id"], *upload_wishes(body, size), size)
            except vault.Refused as refused:
                raise storing_refusal(refused.reason, of_upload=True) from None
            self.send_json(201, {"id": upload_id, "received": 0, "piece": upload_pieces.PIECE_BYTES})
            return
        m_upload = re.fullmatch(r"/items/uploads/([0-9a-f-]{36})(/finish)?", path)
        if m_upload and method == ("POST" if m_upload[2] else "PUT"):
            u = self.require_user(conn)
            try:
                if m_upload[2]:
                    self.answer_upload(conn, u, *upload_pieces.finish(HERE, conn, u, m_upload[1]))
                else:
                    self.take_piece(conn, u, m_upload[1], query.get("at", ""))
            except vault.Refused as refused:
                raise storing_refusal(refused.reason, of_upload=True) from None
            except upload_pieces.Unknown:
                raise ApiError(404, "not_found", "This upload is not open any more.") from None
            except upload_pieces.Unfinished:
                raise ApiError(400, "upload_incomplete", "The upload did not finish. Please try again.", extra={"ok": False, "error": "network"}) from None
            except upload_pieces.Busy:
                raise ApiError(503, "busy", "This upload is being stored.") from None
            return

        if method == "POST" and path == "/arrivals":
            u = self.require_user(conn)
            row = arrivals.ask(HERE, conn, u, self.read_json())
            FOLLOWER.wake()
            self.send_json(200, {"ok": True, "arrival": arrivals.shown(HERE, row, FOLLOWER.share_of(row["id"]))}); return
        m_arrival = re.fullmatch(r"/arrivals/([0-9a-fA-F-]{8,64})", path)
        if m_arrival and method == "DELETE":
            u = self.require_user(conn)
            job_id = arrivals.drop(HERE, conn, u["id"], m_arrival.group(1))
            if job_id:
                FOLLOWER.cancel(u["id"], job_id)
            self.send_json(200, {"ok": True}); return

        m_reading = re.fullmatch(r"/reading(?:/([0-9a-fA-F-]{8,64})(\.pages)?)?", path)
        if m_reading:
            u, item_id, form = self.require_user(conn), m_reading.group(1), reading_shelf.FORMS[m_reading.group(2)]
            if self.headers.get("X-Library-Account") != str(u["id"]):
                raise ApiError(403, "other_account", "This shelf belongs to another account.")
            read = query["file"] if re.fullmatch(r"[0-9a-f]{64}", query.get("file", "")) else None
            if method == "GET":
                self.send_json(200, reading_shelf.book(conn, u, item_id, form, read) if item_id else {"books": reading_shelf.books(conn, u, query.get("item"), read)}); return
            if method == "PUT" and item_id:
                saved = reading_shelf.save(conn, u, item_id, form, self.read_json(reading_shelf.BODY_BYTES), now_iso(), read)
                self.send_json(200, {"ok": True, **saved}); return
            if method == "DELETE" and item_id:
                since = re.fullmatch(r"\d{1,12}", query.get("since", "0"))
                self.send_json(200, {"ok": True, "removed": reading_shelf.remove(conn, u, item_id, moment(-int(since[0]) if since else 0), read)}); return

        m = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})", path)
        m_dl = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})/download", path)
        m_pages = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})/pages(\.pdf)?", path)
        m_cover = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})/cover(?:/(\d{1,4}))?", path)
        if m_cover and m_cover[2] and method == "GET":
            self.item_cover(conn, m_cover[1], int(m_cover[2]), query.get("v", "")); return
        m_jacket = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})/jacket/(\d{1,4})", path)
        if m_jacket and method == "GET":
            self.item_jacket(conn, m_jacket[1], int(m_jacket[2]), query.get("v", "")); return
        if m_cover and not m_cover[2] and method == "PATCH":
            self.choose_cover(conn, m_cover[1]); return
        m_action = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})/(restore|enrichment/retry)", path)
        m_keep = re.fullmatch(r"/items/([0-9a-fA-F-]{8,64})/(keep|copy)", path)
        if m_keep and (method == "POST" or method in ("PATCH", "DELETE") and m_keep.group(2) == "keep"):
            {"POST": self.keep_item, "PATCH": self.edit_kept_item, "DELETE": self.leave_item}[method](conn, m_keep.group(1)); return
        if m_dl and method == "GET":
            self.item_download(conn, m_dl.group(1), query.get("inline") == "1"); return
        if m_pages and (method == "GET" or method == "POST" and not m_pages.group(2)):
            self.item_pages(conn, method, m_pages.group(1), bool(m_pages.group(2))); return
        if m and method == "GET":
            u = self.require_user(conn)
            row = conn.execute("SELECT * FROM items WHERE id=?", (m.group(1),)).fetchone()
            if not row or (row["owner_id"] != u["id"] and u["role"] != "admin" and not (row["visibility"] == "public" and row["deleted_at"] is None)):
                raise ApiError(404, "not_found", "Nothing here.")
            self.send_json(200, {"ok": True, "item": item_for(conn, u, row)}); return
        if m and method == "PATCH":
            u = self.require_user(conn)
            row = conn.execute("SELECT * FROM items WHERE id=?", (m.group(1),)).fetchone()
            if not row or (row["owner_id"] != u["id"] and u["role"] != "admin"):
                raise ApiError(404, "not_found", "Nothing here.")
            body = self.read_json()
            new_name = self.checked_file_name(conn, row["id"], body["fileName"]) if "fileName" in body else None
            kind_changed = False
            changed = checked_details(body)
            sets = [f"{META_FIELDS[name][0]}=?" for name in changed]
            vals = [json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value for value in changed.values()]
            kind = body.get("kind")
            if kind in ALL_ITEM_KINDS and kind != row["kind"]:
                swap = kind in ALLOWED_EXT and row["kind"] in ALLOWED_EXT
                if swap:
                    stored = conn.execute("SELECT extension FROM item_files WHERE item_id=?", (row["id"],)).fetchone()
                    if stored and stored["extension"] not in ALLOWED_EXT[kind]:
                        raise ApiError(400, "invalid_request", f"This file type cannot be saved as a {kind}.")
                if swap or row["metadata_state"] in ("draft", "queued", "failed"):
                    sets.append("kind=?"); vals.append(kind)
                    kind_changed = True
            vis = body.get("visibility")
            if vis in ("private", "public"):
                if vis != row["visibility"]:
                    if vis == "private":
                        vault.let_go(HERE, conn, row["id"])
                    sets.append("visibility=?"); vals.append(vis)
                    if vis == "public" and not row["published_at"]:
                        sets.append("published_at=?"); vals.append(now_iso())
                    audit(conn, u["id"], "item.publish" if vis == "public" else "item.unpublish", "item", row["id"])
            if not sets and new_name is None:
                self.send_json(200, {"ok": True, "item": item_from_row(conn, row)}); return
            if changed.get("title") and row["metadata_state"] in ("review", "failed"):
                sets.append("metadata_state='ready'")
            if new_name is not None:
                conn.execute("UPDATE item_files SET original_filename=? WHERE item_id=?", (new_name, row["id"]))
                audit(conn, u["id"], "item.update", "item", row["id"], {"renamed": True})
            sets.append("updated_at=?"); vals.append(now_iso()); vals.append(row["id"])
            conn.execute(f"UPDATE items SET {', '.join(sets)} WHERE id=?", vals)
            if kind_changed:
                reconcile_enrichment_status(conn, row["id"])
            if changed:
                conn.execute("UPDATE kept_books SET details=json_remove(details, " + ",".join("?" * len(changed)) + ") WHERE user_id=? AND item_id=?", (*(f"$.{name}" for name in changed), u["id"], row["id"]))
                before = checked_details(meta_of(row))
                audit(conn, u["id"], "item.update", "item", row["id"], {"fields": [name for name, value in changed.items() if value != before[name]]})
            if "accept_fields" in body or "acceptFields" in body or body.get("accept_suggestions"):
                conn.execute("UPDATE enrichment_suggestions SET accepted_at=COALESCE(accepted_at,?) WHERE item_id=?", (now_iso(), row["id"]))
                audit(conn, u["id"], "item.suggestion.accept", "item", row["id"])
            conn.commit()
            if vis in ("private", "public"):
                FOLLOWER.tidy()
            row = conn.execute("SELECT * FROM items WHERE id=?", (row["id"],)).fetchone()
            self.send_json(200, {"ok": True, "item": item_for(conn, u, row)}); return
        if m and method == "DELETE":
            u = self.require_user(conn)
            row = conn.execute("SELECT * FROM items WHERE id=?", (m.group(1),)).fetchone()
            if not row or (row["owner_id"] != u["id"] and u["role"] != "admin"):
                raise ApiError(404, "not_found", "Nothing here.")
            if query.get("permanent") == "1":
                self.purge_item(conn, u, row)
                self.send_json(200, {"ok": True}); return
            if row["deleted_at"] is not None:
                self.send_json(200, {"ok": True}); return
            vault.let_go(HERE, conn, row["id"])
            purge_after = purge_moment(conn)
            conn.execute("UPDATE items SET deleted_at=?, deleted_by=?, visibility='private', purge_after=?, updated_at=? WHERE id=?", (now_iso(), u["id"], purge_after, now_iso(), row["id"]))
            audit(conn, u["id"], "item.delete", "item", row["id"])
            conn.commit(); FOLLOWER.tidy(); self.send_json(200, {"ok": True}); return
        if m_action and method == "POST":
            u = self.require_user(conn)
            item_id, action = m_action.group(1), m_action.group(2)
            row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            if not row or (row["owner_id"] != u["id"] and u["role"] != "admin"):
                raise ApiError(404, "not_found", "Nothing here.")
            if action == "restore":
                if row["deleted_at"] is None:
                    self.send_json(200, {"ok": True, "item": item_from_row(conn, row)}); return
                if removed_by_other(u, row):
                    raise ApiError(403, "forbidden", "An admin removed this item. Only an admin can restore it.")
                if row["purge_after"] and (ms(row["purge_after"]) or 0) < int(time.time() * 1000):
                    raise ApiError(410, "expired_token", "This item can no longer be restored.")
                vault.restore(HERE, conn, u["id"], item_id); conn.commit()
                row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                self.send_json(200, {"ok": True, "item": item_from_row(conn, row)}); return
            active = conn.execute("SELECT 1 FROM enrichment_jobs WHERE item_id=? AND status IN ('queued','running')", (item_id,)).fetchone()
            if active:
                raise ApiError(409, "job_unavailable", "The worker is already reading this item.")
            backlog.queue(conn, item_id, now_iso())
            audit(conn, u["id"], "worker.retry", "item", item_id); conn.commit()
            self.send_json(202, {"ok": True}); return

        if path == "/repositories" or path.startswith("/repositories/"):
            u = self.current_user(conn)
            if not beta.sees(conn, u, "repositories"):
                raise ApiError(404, "not_found", "Nothing here.")
            repository_api.handle(self, conn, u, method, path.removeprefix("/repositories"), query, HERE)
            return

        if path.startswith("/tablet/"):
            tablet.handle(self, conn, method, path.removeprefix("/tablet"), HERE)
            return

        if path.startswith("/paper/"):
            paper_api.handle(self, conn, self.require_user(conn), method, path.removeprefix("/paper"), HERE)
            return

        if path == "/book-pages" and method == "GET":
            u = self.require_user(conn)
            self.send_json(200, book_pages.answer(DATA_DIR, conn, u, query.get("q", ""), query.get("but", "")))
            return

        if path.startswith("/desk/"):
            desk.handle(self, conn, self.require_user(conn), method, path.removeprefix("/desk"), HERE)
            return

        if path == "/doors":
            doors.handle(self, conn, self.require_user(conn), method, HERE)
            return

        if path == "/recognise":
            recognise.handle(self, conn, self.require_user(conn), method, HERE)
            return

        if path == "/beyond":
            beyond.handle(self, conn, self.require_user(conn), method, HERE)
            return

        if path.startswith("/translation/"):
            translation_api.handle(self, conn, self.require_user(conn), method, path.removeprefix("/translation"), HERE)
            return

        if path.startswith("/admin/"):
            u = self.require_admin(conn)
            self.route_admin(conn, u, method, path, query)
            return

        raise ApiError(404, "not_found", "Nothing here.")

    def route_admin(self, conn: sqlite3.Connection, u, method: str, path: str, query: dict):
        def audit_account_change(change: str, alias: str, detail: dict | None = None) -> None:
            try:
                audit(conn, u["id"], "live.settings.update", "source-z-account", alias[:64], {"change": change, **(detail or {})})
                conn.commit()
            except sqlite3.Error:
                pass
        if path == "/admin/live" and method == "GET":
            self.send_json(200, legacy_admin_call("GET", "/api/admin/live")); return
        if path == "/admin/live" and method == "POST":
            body = self.read_json()
            allowed = {"search_enabled", "downloads_enabled", "per_client_daily_downloads"}
            patch = {key: body[key] for key in allowed if key in body}
            if not patch:
                raise ApiError(400, "invalid_request", "No live settings were supplied.")
            legacy_admin_call("POST", "/api/admin/live", patch)
            status_payload = legacy_admin_call("GET", "/api/admin/live")
            audit(conn, u["id"], "live.settings.update", "settings", "source-z-live", {"keys": sorted(patch)})
            conn.commit()
            self.send_json(200, status_payload); return
        if path == "/admin/deep-index" and method in ("GET", "POST"):
            if method == "POST":
                changed = deep_index.change(conn, u["id"], self.read_json())
                audit(conn, u["id"], "live.settings.update", "settings", "deep-index", {"keys": changed})
                conn.commit()
            try:
                account = legacy_admin_call("GET", "/api/admin/deep-index", timeout=30.0)
            except ApiError as silent:
                account = {"has_key": True, "credit": None, "error": silent.message}
            credit = account.get("credit")
            self.send_json(200, {**deep_index.overview(conn), "has_key": account.get("has_key"), "credit": None if credit is None else deep_index.dollars(credit), "error": account.get("error")}); return
        if path == "/admin/manycopies" and method == "GET":
            self.send_json(200, legacy_admin_call("GET", "/api/admin/manycopies")); return
        if path == "/admin/manycopies" and method == "POST":
            body = self.read_json()
            patch = {key: body[key] for key in ("search_enabled", "downloads_enabled") if isinstance(body.get(key), bool)}
            if not patch:
                raise ApiError(400, "invalid_request", "No Many Copies settings were supplied.")
            legacy_admin_call("POST", "/api/admin/manycopies", patch)
            audit(conn, u["id"], "live.settings.update", "settings", "many-copies-live", {"keys": sorted(patch)})
            conn.commit()
            self.send_json(200, legacy_admin_call("GET", "/api/admin/manycopies")); return
        if path == "/admin/manycopies/check" and method == "POST":
            self.read_json()
            self.send_json(200, legacy_admin_call("POST", "/api/admin/manycopies/check")); return
        if path == "/admin/manycopies/clear-cache" and method == "POST":
            self.read_json()
            legacy_admin_call("POST", "/api/admin/manycopies/clear-cache")
            audit(conn, u["id"], "live.cache.clear", "cache", "many-copies-live", {})
            conn.commit()
            self.send_json(200, legacy_admin_call("GET", "/api/admin/manycopies")); return
        if path == "/admin/proquest" and method == "GET":
            self.send_json(200, legacy_admin_call("GET", "/api/admin/proquest")); return
        if path == "/admin/proquest" and method == "POST":
            body = self.read_json()
            patch = {key: body[key] for key in ("search_enabled", "downloads_enabled", "max_rows", "zoom_steps", "dpi") if key in body}
            if not patch:
                raise ApiError(400, "invalid_request", "No ProQuest settings were supplied.")
            legacy_admin_call("POST", "/api/admin/proquest", patch)
            audit(conn, u["id"], "live.settings.update", "settings", "proquest-live", {"keys": sorted(patch)})
            conn.commit()
            self.send_json(200, legacy_admin_call("GET", "/api/admin/proquest")); return
        if path == "/admin/proquest/check" and method == "POST":
            self.read_json()
            self.send_json(200, legacy_admin_call("POST", "/api/admin/proquest/check", timeout=180.0)); return
        if path == "/admin/proquest/clear-cache" and method == "POST":
            self.read_json()
            legacy_admin_call("POST", "/api/admin/proquest/clear-cache")
            audit(conn, u["id"], "live.cache.clear", "cache", "proquest-live", {})
            conn.commit()
            self.send_json(200, legacy_admin_call("GET", "/api/admin/proquest")); return
        if path == "/admin/live/check" and method == "POST":
            self.read_json()
            self.send_json(200, legacy_admin_call("POST", "/api/admin/live/check")); return
        if path == "/admin/live/clear-cache" and method == "POST":
            self.read_json()
            legacy_admin_call("POST", "/api/admin/live/clear-cache")
            status_payload = legacy_admin_call("GET", "/api/admin/live")
            audit(conn, u["id"], "live.cache.clear", "cache", "source-z-live", {})
            conn.commit()
            self.send_json(200, status_payload); return
        if path == "/admin/live/accounts" and method == "GET":
            self.send_json(200, legacy_admin_call("GET", "/api/admin/live/accounts")); return
        if path == "/admin/live/accounts" and method == "POST":
            body = self.read_json()
            payload = {key: body.get(key) for key in ("alias", "email", "password") if key in body}
            snapshot = legacy_admin_call("POST", "/api/admin/live/accounts", payload, timeout=180.0)
            added_alias = str(snapshot.get("accounts", [{}])[-1].get("alias") or payload.get("alias") or "auto") if isinstance(snapshot, dict) else str(payload.get("alias") or "auto")
            audit_account_change("account.add", added_alias)
            self.send_json(200, snapshot); return
        if path in ("/admin/live/accounts/probe-all", "/admin/live/accounts/reset-all") and method == "POST":
            self.read_json()
            action = path.rsplit("/", 1)[-1]
            snapshot = legacy_admin_call("POST", "/api/admin/live/accounts/" + action, {}, timeout=240.0)
            audit_account_change("accounts." + action, "all")
            self.send_json(200, snapshot); return
        account_action = re.fullmatch(r"/admin/live/accounts/([a-z0-9][a-z0-9_-]{0,31})/(probe|reset|relogin)", path)
        if account_action and method == "POST":
            alias, action = account_action.group(1), account_action.group(2)
            self.read_json()
            snapshot = legacy_admin_call("POST", f"/api/admin/live/accounts/{alias}/{action}", {}, timeout=180.0)
            audit_account_change("account." + action, alias)
            self.send_json(200, snapshot); return
        account_delete = re.fullmatch(r"/admin/live/accounts/([a-z0-9][a-z0-9_-]{0,31})", path)
        if account_delete and method == "DELETE":
            alias = account_delete.group(1)
            snapshot = legacy_admin_call("DELETE", f"/api/admin/live/accounts/{alias}?purge=1", None, timeout=60.0)
            audit_account_change("account.remove", alias)
            self.send_json(200, snapshot); return
        if path.startswith("/admin/database/") and path != "/admin/database/audit-statement":
            u = self.require_admin(conn)
            global _BABEL_STUDIO_API
            if _BABEL_STUDIO_API is None:
                import importlib.util
                studio_spec = importlib.util.spec_from_file_location("babel_studio_api", Path(__file__).with_name("studio_api.py"))
                if studio_spec is None or studio_spec.loader is None:
                    raise ApiError(500, "internal_error", "The database studio is unavailable.")
                studio = importlib.util.module_from_spec(studio_spec)
                studio_spec.loader.exec_module(studio)
                _BABEL_STUDIO_API = studio
            if _BABEL_STUDIO_API.handle(self, conn, method, path[len("/admin/database"):], query, u, _ModuleContext()):
                return
        if method == "POST" and path == "/admin/database/audit-statement":
            body = self.read_json()
            audit(conn, u["id"], "database.write", "database", "user-library", {"digest": str(body.get("digest", ""))[:64], "rows": int(body.get("rows", 0) or 0)})
            conn.commit(); self.send_json(200, {"ok": True}); return
        m = re.fullmatch(r"/admin/waitlist/(\d+)/(approve|reject|reopen|resend|revoke)", path)
        if m and method == "POST":
            wid, action = int(m.group(1)), m.group(2)
            conn.execute("BEGIN IMMEDIATE")
            req = conn.execute("SELECT * FROM waitlist_requests WHERE id=?", (wid,)).fetchone()
            if not req:
                raise ApiError(404, "not_found", "That request no longer exists.")
            body = self.read_json()
            linked = req["registered_user_id"]
            if linked and conn.execute("SELECT 1 FROM users WHERE id=? AND account_scope='shared'", (linked,)).fetchone():
                if action == "revoke" and conn.execute("SELECT 1 FROM users WHERE id=? AND role='admin'", (linked,)).fetchone():
                    raise ApiError(409, "invalid_request", "Remove the administrator role first.")
                transitions = {
                    "approve": (("pending", "rejected"), "registered", "granted"),
                    "reject": (("pending",), "rejected", "rejected"),
                    "reopen": (("rejected",), "pending", "pending"),
                    "revoke": (("registered",), "rejected", "rejected"),
                }
                if action not in transitions or req["status"] not in transitions[action][0]:
                    raise ApiError(409, "invalid_request", "Check the current request status.")
                _, state, access = transitions[action]
                conn.execute("UPDATE waitlist_requests SET status=?,reviewed_by=?,reviewed_at=?,decision_note=?,updated_at=? WHERE id=?", (state, u["id"], now_iso(), str(body.get("note", ""))[:500], now_iso(), wid))
                set_access(conn, linked, access)
                if action == "approve":
                    enqueue_mail(conn, "waitlist_approved", req["email"], {"display_name": req["display_name"], "linked_account": True})
                if action == "reject" and body.get("sendEmail", True):
                    enqueue_mail(conn, "waitlist_rejected", req["email"], {"display_name": req["display_name"], "optional_note": str(body.get("note", ""))[:500], "linked_account": True})
                audit(conn, u["id"], "waitlist.reject" if action == "revoke" else "waitlist." + action, "waitlist_request", wid, {"access": access, "action": action})
                conn.commit()
                self.send_json(200, {"ok": True, "libraryAccess": access})
                return
            if action == "approve":
                if req["status"] not in ("pending", "rejected", "expired"):
                    raise ApiError(409, "invalid_request", "This request can't be approved in its current state.")
                for old in conn.execute("SELECT id FROM invitations WHERE waitlist_id=? AND used_at IS NULL AND revoked_at IS NULL", (wid,)).fetchall():
                    conn.execute("UPDATE invitations SET revoked_at=? WHERE id=?", (now_iso(), old["id"]))
                raw = token_raw(32); expires = iso_after(hours=float(setting(conn, "invite_ttl_hours", 168) or 168))
                cur = conn.execute("INSERT INTO invitations(waitlist_id,email,token_hash,expires_at,created_by,created_at) VALUES(?,?,?,?,?,?)", (wid, req["email"], sha256_hex(raw), expires, u["id"], now_iso()))
                iid = cur.lastrowid; _RAW_INVITES[iid] = (raw, ms(expires) or 0)
                conn.execute("UPDATE waitlist_requests SET status='approved', reviewed_by=?, reviewed_at=?, decision_note=NULL, updated_at=? WHERE id=?", (u["id"], now_iso(), now_iso(), wid))
                link = f"{PUBLIC_ORIGIN}/register?token={raw}"
                oid, mstatus = enqueue_mail(conn, "waitlist_approved", req["email"], {"display_name": req["display_name"], "email": req["email"], "invitation_url": link, "expiry_hours": int(setting(conn, "invite_ttl_hours", 168) or 168), "expires_at": expires}, invitation_id=iid)
                conn.execute("UPDATE invitations SET send_count=send_count+1, last_sent_at=? WHERE id=?", (now_iso(), iid))
                conn.execute("INSERT INTO invitation_sends(invitation_id,outbox_id,attempt_number,status,created_at,sent_at) VALUES(?,?,?,?,?,?)", (iid, oid, 1, mstatus, now_iso(), now_iso() if mstatus == "sent" else None))
                conn.execute("UPDATE waitlist_requests SET invite_sent_at=? WHERE id=?", (now_iso(), wid))
                audit(conn, u["id"], "waitlist.approve", "waitlist_request", wid); audit(conn, u["id"], "invitation.create", "invitation", iid)
                conn.commit()
                self.send_json(201, {"ok": True, "link": link, "mailSent": mail_configured(conn), "expiresAt": ms(expires), "invitation_id": iid})
                return
            if action == "reject":
                if req["status"] not in ("pending", "approved"):
                    raise ApiError(409, "invalid_request", "This request can't be rejected in its current state.")
                note = str(body.get("note", "")).strip()[:500]
                conn.execute("UPDATE waitlist_requests SET status='rejected', reviewed_by=?, reviewed_at=?, decision_note=?, updated_at=? WHERE id=?", (u["id"], now_iso(), note, now_iso(), wid))
                conn.execute("UPDATE invitations SET revoked_at=? WHERE waitlist_id=? AND used_at IS NULL AND revoked_at IS NULL", (now_iso(), wid))
                if body.get("sendEmail", body.get("send_email", True)):
                    enqueue_mail(conn, "waitlist_rejected", req["email"], {"display_name": req["display_name"], "optional_note": note, "reapply_after": waiting_time(int(setting(conn, "reject_cooldown_days", 30) or 0))})
                audit(conn, u["id"], "waitlist.reject", "waitlist_request", wid); conn.commit(); self.send_json(200, {"ok": True}); return
            if action == "reopen":
                if req["status"] not in ("rejected", "expired", "withdrawn"):
                    raise ApiError(409, "invalid_request", "This request can't be reopened in its current state.")
                conn.execute("UPDATE waitlist_requests SET status='pending', reviewed_by=NULL, reviewed_at=NULL, decision_note='', updated_at=? WHERE id=?", (now_iso(), wid))
                audit(conn, u["id"], "waitlist.reopen", "waitlist_request", wid); conn.commit(); self.send_json(200, {"ok": True}); return
            if action == "revoke":
                inv = conn.execute("SELECT * FROM invitations WHERE waitlist_id=? ORDER BY id DESC LIMIT 1", (wid,)).fetchone()
                if inv and inv["used_at"]:
                    raise ApiError(409, "invalid_request", "This invitation has already been used.")
                conn.execute("UPDATE invitations SET revoked_at=? WHERE waitlist_id=? AND revoked_at IS NULL", (now_iso(), wid))
                conn.execute("UPDATE waitlist_requests SET status='pending', reviewed_at=NULL, updated_at=? WHERE id=?", (now_iso(), wid))
                audit(conn, u["id"], "invitation.revoke", "waitlist_request", wid); conn.commit(); self.send_json(200, {"ok": True}); return
            if action == "resend":
                if req["status"] == "registered":
                    raise ApiError(409, "invalid_request", "This invitation has already been used.")
                return self.route_admin(conn, u, "POST", f"/admin/waitlist/{wid}/approve", query) if False else self._resend_invite(conn, u, req)
        if method == "POST" and path == "/admin/invitations/direct":
            body = self.read_json()
            display = str(body.get("displayName", "")).strip()
            email = str(body.get("email", "")).strip().lower()
            if len(display) < 1 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
                raise ApiError(400, "invalid_request", "Enter a name and valid email address.")
            if conn.execute("SELECT 1 FROM waitlist_requests WHERE email=? AND status IN ('pending','approved','registered')", (email,)).fetchone():
                raise ApiError(409, "invalid_request", "An open request or account already exists for this email.")
            desired = re.sub(r"[^a-z0-9_]", "_", email.split("@")[0].lower())[:32] or "reader"
            cur = conn.execute("INSERT INTO waitlist_requests(display_name,email,desired_username,note,email_verified,status,created_at,updated_at) VALUES(?,?,?,?,1,'pending',?,?)", (display, email, desired, "Invited by admin", now_iso(), now_iso()))
            wid = cur.lastrowid; audit(conn, u["id"], "waitlist.submit", "waitlist_request", wid); conn.commit()
            req = conn.execute("SELECT * FROM waitlist_requests WHERE id=?", (wid,)).fetchone()
            self._approve_direct(conn, u, req); return
        m = re.fullmatch(r"/admin/users/(\d+)/live-limit", path)
        if m and method in ("PATCH", "POST"):
            uid = int(m.group(1))
            target = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not target:
                raise ApiError(404, "not_found", "Member not found.")
            if target["role"] == "admin":
                raise ApiError(400, "invalid_request", "Admin accounts already have unlimited live downloads.")
            body = self.read_json()
            raw_limit = body.get("daily_limit", body.get("dailyLimit"))
            if raw_limit is None or raw_limit == "":
                conn.execute("DELETE FROM user_live_limits WHERE user_id=?", (uid,))
                limit = None
            else:
                try:
                    limit = int(raw_limit)
                except (TypeError, ValueError):
                    raise ApiError(400, "invalid_request", "Daily limit must be a whole number from 0 to 1000.")
                if isinstance(raw_limit, bool) or limit < 0 or limit > 1000:
                    raise ApiError(400, "invalid_request", "Daily limit must be a whole number from 0 to 1000.")
                conn.execute(
                    "INSERT INTO user_live_limits(user_id,daily_limit,updated_at,updated_by) VALUES(?,?,?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET daily_limit=excluded.daily_limit,updated_at=excluded.updated_at,updated_by=excluded.updated_by",
                    (uid, limit, now_iso(), u["id"]),
                )
            audit(conn, u["id"], "settings.update", "user", uid, {"live_daily_download_limit": limit})
            conn.commit()
            self.send_json(200, {"ok": True, "userId": uid, "dailyLimit": limit})
            return
        m = re.fullmatch(r"/admin/users/(\d+)/(status|role|send-reset)", path)
        if m and method in ("PATCH", "POST"):
            uid, action = int(m.group(1)), m.group(2)
            target = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if library_access(conn, target) != "granted":
                raise ApiError(404, "not_found", "Member not found.")
            body = self.read_json() if action != "send-reset" else {}
            active_admins = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND status='active'").fetchone()[0]
            if action == "status":
                st = str(body.get("status", ""))
                if st not in ("active", "suspended"): raise ApiError(400, "invalid_request", "Unknown status.")
                if st == "suspended" and target["role"] == "admin" and target["status"] == "active" and active_admins <= 1:
                    self.send_json(409, {"error": {"code": "last_admin", "message": "The last active admin cannot be suspended."}, "ok": False, "error": "last_admin"}); return
                conn.execute("UPDATE users SET status=?, suspended_at=?, suspended_by=? WHERE id=?", (st, now_iso() if st == "suspended" else None, u["id"] if st == "suspended" else None, uid))
                if st == "suspended":
                    conn.execute("UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (now_iso(), uid))
                    tablet.revoke_all(conn, uid, now_iso())
                    desk_keys.revoke_all(conn, uid, now_iso())
                audit(conn, u["id"], "user.suspend" if st == "suspended" else "user.reactivate", "user", uid); conn.commit(); self.send_json(200, {"ok": True}); return
            if action == "role":
                role = str(body.get("role", ""))
                if role not in ("member", "admin"): raise ApiError(400, "invalid_request", "Unknown role.")
                if role == "member" and target["role"] == "admin" and target["status"] == "active" and active_admins <= 1:
                    self.send_json(409, {"error": {"code": "last_admin", "message": "The last active admin cannot be demoted."}, "ok": False, "error": "last_admin"}); return
                conn.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
                audit(conn, u["id"], "user.grant_admin" if role == "admin" else "user.revoke_admin", "user", uid); conn.commit(); self.send_json(200, {"ok": True}); return
            if action == "send-reset":
                self._issue_reset(conn, u, target); self.send_json(202, {"ok": True}); return
        m = re.fullmatch(r"/admin/items/([0-9a-fA-F-]{8,64})/moderate", path)
        if m and method == "POST":
            item_id = m.group(1); body = self.read_json(); action = str(body.get("action", ""))
            row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            if not row: raise ApiError(404, "not_found", "Item not found.")
            if action in ("unpublish", "remove"):
                vault.let_go(HERE, conn, item_id)
            if action == "unpublish":
                conn.execute("UPDATE items SET visibility='private', moderated_at=?, moderation_note=?, updated_at=? WHERE id=?", (now_iso(), str(body.get("note", ""))[:500], now_iso(), item_id)); audit(conn, u["id"], "item.moderate.unpublish", "item", item_id)
            elif action == "restore_public":
                if row["deleted_at"] is not None: raise ApiError(409, "invalid_request", "Restore the item before making it public.")
                conn.execute("UPDATE items SET visibility='public', published_at=COALESCE(published_at,?), moderated_at=?, updated_at=? WHERE id=?", (now_iso(), now_iso(), now_iso(), item_id)); audit(conn, u["id"], "item.moderate.restore_public", "item", item_id)
            elif action == "remove":
                conn.execute("UPDATE items SET visibility='private', deleted_at=?, deleted_by=?, purge_after=?, moderated_at=?, moderation_note=?, updated_at=? WHERE id=?", (now_iso(), u["id"], purge_moment(conn), now_iso(), str(body.get("note", ""))[:500], now_iso(), item_id)); audit(conn, u["id"], "item.moderate.remove", "item", item_id)
            else:
                raise ApiError(400, "invalid_request", "Unknown moderation action.")
            conn.commit(); FOLLOWER.tidy(); row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone(); self.send_json(200, {"ok": True, "item": item_from_row(conn, row)}); return
        if method == "GET" and path == "/admin/worker":
            self.send_json(200, {"worker": worker_health(conn), "counts": {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM enrichment_jobs GROUP BY status")}, "scans": {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM ocr_jobs GROUP BY status")}, "reading_room_scans": {r["status"]: r["n"] for r in conn.execute("SELECT CASE WHEN status='queued' AND is_scan=1 THEN 'scan_waiting' ELSE status END AS status, COUNT(*) n FROM reading_room_scans GROUP BY 1")}, "remarkable": {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM remarkable_documents GROUP BY status")}, "full_texts": {r["status"]: {"files": r["n"], "pages": r["wanted"], "read": r["answered"]} for r in conn.execute("SELECT status, COUNT(*) n, SUM(wanted) wanted, SUM(answered) answered FROM full_texts GROUP BY status")}, "recent_failures": [dict(r) for r in conn.execute("SELECT id,item_id,status,attempts,last_error_code,last_error_text,model,finished_at FROM enrichment_jobs WHERE status IN ('failed','needs_review') ORDER BY id DESC LIMIT 20")]}); return
        if method == "POST" and re.fullmatch(r"/admin/worker/jobs/\d+/retry", path):
            jid = int(re.search(r"/jobs/(\d+)/", path).group(1))
            j = conn.execute("SELECT * FROM enrichment_jobs WHERE id=?", (jid,)).fetchone()
            if not j: raise ApiError(404, "not_found", "Job not found.")
            if j["status"] in ("queued", "running"): raise ApiError(409, "job_unavailable", "That job is already active.")
            conn.execute("UPDATE enrichment_jobs SET status='queued', phase='extract', progress=0, attempts=0, worker_id=NULL, lease_expires_at=NULL, available_at=?, last_error_code=NULL, last_error_text=NULL, started_at=NULL, finished_at=NULL WHERE id=?", (now_iso(), jid))
            conn.execute("UPDATE items SET metadata_state='queued', updated_at=? WHERE id=?", (now_iso(), j["item_id"]))
            audit(conn, u["id"], "worker.retry", "item", j["item_id"]); conn.commit(); self.send_json(202, {"ok": True}); return
        if method == "PUT" and path == "/admin/traffic":
            is_on = self.read_json().get("everything")
            if not isinstance(is_on, bool):
                raise ApiError(400, "invalid_request", "A switch is on or off.")
            traffic.run_everything(conn, is_on, time.time())
            audit(conn, u["id"], "settings.update", "traffic", None, {"everything": is_on})
            conn.commit()
            self.send_json(200, {"ok": True, "traffic": traffic.shown(conn, now_iso())})
            return
        if method == "POST" and path == "/admin/worker/entries":
            body = self.read_json(); action = body.get("action"); ids = body.get("ids")
            if action not in ("retry", "complete", "reopen") or not isinstance(ids, list) or not 1 <= len(ids) <= backlog.MOST_AT_ONCE or not all(isinstance(one, str) for one in ids):
                raise ApiError(400, "invalid_request", "Choose the items and what to do with them.")
            stamp, done = now_iso(), []
            for item_id in dict.fromkeys(ids):
                known = conn.execute("SELECT 1 FROM items WHERE id=? AND deleted_at IS NULL", (item_id,)).fetchone()
                if known and (backlog.queue(conn, item_id, stamp) if action == "retry" else backlog.set_complete(conn, item_id, action == "complete", stamp)):
                    done.append(item_id)
                    audit(conn, u["id"], "worker.retry" if action == "retry" else "item.update", "item", item_id, None if action == "retry" else {"complete": action == "complete"})
            conn.commit(); self.send_json(202, {"ok": True, "done": done}); return
        if method == "PUT" and path == "/admin/settings":
            try:
                changes = admin_settings.checked(self.read_json())
            except ValueError as exc:
                raise ApiError(400, "invalid_request", str(exc)) from exc
            for key, value in changes.items():
                set_setting(conn, key, value, u["id"])
                audit(conn, u["id"], "settings.update", "settings", key, {"value": value})
            conn.commit(); self.send_json(200, {"ok": True, "settings": state_sections(conn, u)["settings"]}); return
        if method == "GET" and re.fullmatch(r"/admin/outbox/\d+", path):
            mail = conn.execute("SELECT * FROM email_outbox WHERE id=?", (int(path.rsplit("/", 1)[1]),)).fetchone()
            if not mail: raise ApiError(404, "not_found", "Message not found.")
            self.send_json(200, shown_mail(mail)); return
        if method == "POST" and path == "/admin/outbox":
            body = self.read_json(); oid = int(body.get("id", 0)); action = str(body.get("action", ""))
            mail = conn.execute("SELECT status FROM email_outbox WHERE id=?", (oid,)).fetchone()
            if not mail: raise ApiError(404, "not_found", "Message not found.")
            if mail["status"] not in {"retry": ("failed", "cancelled"), "cancel": ("queued", "failed")}.get(action, (mail["status"],)):
                raise ApiError(409, "invalid_request", "This message has moved on.")
            if action == "retry":
                conn.execute("UPDATE email_outbox SET status='queued', attempts=0, last_error=NULL, next_attempt_at=NULL, lease_expires_at=NULL, updated_at=? WHERE id=?", (now_iso(), oid)); audit(conn, u["id"], "outbox.retry", "email_outbox", oid)
            elif action == "cancel":
                conn.execute("UPDATE email_outbox SET status='cancelled', updated_at=? WHERE id=?", (now_iso(), oid)); audit(conn, u["id"], "outbox.cancel", "email_outbox", oid)
            else: raise ApiError(400, "invalid_request", "Unknown outbox action.")
            conn.commit(); self.send_json(200, {"ok": True}); return
        if method == "POST" and path == "/admin/backup":
            b = make_backup(conn, "manual"); audit(conn, u["id"], "database.backup", "database", b["name"]); conn.commit(); self.send_json(201, {"ok": True, "backup": b}); return
        raise ApiError(404, "not_found", "Nothing here.")

    def _resend_invite(self, conn, u, req):
        wid = req["id"]
        if req["status"] != "approved":
            raise ApiError(409, "invalid_request", "Approve the request before sending an invitation.")
        conn.execute("UPDATE invitations SET revoked_at=? WHERE waitlist_id=? AND used_at IS NULL AND revoked_at IS NULL", (now_iso(), wid))
        raw = token_raw(32); expires = iso_after(hours=float(setting(conn, "invite_ttl_hours", 168) or 168))
        cur = conn.execute("INSERT INTO invitations(waitlist_id,email,token_hash,expires_at,created_by,created_at) VALUES(?,?,?,?,?,?)", (wid, req["email"], sha256_hex(raw), expires, u["id"], now_iso()))
        iid = cur.lastrowid; _RAW_INVITES[iid] = (raw, ms(expires) or 0)
        link = f"{PUBLIC_ORIGIN}/register?token={raw}"
        oid, mstatus = enqueue_mail(conn, "waitlist_approved", req["email"], {"display_name": req["display_name"], "email": req["email"], "invitation_url": link, "expiry_hours": int(setting(conn, "invite_ttl_hours", 168) or 168), "expires_at": expires}, invitation_id=iid)
        conn.execute("UPDATE invitations SET send_count=send_count+1, last_sent_at=? WHERE id=?", (now_iso(), iid))
        conn.execute("INSERT INTO invitation_sends(invitation_id,outbox_id,attempt_number,status,created_at,sent_at) VALUES(?,?,?,?,?,?)", (iid, oid, 1, mstatus, now_iso(), now_iso() if mstatus == "sent" else None))
        audit(conn, u["id"], "invitation.resend", "invitation", iid); conn.commit()
        self.send_json(201, {"ok": True, "link": link, "mailSent": mail_configured(conn), "expiresAt": ms(expires), "invitation_id": iid})

    def _approve_direct(self, conn, u, req):
        wid = req["id"]; raw = token_raw(32); expires = iso_after(hours=float(setting(conn, "invite_ttl_hours", 168) or 168))
        cur = conn.execute("INSERT INTO invitations(waitlist_id,email,token_hash,expires_at,created_by,created_at) VALUES(?,?,?,?,?,?)", (wid, req["email"], sha256_hex(raw), expires, u["id"], now_iso()))
        iid = cur.lastrowid; _RAW_INVITES[iid] = (raw, ms(expires) or 0)
        conn.execute("UPDATE waitlist_requests SET status='approved', reviewed_by=?, reviewed_at=?, updated_at=? WHERE id=?", (u["id"], now_iso(), now_iso(), wid))
        link = f"{PUBLIC_ORIGIN}/register?token={raw}"
        oid, mstatus = enqueue_mail(conn, "waitlist_approved", req["email"], {"display_name": req["display_name"], "email": req["email"], "invitation_url": link, "expiry_hours": int(setting(conn, "invite_ttl_hours", 168) or 168), "expires_at": expires}, invitation_id=iid)
        conn.execute("UPDATE invitations SET send_count=send_count+1, last_sent_at=? WHERE id=?", (now_iso(), iid))
        conn.execute("INSERT INTO invitation_sends(invitation_id,outbox_id,attempt_number,status,created_at,sent_at) VALUES(?,?,?,?,?,?)", (iid, oid, 1, mstatus, now_iso(), now_iso() if mstatus == "sent" else None))
        audit(conn, u["id"], "waitlist.approve", "waitlist_request", wid); audit(conn, u["id"], "invitation.create", "invitation", iid); conn.commit()
        self.send_json(201, {"ok": True, "link": link, "mailSent": mail_configured(conn), "expiresAt": ms(expires), "invitation_id": iid})

    def _issue_reset(self, conn, actor, target):
        raw = token_raw(32); expires = iso_after(minutes=int(setting(conn, "reset_ttl_minutes", 60) or 60))
        cur = conn.execute("INSERT INTO password_reset_tokens(user_id,token_hash,expires_at,created_at) VALUES(?,?,?,?)", (target["id"], sha256_hex(raw), expires, now_iso()))
        enqueue_mail(conn, "password_reset", target["email"], {"display_name": target["display_name"], "reset_url": f"{PUBLIC_ORIGIN}/reset-password?token={raw}", "expiry_minutes": int(setting(conn, "reset_ttl_minutes", 60) or 60)}, reset_id=cur.lastrowid)
        audit(conn, actor["id"] if actor else None, "user.send_reset", "user", target["id"]); conn.commit()

    def checked_file_name(self, conn: sqlite3.Connection, item_id: str, requested) -> str | None:
        current = conn.execute("SELECT original_filename, extension FROM item_files WHERE item_id=?", (item_id,)).fetchone()
        if not current:
            raise ApiError(404, "not_found", "Nothing here.")
        name = str(requested or "").strip()
        if not name or len(name) > 200 or clean_filename(name) != name:
            raise ApiError(400, "invalid_request", 'Use 200 characters or less. Do not use \\ / : * ? " < > |')
        if ext_of(name) != current["extension"].lower():
            raise ApiError(400, "invalid_request", f"Keep the .{current['extension']} extension.")
        return None if name == current["original_filename"] else name

    def public_item(self, conn: sqlite3.Connection, item_id: str) -> sqlite3.Row:
        row = conn.execute(f"SELECT i.* FROM items i WHERE i.id=? AND {vault.PUBLIC}", (item_id,)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "Nothing here.")
        return row

    def keep_item(self, conn: sqlite3.Connection, item_id: str):
        u, body = self.require_user(conn), self.read_json()
        self.public_item(conn, item_id)
        try:
            kept = vault.keep(HERE, conn, u, item_id)
        except OSError:
            raise ApiError(503, "unavailable", "This file cannot be read at the moment.") from None
        if kept.fresh and isinstance(body.get("details"), dict):
            self.change_kept(conn, u, self.public_item(conn, kept.item_id), body["details"])
        self.send_kept(conn, u, kept.item_id)

    def edit_kept_item(self, conn: sqlite3.Connection, item_id: str):
        u, body = self.require_user(conn), self.read_json()
        row = self.public_item(conn, item_id)
        if not vault.reference(conn, u["id"], item_id):
            raise ApiError(404, "not_found", "Nothing here.")
        self.change_kept(conn, u, row, body)
        self.send_kept(conn, u, item_id)

    def leave_item(self, conn: sqlite3.Connection, item_id: str):
        u = self.require_user(conn)
        kept = vault.reference(conn, u["id"], item_id)
        conn.execute("DELETE FROM kept_books WHERE user_id=? AND item_id=?", (u["id"], item_id))
        conn.commit()
        self.send_json(200, {"ok": True, "details": json.loads(kept["details"]) if kept else {}})

    def change_kept(self, conn: sqlite3.Connection, u, row, said: dict):
        changed, shared = checked_details(said), meta_of(row)
        with vault.writing(conn):
            kept = vault.reference(conn, u["id"], row["id"])
            details = {**json.loads(kept["details"] if kept else "{}"), **changed}
            own = {name: value for name, value in details.items() if value and value != shared[name]}
            conn.execute("UPDATE kept_books SET details=? WHERE user_id=? AND item_id=?", (json.dumps(own, ensure_ascii=False), u["id"], row["id"]))

    def send_kept(self, conn: sqlite3.Connection, u, item_id: str):
        self.send_json(200, {"ok": True, "item": item_for(conn, u, conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())})

    def purge_item(self, conn: sqlite3.Connection, u, row):
        if row["deleted_at"] is None:
            raise ApiError(409, "invalid_request", "Move the item to the trash first.")
        if removed_by_other(u, row):
            raise ApiError(403, "forbidden", "An admin removed this item. Only an admin can delete it.")
        vault.let_go(HERE, conn, row["id"])
        stored = conn.execute("SELECT storage_key, sha256 FROM item_files WHERE item_id=?", (row["id"],)).fetchone()
        conn.execute("DELETE FROM items WHERE id=?", (row["id"],))
        audit(conn, u["id"], "item.delete", "item", row["id"], {"permanent": True})
        conn.commit()
        if stored:
            original_pages.forget(conn, DATA_DIR, stored["sha256"])
            covers.forget(conn, DATA_DIR, stored["sha256"])
        if stored and not vault.discard(HERE, row["id"], stored["storage_key"]):
            self.log_message("purge left a file behind for item %s", row["id"])

    def readable_file(self, conn: sqlite3.Connection, item_id: str, is_opened: bool = False) -> sqlite3.Row:
        user = self.require_user(conn)
        f = reading_shelf.file_named(conn, user, item_id)
        if not f:
            raise ApiError(404, "not_found", "Nothing here.")
        if is_opened:
            traffic.VISITS.note(db, user["id"], sha256=f["sha256"])
        return f

    def item_download(self, conn: sqlite3.Connection, item_id: str, inline: bool = False):
        f = self.readable_file(conn, item_id, is_opened=True)
        self.send_stored_file(resolve_storage_path(f["storage_key"]), f["mime_type"], f["original_filename"], f["extension"], inline)

    def item_cover(self, conn: sqlite3.Connection, item_id: str, width: int, known: str):
        self.readable_file(conn, item_id)
        found = covers.read(conn, DATA_DIR, item_id, width)
        if not found:
            raise ApiError(404, "not_found", "Nothing here.")
        self.send_picture(*found, width, known)

    def item_jacket(self, conn: sqlite3.Connection, item_id: str, width: int, known: str):
        self.readable_file(conn, item_id)
        u, row = self.require_user(conn), conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        made = jackets.of_item(conn, u["id"], item_for(conn, u, row)) if row and width in covers.WIDTHS else None
        data = jackets.read(DATA_DIR, made, width) if made else None
        if not data:
            raise ApiError(404, "not_found", "Nothing here.")
        self.send_picture(data, jackets.shown(made)["version"], width, known)

    def send_picture(self, data: bytes, version: str, width: int, known: str):
        tag = f'"{version}-{width}"'
        is_known = tag in (self.headers.get("If-None-Match") or "")
        self.send_response(304 if is_known else 200)
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", "private, max-age=31536000, immutable" if known == version else "private, no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        if not is_known:
            self.send_header("Content-Type", covers.MIME)
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if not is_known and self.command != "HEAD":
            self.wfile.write(data)

    def choose_cover(self, conn: sqlite3.Connection, item_id: str):
        self.require_admin(conn)
        is_shown = self.read_json().get("shown")
        if not isinstance(is_shown, bool):
            raise ApiError(400, "invalid_request", "Say if the cover is shown.")
        if not covers.choose(conn, item_id, is_shown):
            raise ApiError(404, "not_found", "Nothing here.")
        self.send_json(200, {"ok": True})

    def item_pages(self, conn: sqlite3.Connection, method: str, item_id: str, as_pdf: bool):
        f = self.readable_file(conn, item_id, is_opened=True)
        if f["extension"] != "epub":
            raise ApiError(404, "not_found", "Nothing here.")
        if as_pdf:
            self.send_stored_file(original_pages.file_of(DATA_DIR, f["sha256"]), "application/pdf", f"{Path(f['original_filename']).stem}.pdf", "pdf", True)
            return
        if method == "POST":
            original_pages.want(conn, DATA_DIR, f["sha256"], self.require_user(conn)["id"], self.read_json().get("ask") is True, now_iso())
        self.send_json(200, original_pages.state(conn, DATA_DIR, f["sha256"]))

    def send_stored_file(self, path: Path, mime_type: str, name: str, extension: str, inline: bool):
        disk_path = _long_path(path)
        if not os.path.isfile(disk_path):
            raise ApiError(404, "not_found", "Nothing here.")
        size = os.stat(disk_path).st_size
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng:
            mm = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
            if not mm:
                raise ApiError(416, "invalid_request", "Invalid range.")
            if mm.group(1) == "" and mm.group(2):
                n = int(mm.group(2)); start = max(0, size - n); end = size - 1
            else:
                start = int(mm.group(1) or 0); end = int(mm.group(2)) if mm.group(2) else size - 1
            if start >= size or end < start:
                self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.send_header("Content-Length", "0"); self.end_headers(); return
            end = min(end, size - 1); status = 206
        length = end - start + 1
        self.send_response(status)
        media_type = mime_type.split(";")[0].strip().lower()
        inline = inline and media_type in INLINE_TYPES
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(length))
        if inline and media_type != "application/pdf":
            self.send_header("Content-Security-Policy", "sandbox")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        fallback = re.sub(r"[^A-Za-z0-9._ -]", "_", name) or f"download.{extension}"
        self.send_header("Content-Disposition", f"{'inline' if inline else 'attachment'}; filename=\"{fallback}\"; filename*=UTF-8''{urllib.parse.quote(name)}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(disk_path, "rb") as inp:
            inp.seek(start); remaining = length
            while remaining > 0:
                chunk = inp.read(min(1024 * 1024, remaining))
                if not chunk: break
                self.wfile.write(chunk); remaining -= len(chunk)


def claim_service(name: str):
    folder = Path(os.environ.get("BABEL_DATA_DIR", str(HOME / "data"))).resolve()
    deadline = time.monotonic() + SERVICE_LOCK_WAIT_SECONDS
    while True:
        try:
            return instance_lock.acquire(folder / f"{name}.service.lock")
        except instance_lock.InstanceRunning as exc:
            if time.monotonic() >= deadline:
                raise SystemExit(f"Another Babel {name} is already running (PID {exc.pid or 'unknown'}).") from exc
            time.sleep(0.25)


class LibraryServer(ThreadingHTTPServer):
    request_queue_size = 200
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def has_file(sha256: str) -> bool:
    conn = db()
    try:
        return conn.execute("SELECT 1 FROM item_files WHERE sha256=? LIMIT 1", (sha256,)).fetchone() is not None
    finally:
        conn.close()


def run_server():
    from logsetup import setup as setup_logs
    setup_logs("server")
    load_env_file()
    lock = claim_service("server")
    init_db()
    READER.start(DATA_DIR / "reader")
    FACES.start(DATA_DIR / "typefaces")
    TRANSLATOR.start(DATA_DIR / "translations", has_file)
    XRAYS.start(DATA_DIR)
    XRAYS.library = functools.partial(precedent_shelf.near, DATA_DIR)
    DOORS.start(DATA_DIR)
    paper_index.start()
    host = os.environ.get("BABEL_BIND_HOST", "127.0.0.1")
    port = int(os.environ.get("BABEL_BIND_PORT", "8750"))
    httpd = LibraryServer((host, port), Handler)
    FOLLOWER.start()
    print(f"The Library of Babel listening on {host}:{port}", flush=True)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        FOLLOWER.stop()
        instance_lock.release(lock)


if __name__ == "__main__":
    run_server()
