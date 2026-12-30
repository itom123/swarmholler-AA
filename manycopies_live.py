from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import library_files
from data_home import data_root
from manycopies_api import GROUPS, ManyCopiesAPI, ManyCopiesError, member_message

LOG = logging.getLogger(__name__)
ROOT = data_root()

ALLOWED_EXTENSIONS = {"epub", "pdf", "mobi", "azw3", "azw", "fb2", "djvu", "txt"}
MAX_QUERY_LENGTH = 180
MAX_ROWS = 20
MOST_DOWNLOADS = 2
AWAY = {"network", "upstream", "timeout"}
SLOW_SECONDS, SLOW_BYTES = 120.0, 512 * 1024
MAX_OFFSET = 10_000_000
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
KEY_PATTERNS = {
    "book": re.compile(r"^libgenrs:[a-z0-9_-]{1,32}:[0-9]{1,12}$"),
    "pg": re.compile(r"^[0-9]{1,10}$"),
    "article": re.compile(r"^PMC[0-9]{4,12}$"),
}
SAFE_NAME = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Config:
    DEFAULTS = {
        "search_enabled": True,
        "downloads_enabled": True,
        "max_rows": 20,
        "cache_fresh_seconds": 300,
        "summary_fresh_seconds": 600,
        "timeout_seconds": 15,
        "max_download_bytes": MAX_DOWNLOAD_BYTES,
        "per_client_searches_per_minute": 12,
        "per_client_searches_per_hour": 240,
    }

    def __init__(
        self,
        root: str | os.PathLike[str] = ROOT,
        *,
        flags_path: str | os.PathLike[str] | None = None,
        cache_path: str | os.PathLike[str] | None = None,
        stage_path: str | os.PathLike[str] | None = None,
        base_url: str | None = None,
    ):
        self.root = Path(root).resolve()
        self.flags_path = Path(
            flags_path or os.environ.get("SWARMHOLLER_MANYCOPIES_FLAGS") or self.root / "manycopies_live.json"
        ).resolve()
        self.cache_path = Path(
            cache_path or os.environ.get("SWARMHOLLER_MANYCOPIES_CACHE") or self.root / "manycopies_live.db"
        ).resolve()
        self.stage_path = Path(
            stage_path or os.environ.get("SWARMHOLLER_MANYCOPIES_STAGE") or self.root / "downloads" / ".manycopies-staging"
        ).resolve()
        self.base_url = base_url or os.environ.get("SWARMHOLLER_MANYCOPIES_URL")
        self._flags = dict(self.DEFAULTS)
        self.reload_flags()

    def reload_flags(self) -> dict[str, Any]:
        values = dict(self.DEFAULTS)
        try:
            if self.flags_path.is_file():
                raw = json.loads(self.flags_path.read_text(encoding="utf-8"))
                if not isinstance(raw, Mapping):
                    raise ValueError("flags must be an object")
                for key, default in self.DEFAULTS.items():
                    if key in raw:
                        if isinstance(default, bool):
                            values[key] = bool(raw[key])
                        elif isinstance(default, int):
                            values[key] = max(0, int(raw[key]))
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            LOG.warning("manycopies flags invalid; feature is off: %s", type(exc).__name__)
            values = {**self.DEFAULTS, "search_enabled": False, "downloads_enabled": False}
        if values["downloads_enabled"] and not values["search_enabled"]:
            values["downloads_enabled"] = False
        self._flags = values
        return dict(values)

    @property
    def flags(self) -> dict[str, Any]:
        return dict(self._flags)

    def save_flags(self, values: Mapping[str, Any]) -> dict[str, Any]:
        merged = dict(self._flags)
        for key, default in self.DEFAULTS.items():
            if key in values:
                if isinstance(default, bool):
                    merged[key] = bool(values[key])
                elif isinstance(default, int):
                    merged[key] = max(0, int(values[key]))
        if merged["downloads_enabled"] and not merged["search_enabled"]:
            raise ValueError("downloads_enabled requires search_enabled")
        self.flags_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.flags_path.with_name(self.flags_path.name + ".tmp-" + uuid.uuid4().hex)
        temporary.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.flags_path)
        self._flags = merged
        return dict(merged)


class ManyCopiesCache:
    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS mc_queries (
                  qkey TEXT PRIMARY KEY,
                  group_name TEXT NOT NULL,
                  q TEXT NOT NULL,
                  offset_n INTEGER NOT NULL,
                  fetched_at REAL NOT NULL,
                  more INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mc_rows (
                  qkey TEXT NOT NULL REFERENCES mc_queries(qkey) ON DELETE CASCADE,
                  pos INTEGER NOT NULL,
                  kind TEXT NOT NULL,
                  item_key TEXT NOT NULL,
                  title TEXT, author TEXT, year TEXT, lang TEXT, format TEXT,
                  bytes INTEGER, doi TEXT, status TEXT, btih TEXT,
                  PRIMARY KEY (qkey, pos)
                );
                CREATE INDEX IF NOT EXISTS mc_rows_item ON mc_rows(kind, item_key);
                CREATE TABLE IF NOT EXISTS mc_summary (
                  id INTEGER PRIMARY KEY CHECK (id = 1),
                  fetched_at REAL NOT NULL,
                  body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mc_events (
                  id INTEGER PRIMARY KEY, at REAL NOT NULL, op TEXT NOT NULL,
                  qhash TEXT, rows INTEGER, duration_ms INTEGER, exit_class TEXT, detail TEXT
                );
                """
            )
            conn.commit()

    @staticmethod
    def key(group: str, q: str, offset: int) -> str:
        raw = f"{group}\0{q}\0{int(offset)}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def get_query(self, qkey: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM mc_queries WHERE qkey=?", (qkey,)).fetchone()
            if row is None:
                return None
            rows = [
                dict(item)
                for item in conn.execute("SELECT * FROM mc_rows WHERE qkey=? ORDER BY pos", (qkey,))
            ]
            result = dict(row)
            result["rows"] = rows
            return result

    def put_query(self, qkey: str, group: str, q: str, offset: int, fetched_at: float, more: bool, rows: list[dict]) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO mc_queries(qkey,group_name,q,offset_n,fetched_at,more) VALUES (?,?,?,?,?,?)",
                (qkey, group, q, int(offset), float(fetched_at), 1 if more else 0),
            )
            conn.execute("DELETE FROM mc_rows WHERE qkey=?", (qkey,))
            conn.executemany(
                """INSERT INTO mc_rows(qkey,pos,kind,item_key,title,author,year,lang,format,bytes,doi,status,btih)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    (
                        qkey,
                        pos,
                        row["kind"],
                        row["key"],
                        row.get("title") or "",
                        row.get("author") or "",
                        row.get("year") or "",
                        row.get("lang") or "",
                        row.get("format") or "",
                        int(row.get("bytes") or 0),
                        row.get("doi") or "",
                        row.get("status") or "",
                        row.get("btih") or "",
                    )
                    for pos, row in enumerate(rows)
                ],
            )
            conn.commit()

    def get_row(self, kind: str, key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                """SELECT r.* FROM mc_rows r JOIN mc_queries q ON q.qkey=r.qkey
                   WHERE r.kind=? AND r.item_key=? ORDER BY q.fetched_at DESC LIMIT 1""",
                (kind, key),
            ).fetchone()
            return dict(row) if row else None

    def get_summary(self) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM mc_summary WHERE id=1").fetchone()
            if row is None:
                return None
            try:
                body = json.loads(row["body"])
            except ValueError:
                return None
            return {"fetched_at": float(row["fetched_at"]), "body": body}

    def put_summary(self, fetched_at: float, body: dict) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO mc_summary(id,fetched_at,body) VALUES (1,?,?)",
                (float(fetched_at), json.dumps(body, ensure_ascii=False)),
            )
            conn.commit()

    def event(self, op: str, *, qhash: str | None = None, rows: int | None = None, duration_ms: int | None = None, exit_class: str | None = None, detail: str | None = None) -> None:
        try:
            with closing(self._connect()) as conn:
                conn.execute(
                    "INSERT INTO mc_events(at,op,qhash,rows,duration_ms,exit_class,detail) VALUES (?,?,?,?,?,?,?)",
                    (time.time(), op, qhash, rows, duration_ms, exit_class, (detail or "")[:500]),
                )
                conn.commit()
        except sqlite3.Error:
            pass

    def stats(self) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            books = conn.execute("SELECT count(DISTINCT item_key) FROM mc_rows").fetchone()[0]
            queries = conn.execute("SELECT count(*) FROM mc_queries").fetchone()[0]
            events = [
                dict(row)
                for row in conn.execute("SELECT at,op,qhash,rows,duration_ms,exit_class,detail FROM mc_events ORDER BY id DESC LIMIT 20")
            ]
            size = self.path.stat().st_size if self.path.is_file() else 0
            return {"books": books, "queries": queries, "events": events, "size_bytes": size}

    def clear(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM mc_rows")
            conn.execute("DELETE FROM mc_queries")
            conn.execute("DELETE FROM mc_summary")
            conn.commit()


def normalize_query(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = CONTROL.sub(" ", text)
    return " ".join(text.split())[:MAX_QUERY_LENGTH]


def _text(value: Any, limit: int) -> str:
    return CONTROL.sub(" ", str(value or "")).strip()[:limit]


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def normalize_row(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    kind = str(raw.get("kind") or "")
    key = str(raw.get("key") or "").strip()
    if kind not in KEY_PATTERNS or not key or len(key) > 200 or CONTROL.search(key):
        return None
    return {
        "kind": kind,
        "key": key,
        "title": _text(raw.get("title"), 500),
        "author": _text(raw.get("author"), 500),
        "year": _text(raw.get("year"), 20),
        "lang": _text(raw.get("lang"), 40),
        "format": _text(raw.get("format"), 16).lower(),
        "bytes": _int(raw.get("bytes")),
        "doi": _text(raw.get("doi"), 120).lower(),
        "status": _text(raw.get("status"), 40),
        "btih": _text(raw.get("btih"), 80).lower(),
    }


def normalize_search(payload: Any) -> tuple[list[dict[str, Any]], bool]:
    if not isinstance(payload, Mapping) or not isinstance(payload.get("rows"), list):
        raise ManyCopiesError("bad_output")
    rows = [row for row in (normalize_row(item) for item in payload["rows"]) if row is not None]
    return rows, bool(payload.get("more"))


def normalize_summary(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ManyCopiesError("bad_output")
    counts = payload.get("counts") if isinstance(payload.get("counts"), Mapping) else {}
    output: dict[str, Any] = {}
    for key in ("book", "article", "pg"):
        if key in counts:
            output[key] = _int(counts[key])
    for key in ("libraryBooks", "relatedFiles", "paperArchiveFiles"):
        if key in payload:
            output[key] = _int(payload[key])
    for key in ("updated", "booksAt"):
        if key in payload:
            output[key] = _text(payload[key], 64)
    for key in ("browseMaxOffset", "paperFormats"):
        if isinstance(payload.get(key), Mapping):
            output[key] = {k: _int(v) for k, v in payload[key].items() if isinstance(k, str)}
    return output


def validate_key(kind: Any, key: Any) -> tuple[str, str]:
    kind_s = str(kind or "")
    key_s = str(key or "").strip()
    pattern = KEY_PATTERNS.get(kind_s)
    if pattern is None or not key_s or len(key_s) > 200 or not pattern.fullmatch(key_s):
        raise ManyCopiesError("invalid_key")
    return kind_s, key_s


def valid_magic(path: Path, extension: str) -> bool:
    try:
        with path.open("rb") as stream:
            prefix = stream.read(16)
    except OSError:
        return False
    if extension == "pdf":
        return prefix.startswith(b"%PDF-")
    if extension == "epub":
        return prefix.startswith(b"PK\x03\x04")
    if extension in {"mobi", "azw", "azw3"}:
        try:
            with path.open("rb") as stream:
                stream.seek(60)
                return stream.read(8) in {b"BOOKMOBI", b"TPZ0BOOK"}
        except OSError:
            return False
    if extension == "djvu":
        return prefix.startswith(b"AT&TFORM")
    if extension == "fb2":
        try:
            with path.open("rb") as stream:
                return b"<FictionBook" in stream.read(4096)
        except OSError:
            return False
    if extension == "txt":
        return True
    return False


def _safe_name(title: str, author: str, extension: str, key: str) -> str:
    base = f"{title} - {author.split(';')[0].split(' · ')[0]}".strip(" -")
    base = SAFE_NAME.sub("_", base)[:150].strip(" .")
    if not base:
        base = SAFE_NAME.sub("_", key)[:150]
    return f"{base}.{extension}"


class ManyCopiesLive:
    def __init__(
        self,
        config: Config | None = None,
        *,
        api: ManyCopiesAPI | None = None,
        cache: ManyCopiesCache | None = None,
        local_search: Callable[..., Any] | None = None,
        library=None,
    ):
        self.config = config or Config()
        self.api = api or ManyCopiesAPI(self.config.base_url, timeout=float(self.config.flags.get("timeout_seconds") or 15))
        self._cache = cache
        self.local_search = local_search
        self.library = library
        self._flight_lock = threading.RLock()
        self._flights: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._rate_lock = threading.RLock()
        self._rates: dict[str, deque[float]] = defaultdict(deque)
        self._circuit_lock = threading.RLock()
        self._network_failures: deque[float] = deque()
        self._circuit_until = 0.0
        self._slot_cond = threading.Condition()
        self._active_total = 0
        self._download_lock = threading.Lock()

    @property
    def cache(self) -> ManyCopiesCache:
        if self._cache is None:
            self._cache = ManyCopiesCache(self.config.cache_path)
        return self._cache

    @cache.setter
    def cache(self, value: ManyCopiesCache) -> None:
        self._cache = value

    def start_auto_probe(self) -> bool:
        return False

    def stop_auto_probe(self) -> None:
        pass

    def _rate_check(self, client: str) -> int | None:
        if not client:
            return None
        flags = self.config.flags
        minute_limit = int(flags.get("per_client_searches_per_minute") or 12)
        hour_limit = int(flags.get("per_client_searches_per_hour") or 240)
        now = time.monotonic()
        with self._rate_lock:
            calls = self._rates[client]
            while calls and now - calls[0] >= 3600:
                calls.popleft()
            if len(calls) >= hour_limit:
                return max(1, int(3600 - (now - calls[0])))
            recent = [stamp for stamp in calls if now - stamp < 60]
            if len(recent) >= minute_limit:
                return max(1, int(60 - (now - recent[0])))
            calls.append(now)
        return None

    def _circuit_is_open(self) -> bool:
        with self._circuit_lock:
            return time.monotonic() < self._circuit_until

    def _network_failure(self) -> None:
        now = time.monotonic()
        with self._circuit_lock:
            while self._network_failures and now - self._network_failures[0] >= 300:
                self._network_failures.popleft()
            self._network_failures.append(now)
            if len(self._network_failures) >= 3:
                self._circuit_until = now + 120

    def _network_success(self) -> None:
        with self._circuit_lock:
            self._network_failures.clear()
            self._circuit_until = 0.0

    @staticmethod
    def _iso(ts: float | None) -> str | None:
        if not ts:
            return None
        return datetime.fromtimestamp(float(ts), timezone.utc).isoformat()

    def _local_state(self, row: Mapping[str, Any]) -> dict[str, Any]:
        if not self.local_search or row.get("kind") != "article" or not row.get("doi"):
            return {"state": "none", "candidate": None}
        try:
            found = self.local_search(row["doi"], "", "", 0, 3) or []
        except Exception:
            found = []
        for candidate in found:
            doi = str(candidate.get("doi") or "").strip().lower()
            if doi and doi == row["doi"]:
                return {
                    "state": "catalogue",
                    "candidate": {"source_id": candidate.get("source_id"), "title": candidate.get("title"), "doi": doi},
                }
        return {"state": "none", "candidate": None}

    def _row(self, row: Mapping[str, Any]) -> dict[str, Any]:
        output = {
            "source": "manycopies",
            "kind": row["kind"],
            "key": row["item_key"] if "item_key" in row else row["key"],
            "title": row.get("title") or "",
            "author": row.get("author") or "",
            "year": row.get("year") or "",
            "lang": row.get("lang") or "",
            "format": row.get("format") or "",
            "bytes": int(row.get("bytes") or 0),
            "doi": row.get("doi") or "",
            "status": row.get("status") or "",
            "btih": row.get("btih") or "",
        }
        output["md5"] = library_files.md5_of(f"manycopies:{output['kind']}:{output['key']}")
        output["local"] = self._local_state(output)
        return output

    def _page(self, state: str, cached_at: float | None, group: str, q: str, offset: int, rows: list[dict], more: bool, notice: str | None = None) -> dict[str, Any]:
        return {
            "state": state,
            "cached_at": self._iso(cached_at),
            "group": group,
            "q": q,
            "offset": offset,
            "next_offset": offset + MAX_ROWS if more else None,
            "more": bool(more),
            "rows": [self._row(row) for row in rows],
            "notice": notice,
        }

    def search(self, query: str, group: str = "books", offset: int = 0, client: str = "", refresh: bool = False) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled"):
            raise ManyCopiesError("disabled")
        if group not in GROUPS:
            raise ManyCopiesError("invalid_key", "Unknown Many Copies search group.")
        q = normalize_query(query)
        try:
            offset = int(offset)
        except (TypeError, ValueError) as exc:
            raise ValueError("offset must be a non-negative integer") from exc
        if offset < 0 or offset > MAX_OFFSET:
            raise ValueError("offset is out of range")
        if not q:
            return self._page("fresh", time.time(), group, q, offset, [], False)
        qkey = self.cache.key(group, q, offset)
        cached = self.cache.get_query(qkey)
        now = time.time()
        raw_ttl = flags.get("cache_fresh_seconds")
        ttl = 300.0 if raw_ttl is None else float(raw_ttl)
        if cached and not refresh and now - float(cached["fetched_at"]) < ttl:
            return self._page("cached", float(cached["fetched_at"]), group, q, offset, cached["rows"], bool(cached["more"]))
        if self._circuit_is_open():
            if cached:
                return self._page("stale", float(cached["fetched_at"]), group, q, offset, cached["rows"], bool(cached["more"]), "circuit_open")
            raise ManyCopiesError("circuit_open")
        retry_after = self._rate_check(client)
        if retry_after is not None:
            if cached:
                return self._page("stale", float(cached["fetched_at"]), group, q, offset, cached["rows"], bool(cached["more"]), "rate_limited")
            raise ManyCopiesError("rate_limited", retry_after=retry_after)
        with self._flight_lock:
            existing = self._flights.get(qkey)
            if existing is None:
                event = threading.Event()
                holder: dict[str, Any] = {}
                self._flights[qkey] = (event, holder)
                owner = True
            else:
                event, holder = existing
                owner = False
        if not owner:
            event.wait(timeout=float(flags.get("timeout_seconds") or 15) + 5)
            if "error" in holder:
                exc = holder["error"]
                if cached:
                    return self._page("stale", float(cached["fetched_at"]), group, q, offset, cached["rows"], bool(cached["more"]), exc.code)
                raise exc
            return holder["result"]
        started = time.monotonic()
        try:
            payload = self.api.search(group, q, offset)
            rows, more = normalize_search(payload)
            fetched = time.time()
            self.cache.put_query(qkey, group, q, offset, fetched, more, rows)
            self.cache.event("search", qhash=qkey[:12], rows=len(rows), duration_ms=int((time.monotonic() - started) * 1000), exit_class="ok")
            self._network_success()
            result = self._page("fresh", fetched, group, q, offset, rows, more)
            holder["result"] = result
            return result
        except ManyCopiesError as exc:
            holder["error"] = exc
            if exc.code in AWAY:
                self._network_failure()
            self.cache.event("search", qhash=qkey[:12], duration_ms=int((time.monotonic() - started) * 1000), exit_class=exc.code)
            if cached:
                result = self._page("stale", float(cached["fetched_at"]), group, q, offset, cached["rows"], bool(cached["more"]), exc.code)
                holder["result"] = result
                return result
            raise
        finally:
            event.set()
            with self._flight_lock:
                self._flights.pop(qkey, None)

    def summary(self, refresh: bool = False) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled"):
            raise ManyCopiesError("disabled")
        cached = self.cache.get_summary()
        now = time.time()
        raw_ttl = flags.get("summary_fresh_seconds")
        ttl = 600.0 if raw_ttl is None else float(raw_ttl)
        if cached and not refresh and now - float(cached["fetched_at"]) < ttl:
            return {"state": "cached", "cached_at": self._iso(cached["fetched_at"]), "summary": cached["body"], "notice": None}
        if self._circuit_is_open():
            if cached:
                return {"state": "stale", "cached_at": self._iso(cached["fetched_at"]), "summary": cached["body"], "notice": "circuit_open"}
            raise ManyCopiesError("circuit_open")
        try:
            body = normalize_summary(self.api.summary())
            fetched = time.time()
            self.cache.put_summary(fetched, body)
            self._network_success()
            return {"state": "fresh", "cached_at": self._iso(fetched), "summary": body, "notice": None}
        except ManyCopiesError as exc:
            if cached:
                return {"state": "stale", "cached_at": self._iso(cached["fetched_at"]), "summary": cached["body"], "notice": exc.code}
            raise

    def book(self, kind: str, key: str) -> dict[str, Any] | None:
        kind, key = validate_key(kind, key)
        row = self.cache.get_row(kind, key)
        return self._row(row) if row else None

    def status(self) -> dict[str, Any]:
        flags = self.config.flags
        enabled = bool(flags.get("search_enabled"))
        queries = self._cache.stats()["queries"] if self._cache is not None else 0
        return {
            "enabled": enabled,
            "search_enabled": enabled,
            "downloads_enabled": bool(flags.get("downloads_enabled")),
            "available": "ready" if enabled else "off",
            "groups": list(GROUPS),
            "cache": {"queries": queries},
            "circuit": "open" if self._circuit_is_open() else "closed",
        }

    def admin_status(self) -> dict[str, Any]:
        stats = self.cache.stats()
        return {
            "flags": self.config.flags,
            "cache": {"books": stats["books"], "queries": stats["queries"], "size_bytes": stats["size_bytes"]},
            "circuit": {"state": "open" if self._circuit_is_open() else "closed", "failures": len(self._network_failures)},
            "health": self._health(stats["events"]),
            "events": stats["events"],
        }

    @staticmethod
    def _health(events: list[dict[str, Any]]) -> dict[str, Any]:
        last = events[0] if events else {}
        return {"checked_at": last.get("at"), "error": last["exit_class"] if last.get("exit_class") in AWAY else None}

    def admin_check(self) -> dict[str, Any]:
        started = time.monotonic()
        try:
            normalize_summary(self.api.summary())
            self._network_success()
            answer = "ok"
        except ManyCopiesError as exc:
            answer = exc.code
        self.cache.event("check", duration_ms=int((time.monotonic() - started) * 1000), exit_class=answer)
        return self.admin_status()

    def check_download_admission(self, kind: Any, key: Any, *, confirm: bool) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled") or not flags.get("downloads_enabled"):
            raise ManyCopiesError("disabled")
        kind, key = validate_key(kind, key)
        if kind == "pg":
            raise ManyCopiesError("unsupported_format", member_message("unsupported_format"))
        row = self.cache.get_row(kind, key)
        if row is None:
            raise ManyCopiesError("not_found")
        if int(row.get("bytes") or 0) > int(flags.get("max_download_bytes") or MAX_DOWNLOAD_BYTES):
            raise ManyCopiesError("too_large")
        if not confirm:
            raise ManyCopiesError("confirm_required")
        return row

    def held(self, kind: str, key: str) -> Any:
        try:
            kind, key = validate_key(kind, key)
        except ManyCopiesError:
            return None
        if self.library is None:
            return None
        return self.library.find(found=f"manycopies:{kind}:{key}")

    def _acquire_slot(self, wait: float = 30.0, should_stop: Callable[[], bool] | None = None) -> bool:
        deadline = time.monotonic() + max(0.0, wait)
        with self._slot_cond:
            while True:
                if self._active_total < MOST_DOWNLOADS:
                    self._active_total += 1
                    return True
                if time.monotonic() >= deadline or (should_stop is not None and should_stop()):
                    return False
                self._slot_cond.wait(0.5)

    def _release_slot(self) -> None:
        with self._slot_cond:
            self._active_total = max(0, self._active_total - 1)
            self._slot_cond.notify_all()

    def download(self, kind: str, key: str, stage_dir: str | os.PathLike[str], *, client: str = "", progress_cb: Callable[[int, int], None] | None = None, should_stop: Callable[[], bool] | None = None, owner: str | None = None) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled") or not flags.get("downloads_enabled"):
            raise ManyCopiesError("disabled")
        kind, key = validate_key(kind, key)
        if kind == "pg":
            raise ManyCopiesError("unsupported_format")
        row = self.cache.get_row(kind, key)
        if row is None:
            raise ManyCopiesError("not_found")
        max_bytes = int(flags.get("max_download_bytes") or MAX_DOWNLOAD_BYTES)
        if int(row.get("bytes") or 0) > max_bytes:
            raise ManyCopiesError("too_large")
        stage = Path(stage_dir).resolve()
        stage.mkdir(parents=True, exist_ok=True)
        if not self._acquire_slot(should_stop=should_stop):
            raise ManyCopiesError("busy")
        started = time.monotonic()
        try:
            try:
                stream = self.api.open_download(key)
            except ManyCopiesError as exc:
                if exc.code in AWAY:
                    self._network_failure()
                self.cache.event("download", exit_class=exc.code, detail=kind)
                raise
            with stream:
                extension = str(row.get("format") or "").strip().lower()
                if not extension:
                    suffix = Path(stream.filename or "").suffix.lower().lstrip(".")
                    extension = suffix if suffix in ALLOWED_EXTENSIONS else ""
                if extension not in ALLOWED_EXTENSIONS:
                    raise ManyCopiesError("unsupported_format")
                expected = int(row.get("bytes") or 0) or stream.total
                if expected and stream.total and int(expected) != int(stream.total):
                    raise ManyCopiesError("size_mismatch")
                if expected and int(expected) > max_bytes:
                    raise ManyCopiesError("too_large")
                target = stage / f"download.{extension}"
                digest_sha = hashlib.sha256()
                digest_md5 = hashlib.md5()
                written = 0
                next_report = 0
                looked_at, seen = time.monotonic(), 0
                with target.open("wb") as sink:
                    while True:
                        if should_stop is not None and should_stop():
                            raise ManyCopiesError("cancelled")
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        written += len(chunk)
                        if time.monotonic() - looked_at >= SLOW_SECONDS:
                            if written - seen < SLOW_BYTES:
                                raise ManyCopiesError("timeout")
                            looked_at, seen = time.monotonic(), written
                        if written > max_bytes:
                            raise ManyCopiesError("too_large")
                        sink.write(chunk)
                        digest_sha.update(chunk)
                        digest_md5.update(chunk)
                        if progress_cb and written >= next_report:
                            next_report = written + 256 * 1024
                            progress_cb(written, int(expected or 0))
                if expected and written != int(expected):
                    raise ManyCopiesError("size_mismatch")
                known_md5 = library_files.md5_of(f"manycopies:{kind}:{key}")
                if written <= 0 or not valid_magic(target, extension) or known_md5 not in (None, digest_md5.hexdigest()):
                    raise ManyCopiesError("verification_failed")
                name = _safe_name(row.get("title") or "", (row.get("author") or "") if kind == "book" else "", extension, key)
                target = target.replace(stage / name)
                result = {
                    "kind": kind,
                    "key": key,
                    "path": str(target),
                    "size": written,
                    "title": row.get("title") or key,
                    "author": row.get("author") or "",
                    "name": name,
                    "extension": extension,
                    "sha256": digest_sha.hexdigest(),
                    "md5": digest_md5.hexdigest(),
                    "duration_ms": int((time.monotonic() - started) * 1000),
                }
                self.cache.event("download", rows=1, duration_ms=result["duration_ms"], exit_class="ok", detail=kind)
                self._network_success()
                return result
        finally:
            self._release_slot()


__all__ = [
    "ALLOWED_EXTENSIONS",
    "Config",
    "GROUPS",
    "ManyCopiesAPI",
    "ManyCopiesCache",
    "ManyCopiesError",
    "ManyCopiesLive",
    "member_message",
    "normalize_query",
    "normalize_row",
    "normalize_search",
    "normalize_summary",
    "validate_key",
    "valid_magic",
]
