from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

from data_home import data_root

ROOT = data_root()
ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
MIN_BLOCK_ENV = "SWARMHOLLER_ZLIB_MIN_BLOCK"
RESET_HOUR_ENV = "SWARMHOLLER_ZLIB_RESET_HOUR"
RESET_MINUTE_ENV = "SWARMHOLLER_ZLIB_RESET_MINUTE"
AUTO_PROBE_ENV = "SWARMHOLLER_ZLIB_AUTO_PROBE"
AUTO_PROBE_DELAY_ENV = "SWARMHOLLER_ZLIB_AUTO_PROBE_DELAY"
AUTO_PROBE_WINDOW_ENV = "SWARMHOLLER_ZLIB_AUTO_PROBE_WINDOW"
AUTO_PROBE_INTERVAL_ENV = "SWARMHOLLER_ZLIB_AUTO_PROBE_INTERVAL"

_QUOTA_PATTERNS = (
    r"daily\s+(?:download\s+)?limit",
    r"(?:download|downloads)\s+(?:limit|quota)\s+(?:has\s+been\s+|was\s+)?(?:reached|exceeded|exhausted|used)",
    r"(?:reached|exceeded|hit)\s+(?:the\s+|your\s+)?(?:daily\s+)?(?:download\s+|downloads\s+)?(?:limit|quota|allowance)",
    r"(?:limit|quota)\s+(?:of\s+books\s+you\s+can\s+download|for\s+(?:today(?:'s)?\s+)?downloads?)",
    r"you(?:'ve|\s+have)?\s+(?:reached|used)\s+(?:the\s+|your\s+)?(?:daily\s+)?(?:download\s+)?(?:limit|quota|allowance)",
    r"no\s+(?:more\s+)?(?:downloads?|quota|allowance)\s+(?:left|remaining|available)",
    r"downloads?\s+(?:are|is)\s+(?:not\s+available|unavailable|disabled)\s+(?:today|for\s+today|until)",
    r"too\s+many\s+downloads",
    r"limit\s+of\s+\d+\s+(?:books?|downloads?)",
    r"daily\s+downloads?\s+(?:exhausted|exceeded|unavailable)",
)
QUOTA_ERROR_RE = re.compile("|".join(f"(?:{part})" for part in _QUOTA_PATTERNS), re.I)


class AccountPoolError(RuntimeError):
    pass


class AccountExists(AccountPoolError):
    pass


class AccountNotFound(AccountPoolError):
    pass


class NoAccountsAvailable(AccountPoolError):
    pass


def strip_ansi(value: Any) -> str:
    return ANSI_RE.sub("", str(value or ""))


def is_quota_error(stderr: Any, exit_code: int | None = 1) -> bool:
    if exit_code != 1:
        return False
    return bool(QUOTA_ERROR_RE.search(strip_ansi(stderr)))


def redact_error(value: Any, limit: int = 360) -> str:
    text = strip_ansi(value)
    text = re.sub(r"(?i)\b(?:https?|ftp)://[^\s\"'<>]+", "[url]", text)
    text = re.sub(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[email]", text)
    text = re.sub(r"(?i)(?:[A-Z]:\\|\\\\)[^\s\"'<>]+", "[path]", text)
    text = re.sub(r"(?<![\w])/(?:[^\s/]+/)+[^\s]*", "[path]", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b", "[host]", text)
    text = re.sub(r"(?i)\b(?:password|passwd|token|cookie|remix_userkey|remix_userid)\s*[=:]\s*\S+", "[secret]", text)
    text = "".join(ch if ch in "\r\n\t" or ord(ch) >= 32 else " " for ch in text).strip()
    return text[-limit:]


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _find_binary(explicit: str | os.PathLike[str] | None = None) -> str:
    override = str(explicit or os.environ.get("SWARMHOLLER_ZLIB_BIN") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return str(candidate)
        found = shutil.which(override)
        if found:
            return found
        raise AccountPoolError(f"zlib binary not found: {override}")
    found = shutil.which("zlib")
    if found:
        return found
    if sys.platform == "win32":
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "zlib.exe"
        if candidate.is_file():
            return str(candidate)
    raise AccountPoolError("zlib binary not found; pass --binary or set SWARMHOLLER_ZLIB_BIN")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  alias TEXT PRIMARY KEY,
  data_dir TEXT NOT NULL UNIQUE,
  added_at REAL NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_used_at REAL,
  last_ok_at REAL,
  daily_used INTEGER,
  daily_limit INTEGER,
  daily_remaining INTEGER,
  reported_used INTEGER,
  quota_known INTEGER NOT NULL DEFAULT 0,
  quota_checked_at REAL,
  blocked_until REAL NOT NULL DEFAULT 0,
  block_reason TEXT,
  last_error_code TEXT,
  last_error TEXT
);
CREATE TABLE IF NOT EXISTS account_credentials (
  alias TEXT PRIMARY KEY,
  email TEXT NOT NULL DEFAULT '',
  password TEXT NOT NULL DEFAULT '',
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pool_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Account:
    alias: str
    data_dir: str
    added_at: float
    enabled: bool
    last_used_at: float | None
    last_ok_at: float | None
    daily_used: int | None
    daily_limit: int | None
    daily_remaining: int | None
    reported_used: int | None
    quota_known: bool
    quota_checked_at: float | None
    blocked_until: float
    block_reason: str | None
    last_error_code: str | None
    last_error: str | None

    def state(self, now: float | None = None) -> str:
        now = time.time() if now is None else now
        if not self.enabled:
            return "disabled"
        if self.blocked_until > now:
            return "blocked"
        if self.quota_known and (self.daily_remaining is None or self.daily_remaining <= 0):
            return "exhausted"
        return "available"

    def public(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        return {
            "alias": self.alias,
            "state": self.state(now),
            "quota_known": self.quota_known,
            "used": self.daily_used,
            "limit": self.daily_limit,
            "remaining": self.daily_remaining,
            "blocked_until": _iso(self.blocked_until) if self.blocked_until > 0 else None,
            "block_reason": self.block_reason,
            "last_used_at": _iso(self.last_used_at),
            "last_ok_at": _iso(self.last_ok_at),
            "quota_checked_at": _iso(self.quota_checked_at),
            "last_error_code": self.last_error_code,
            "last_error": self.last_error,
        }


def _iso(ts: float | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


class AccountPool:
    def __init__(
        self,
        root: str | os.PathLike[str] | None = None,
        *,
        binary: str | os.PathLike[str] | None = None,
        reset_hour: int | None = None,
        reset_minute: int | None = None,
        min_block_seconds: int | None = None,
        login_timeout: float = 60.0,
        auto_probe: bool | None = None,
        auto_probe_delay: float | None = None,
        auto_probe_window: float | None = None,
        auto_probe_interval: float | None = None,
        now_fn=None,
    ):
        self.root = Path(root or os.environ.get("SWARMHOLLER_ZLIB_ACCOUNTS") or (ROOT / "data" / "zlib-accounts")).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.accounts_dir = (self.root / "accounts").resolve()
        self.accounts_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "account_pool.db"
        self._binary_explicit = str(binary) if binary else None
        try:
            self.binary = _find_binary(binary)
        except AccountPoolError:
            self.binary = ""
        self.reset_hour = self._env_int(RESET_HOUR_ENV, 21, reset_hour)
        self.reset_minute = self._env_int(RESET_MINUTE_ENV, 0, reset_minute)
        self.min_block_seconds = max(0, self._env_int(MIN_BLOCK_ENV, 300, min_block_seconds))
        self.auto_probe = self._env_bool(AUTO_PROBE_ENV, True, auto_probe)
        self.auto_probe_delay = max(0.0, self._env_float(AUTO_PROBE_DELAY_ENV, 5.0, auto_probe_delay))
        self.auto_probe_window = max(0.0, self._env_float(AUTO_PROBE_WINDOW_ENV, 60.0, auto_probe_window))
        self.auto_probe_interval = max(0.05, self._env_float(AUTO_PROBE_INTERVAL_ENV, 10.0, auto_probe_interval))
        self.login_timeout = float(login_timeout)
        self._now = now_fn or time.time
        self._auto_probe_lock = threading.Lock()
        self._auto_probe_stop = threading.Event()
        self._auto_probe_thread: threading.Thread | None = None
        self._last_auto_probe_at: float | None = None
        self._last_auto_probe_error: str | None = None
        self._init()

    @staticmethod
    def _env_int(name: str, default: int, explicit: int | None) -> int:
        if explicit is not None:
            return int(explicit)
        try:
            return int(os.environ.get(name, default))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _env_float(name: str, default: float, explicit: float | None) -> float:
        if explicit is not None:
            return float(explicit)
        try:
            return float(os.environ.get(name, default))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _env_bool(name: str, default: bool, explicit: bool | None) -> bool:
        if explicit is not None:
            return bool(explicit)
        raw = os.environ.get(name)
        if raw is None or not raw.strip():
            return default
        return raw.strip().lower() not in {"0", "false", "no", "off"}

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=15.0, isolation_level=None, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        return db

    @contextmanager
    def _db(self):
        db = self._connect()
        try:
            yield db
        finally:
            db.close()

    def _init(self) -> None:
        with self._db() as db:
            db.executescript(_SCHEMA)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(accounts)")}
            if "reported_used" not in columns:
                db.execute("ALTER TABLE accounts ADD COLUMN reported_used INTEGER")
                db.execute("UPDATE accounts SET reported_used=daily_used WHERE daily_used IS NOT NULL")

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._db() as db:
            row = db.execute("SELECT value FROM pool_settings WHERE key=?", (str(key),)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO pool_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(key), str(value)),
            )

    @staticmethod
    def _normalise_domain(value: Any) -> str | None:
        text = str(value or "").strip()
        if not text:
            return None
        if not text.startswith(("http://", "https://")):
            text = "https://" + text
        return text.rstrip("/")

    def _session_domain(self, session_path: Path) -> str | None:
        try:
            if not session_path.is_file() or session_path.stat().st_size > 2 * 1024 * 1024:
                return None
            data = json.loads(session_path.read_text(encoding="utf-8"))
            if isinstance(data, Mapping):
                return self._normalise_domain(data.get("domain"))
        except Exception:
            pass
        return None

    def _discover_domain(self) -> str | None:
        for account in self.list(enabled_only=False):
            found = self._session_domain(Path(account.data_dir) / "session.json")
            if found:
                return found
        return self._session_domain(Path.home() / ".config" / "zlib" / "session.json")

    def resolve_domain(self, explicit: str | None = None, *, persist: bool = False) -> str | None:
        domain = self._normalise_domain(explicit)
        if not domain:
            domain = self._normalise_domain(os.environ.get("SWARMHOLLER_ZLIB_DOMAIN") or os.environ.get("ZLIB_DOMAIN"))
        if not domain:
            domain = self._normalise_domain(self.get_setting("domain"))
        if not domain:
            domain = self._discover_domain()
        if domain and persist:
            self.set_setting("domain", domain)
        return domain

    @staticmethod
    def _row(row: Mapping[str, Any]) -> Account:
        return Account(
            alias=row["alias"],
            data_dir=row["data_dir"],
            added_at=float(row["added_at"]),
            enabled=bool(row["enabled"]),
            last_used_at=row["last_used_at"],
            last_ok_at=row["last_ok_at"],
            daily_used=row["daily_used"],
            daily_limit=row["daily_limit"],
            daily_remaining=row["daily_remaining"],
            reported_used=row["reported_used"],
            quota_known=bool(row["quota_known"]),
            quota_checked_at=row["quota_checked_at"],
            blocked_until=float(row["blocked_until"] or 0),
            block_reason=row["block_reason"],
            last_error_code=row["last_error_code"],
            last_error=row["last_error"],
        )

    @staticmethod
    def _validate_alias(alias: str) -> str:
        alias = str(alias or "").strip().lower()
        if not ALIAS_RE.fullmatch(alias):
            raise ValueError("alias must match ^[a-z0-9][a-z0-9_-]{0,31}$")
        return alias

    def _dir_for(self, alias: str) -> Path:
        directory = (self.accounts_dir / alias).resolve()
        directory.relative_to(self.accounts_dir)
        return directory

    def _get(self, db: sqlite3.Connection, alias: str) -> Account:
        row = db.execute("SELECT * FROM accounts WHERE alias=?", (alias,)).fetchone()
        if not row:
            raise AccountNotFound(alias)
        return self._row(row)

    def get(self, alias: str) -> Account:
        alias = self._validate_alias(alias)
        with self._db() as db:
            return self._get(db, alias)

    def list(self, *, enabled_only: bool = False) -> list[Account]:
        with self._db() as db:
            query = "SELECT * FROM accounts" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY added_at, alias"
            return [self._row(row) for row in db.execute(query).fetchall()]

    def count(self) -> int:
        with self._db() as db:
            return int(db.execute("SELECT COUNT(*) FROM accounts WHERE enabled=1").fetchone()[0])

    def save_credentials(self, alias: str, email: str, password: str) -> None:
        alias = self._validate_alias(alias)
        with self._db() as db:
            self._get(db, alias)
            db.execute(
                "INSERT INTO account_credentials(alias,email,password,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(alias) DO UPDATE SET email=excluded.email,password=excluded.password,updated_at=excluded.updated_at",
                (alias, str(email or "").strip(), str(password or ""), self._now()),
            )

    def get_credentials(self, alias: str) -> dict[str, str] | None:
        alias = self._validate_alias(alias)
        with self._db() as db:
            row = db.execute("SELECT alias,email,password,updated_at FROM account_credentials WHERE alias=?", (alias,)).fetchone()
            return dict(row) if row else None

    def list_credential_emails(self) -> dict[str, str]:
        with self._db() as db:
            return {row["alias"]: row["email"] for row in db.execute("SELECT alias,email FROM account_credentials").fetchall()}

    def delete_credentials(self, alias: str) -> None:
        alias = self._validate_alias(alias)
        with self._db() as db:
            db.execute("DELETE FROM account_credentials WHERE alias=?", (alias,))

    def next_alias(self, prefix: str = "acct") -> str:
        used = {a.alias for a in self.list()}
        for number in range(1, 1000):
            candidate = f"{prefix}{number:02d}"
            if candidate not in used:
                return candidate
        raise AccountPoolError("no free account alias in 01..999")

    def admin_snapshot(self) -> dict[str, Any]:
        data = self.summary()
        emails = self.list_credential_emails()
        for item in data["accounts"]:
            alias = item["alias"]
            item["email"] = emails.get(alias, "")
            item["has_password"] = bool(self.get_credentials(alias))
        data["db_path"] = str(self.db_path)
        data["binary"] = self.binary or ""
        data["reset_at"] = _iso(self.next_reset_at())
        data["auto_probe"] = self.auto_probe_status()
        data["server_time"] = _iso(self._now())
        return data

    def next_reset_at(self, now: float | None = None) -> float:
        now = self._now() if now is None else now
        local = datetime.fromtimestamp(now).astimezone()
        target = local.replace(hour=max(0, min(23, self.reset_hour)), minute=max(0, min(59, self.reset_minute)), second=0, microsecond=0)
        if target <= local:
            target = target + timedelta(days=1)
        return float(target.timestamp())

    def _block_until(self, now: float) -> float:
        return max(self.next_reset_at(now), now + self.min_block_seconds)

    def _auto_probe_window_at(self, now: float) -> tuple[float, float]:
        local = datetime.fromtimestamp(now).astimezone()
        boundary = local.replace(
            hour=max(0, min(23, self.reset_hour)),
            minute=max(0, min(59, self.reset_minute)),
            second=0,
            microsecond=0,
        )
        if boundary.timestamp() > now:
            boundary -= timedelta(days=1)
        start = boundary.timestamp() + self.auto_probe_delay
        end = start + self.auto_probe_window
        if now > end:
            boundary += timedelta(days=1)
            start = boundary.timestamp() + self.auto_probe_delay
            end = start + self.auto_probe_window
        return start, end

    def auto_probe_status(self) -> dict[str, Any]:
        with self._auto_probe_lock:
            thread = self._auto_probe_thread
            running = bool(thread and thread.is_alive())
        now = self._now()
        start, end = self._auto_probe_window_at(now)
        return {
            "enabled": bool(self.auto_probe),
            "running": running,
            "window_start": _iso(start),
            "window_end": _iso(end),
            "interval_seconds": self.auto_probe_interval,
            "last_probe_at": _iso(self._last_auto_probe_at),
            "last_error": self._last_auto_probe_error,
        }

    def _auto_probe_loop(self) -> None:
        while not self._auto_probe_stop.is_set():
            now = self._now()
            start, end = self._auto_probe_window_at(now)
            if now < start:
                self._auto_probe_stop.wait(min(60.0, max(0.05, start - now)))
                continue
            if now > end:
                continue
            try:
                accounts = self.refresh_many(force=True, include_blocked=True, timeout=20)
                failed = [account.alias for account in accounts if account.last_error_code]
                self._last_auto_probe_error = ("probe failed: " + ",".join(failed)) if failed else None
            except Exception as exc:
                self._last_auto_probe_error = redact_error(exc) or type(exc).__name__
            self._last_auto_probe_at = self._now()
            remaining = max(0.0, end - self._now())
            if remaining > 0:
                self._auto_probe_stop.wait(min(self.auto_probe_interval, remaining, 60.0))

    def start_auto_probe(self) -> bool:
        if not self.auto_probe:
            return False
        with self._auto_probe_lock:
            if self._auto_probe_thread and self._auto_probe_thread.is_alive():
                return False
            self._auto_probe_stop.clear()
            thread = threading.Thread(target=self._auto_probe_loop, name="zlib-quota-auto-probe", daemon=True)
            self._auto_probe_thread = thread
            thread.start()
            return True

    def stop_auto_probe(self, timeout: float = 5.0) -> None:
        with self._auto_probe_lock:
            thread = self._auto_probe_thread
        if thread is None:
            return
        self._auto_probe_stop.set()
        if thread is not threading.current_thread():
            thread.join(timeout)
        with self._auto_probe_lock:
            if self._auto_probe_thread is thread and not thread.is_alive():
                self._auto_probe_thread = None

    def _expire_blocks(self, db: sqlite3.Connection, now: float) -> None:
        db.execute(
            "UPDATE accounts SET blocked_until=0, block_reason=NULL, quota_checked_at=NULL "
            "WHERE enabled=1 AND blocked_until>0 AND blocked_until<=?",
            (now,),
        )

    def _run_cli(self, data_dir: str | os.PathLike[str], args: Iterable[str], timeout: float) -> subprocess.CompletedProcess[str]:
        if not self.binary:
            raise AccountPoolError("zlib binary not found; install it, pass --binary, or set SWARMHOLLER_ZLIB_BIN")
        environment = os.environ.copy()
        environment["ZLIB_DATA_DIR"] = str(Path(data_dir).resolve())
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run(
            [self.binary, *(str(a) for a in args)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            env=environment,
            creationflags=creationflags,
            check=False,
        )

    def add(
        self,
        alias: str,
        *,
        email: str | None = None,
        password: str | None = None,
        cookies: str | os.PathLike[str] | None = None,
        domain: str | None = None,
        timeout: float | None = None,
    ) -> Account:
        alias = self._validate_alias(alias)
        if not cookies and not password:
            raise ValueError("add() needs password= or cookies=")
        with self._db() as db:
            if db.execute("SELECT 1 FROM accounts WHERE alias=?", (alias,)).fetchone():
                raise AccountExists(alias)
        directory = self._dir_for(alias)
        existed = directory.exists()
        directory.mkdir(parents=True, exist_ok=True)
        args: list[str] = ["login"]
        if cookies:
            cookie_path = Path(cookies).expanduser().resolve()
            if not cookie_path.is_file():
                if not existed:
                    shutil.rmtree(directory, ignore_errors=True)
                raise AccountPoolError(f"cookie file not found: {cookie_path}")
            args.extend(["--cookies", str(cookie_path)])
        if email:
            args.extend(["--email", str(email)])
        if password:
            args.extend(["--password", str(password)])
        resolved_domain = self.resolve_domain(domain)
        if resolved_domain:
            args.extend(["--domain", resolved_domain])
        try:
            completed = self._run_cli(directory, args, timeout or self.login_timeout)
        except Exception:
            if not existed:
                shutil.rmtree(directory, ignore_errors=True)
            raise
        if completed.returncode != 0 or not (directory / "session.json").is_file():
            if not existed:
                shutil.rmtree(directory, ignore_errors=True)
            detail = redact_error(completed.stderr or completed.stdout or f"exit {completed.returncode}")
            raise AccountPoolError(f"login failed for {alias}: {detail or 'no session saved'}")
        now = self._now()
        with self._db() as db:
            db.execute(
                "INSERT INTO accounts(alias,data_dir,added_at,enabled,blocked_until) VALUES(?,?,?,?,0)",
                (alias, str(directory), now, 1),
            )
        if password:
            self.save_credentials(alias, email or "", password)
        if resolved_domain:
            self.set_setting("domain", resolved_domain)
        try:
            return self.refresh(alias, timeout=20)
        except Exception as exc:
            if not self.get(alias).last_error_code:
                self._record_error(alias, "probe_failed", str(exc))
            return self.get(alias)

    def import_session(
        self,
        alias: str,
        session_file: str | os.PathLike[str],
        *,
        config_file: str | os.PathLike[str] | None = None,
    ) -> Account:
        alias = self._validate_alias(alias)
        source = Path(session_file).expanduser().resolve()
        if not source.is_file():
            raise AccountPoolError(f"session file not found: {source}")
        with self._db() as db:
            if db.execute("SELECT 1 FROM accounts WHERE alias=?", (alias,)).fetchone():
                raise AccountExists(alias)
        directory = self._dir_for(alias)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "session.json"
        shutil.copyfile(source, target)
        if os.name != "nt":
            try:
                target.chmod(0o600)
            except OSError:
                pass
        if config_file:
            cfg = Path(config_file).expanduser().resolve()
            if cfg.is_file():
                shutil.copyfile(cfg, directory / "config.json")
        domain = self._session_domain(target)
        if domain:
            self.set_setting("domain", domain)
        now = self._now()
        with self._db() as db:
            db.execute(
                "INSERT INTO accounts(alias,data_dir,added_at,enabled,blocked_until) VALUES(?,?,?,?,0)",
                (alias, str(directory), now, 1),
            )
        try:
            return self.refresh(alias, timeout=20)
        except Exception as exc:
            if not self.get(alias).last_error_code:
                self._record_error(alias, "probe_failed", str(exc))
            return self.get(alias)

    def remove(self, alias: str, *, purge: bool = False) -> None:
        alias = self._validate_alias(alias)
        with self._db() as db:
            account = self._get(db, alias)
            db.execute("DELETE FROM accounts WHERE alias=?", (alias,))
            db.execute("DELETE FROM account_credentials WHERE alias=?", (alias,))
        if purge:
            directory = Path(account.data_dir).resolve()
            directory.relative_to(self.accounts_dir)
            shutil.rmtree(directory, ignore_errors=True)

    def relogin(
        self,
        alias: str,
        email: str,
        password: str,
        *,
        domain: str | None = None,
        timeout: float | None = None,
    ) -> Account:
        alias = self._validate_alias(alias)
        account = self.get(alias)
        directory = Path(account.data_dir).resolve()
        directory.relative_to(self.accounts_dir)
        directory.mkdir(parents=True, exist_ok=True)
        args = ["login", "--email", str(email), "--password", str(password)]
        resolved_domain = self.resolve_domain(domain)
        if resolved_domain:
            args.extend(["--domain", resolved_domain])
        completed = self._run_cli(directory, args, timeout or self.login_timeout)
        if completed.returncode != 0 or not (directory / "session.json").is_file():
            detail = redact_error(completed.stderr or completed.stdout or f"exit {completed.returncode}")
            raise AccountPoolError(f"login failed for {alias}: {detail or 'unknown error'}")
        if password:
            self.save_credentials(alias, email, password)
        if resolved_domain:
            self.set_setting("domain", resolved_domain)
        with self._db() as db:
            db.execute("UPDATE accounts SET blocked_until=0,block_reason=NULL,quota_checked_at=NULL,last_error_code=NULL,last_error=NULL WHERE alias=?", (alias,))
        try:
            return self.refresh(alias, timeout=20)
        except Exception as exc:
            if not self.get(alias).last_error_code:
                self._record_error(alias, "probe_failed", str(exc))
            return self.get(alias)

    def set_enabled(self, alias: str, enabled: bool) -> Account:
        alias = self._validate_alias(alias)
        with self._db() as db:
            self._get(db, alias)
            db.execute("UPDATE accounts SET enabled=? WHERE alias=?", (1 if enabled else 0, alias))
            return self._get(db, alias)

    def refresh(self, alias: str, *, timeout: float = 20.0) -> Account:
        alias = self._validate_alias(alias)
        account = self.get(alias)
        now = self._now()
        try:
            completed = self._run_cli(account.data_dir, ["profile", "--json"], timeout)
        except subprocess.TimeoutExpired:
            self._record_error(alias, "timeout", "profile timed out")
            raise AccountPoolError("profile timed out") from None
        code, stdout, stderr = completed.returncode, completed.stdout, completed.stderr
        if code == 0:
            try:
                payload = json.loads(stdout)
            except (TypeError, ValueError, json.JSONDecodeError):
                self._record_error(alias, "bad_output", "profile returned invalid JSON")
                raise AccountPoolError("profile returned invalid JSON") from None
            if not isinstance(payload, Mapping):
                self._record_error(alias, "bad_output", "profile returned non-object JSON")
                raise AccountPoolError("profile returned non-object JSON")
            known = bool(payload.get("quota_known", False))
            used = _safe_int(payload.get("daily_amount")) if known else None
            limit = _safe_int(payload.get("daily_allowed")) if known else None
            remaining = _safe_int(payload.get("daily_remaining")) if known else None
            reported_used = used
            if known and remaining is None and used is not None and limit is not None:
                remaining = max(0, limit - used)
            old = account
            day_changed = bool(
                old.quota_checked_at
                and datetime.fromtimestamp(old.quota_checked_at).astimezone().date()
                != datetime.fromtimestamp(now).astimezone().date()
            )
            counter_dropped = bool(old.reported_used is not None and used is not None and used < old.reported_used)
            cached_ahead = bool(old.daily_used is not None and used is not None and used < old.daily_used)
            rolled = day_changed or counter_dropped or bool(old.blocked_until and old.blocked_until <= now)
            if known and cached_ahead and not rolled and old.daily_remaining is not None:
                used = old.daily_used
                remaining = old.daily_remaining
            if known and reported_used is not None:
                if counter_dropped or old.reported_used is None or reported_used > old.reported_used:
                    next_reported = reported_used
                else:
                    next_reported = old.reported_used
            else:
                next_reported = old.reported_used
            blocked_until = old.blocked_until
            block_reason = old.block_reason
            if blocked_until and blocked_until <= now:
                blocked_until, block_reason = 0.0, None
            if old.block_reason and counter_dropped:
                blocked_until, block_reason = 0.0, None
            if known and (remaining is None or remaining <= 0):
                blocked_until = max(blocked_until, self._block_until(now))
                block_reason = "quota_zero"
            with self._db() as db:
                db.execute(
                    "UPDATE accounts SET daily_used=?,daily_limit=?,daily_remaining=?,reported_used=?,quota_known=?,quota_checked_at=?,"
                    "blocked_until=?,block_reason=?,last_error_code=NULL,last_error=NULL,last_ok_at=? WHERE alias=?",
                    (used, limit, remaining, next_reported, 1 if known else 0, now, blocked_until, block_reason, now, alias),
                )
                return self._get(db, alias)
        if code == 3:
            self._record_error(alias, "signed_out", stderr or "not signed in")
            raise AccountPoolError("signed out")
        if code == 1 and is_quota_error(stderr, code):
            self.mark_quota_hit(alias, stderr)
            raise AccountPoolError("quota rejected")
        self._record_error(alias, "network" if code == 4 else "upstream", stderr or f"exit {code}")
        raise AccountPoolError(redact_error(stderr) or f"profile exit {code}")

    def refresh_many(
        self,
        aliases: Iterable[str] | None = None,
        *,
        ttl: float | None = 300.0,
        force: bool = False,
        include_blocked: bool = False,
        timeout: float = 20.0,
    ) -> list[Account]:
        now = self._now()
        wanted = {self._validate_alias(a) for a in aliases} if aliases else None
        errors: list[tuple[str, str]] = []
        for account in self.list(enabled_only=True):
            if wanted is not None and account.alias not in wanted:
                continue
            if not include_blocked and account.blocked_until > now:
                continue
            expired = bool(account.blocked_until and account.blocked_until <= now)
            fresh = bool(account.quota_checked_at and ttl is not None and (now - account.quota_checked_at) < ttl)
            if not force and fresh and not expired:
                continue
            try:
                self.refresh(account.alias, timeout=timeout)
            except AccountPoolError as exc:
                errors.append((account.alias, str(exc)))
        result = self.list()
        if wanted is not None:
            return [a for a in result if a.alias in wanted]
        return result

    def _record_error(self, alias: str, code: str, detail: Any) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE accounts SET last_error_code=?,last_error=? WHERE alias=?",
                (str(code), redact_error(detail) or None, alias),
            )

    def mark_error(self, alias: str, code: str, detail: Any = "") -> None:
        alias = self._validate_alias(alias)
        self._record_error(alias, code, detail)

    def note_ok(self, alias: str) -> None:
        alias = self._validate_alias(alias)
        now = self._now()
        with self._db() as db:
            db.execute(
                "UPDATE accounts SET last_ok_at=?,last_error_code=NULL,last_error=NULL WHERE alias=?",
                (now, alias),
            )

    def mark_success(self, alias: str) -> Account:
        alias = self._validate_alias(alias)
        now = self._now()
        with self._db() as db:
            account = self._get(db, alias)
            used, remaining = account.daily_used, account.daily_remaining
            blocked_until, block_reason = account.blocked_until, account.block_reason
            if account.quota_known and remaining is not None:
                remaining = max(0, remaining - 1)
                if used is not None:
                    used += 1
                if remaining <= 0:
                    blocked_until = max(blocked_until, self._block_until(now))
                    block_reason = "quota_zero"
            db.execute(
                "UPDATE accounts SET daily_used=?,daily_remaining=?,blocked_until=?,block_reason=?,"
                "last_ok_at=?,last_used_at=?,last_error_code=NULL,last_error=NULL WHERE alias=?",
                (used, remaining, blocked_until, block_reason, now, now, alias),
            )
            return self._get(db, alias)

    def mark_quota_hit(self, alias: str, detail: Any = "") -> Account:
        alias = self._validate_alias(alias)
        now = self._now()
        blocked_until = self._block_until(now)
        text = redact_error(detail) or "quota rejected by upstream"
        with self._db() as db:
            self._get(db, alias)
            db.execute(
                "UPDATE accounts SET blocked_until=?,block_reason='server_limit',last_error_code='quota_exhausted',"
                "last_error=?,last_used_at=? WHERE alias=?",
                (blocked_until, text, now, alias),
            )
            return self._get(db, alias)

    def reset(self, aliases: Iterable[str] | None = None) -> int:
        wanted = [self._validate_alias(a) for a in aliases] if aliases else None
        now = self._now()
        with self._db() as db:
            if wanted:
                count = 0
                for alias in wanted:
                    self._get(db, alias)
                    db.execute(
                        "UPDATE accounts SET blocked_until=0,block_reason=NULL,quota_checked_at=NULL,last_error_code=NULL,last_error=NULL WHERE alias=?",
                        (alias,),
                    )
                    count += 1
                return count
            cursor = db.execute(
                "UPDATE accounts SET blocked_until=0,block_reason=NULL,quota_checked_at=NULL,last_error_code=NULL,last_error=NULL"
            )
            return int(cursor.rowcount)

    def pick(self, *, exclude: Iterable[str] = (), touch: bool = True, allow_unknown: bool = True) -> Account:
        excluded = {self._validate_alias(a) for a in exclude}
        now = self._now()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._expire_blocks(db, now)
                rows = [self._row(r) for r in db.execute("SELECT * FROM accounts WHERE enabled=1").fetchall()]
                candidates = []
                for account in rows:
                    if account.alias in excluded:
                        continue
                    if account.blocked_until > now:
                        continue
                    if account.quota_known and (account.daily_remaining is None or account.daily_remaining <= 0):
                        continue
                    if not allow_unknown and not account.quota_known:
                        continue
                    candidates.append(account)
                if not candidates:
                    db.execute("COMMIT")
                    raise NoAccountsAvailable("no enabled account with remaining quota")
                candidates.sort(key=lambda a: (a.last_used_at is not None, a.last_used_at or 0.0, a.added_at, a.alias))
                chosen = candidates[0]
                if touch:
                    db.execute("UPDATE accounts SET last_used_at=? WHERE alias=?", (now, chosen.alias))
                db.execute("COMMIT")
                return self.get(chosen.alias)
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def pick_any(self, *, exclude: Iterable[str] = (), touch: bool = True) -> Account:
        try:
            return self.pick(exclude=exclude, touch=touch)
        except NoAccountsAvailable:
            pass
        excluded = {self._validate_alias(a) for a in exclude}
        now = self._now()
        with self._db() as db:
            rows = [self._row(r) for r in db.execute("SELECT * FROM accounts WHERE enabled=1").fetchall()]
            candidates = [a for a in rows if a.alias not in excluded]
            if not candidates:
                raise NoAccountsAvailable("no enabled account left to try")
            candidates.sort(key=lambda a: (a.last_used_at is not None, a.last_used_at or 0.0, a.added_at, a.alias))
            chosen = candidates[0]
            if touch:
                db.execute("UPDATE accounts SET last_used_at=? WHERE alias=?", (now, chosen.alias))
            return self.get(chosen.alias)

    def has_available(self, *, exclude: Iterable[str] = ()) -> bool:
        try:
            self.pick(exclude=exclude, touch=False)
            return True
        except NoAccountsAvailable:
            return False

    def summary(self) -> dict[str, Any]:
        now = self._now()
        with self._db() as db:
            self._expire_blocks(db, now)
            rows = [self._row(r) for r in db.execute("SELECT * FROM accounts ORDER BY added_at, alias").fetchall()]
        enabled = [a for a in rows if a.enabled]
        states = [a.state(now) for a in enabled]
        known = [a for a in enabled if a.quota_known]
        usable_known = [a for a in enabled if a.quota_known and a.state(now) == "available"]
        unknown = [a for a in enabled if not a.quota_known]
        total_remaining = sum(max(0, a.daily_remaining or 0) for a in usable_known)
        can_try = sum(1 for a in enabled if a.state(now) == "available")
        return {
            "total": len(rows),
            "enabled": len(enabled),
            "available": sum(1 for s in states if s == "available"),
            "blocked": sum(1 for s in states if s == "blocked"),
            "exhausted": sum(1 for s in states if s == "exhausted"),
            "disabled": sum(1 for a in rows if not a.enabled),
            "quota_known": len(known),
            "unknown_quota": len(unknown),
            "remaining": total_remaining if known else None,
            "limit": sum(a.daily_limit or 0 for a in known) if known else None,
            "used": sum(a.daily_used or 0 for a in known) if known else None,
            "can_try": can_try,
            "signed_out": sum(1 for a in enabled if a.last_error_code == "signed_out"),
            "accounts": [a.public(now) for a in rows],
        }

    def describe(self, now: float | None = None) -> str:
        now = self._now() if now is None else now
        lines = []
        for account in self.list():
            state = account.state(now)
            if account.quota_known:
                quota = f"{account.daily_used if account.daily_used is not None else '?'}/{account.daily_limit if account.daily_limit is not None else '?'} used, {account.daily_remaining} remaining"
            else:
                quota = "quota unknown"
            extra = ""
            if account.blocked_until > now:
                extra = f" blocked until {_iso(account.blocked_until)} ({account.block_reason or 'limit'})"
            elif account.last_error_code:
                extra = f" last error {account.last_error_code}"
            lines.append(f"{account.alias:<12} {state:<10} {quota}{extra}")
        return "\n".join(lines) if lines else "no accounts"


def _make_pool(args: argparse.Namespace) -> AccountPool:
    return AccountPool(args.root, binary=args.binary)


def _cmd_add(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    password = None
    if args.cookies:
        pass
    elif args.password_env:
        password = os.environ.get(args.password_env)
        if password is None:
            raise AccountPoolError(f"environment variable not set: {args.password_env}")
    elif args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        email = args.email or input("Account email: ").strip()
        args.email = email
        password = getpass.getpass("Account password (not stored): ")
    account = pool.add(args.alias, email=args.email, password=password, cookies=args.cookies, domain=args.domain)
    print(json.dumps(account.public(), indent=2, ensure_ascii=False) if args.json else pool.describe())
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    account = pool.import_session(args.alias, args.session_file, config_file=args.config_file)
    print(json.dumps(account.public(), indent=2, ensure_ascii=False) if args.json else pool.describe())
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    if args.json:
        print(json.dumps(pool.summary(), indent=2, ensure_ascii=False))
    else:
        print(pool.describe())
        summary = pool.summary()
        known = f"{summary['remaining']}/{summary['limit']} remaining" if summary["quota_known"] else "quota unknown"
        print(f"\n{summary['enabled']} enabled, {summary['available']} available, {summary['blocked']} blocked, {summary['exhausted']} exhausted; {known}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    accounts = pool.refresh_many(args.aliases or None, force=not args.stale_only, include_blocked=True)
    for account in accounts:
        if account.last_error_code:
            print(f"{account.alias}: {account.last_error_code} - {account.last_error or ''}", file=sys.stderr)
    print(json.dumps(pool.summary(), indent=2, ensure_ascii=False) if args.json else pool.describe())
    return 0 if any(not a.last_error_code or a.block_reason for a in accounts) else 1


def _cmd_reset(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    count = pool.reset(args.aliases or None)
    print(f"reset {count} account(s)")
    return 0


def _cmd_remove(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    pool.remove(args.alias, purge=args.purge)
    print(f"removed {args.alias}" + (" and deleted its session directory" if args.purge else "; session files kept"))
    return 0


def _cmd_pick(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    exclude = [item for item in (args.exclude or "").split(",") if item]
    account = pool.pick_any(exclude=exclude, touch=False) if args.any else pool.pick(exclude=exclude, touch=False)
    if args.json:
        print(json.dumps(account.public(), ensure_ascii=False))
    else:
        print(account.alias)
    return 0


def _cmd_download(args: argparse.Namespace) -> int:
    pool = _make_pool(args)
    directory = str(Path(args.dir).expanduser().resolve())
    Path(directory).mkdir(parents=True, exist_ok=True)
    extra = list(getattr(args, "extra_args", None) or [])
    tried: set[str] = set()
    last_stdout = ""
    last_stderr = ""
    last_code = 1
    while True:
        try:
            account = pool.pick(exclude=tried)
        except NoAccountsAvailable:
            if last_code:
                if last_stdout:
                    sys.stdout.write(last_stdout)
                if last_stderr:
                    sys.stderr.write(last_stderr)
            print("no account with remaining quota; run `probe` after reset or `reset <alias>` to retry an account", file=sys.stderr)
            return 3
        child_args = ["download", args.book_id, "--dir", directory, "--json", "--no-embed", *extra]
        try:
            completed = pool._run_cli(account.data_dir, child_args, args.timeout)
        except subprocess.TimeoutExpired:
            pool.mark_error(account.alias, "timeout", "download timed out")
            print(f"{account.alias}: download timed out; outcome uncertain, not retried automatically", file=sys.stderr)
            return 124
        except OSError as exc:
            print(f"failed to start zlib: {exc}", file=sys.stderr)
            return 127
        last_code, last_stdout, last_stderr = completed.returncode, completed.stdout, completed.stderr
        if completed.returncode == 0:
            pool.mark_success(account.alias)
            if completed.stdout:
                sys.stdout.write(completed.stdout)
            if completed.stderr:
                sys.stderr.write(completed.stderr)
            print(f"[zsw] downloaded with {account.alias}", file=sys.stderr)
            return 0
        if is_quota_error(completed.stderr, completed.returncode):
            pool.mark_quota_hit(account.alias, completed.stderr)
            tried.add(account.alias)
            print(f"[zsw] {account.alias} hit the server limit; switching account", file=sys.stderr)
            continue
        if completed.returncode == 3:
            pool.mark_error(account.alias, "signed_out", completed.stderr)
            tried.add(account.alias)
            print(f"[zsw] {account.alias} is signed out; switching account", file=sys.stderr)
            continue
        if completed.stdout:
            sys.stdout.write(completed.stdout)
        if completed.stderr:
            sys.stderr.write(completed.stderr)
        pool.mark_error(account.alias, "network" if completed.returncode == 4 else "upstream", completed.stderr)
        return completed.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zlib_accounts.py", description="Quota-aware multi-account switcher for the zlib CLI")
    parser.add_argument("--root", default=None, help="pool directory (default: data/zlib-accounts or $SWARMHOLLER_ZLIB_ACCOUNTS)")
    parser.add_argument("--binary", default=None, help="zlib executable (default: $SWARMHOLLER_ZLIB_BIN, PATH, WinGet link)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="log in an account and store its isolated session")
    p.add_argument("alias")
    p.add_argument("--email")
    p.add_argument("--password-env", metavar="VAR", help="read the password from an environment variable")
    p.add_argument("--password-stdin", action="store_true", help="read one password line from stdin")
    p.add_argument("--cookies", help="import a Netscape cookie file instead of password login")
    p.add_argument("--domain", help="login domain (otherwise $ZLIB_DOMAIN / CLI default)")
    p.set_defaults(func=_cmd_add)

    p = sub.add_parser("import", help="copy an existing zlib session.json into a new account slot")
    p.add_argument("alias")
    p.add_argument("--session-file", required=True)
    p.add_argument("--config-file")
    p.set_defaults(func=_cmd_import)

    p = sub.add_parser("list", help="show account states and aggregate quota")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("probe", help="refresh quota with `zlib profile --json`")
    p.add_argument("aliases", nargs="*")
    p.add_argument("--stale-only", action="store_true", help="skip accounts checked within the profile TTL")
    p.set_defaults(func=_cmd_probe)

    p = sub.add_parser("reset", help="clear blocks/errors so accounts are retried")
    p.add_argument("aliases", nargs="*")
    p.set_defaults(func=_cmd_reset)

    p = sub.add_parser("remove", help="remove an account from the pool")
    p.add_argument("alias")
    p.add_argument("--purge", action="store_true", help="also delete the account's CLI session directory")
    p.set_defaults(func=_cmd_remove)

    p = sub.add_parser("pick", help="show the account the next download would use")
    p.add_argument("--exclude", default="", help="comma-separated aliases to skip")
    p.add_argument("--any", action="store_true", help="fall back to blocked/exhausted accounts, as search does")
    p.set_defaults(func=_cmd_pick)

    p = sub.add_parser("download", help="download a book, rotating accounts if the server reports a quota limit")
    p.add_argument("book_id")
    p.add_argument("--dir", default=".", help="destination directory")
    p.add_argument("--timeout", type=float, default=20 * 60, help="seconds per account attempt")
    p.set_defaults(func=_cmd_download)
    return parser


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    extra: list[str] = []
    if "--" in raw:
        split = raw.index("--")
        raw, extra = raw[:split], raw[split + 1 :]
    parser = build_parser()
    args = parser.parse_args(raw)
    args.extra_args = extra
    try:
        return int(args.func(args) or 0)
    except AccountPoolError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("cancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
