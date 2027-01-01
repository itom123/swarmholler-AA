from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from data_home import data_root
from proquest_cli import DEFAULT_DATA_DIR

LOG = logging.getLogger(__name__)
ROOT = data_root()
CLI = Path(__file__).resolve().with_name("proquest_cli.py")
CLI_WAIT_SECONDS = 30.0
MAX_ROWS = 20
SITE_ROWS = 10
MAX_PAGE = 1000
MAX_QUERY_LENGTH = 300
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
DOC_ID = re.compile(r"^[0-9]{1,12}$")
SAFE_NAME = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class ProQuestError(RuntimeError):
    def __init__(self, code: str, message: str | None = None, *, retry_after: int | None = None):
        self.code = code
        self.retry_after = retry_after
        self.message = message or member_message(code)
        super().__init__(self.message)


def member_message(code: str) -> str:
    return {
        "disabled": "ProQuest is switched off by the librarian.",
        "signed_out": "ProQuest needs the operator to sign in.",
        "network": "ProQuest could not be reached. Try again later.",
        "upstream": "ProQuest returned an error. Try again later.",
        "timeout": "ProQuest took too long to answer.",
        "bad_output": "ProQuest returned an unreadable answer.",
        "usage": "ProQuest could not accept this request.",
        "not_installed": "The ProQuest CLI is not installed.",
        "rate_limited": "ProQuest search is temporarily limited. Try again later.",
        "not_found": "Search for this ProQuest book first.",
        "invalid_id": "That ProQuest book reference is not valid.",
        "confirm_required": "Confirm the ProQuest download before continuing.",
        "busy": "ProQuest is busy. Try again in a moment.",
        "cancelled": "The ProQuest request was cancelled.",
        "verification_failed": "The ProQuest PDF failed verification.",
        "too_large": "The ProQuest PDF is too large.",
    }.get(code, "ProQuest is temporarily unavailable.")


def normalize_query(value: Any) -> str:
    query = re.sub(r"\s+", " ", str(value or "")).strip()
    if not query:
        raise ValueError("A search query is required")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError("Search query is too long")
    if CONTROL.search(query):
        raise ValueError("Search query contains unsupported control characters")
    return query


def validate_doc_id(value: Any) -> str:
    text = str(value or "").strip()
    if not DOC_ID.fullmatch(text):
        raise ProQuestError("invalid_id")
    return text


def _text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _integer(value: Any, low: int = 0, high: int = 9999) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def normalize_row(raw: Mapping[str, Any], now: float | None = None) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    doc_id = str(raw.get("doc_id") or raw.get("id") or "").strip()
    if not DOC_ID.fullmatch(doc_id):
        return None
    stamp = datetime.fromtimestamp(float(now or time.time()), timezone.utc).isoformat()
    authors = []
    for value in raw.get("authors") or []:
        text = _text(value, 300)
        if text and text not in authors:
            authors.append(text)
    isbns = []
    for value in raw.get("isbns") or []:
        text = _text(value, 40)
        if text and text not in isbns:
            isbns.append(text)
    year = _integer(raw.get("year"), 1000, 2999)
    return {
        "source": "proquest",
        "id": doc_id,
        "uid": f"proquest:{doc_id}",
        "doc_id": doc_id,
        "title": re.sub(r"\s+([:;])\s", r"\1 ", _text(raw.get("title") or doc_id, 500)),
        "authors": authors,
        "author": _text(raw.get("author") or ", ".join(authors), 600),
        "publisher": _text(raw.get("publisher"), 300) or None,
        "year": year,
        "language": _text(raw.get("language"), 40) or None,
        "isbns": isbns,
        "isbn": isbns,
        "abstract": _text(raw.get("abstract"), 4000) or None,
        "format": "pdf",
        "extension": "pdf",
        "detail_url": _text(raw.get("detail_url"), 1000) or None,
        "reader_url": _text(raw.get("reader_url"), 1000) or None,
        "first_seen": stamp,
        "last_seen": stamp,
        "local": {"state": "none"},
    }


class Config:
    DEFAULTS = {
        "search_enabled": True,
        "downloads_enabled": True,
        "max_rows": MAX_ROWS,
        "cache_fresh_seconds": 600,
        "timeout_seconds": 180,
        "download_timeout_seconds": 3600,
        "max_download_bytes": MAX_DOWNLOAD_BYTES,
        "per_client_searches_per_minute": 4,
        "per_client_searches_per_hour": 60,
        "zoom_steps": 4,
        "dpi": 262,
    }

    def __init__(
        self,
        root: str | os.PathLike[str] = ROOT,
        *,
        flags_path: str | os.PathLike[str] | None = None,
        cache_path: str | os.PathLike[str] | None = None,
        stage_path: str | os.PathLike[str] | None = None,
        data_dir: str | os.PathLike[str] | None = None,
        binary: Sequence[str] | str | None = None,
    ):
        self.root = Path(root).resolve()
        self.flags_path = Path(flags_path or os.environ.get("SWARMHOLLER_PROQUEST_FLAGS") or self.root / "proquest_live.json").resolve()
        self.cache_path = Path(cache_path or os.environ.get("SWARMHOLLER_PROQUEST_CACHE") or self.root / "proquest_live.db").resolve()
        self.stage_path = Path(stage_path or os.environ.get("SWARMHOLLER_PROQUEST_STAGE") or self.root / "downloads" / ".proquest-staging").resolve()
        self.data_dir = Path(data_dir or os.environ.get("SWARMHOLLER_PROQUEST_DATA") or DEFAULT_DATA_DIR).expanduser().resolve()
        override = binary or os.environ.get("SWARMHOLLER_PROQUEST_BIN")
        if isinstance(override, str) and override.strip():
            self.command = [sys.executable, override.strip()] if override.strip().lower().endswith(".py") else [override.strip()]
        elif isinstance(override, Sequence) and not isinstance(override, (str, bytes)):
            self.command = [str(item) for item in override]
        else:
            self.command = [sys.executable, str(CLI)]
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
                    if key not in raw:
                        continue
                    if isinstance(default, bool):
                        values[key] = bool(raw[key])
                    elif isinstance(default, int):
                        values[key] = max(0, int(raw[key]))
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            LOG.warning("proquest flags invalid; feature remains off: %s", type(exc).__name__)
            values = {**self.DEFAULTS, "search_enabled": False, "downloads_enabled": False}
        values["max_rows"] = max(1, min(int(values.get("max_rows") or MAX_ROWS), MAX_ROWS))
        values["timeout_seconds"] = max(10, min(int(values.get("timeout_seconds") or 180), 600))
        values["download_timeout_seconds"] = max(60, min(int(values.get("download_timeout_seconds") or 3600), 14400))
        values["zoom_steps"] = max(0, min(int(values.get("zoom_steps") or 0), 12))
        values["dpi"] = max(72, min(int(values.get("dpi") or 262), 600))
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
            if key not in values:
                continue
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
        return self.reload_flags()


class ProQuestCache:
    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    @contextmanager
    def _db(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _init(self) -> None:
        with self._db() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS queries (
                    qkey TEXT PRIMARY KEY,
                    q TEXT NOT NULL,
                    page INTEGER NOT NULL,
                    fetched_at REAL NOT NULL,
                    rows_json TEXT NOT NULL,
                    has_more INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS books (
                    doc_id TEXT PRIMARY KEY,
                    row_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    at REAL NOT NULL,
                    op TEXT NOT NULL,
                    exit_class TEXT,
                    rows INTEGER,
                    duration_ms INTEGER
                );
                """
            )

    @staticmethod
    def key(q: str, page: int, limit: int) -> str:
        return hashlib.sha256(f"{q.strip().lower()}|{int(page)}|{int(limit)}".encode("utf-8")).hexdigest()

    def get_query(self, qkey: str) -> dict[str, Any] | None:
        with self._db() as connection:
            row = connection.execute("SELECT * FROM queries WHERE qkey=?", (qkey,)).fetchone()
            if row is None:
                return None
            return {
                "q": row["q"],
                "page": int(row["page"]),
                "fetched_at": float(row["fetched_at"]),
                "rows": json.loads(row["rows_json"]),
                "has_more": bool(row["has_more"]),
            }

    def put_query(self, qkey: str, q: str, page: int, fetched_at: float, rows: list[dict[str, Any]], has_more: bool) -> None:
        with self._db() as connection:
            connection.execute(
                "INSERT INTO queries(qkey,q,page,fetched_at,rows_json,has_more) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(qkey) DO UPDATE SET q=excluded.q,page=excluded.page,fetched_at=excluded.fetched_at,rows_json=excluded.rows_json,has_more=excluded.has_more",
                (qkey, q, int(page), float(fetched_at), json.dumps(rows, ensure_ascii=False, separators=(",", ":")), int(bool(has_more))),
            )
            for row in rows:
                self.put_book(row, connection=connection)

    def put_book(self, row: Mapping[str, Any], *, connection: sqlite3.Connection | None = None) -> None:
        doc_id = str(row.get("doc_id") or row.get("id") or "")
        if not doc_id:
            return
        stamp = time.time()
        own = connection is None
        connection = connection or self._connect()
        try:
            connection.execute(
                "INSERT INTO books(doc_id,row_json,updated_at) VALUES(?,?,?) ON CONFLICT(doc_id) DO UPDATE SET row_json=excluded.row_json,updated_at=excluded.updated_at",
                (doc_id, json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")), stamp),
            )
            connection.commit()
        finally:
            if own:
                connection.close()

    def get_book(self, doc_id: str) -> dict[str, Any] | None:
        with self._db() as connection:
            row = connection.execute("SELECT row_json FROM books WHERE doc_id=?", (doc_id,)).fetchone()
            return json.loads(row["row_json"]) if row else None

    def event(self, op: str, *, rows: int | None = None, duration_ms: int | None = None, exit_class: str | None = None) -> None:
        with self._db() as connection:
            connection.execute(
                "INSERT INTO events(at,op,exit_class,rows,duration_ms) VALUES(?,?,?,?,?)",
                (time.time(), op, exit_class, rows, duration_ms),
            )
            connection.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 200)")
            connection.commit()

    def stats(self) -> dict[str, Any]:
        with self._db() as connection:
            queries = connection.execute("SELECT count(*) FROM queries").fetchone()[0]
            books = connection.execute("SELECT count(*) FROM books").fetchone()[0]
            size = self.path.stat().st_size if self.path.exists() else 0
            events = [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY id DESC LIMIT 50").fetchall()]
            return {"queries": queries, "books": books, "size_bytes": size, "events": events}

    def clear(self) -> None:
        with self._db() as connection:
            connection.execute("DELETE FROM queries")
            connection.execute("DELETE FROM books")
            connection.commit()


class ProQuestLive:
    def __init__(
        self,
        config: Config | None = None,
        *,
        runner: Callable[[str, list[str], float], tuple[int, str, str]] | None = None,
        cache: ProQuestCache | None = None,
        local_search: Callable[..., Any] | None = None,
        library=None,
    ):
        self.config = config or Config()
        self.runner = runner or self._run_cli
        self._cache = cache
        self.local_search = local_search
        self.library = library
        self._cli_lock = threading.Lock()
        self._rate_lock = threading.RLock()
        self._rates: dict[str, deque[float]] = defaultdict(deque)
        self._slot = threading.Lock()

    @property
    def cache(self) -> ProQuestCache:
        if self._cache is None:
            self._cache = ProQuestCache(self.config.cache_path)
        return self._cache

    @cache.setter
    def cache(self, value: ProQuestCache) -> None:
        self._cache = value

    def _command_line(self, command: str, args: list[str]) -> list[str]:
        return [*self.config.command, "--data-dir", str(self.config.data_dir), command, "--json", *args]

    def _run_cli(self, command: str, args: list[str], timeout: float) -> tuple[int, str, str]:
        try:
            result = subprocess.run(
                self._command_line(command, args),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                cwd=str(self.config.root),
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            return result.returncode, result.stdout, result.stderr
        except FileNotFoundError as exc:
            raise ProQuestError("not_installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise ProQuestError("timeout") from exc
        except OSError as exc:
            raise ProQuestError("network") from exc

    def _call(self, command: str, args: list[str], timeout: float) -> dict[str, Any]:
        takes_turns = command in {"search", "detail"}
        if takes_turns and not self._cli_lock.acquire(timeout=CLI_WAIT_SECONDS):
            raise ProQuestError("busy")
        try:
            code, stdout, stderr = self.runner(command, args, timeout)
        finally:
            if takes_turns:
                self._cli_lock.release()
        payload: Any = None
        try:
            payload = json.loads(stdout) if stdout.strip() else None
        except json.JSONDecodeError:
            payload = None
        if code == 0 and isinstance(payload, dict) and payload.get("ok") is True:
            return payload
        error = payload.get("error") if isinstance(payload, dict) else None
        error_code = str(error.get("code") or "") if isinstance(error, dict) else ""
        mapping = {2: "usage", 3: "signed_out", 4: "network", 5: "upstream", 6: "bad_output", 7: "timeout", 130: "cancelled"}
        mapped = error_code if error_code in {"usage", "signed_out", "network", "upstream", "bad_output", "timeout", "cancelled"} else mapping.get(code, "bad_output")
        message = str(error.get("message") or "").strip() if isinstance(error, dict) else ""
        raise ProQuestError(mapped, message or member_message(mapped))

    def _rate_check(self, client: str) -> int | None:
        if not client:
            return None
        flags = self.config.flags
        minute_limit = int(flags.get("per_client_searches_per_minute") or 4)
        hour_limit = int(flags.get("per_client_searches_per_hour") or 60)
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

    @staticmethod
    def _iso(ts: float | None) -> str | None:
        if not ts:
            return None
        return datetime.fromtimestamp(float(ts), timezone.utc).isoformat()

    def _row(self, row: Mapping[str, Any]) -> dict[str, Any]:
        output = dict(row)
        output.setdefault("source", "proquest")
        output.setdefault("format", "pdf")
        output.setdefault("local", {"state": "none"})
        return output

    def _page(self, state: str, cached_at: float | None, q: str, page: int, rows: list[dict[str, Any]], has_more: bool, notice: str | None = None) -> dict[str, Any]:
        return {
            "state": state,
            "cached_at": self._iso(cached_at),
            "q": q,
            "page": int(page),
            "page_size": min(SITE_ROWS, int(self.config.flags.get("max_rows") or MAX_ROWS)),
            "has_more": bool(has_more),
            "next_page": int(page) + 1 if has_more else None,
            "rows": [self._row(row) for row in rows],
            "notice": notice,
        }

    def search(self, query: str, page: int = 1, client: str = "", refresh: bool = False) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled"):
            raise ProQuestError("disabled")
        q = normalize_query(query)
        try:
            page = int(page)
        except (TypeError, ValueError) as exc:
            raise ValueError("page must be a positive integer") from exc
        if page < 1 or page > MAX_PAGE:
            raise ValueError("page is out of range")
        limit = int(flags.get("max_rows") or MAX_ROWS)
        qkey = self.cache.key(q, page, limit)
        cached = self.cache.get_query(qkey)
        now = time.time()
        ttl = float(flags.get("cache_fresh_seconds") or 600)
        if cached and not refresh and now - float(cached["fetched_at"]) < ttl:
            return self._page("cached", float(cached["fetched_at"]), q, page, cached["rows"], cached["has_more"])
        retry_after = self._rate_check(client)
        if retry_after is not None:
            if cached:
                return self._page("stale", float(cached["fetched_at"]), q, page, cached["rows"], cached["has_more"], "rate_limited")
            raise ProQuestError("rate_limited", retry_after=retry_after)
        started = time.monotonic()
        try:
            payload = self._call("search", [f"--query={q}", "--page", str(page), "--limit", str(limit)], float(flags.get("timeout_seconds") or 180))
        except ProQuestError as exc:
            self.cache.event("search", duration_ms=int((time.monotonic() - started) * 1000), exit_class=exc.code)
            if cached and exc.code in {"network", "upstream", "timeout", "signed_out", "busy"}:
                return self._page("stale", float(cached["fetched_at"]), q, page, cached["rows"], cached["has_more"], exc.code)
            raise
        rows = []
        for raw in payload.get("rows") or []:
            row = normalize_row(raw)
            if row is not None:
                rows.append(row)
        rows = rows[:limit]
        has_more = bool(payload.get("has_more"))
        fetched_at = time.time()
        self.cache.put_query(qkey, q, page, fetched_at, rows, has_more)
        self.cache.event("search", rows=len(rows), duration_ms=int((time.monotonic() - started) * 1000), exit_class="ok")
        return self._page("fresh", fetched_at, q, page, rows, has_more)

    def book(self, doc_id: str) -> dict[str, Any] | None:
        doc_id = validate_doc_id(doc_id)
        row = self.cache.get_book(doc_id)
        if row is None:
            return None
        return self._row(row)

    def detail(self, doc_id: str) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled"):
            raise ProQuestError("disabled")
        doc_id = validate_doc_id(doc_id)
        started = time.monotonic()
        try:
            payload = self._call("detail", ["--id", doc_id], float(flags.get("timeout_seconds") or 180))
        except ProQuestError as exc:
            self.cache.event("detail", duration_ms=int((time.monotonic() - started) * 1000), exit_class=exc.code)
            cached = self.cache.get_book(doc_id)
            if cached is not None and exc.code in {"network", "upstream", "timeout", "signed_out"}:
                return self._row(cached)
            raise
        row = normalize_row(payload.get("row") or {})
        if row is None:
            raise ProQuestError("bad_output")
        self.cache.put_book(row)
        self.cache.event("detail", rows=1, duration_ms=int((time.monotonic() - started) * 1000), exit_class="ok")
        return self._row(row)

    def status(self) -> dict[str, Any]:
        flags = self.config.flags
        enabled = bool(flags.get("search_enabled"))
        try:
            payload = self._call("status", [], 20.0)
            signed_in = bool(payload.get("signed_in"))
            library = payload.get("library")
        except ProQuestError as exc:
            return {"enabled": enabled, "search_enabled": enabled, "downloads_enabled": bool(flags.get("downloads_enabled")), "available": "off" if not enabled else ("signed_out" if exc.code == "signed_out" else "unavailable"), "signed_in": False, "library": None, "error": exc.code}
        available = "off" if not enabled else ("ready" if signed_in else "signed_out")
        return {"enabled": enabled, "search_enabled": enabled, "downloads_enabled": bool(flags.get("downloads_enabled")), "available": available, "signed_in": signed_in, "library": library}

    def admin_status(self) -> dict[str, Any]:
        stats = self.cache.stats()
        events = stats.pop("events")
        last = events[0] if events else {}
        return {"flags": self.config.flags, "cache": stats, "health": {"checked_at": last.get("at"), "error": last.get("exit_class") if last.get("exit_class") in {"network", "upstream", "timeout", "signed_out"} else None}, "events": events}

    def admin_check(self) -> dict[str, Any]:
        started = time.monotonic()
        try:
            payload = self._call("status", ["--verify"], 120.0)
            answer = "ok" if payload.get("signed_in") else "signed_out"
        except ProQuestError as exc:
            answer = exc.code
        self.cache.event("check", duration_ms=int((time.monotonic() - started) * 1000), exit_class=answer)
        return self.admin_status()

    def check_download_admission(self, doc_id: Any, *, confirm: bool) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled") or not flags.get("downloads_enabled"):
            raise ProQuestError("disabled")
        doc_id = validate_doc_id(doc_id)
        row = self.cache.get_book(doc_id)
        if row is None:
            raise ProQuestError("not_found")
        if not confirm:
            raise ProQuestError("confirm_required")
        return self._row(row)

    def download(self, doc_id: str, stage_dir: str | os.PathLike[str], *, client: str = "", progress_cb: Callable[[int, int], None] | None = None, should_stop: Callable[[], bool] | None = None, owner: str | None = None) -> dict[str, Any]:
        flags = self.config.flags
        if not flags.get("search_enabled") or not flags.get("downloads_enabled"):
            raise ProQuestError("disabled")
        doc_id = validate_doc_id(doc_id)
        row = self.cache.get_book(doc_id)
        if row is None:
            raise ProQuestError("not_found")
        if should_stop is not None and should_stop():
            raise ProQuestError("cancelled")
        if not self._slot.acquire(blocking=False):
            raise ProQuestError("busy")
        started = time.monotonic()
        stage = Path(stage_dir).resolve()
        stage.mkdir(parents=True, exist_ok=True)
        target = stage / "capture.pdf"
        try:
            if progress_cb:
                progress_cb(0, 0)
            payload = self._call(
                "download",
                ["--id", doc_id, "--out", str(target), "--zoom-steps", str(int(flags.get("zoom_steps") or 0)), "--dpi", str(int(flags.get("dpi") or 262))],
                float(flags.get("download_timeout_seconds") or 3600),
            )
            if should_stop is not None and should_stop():
                raise ProQuestError("cancelled")
            if not target.is_file():
                raise ProQuestError("verification_failed")
            raw = target.read_bytes()
            if not raw.startswith(b"%PDF-") or len(raw) > int(flags.get("max_download_bytes") or MAX_DOWNLOAD_BYTES):
                raise ProQuestError("verification_failed")
            pages = _integer(payload.get("pages"), 1, 10000)
            if pages is None or int(payload.get("pages") or 0) != pages:
                raise ProQuestError("verification_failed")
            title = _text(row.get("title") or doc_id, 300)
            author = _text(row.get("author"), 200)
            name = SAFE_NAME.sub("_", f"{title} - {author}".strip(" -"))[:160] or f"proquest_{doc_id}"
            final_path = stage / (name + ".pdf")
            if target != final_path:
                target.replace(final_path)
            result = {
                "doc_id": doc_id,
                "path": str(final_path),
                "name": final_path.name,
                "extension": "pdf",
                "pages": pages,
                "size": len(raw),
                "title": title,
                "author": author,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "md5": hashlib.md5(raw).hexdigest(),
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
            self.cache.event("download", rows=pages, duration_ms=result["duration_ms"], exit_class="ok")
            return result
        except ProQuestError as exc:
            self.cache.event("download", duration_ms=int((time.monotonic() - started) * 1000), exit_class=exc.code)
            raise
        finally:
            self._slot.release()


__all__ = [
    "Config",
    "ProQuestCache",
    "ProQuestError",
    "ProQuestLive",
    "member_message",
    "normalize_query",
    "normalize_row",
    "validate_doc_id",
]
