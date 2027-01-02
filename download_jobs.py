from __future__ import annotations

import hashlib
import itertools
import json
import logging
import math
import queue
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import traceback
import uuid
from contextlib import closing, contextmanager, suppress
from pathlib import Path

import federation
import ebook_convert
import fsutil
import instance_lock
import job_progress
import library_files
import open_papers
import retrieval
import scimag
import scimag_fetch
from releases import cached_manifest
from sg_tunnel import TransferStalled, TunnelUnavailable, WorkerError

ACTIVE = ("queued", "resolving", "downloading", "verifying", "converting")
LOG = logging.getLogger(__name__)
MAX_ACTIVE_PER_CLIENT = 10
WORKERS = 4
CONVERSIONS = threading.BoundedSemaphore(2)
MAX_ACTIVE_TOTAL = 100
LIVE_SLOT_WAIT_SECONDS = 60
DATABASE_WAIT_SECONDS = 60
DATABASE_RETRY_SECONDS = 1
DATABASE_BLOCKED = (
    sqlite3.SQLITE_BUSY,
    sqlite3.SQLITE_LOCKED,
    sqlite3.SQLITE_IOERR,
    sqlite3.SQLITE_CANTOPEN,
)
ORPHAN_PATTERNS = (
    re.compile(r"^[0-9a-f]{32}\.[a-z0-9.]{1,8}$"),
    re.compile(r"^[a-z0-9._-]{1,125}-[0-9a-f]{12}\.pdf$"),
)

SQLITE_INT_MAX = 2**63 - 1
MAX_ETA_SECONDS = 30 * 24 * 60 * 60
ETA_WARMUP_SECONDS = 3.0
SPEED_SMOOTHING_SECONDS = 6.0
STALL_TIMEOUT_SECONDS = 5.0
DEFAULT_RETENTION_SECONDS = 24 * 60 * 60
DEFAULT_SWEEP_INTERVAL = 60.0
TERMINAL_STATUSES = ("ready", "failed", "expired")


class JobCancelled(Exception):
    pass


class JobLimitExceeded(ValueError):
    pass


def _retention_label(seconds):
    hours = seconds / 3600.0
    if hours >= 1 and abs(hours - round(hours)) < 1e-9:
        count = int(round(hours))
        return f"{count} hour" + ("" if count == 1 else "s")
    minutes = seconds / 60.0
    if minutes >= 1 and abs(minutes - round(minutes)) < 1e-9:
        count = int(round(minutes))
        return f"{count} minute" + ("" if count == 1 else "s")
    return f"{seconds:g} second" + ("" if seconds == 1 else "s")


def _finite_float(value, default=None):
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _bounded_int(value, default=0):
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(0, min(number, SQLITE_INT_MAX))


def _clear_transfer_speed(state):
    state["speed"] = 0.0
    state["last_time"] = 0.0
    state["last_bytes"] = 0
    state["speed_started_at"] = 0.0
    state["speed_start_bytes"] = 0
    state["speed_max_bytes"] = 0
    state["speed_last_progress"] = 0.0
    state["speed_stalled"] = False


def _update_transfer_speed(state, now, done, total):
    done = max(0, done)
    bounded = min(done, total) if total > 0 else done
    speed = max(0.0, float(state.get("speed") or 0.0))
    started = float(state.get("speed_started_at") or 0.0)
    start_bytes = int(state.get("speed_start_bytes") or 0)
    max_bytes = int(state.get("speed_max_bytes") or 0)
    last_time = float(state.get("last_time") or 0.0)
    last_bytes = int(state.get("last_bytes") or 0)
    last_progress = float(state.get("speed_last_progress") or 0.0)
    stalled = bool(state.get("speed_stalled"))

    if not started:
        started = now
        start_bytes = done
        max_bytes = done
        last_time = now
        last_bytes = done
        last_progress = now

    if done > max_bytes:
        if stalled:
            start_bytes = max_bytes
            started = now
            last_time = now
            last_bytes = max_bytes
            speed = 0.0
            stalled = False
        max_bytes = done
        last_progress = now
    elif (
        not stalled
        and started
        and now - last_progress >= STALL_TIMEOUT_SECONDS
        and (total <= 0 or bounded < total)
    ):
        stalled = True
        speed = 0.0

    if not stalled and started:
        elapsed = now - started
        dt = now - last_time
        if dt >= 0.2:
            instant = max(0, done - last_bytes) / dt
            if elapsed < ETA_WARMUP_SECONDS:
                speed = max(0.0, done - start_bytes) / elapsed
            elif speed <= 0:
                speed = max(0.0, done - start_bytes) / elapsed
            else:
                alpha = 1.0 - math.exp(-dt / SPEED_SMOOTHING_SECONDS)
                speed += alpha * (instant - speed)
            last_time = now
            last_bytes = done
    else:
        speed = 0.0

    eta = None
    elapsed = now - started if started else 0.0
    if (
        not stalled
        and total > 0
        and bounded < total
        and started
        and elapsed >= ETA_WARMUP_SECONDS
        and speed > 0
    ):
        estimate = (total - bounded) / speed
        if math.isfinite(estimate) and estimate <= MAX_ETA_SECONDS:
            eta = max(1, math.ceil(estimate))

    state["speed"] = speed
    state["last_time"] = last_time
    state["last_bytes"] = last_bytes
    state["speed_started_at"] = started
    state["speed_start_bytes"] = start_bytes
    state["speed_max_bytes"] = max_bytes
    state["speed_last_progress"] = last_progress
    state["speed_stalled"] = stalled
    return speed, eta


def _normalize_field(column, value):
    if column in ("bytes_downloaded", "bytes_total"):
        return _bounded_int(value)
    if column == "intermediate_bytes":
        return _bounded_int(value)
    if column == "eta_seconds":
        if value is None:
            return None
        try:
            seconds = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return seconds if 0 <= seconds <= MAX_ETA_SECONDS else None
    if column == "progress":
        number = _finite_float(value)
        return None if number is None else max(0.0, min(100.0, number))
    if column == "speed_bps":
        number = _finite_float(value, 0.0)
        return max(0.0, number)
    if column in (
        "started_at",
        "finished_at",
        "updated_at",
        "last_downloaded_at",
        "expires_at",
        "intermediate_cleaned_at",
        "resolve_seconds",
        "transfer_seconds",
        "postprocess_seconds",
    ):
        return _finite_float(value)
    if column == "delivery_count":
        return _bounded_int(value)
    if column in {
        "status",
        "message",
        "error",
        "local_path",
        "source_path",
        "filename",
        "fail_stage",
        "progress",
        "speed_bps",
        "eta_seconds",
        "bytes_downloaded",
        "bytes_total",
        "started_at",
        "finished_at",
        "updated_at",
        "last_downloaded_at",
        "expires_at",
        "delivery_count",
        "intermediate_bytes",
        "intermediate_cleaned_at",
        "resolve_seconds",
        "transfer_seconds",
        "postprocess_seconds",
        "fail_stage",
    }:
        return None if value is None else str(value)
    raise ValueError(f"Unknown job field: {column}")


class JobManager:
    def __init__(
        self,
        search,
        downloads_dir,
        db_path,
        *,
        timeout=600,
        workers=WORKERS,
        retention_seconds=DEFAULT_RETENTION_SECONDS,
        cleanup_interval=DEFAULT_SWEEP_INTERVAL,
        live=None,
        manycopies=None,
        proquest=None,
        library=None,
    ):
        self.search = search
        self.library = library
        self.downloads = Path(downloads_dir).resolve()
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout = int(timeout)
        self.retention_seconds = max(0.0, float(retention_seconds))
        self.cleanup_interval = max(0.01, float(cleanup_interval))
        self.live = live
        self.manycopies = manycopies
        self.proquest = proquest
        self._live_slot_jobs = set()
        self._lock = threading.RLock()
        self._stopping = threading.Event()
        self._queue = queue.Queue()
        self._serving = {}
        self._cancelled = set()
        self._local = threading.local()
        self._connections = []
        self._connections_lock = threading.Lock()
        self._instance_lock = instance_lock.acquire(str(self.db_path) + ".lock")
        try:
            self._connect_at_start()
            self._init_db()
        except BaseException:
            instance_lock.release(self._instance_lock)
            self._instance_lock = None
            raise
        if self.retention_seconds > 0:
            self._sweep_expired()
            self._sweep_orphan_files()
        self._cleaner = None
        if self.retention_seconds > 0:
            self._cleaner = threading.Thread(
                target=self._cleaner_loop, name="swarmholler-cleaner", daemon=True
            )
            self._cleaner.start()
        self._workers = [
            threading.Thread(
                target=self._worker, name=f"swarmholler-download-{i}", daemon=True
            )
            for i in range(max(1, int(workers)))
        ]
        for worker in self._workers:
            worker.start()
        self._live_queue = queue.Queue() if live is not None else None
        self._live_worker = None
        if self._live_queue is not None:
            self._live_worker = threading.Thread(
                target=self._worker, args=(self._live_queue,),
                name="swarmholler-live-0", daemon=True,
            )
            self._live_worker.start()
        self._requeue_pending()

    def _connect(self):
        cached = getattr(self._local, "db", None)
        if cached is not None:
            return cached
        db = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=15000")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
        except BaseException:
            db.close()
            raise
        self._local.db = db
        with self._connections_lock:
            self._connections.append(db)
        return db

    def _connect_at_start(self):
        deadline = time.monotonic() + DATABASE_WAIT_SECONDS
        told = False
        while True:
            try:
                return self._connect()
            except sqlite3.OperationalError as error:
                code = getattr(error, "sqlite_errorcode", 0)
                if code & 0xFF not in DATABASE_BLOCKED or time.monotonic() >= deadline:
                    raise
                if not told:
                    LOG.warning(
                        "the jobs database is blocked (%s); trying again for %s seconds",
                        error.sqlite_errorname, DATABASE_WAIT_SECONDS,
                    )
                    told = True
            time.sleep(DATABASE_RETRY_SECONDS)

    @contextmanager
    def _db(self):
        yield self._connect()

    def _init_db(self):
        with self._lock, self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    dedupe_key TEXT NOT NULL,
                    client_id TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL,
                    params TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    progress REAL,
                    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
                    bytes_total INTEGER NOT NULL DEFAULT 0,
                    speed_bps REAL NOT NULL DEFAULT 0,
                    eta_seconds INTEGER,
                    message TEXT NOT NULL DEFAULT '',
                    error TEXT,
                    local_path TEXT,
                    source_path TEXT,
                    filename TEXT,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    last_downloaded_at REAL,
                    expires_at REAL,
                    delivery_count INTEGER NOT NULL DEFAULT 0,
                    intermediate_bytes INTEGER NOT NULL DEFAULT 0,
                    intermediate_cleaned_at REAL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS jobs_dedupe ON jobs(dedupe_key, status);
                CREATE INDEX IF NOT EXISTS jobs_client ON jobs(client_id, updated_at);
                CREATE TABLE IF NOT EXISTS job_clients (
                    job_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    added_at REAL NOT NULL,
                    PRIMARY KEY (job_id, client_id)
                );
                CREATE INDEX IF NOT EXISTS job_clients_client
                    ON job_clients(client_id, job_id);
                """
            )
            columns = {
                row["name"] for row in db.execute("PRAGMA table_info(jobs)").fetchall()
            }
            for name, definition in (
                ("source_path", "TEXT"),
                ("last_downloaded_at", "REAL"),
                ("expires_at", "REAL"),
                ("delivery_count", "INTEGER NOT NULL DEFAULT 0"),
                ("intermediate_bytes", "INTEGER NOT NULL DEFAULT 0"),
                ("intermediate_cleaned_at", "REAL"),
                ("resolve_seconds", "REAL"),
                ("transfer_seconds", "REAL"),
                ("postprocess_seconds", "REAL"),
                ("fail_stage", "TEXT"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
            db.execute(
                "CREATE INDEX IF NOT EXISTS jobs_expiry ON jobs(status, expires_at)"
            )
            db.execute(
                """INSERT OR IGNORE INTO job_clients(job_id, client_id, added_at)
                   SELECT id, client_id, COALESCE(started_at, created_at, updated_at)
                   FROM jobs WHERE client_id IS NOT NULL AND client_id != ''"""
            )
            now = time.time()
            failed_active = db.execute(
                """
                UPDATE jobs SET status='failed',
                    error=CASE WHEN mode='zlive'
                        THEN 'Outcome uncertain — not retried automatically'
                        ELSE 'The server restarted before this download finished.' END,
                    message='Interrupted by restart', speed_bps=0, eta_seconds=NULL,
                    finished_at=?, updated_at=?
                WHERE status IN
                    ('queued','resolving','downloading','verifying','converting')
                  AND started_at IS NOT NULL
                """,
                (now, now),
            ).rowcount
            invalid_alternates = db.execute(
                """
                SELECT id, local_path FROM jobs
                WHERE mode='scimag' AND status='ready' AND (
                    local_path IS NULL OR lower(local_path) NOT LIKE '%.pdf' OR
                    (filename IS NOT NULL AND lower(filename) NOT LIKE '%.pdf')
                )
                """
            ).fetchall()
            for invalid in invalid_alternates:
                stale = self._validated_path(invalid["local_path"])
                if stale is not None:
                    try:
                        stale.unlink(missing_ok=True)
                    except OSError:
                        pass
                db.execute(
                    """
                    UPDATE jobs SET status='failed', local_path=NULL, source_path=NULL,
                        filename=NULL, error=?, message='Needs re-download', speed_bps=0,
                        eta_seconds=NULL, updated_at=? WHERE id=?
                    """,
                    (
                        "The alternate copy was a source archive, not a PDF. "
                        "Request it again to extract the matched paper on this PC.",
                        now,
                        invalid["id"],
                    ),
                )
            db.execute(
                """
                UPDATE jobs SET status='failed',
                    error='This older download is a LIT/legacy ebook that iPhone cannot open. Request the book again to receive the EPUB version.',
                    message='Needs EPUB conversion', speed_bps=0, eta_seconds=NULL,
                    finished_at=?, updated_at=?
                WHERE status='ready' AND (
                    lower(local_path) LIKE '%.lit' OR
                    lower(local_path) LIKE '%.mobi' OR
                    lower(local_path) LIKE '%.azw' OR
                    lower(local_path) LIKE '%.azw3' OR
                    lower(local_path) LIKE '%.fb2' OR
                    lower(local_path) LIKE '%.fb2.zip'
                )
                """,
                (now, now),
            )
            if self.retention_seconds > 0:
                db.execute(
                    """
                    UPDATE jobs SET expires_at = COALESCE(finished_at, updated_at, created_at) + ?
                    WHERE status='ready' AND expires_at IS NULL
                    """,
                    (self.retention_seconds,),
                )
            db.commit()
            if failed_active:
                LOG.warning(
                    "marked %d interrupted job(s) failed during startup reconciliation",
                    failed_active,
                )
        _, failed_staging = self._sweep_stale_staging()
        if not failed_staging:
            with self._lock, self._db() as db:
                db.execute(
                    """
                    UPDATE jobs SET intermediate_cleaned_at=?
                    WHERE mode='scimag' AND status!='ready'
                      AND intermediate_bytes>0 AND intermediate_cleaned_at IS NULL
                    """,
                    (time.time(),),
                )
                db.commit()

    def _update(self, job_id, **fields):
        if not fields:
            return
        allowed = {
            "status",
            "progress",
            "bytes_downloaded",
            "bytes_total",
            "speed_bps",
            "eta_seconds",
            "message",
            "error",
            "local_path",
            "source_path",
            "filename",
            "started_at",
            "finished_at",
            "last_downloaded_at",
            "expires_at",
            "delivery_count",
            "intermediate_bytes",
            "intermediate_cleaned_at",
            "resolve_seconds",
            "transfer_seconds",
            "postprocess_seconds",
            "fail_stage",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unknown job fields: {unknown}")
        fields["updated_at"] = time.time()
        fields = {
            column: _normalize_field(column, value)
            for column, value in fields.items()
        }
        assignments = ", ".join(f"{column}=?" for column in fields)
        with self._lock, self._db() as db:
            db.execute(
                f"UPDATE jobs SET {assignments} WHERE id=?",
                (*fields.values(), job_id),
            )
            db.commit()

    def _row(self, job_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def _validated_path(self, local_path):
        if not local_path:
            return None
        raw = Path(local_path)
        try:
            if raw.is_symlink():
                return None
            path = raw.resolve(strict=True)
            path.relative_to(self.downloads)
            if not path.is_file():
                return None
            return path
        except (OSError, ValueError):
            return None

    def _delivery_path(self, row):
        path = self._validated_path(row.get("local_path"))
        if path is None:
            return None
        if row.get("mode") == "scimag" and path.suffix.lower() != ".pdf":
            return None
        return path

    def _intermediate_path(self, raw):
        if not raw:
            return None
        candidate = Path(raw)
        try:
            if candidate.is_symlink():
                return None
            resolved = candidate.resolve(strict=False)
            resolved.relative_to(self.downloads)
            if resolved == self.downloads:
                return None
            return resolved
        except (OSError, ValueError):
            return None

    def _sweep_stale_staging(self):
        try:
            entries = list(self.downloads.iterdir())
        except OSError:
            return 0, ["downloads directory unreadable"]
        removed = 0
        failed = []
        for entry in entries:
            if not entry.name.startswith(".swarmholler-"):
                continue
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                fsutil.remove_with_retry(entry, total_seconds=5.0)
                removed += 1
            except OSError as exc:
                LOG.warning("staging: could not remove %s: %s", entry.name, exc)
                failed.append(entry.name)
        return removed, failed

    def _sweep_orphan_files(self, now=None):
        if self.retention_seconds <= 0:
            return 0
        now = time.time() if now is None else float(now)
        cutoff = now - self.retention_seconds
        active = ("queued", "resolving", "downloading", "verifying", "converting", "ready")
        marks = ",".join("?" for _ in active)
        refs = set()
        with self._db() as db:
            rows = db.execute(
                f"SELECT local_path, source_path FROM jobs WHERE status IN ({marks})",
                active,
            ).fetchall()
        for row in rows:
            for key in ("local_path", "source_path"):
                normalized = self._intermediate_path(row[key])
                if normalized is not None:
                    refs.add(str(normalized))
        try:
            entries = list(self.downloads.iterdir())
        except OSError:
            return 0
        removed = 0
        for entry in entries:
            if entry.is_symlink() or not entry.is_file():
                continue
            if not any(pattern.fullmatch(entry.name.lower()) for pattern in ORPHAN_PATTERNS):
                continue
            try:
                normalized = str(entry.resolve(strict=True))
                if normalized in refs or entry.stat().st_mtime > cutoff:
                    continue
                entry.unlink()
                removed += 1
                LOG.info("removed orphaned deliverable %s", entry.name)
            except OSError as exc:
                LOG.warning("could not sweep orphan %s: %s", entry.name, exc)
        return removed

    def _note_intermediate(self, job_id, target, path, size):
        staged = self._intermediate_path(path)
        if staged is None:
            return
        entry = {"path": str(staged), "bytes": _bounded_int(size)}
        target.setdefault("intermediates", []).append(entry)
        self._update(job_id, intermediate_bytes=entry["bytes"])

    def _cleanup_intermediates(self, job_id, intermediates):
        if not intermediates:
            return
        total = 0
        failures = []
        for item in intermediates:
            staged = self._intermediate_path(item.get("path"))
            total += _bounded_int(item.get("bytes"))
            if staged is None:
                continue
            if staged.exists() or staged.is_symlink():
                try:
                    fsutil.remove_with_retry(staged, total_seconds=30.0)
                except OSError as exc:
                    failures.append(f"{staged.name}: {exc}")
                    continue
            try:
                staged.parent.rmdir()
            except OSError:
                pass
            if staged.exists():
                failures.append(f"{staged.name}: still present")
        fields = {"intermediate_bytes": total}
        if not failures:
            fields["intermediate_cleaned_at"] = time.time()
        self._update(job_id, **fields)
        if failures:
            raise OSError(
                "Could not remove the large source archive immediately: "
                + "; ".join(failures)
            )

    def _public(self, row):
        path = self._delivery_path(row)
        available = row["status"] == "ready" and path is not None
        return {
            "id": row["id"],
            "mode": row["mode"],
            "result": row["dedupe_key"],
            "title": row["title"],
            "status": row["status"],
            "progress": row["progress"],
            "bytes_downloaded": row["bytes_downloaded"],
            "bytes_total": row["bytes_total"],
            "speed_bps": row["speed_bps"],
            "eta_seconds": row["eta_seconds"],
            "message": row["message"],
            "error": row["error"],
            "filename": row["filename"] if available else None,
            "file_url": f"/api/jobs/{row['id']}/file" if available else None,
            "available": available,
            "expires_at": row.get("expires_at"),
            "last_downloaded_at": row.get("last_downloaded_at"),
            "delivery_count": row.get("delivery_count") or 0,
            "intermediate_bytes": row.get("intermediate_bytes") or 0,
            "intermediate_cleared": row.get("intermediate_cleaned_at") is not None,
            "intermediate_cleaned_at": row.get("intermediate_cleaned_at"),
            "resolve_seconds": row.get("resolve_seconds"),
            "transfer_seconds": row.get("transfer_seconds"),
            "postprocess_seconds": row.get("postprocess_seconds"),
            "fail_stage": row.get("fail_stage"),
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "updated_at": row["updated_at"],
        }

    def list_jobs(self, client_id="", limit=25, since=None):
        limit = max(1, min(100, int(limit)))
        if not client_id:
            return []
        sql = """SELECT jobs.* FROM jobs
                 JOIN job_clients ON job_clients.job_id=jobs.id
                 WHERE job_clients.client_id=?"""
        params = [client_id]
        if since is not None:
            sql += " AND jobs.updated_at > ?"
            params.append(float(since))
        sql += """ ORDER BY CASE WHEN jobs.status IN
                      ('queued','resolving','downloading','verifying','converting')
                      THEN 0 ELSE 1 END, jobs.updated_at DESC LIMIT ?"""
        params.append(limit)
        with self._db() as db:
            rows = db.execute(sql, params).fetchall()
        return [self._public(dict(row)) for row in rows]

    def list_all(self, limit=100):
        limit = max(1, min(500, int(limit)))
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._public(dict(row)) for row in rows]

    def clear_jobs(self, client_id="", ids=None):
        client = self._client_id(client_id)
        if not client:
            raise ValueError("A client identifier is required")
        wanted = None
        if ids is not None:
            wanted = []
            for value in ids:
                if not re.fullmatch(r"[0-9a-f]{32}", str(value)):
                    raise ValueError("Invalid job identifier")
                wanted.append(str(value))
            wanted = set(wanted)
        removed_files = 0
        with self._lock, self._db() as db:
            params = [client]
            sql = """SELECT jobs.* FROM jobs
                     JOIN job_clients ON job_clients.job_id=jobs.id
                     WHERE job_clients.client_id=?
                       AND jobs.status IN ('ready','failed','expired')"""
            if wanted is not None:
                if not wanted:
                    rows = []
                else:
                    marks = ",".join("?" for _ in wanted)
                    sql += f" AND jobs.id IN ({marks})"
                    params.extend(sorted(wanted))
                    rows = [dict(row) for row in db.execute(sql, params).fetchall()]
            else:
                rows = [dict(row) for row in db.execute(sql, params).fetchall()]
            rows.sort(key=lambda row: row.get("updated_at") or 0, reverse=True)
            clearable = [
                row
                for row in rows
                if not (row["status"] == "ready" and self._serving.get(row["id"]))
            ]
            orphaned = []
            cleared = 0
            for row in clearable:
                db.execute(
                    "DELETE FROM job_clients WHERE job_id=? AND client_id=?",
                    (row["id"], client),
                )
                cleared += 1
                other = db.execute(
                    "SELECT count(*) FROM job_clients WHERE job_id=?",
                    (row["id"],),
                ).fetchone()[0]
                if not other:
                    db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
                    if row["status"] == "ready":
                        orphaned.append(row)
            db.commit()
            for row in orphaned:
                for key in ("local_path", "source_path"):
                    path = self._validated_path(row.get(key))
                    if path is None:
                        continue
                    in_use = db.execute(
                        """
                        SELECT 1 FROM jobs
                        WHERE id != ? AND status IN
                            ('queued','resolving','downloading','verifying','converting','ready')
                          AND (local_path=? OR source_path=?)
                        LIMIT 1
                        """,
                        (row["id"], str(path), str(path)),
                    ).fetchone()
                    if in_use is not None:
                        continue
                    try:
                        path.unlink()
                        removed_files += 1
                    except OSError:
                        pass
            remaining = db.execute(
                """SELECT COUNT(*) FROM jobs
                   JOIN job_clients ON job_clients.job_id=jobs.id
                   WHERE job_clients.client_id=?""",
                (client,),
            ).fetchone()[0]
        return {
            "cleared": cleared,
            "remaining": int(remaining),
            "files_removed": removed_files,
        }

    def get_job(self, job_id):
        row = self._row(job_id)
        return self._public(row) if row else None

    def file_for_job(self, job_id):
        row = self._row(job_id)
        if not row or row["status"] != "ready":
            return None, None
        path = self._delivery_path(row)
        if path is None:
            return None, None
        return self._public(row), path

    def acquire_file(self, job_id):
        with self._lock:
            row = self._row(job_id)
            if not row or row["status"] != "ready":
                return None, None
            path = self._delivery_path(row)
            if path is None:
                return None, None
            self._serving[job_id] = self._serving.get(job_id, 0) + 1
            return self._public(row), path

    def release_file(self, job_id, completed=False):
        with self._lock:
            remaining = self._serving.get(job_id, 0) - 1
            if remaining > 0:
                self._serving[job_id] = remaining
            else:
                self._serving.pop(job_id, None)
            if not completed or self.retention_seconds <= 0:
                return
            row = self._row(job_id)
            if not row or row["status"] != "ready":
                return
            now = time.time()
            self._update(
                job_id,
                last_downloaded_at=now,
                expires_at=now + self.retention_seconds,
                delivery_count=(row.get("delivery_count") or 0) + 1,
            )

    @staticmethod
    def _client_id(value):
        value = str(value or "").strip()
        if not value:
            return ""
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value):
            raise ValueError("Invalid client identifier")
        return value

    @staticmethod
    def _normalize_request(args):
        if not isinstance(args, dict):
            raise ValueError("Expected a JSON object")
        mode = args.get("mode")
        title = str(args.get("title") or "").strip()[:300]
        if mode == "open":
            doi = open_papers.normalize(str(args.get("doi") or ""))
            params = {"mode": "open", "doi": doi}
            return mode, params, title or doi, f"open:{doi}"
        if mode == "scimag":
            doi = open_papers.normalize(str(args.get("doi") or ""))
            digest = str(args.get("md5") or "").strip().lower()
            if not re.fullmatch(r"[0-9a-f]{32}", digest):
                raise ValueError("Invalid catalog MD5")
            params = {"mode": "scimag", "doi": doi, "md5": digest}
            return mode, params, title or doi, f"scimag:{doi}:{digest}"
        if mode == "zlive":
            import zlib_live
            book_id = zlib_live.validate_book_id(args.get("id"))
            title = str(args.get("title") or "").strip()[:300]
            params = {"mode": "zlive", "id": book_id, "confirm": bool(args.get("confirm"))}
            return mode, params, title or book_id, f"zlive:{book_id}"
        if mode == "manycopies":
            import manycopies_live
            kind, key = manycopies_live.validate_key(args.get("kind"), args.get("key"))
            if kind == "pg":
                raise manycopies_live.ManyCopiesError("unsupported_format")
            title = str(args.get("title") or "").strip()[:300]
            params = {"mode": "manycopies", "kind": kind, "key": key, "confirm": bool(args.get("confirm"))}
            return mode, params, title or key, f"manycopies:{kind}:{key}"
        if mode == "proquest":
            import proquest_live
            doc_id = proquest_live.validate_doc_id(args.get("id") or args.get("doc_id"))
            title = str(args.get("title") or "").strip()[:300]
            params = {"mode": "proquest", "id": doc_id, "confirm": bool(args.get("confirm"))}
            return mode, params, title or doc_id, f"proquest:{doc_id}"
        if mode == "file":
            digest = str(args.get("md5") or "").strip().lower()
            if not re.fullmatch(r"[0-9a-f]{32}", digest):
                raise ValueError("Invalid catalog MD5")
            source_id = str(args.get("id") or args.get("source_id") or "").strip()
            if not source_id or len(source_id) > 256:
                raise ValueError("A catalog source ID is required")
            params = {"mode": "file", "md5": digest, "id": source_id}
            params["authors"] = str(args.get("authors") or "").strip()[:300]
            return mode, params, title or digest, f"file:{digest}:{source_id}"
        raise ValueError("Unknown retrieval method")

    def submit(self, args, client_id=""):
        mode, params, title, dedupe_key = self._normalize_request(args)
        if mode == "zlive" and self.live is not None:
            try:
                cached = self.live.cache.get_book(params["id"])
            except Exception:
                cached = None
            if cached and cached.get("title"):
                author = ", ".join((cached.get("authors") or [])[:2])
                title = (cached["title"] + (f" — {author}" if author else ""))[:300]
        if mode == "manycopies" and self.manycopies is not None:
            try:
                cached = self.manycopies.cache.get_row(params["kind"], params["key"])
            except Exception:
                cached = None
            if cached and cached.get("title"):
                author = cached.get("author") or ""
                title = (cached["title"] + (f" — {author}" if author else ""))[:300]
        if mode == "proquest" and self.proquest is not None:
            try:
                cached = self.proquest.cache.get_book(params["id"])
            except Exception:
                cached = None
            if cached and cached.get("title"):
                author = cached.get("author") or ""
                title = (cached["title"] + (f" — {author}" if author else ""))[:300]
        client = self._client_id(client_id)
        if mode in ("zlive", "manycopies", "proquest"):
            params["client"] = client
        now = time.time()
        with self._lock:
            with self._db() as db:
                rows = db.execute(
                    """
                    SELECT * FROM jobs WHERE dedupe_key=? AND status IN
                    ('ready','queued','resolving','downloading','verifying','converting')
                    ORDER BY CASE WHEN status='ready' THEN 1 ELSE 0 END,
                             created_at DESC
                    """,
                    (dedupe_key,),
                ).fetchall()
                for row in rows:
                    row = dict(row)
                    if row["status"] != "ready" or self._delivery_path(row):
                        if client:
                            db.execute(
                                "INSERT OR IGNORE INTO job_clients(job_id, client_id, added_at) VALUES (?,?,?)",
                                (row["id"], client, now),
                            )
                            db.commit()
                        return self._public(row)
                active_ph = ",".join("?" for _ in ACTIVE)
                client_active = db.execute(
                    f"SELECT count(*) FROM jobs WHERE client_id=? AND status IN ({active_ph})",
                    (client, *ACTIVE),
                ).fetchone()[0]
                total_active = db.execute(
                    f"SELECT count(*) FROM jobs WHERE status IN ({active_ph})",
                    ACTIVE,
                ).fetchone()[0]
                if client_active >= MAX_ACTIVE_PER_CLIENT:
                    raise JobLimitExceeded(
                        "This device already has the maximum number of active jobs."
                    )
                if total_active >= MAX_ACTIVE_TOTAL:
                    raise JobLimitExceeded(
                        "The download queue is full. Try again after some jobs finish."
                    )
                job_id = uuid.uuid4().hex
                db.execute(
                    """
                    INSERT INTO jobs (
                        id, dedupe_key, client_id, mode, params, title, status,
                        progress, bytes_downloaded, bytes_total, speed_bps,
                        eta_seconds, message, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, 0, 0, 0, NULL, ?, ?, ?)
                    """,
                    (
                        job_id,
                        dedupe_key,
                        client,
                        mode,
                        json.dumps(params, ensure_ascii=False),
                        title,
                        "Waiting for the live source" if mode in ("zlive", "proquest") else "Waiting for a download slot",
                        now,
                        now,
                    ),
                )
                if client:
                    db.execute(
                        "INSERT OR IGNORE INTO job_clients(job_id, client_id, added_at) VALUES (?,?,?)",
                        (job_id, client, now),
                    )
                db.commit()
                row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        (self._queue if self._held(params) else self._queue_for(mode)).put(job_id)
        return self._public(dict(row))

    def _held(self, params):
        if params["mode"] == "zlive":
            return self.live.held(params["id"]) if self.live is not None else None
        if params["mode"] == "manycopies":
            return self.manycopies.held(params["kind"], params["key"]) if self.manycopies is not None else None
        if params["mode"] == "proquest":
            return None
        if self.library is None:
            return None
        if params["mode"] == "open":
            return self.library.find(found=f"doi:{params['doi']}")
        return self.library.find(found=f"md5:{params['md5']}", md5s=[params["md5"]])

    def _take_from_library(self, held, target):
        name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", target["title"])[:150].strip(" .") or held.sha256[:12]
        stage = self.downloads / f".swarmholler-held-{target['job_id']}"
        stage.mkdir()
        try:
            library_files.copy_whole(held, stage / "file")
            for published in (self.downloads / f"{name}.{held.extension}", self.downloads / f"{name} [{held.sha256[:12]}].{held.extension}"):
                with suppress(FileExistsError):
                    fsutil.publish(stage / "file", published)
                    break
        finally:
            fsutil.remove_with_retry(stage, total_seconds=5.0)
        target["held"] = held
        target["path"] = published
        return published

    def _queue_for(self, mode):
        if mode in ("zlive", "proquest") and self._live_queue is not None:
            return self._live_queue
        return self._queue

    def live_pending(self, client_id=""):
        client = str(client_id or "").strip()
        with self._db() as db:
            if client:
                return db.execute(
                    "SELECT count(*) FROM jobs WHERE mode='zlive' AND status='queued' AND client_id=?",
                    (client,),
                ).fetchone()[0]
            return db.execute(
                "SELECT count(*) FROM jobs WHERE mode='zlive' AND status='queued'"
            ).fetchone()[0]

    def cancel(self, job_id, client_id):
        client = self._client_id(client_id)
        if not client:
            raise ValueError("A client identifier is required")
        with self._lock:
            row = self._row(job_id)
            if row is None:
                return None
            with self._db() as db:
                owned = db.execute(
                    "SELECT 1 FROM job_clients WHERE job_id=? AND client_id=?",
                    (job_id, client),
                ).fetchone()
            if owned is None:
                raise PermissionError("This job belongs to another client")
            if row["status"] == "queued":
                self._cancelled.add(job_id)
                self._fail(job_id, "Cancelled", fail_stage="queued")
                self._cancelled.discard(job_id)
                return self.get_job(job_id)
            if row["status"] in ACTIVE:
                self._cancelled.add(job_id)
                return self.get_job(job_id)
            return self.get_job(job_id)

    def _worker(self, jobs=None):
        jobs = self._queue if jobs is None else jobs
        while not self._stopping.is_set():
            job_id = jobs.get()
            try:
                if job_id is None or self._stopping.is_set():
                    return
                self._run(job_id)
            finally:
                jobs.task_done()

    def _requeue_pending(self):
        with self._db() as db:
            rows = db.execute(
                "SELECT id, mode FROM jobs WHERE status='queued' ORDER BY created_at, id"
            ).fetchall()
        for row in rows:
            self._queue_for(row["mode"]).put(row["id"])
        if rows:
            LOG.info("requeued %d job(s) that had not started", len(rows))

    @staticmethod
    def _timing_snapshot(state):
        values = {
            "resolve_seconds": float(state.get("resolve_seconds") or 0.0),
            "transfer_seconds": float(state.get("transfer_seconds") or 0.0),
            "postprocess_seconds": float(state.get("postprocess_seconds") or 0.0),
        }
        started = float(state.get("timing_started") or 0.0)
        bucket = str(state.get("timing_bucket") or "resolve")
        if started:
            values[bucket + "_seconds"] += max(0.0, time.monotonic() - started)
        return values

    @staticmethod
    def _timing_tick(state):
        now = time.monotonic()
        started = float(state.get("timing_started") or now)
        bucket = str(state.get("timing_bucket") or "resolve")
        state[bucket + "_seconds"] = float(state.get(bucket + "_seconds") or 0.0) + max(
            0.0, now - started
        )
        state["timing_started"] = now

    def _run(self, job_id):
        with self._lock:
            if job_id in self._cancelled:
                self._cancelled.discard(job_id)
                return
        row = self._row(job_id)
        if not row or row["status"] != "queued":
            return
        params = json.loads(row["params"])
        self._update(
            job_id,
            status="resolving",
            progress=0.0,
            message="Preparing download",
            started_at=time.time(),
        )
        LOG.info("job %s started mode=%s", job_id[:8], params.get("mode"))
        target = {"path": None, "intermediates": [], "intermediates_cleared": False, "job_id": job_id, "title": row["title"]}
        state = {
            "stage": None,
            "total": 0,
            "speed": 0.0,
            "last_time": 0.0,
            "last_bytes": 0,
            "last_write": 0.0,
            "written_status": None,
            "written_message": None,
            "bytes_done": 0,
            "resolve_seconds": 0.0,
            "transfer_seconds": 0.0,
            "postprocess_seconds": 0.0,
            "timing_bucket": "resolve",
            "timing_started": time.monotonic(),
        }
        _clear_transfer_speed(state)
        try:
            with (
                job_progress.reporting(
                    lambda stage, done, total, message: self._on_progress(
                        job_id, state, stage, done, total, message
                    )
                ),
                job_progress.tracking_intermediates(
                    lambda path, size: self._note_intermediate(
                        job_id, target, path, size
                    )
                ),
            ):
                try:
                    raw_path, reused = self._obtain(params, target)
                except FileExistsError:
                    raw_path = self._validated_path(target["path"])
                    if raw_path is None:
                        raise
                    reused = True
                raw_path = self._validated_path(str(raw_path))
                if raw_path is None:
                    raise ValueError("Download did not produce a file in downloads")
                delivered = raw_path if target.get("held") else self._prepare_delivery(raw_path, row["title"], params)
                delivered = self._validated_path(str(delivered))
                if delivered is None:
                    raise ValueError("Converted EPUB was not written to downloads")
            is_published = False
            if params.get("mode") in ("zlive", "manycopies", "proquest") and not target.get("held"):
                staged = delivered
                published = self._publish(staged)
                try:
                    staged.unlink(missing_ok=True)
                    staged.parent.rmdir()
                except OSError:
                    pass
                delivered = published.resolve(strict=True)
                is_published = True
            if params.get("mode") == "zlive" and self.live is not None:
                result = target.get("zlive_result") or self.live.cache.get_fetch(params["id"]) or {}
                self.live.cache.remember_fetch(
                    params["id"],
                    job_id=job_id,
                    path=str(delivered),
                    format=result.get("extension") or result.get("format") or delivered.suffix.lower().lstrip("."),
                    size_bytes=delivered.stat().st_size,
                    sha256=result.get("sha256") or (target["held"].sha256 if target.get("held") else None),
                    md5=result.get("md5"),
                    verified=1,
                    ambiguous=0,
                    downloaded_at=time.time(),
                )
            self._ready(
                job_id,
                delivered,
                reused and delivered == raw_path,
                converted=(delivered != raw_path and not is_published),
                source_path=raw_path if delivered != raw_path and not is_published else None,
                intermediates=target["intermediates"],
                state=state,
            )
            target["intermediates_cleared"] = True
        except JobCancelled:
            self._fail(job_id, "Cancelled", state=state)
        except TransferStalled:
            self._fail(
                job_id,
                "No seeds answered before the stall window elapsed. "
                "Try again later.",
                state=state,
            )
        except TunnelUnavailable as exc:
            self._fail(
                job_id,
                "Could not reach the download server over SSH. Nothing was downloaded. "
                + str(exc),
                state=state,
            )
        except WorkerError as exc:
            self._fail(job_id, str(exc), state=state)
        except subprocess.TimeoutExpired:
            if params.get("mode") == "zlive":
                self.live.release_download_slot(job_id)
                self._fail(
                    job_id,
                    "Outcome uncertain — not retried automatically",
                    state=state,
                )
            else:
                self._fail(
                    job_id,
                    "Transfer or conversion timed out. Try again later.",
                    state=state,
                )
        except TimeoutError as exc:
            if params.get("mode") == "zlive":
                self.live.release_download_slot(job_id)
                self._fail(
                    job_id,
                    "Outcome uncertain — not retried automatically",
                    state=state,
                )
            elif params.get("mode") == "file":
                self._fail(
                    job_id,
                    "Torrent timed out waiting for seeds. Try again later; "
                    "large files get more time automatically.",
                    state=state,
                )
            else:
                self._fail(job_id, str(exc) or "Transfer timed out", state=state)
        except subprocess.SubprocessError as exc:
            self._fail(
                job_id,
                "Transfer failed. Check aria2c and peer availability. "
                + (
                    f"(exit {exc.returncode})"
                    if getattr(exc, "returncode", None)
                    else str(exc)[:300]
                ),
                state=state,
            )
        except Exception as exc:
            if params.get("mode") == "zlive" and self.live is not None:
                self.live.release_download_slot(job_id)
                if isinstance(exc, TimeoutError) or isinstance(exc, subprocess.TimeoutExpired) or getattr(exc, "code", None) == "timeout":
                    reason = "Outcome uncertain — not retried automatically"
                elif getattr(exc, "code", None) == "ambiguous":
                    reason = "Outcome uncertain — not retried automatically"
                else:
                    reason = str(exc) or type(exc).__name__
                self._fail(job_id, reason, state=state)
            else:
                if not isinstance(exc, (ValueError, OSError)):
                    LOG.exception("job %s failed unexpectedly", job_id[:8])
                self._fail(job_id, str(exc) or type(exc).__name__, state=state)
        finally:
            if params.get("mode") == "zlive" and self.live is not None:
                self.live.release_download_slot(job_id)
            if target.get("stage"):
                shutil.rmtree(target["stage"], ignore_errors=True)
            if target["intermediates"] and not target["intermediates_cleared"]:
                try:
                    self._cleanup_intermediates(job_id, target["intermediates"])
                except OSError as exc:
                    LOG.warning("job %s cleanup: %s", job_id[:8], exc)
            with self._lock:
                self._cancelled.discard(job_id)

    def _obtain(self, params, target):
        mode = params["mode"]
        folder = self.downloads
        folder.mkdir(parents=True, exist_ok=True)
        held = self._held(params)
        if held:
            with suppress(OSError):
                return self._take_from_library(held, target), True
        if mode == "zlive":
            if self.live is None:
                raise ValueError("Live source is not configured")
            job_id = target.get("job_id")
            admission = self.live.check_download_admission(
                params["id"], params.get("client", ""),
                confirm=params.get("confirm", False), reserve_slot=True,
                client_limit=params.get("client_limit"),
                owner=job_id, wait=LIVE_SLOT_WAIT_SECONDS,
                should_stop=lambda: self._stopping.is_set() or job_id in self._cancelled,
                from_library=False,
            )
            if admission.get("reused"):
                fetch = admission.get("fetch") or {}
                existing_path = Path(fetch.get("path") or "")
                if existing_path.is_file() and not existing_path.is_symlink():
                    target["path"] = existing_path
                    return existing_path, True
            stage_root = self.live.config.stage_path / str(job_id or uuid.uuid4().hex)
            stage_root.mkdir(parents=True, exist_ok=True)
            target["path"] = stage_root
            job_progress.emit("resolving", 0, 0, "Preparing live source download")
            result = self.live.download(
                params["id"], stage_root,
                progress_cb=lambda text: self._on_zlive_progress(job_id, text),
                owner=job_id,
            )
            target["zlive_result"] = result
            params["extension"] = result.get("extension")
            return Path(result["path"]), False
        if mode == "manycopies":
            if self.manycopies is None:
                raise ValueError("Many Copies is not configured")
            job_id = target.get("job_id")
            stage_root = self.downloads / ".manycopies-staging" / str(job_id or uuid.uuid4().hex)
            stage_root.mkdir(parents=True, exist_ok=True)
            target["path"] = target["stage"] = stage_root
            job_progress.emit("resolving", 0, 0, "Preparing Many Copies download")
            result = self.manycopies.download(
                params["kind"],
                params["key"],
                stage_root,
                client=params.get("client", ""),
                progress_cb=lambda done, total: job_progress.emit("downloading", done, total, "Downloading from Many Copies"),
                should_stop=lambda: self._stopping.is_set() or job_id in self._cancelled,
                owner=job_id,
            )
            params["extension"] = result.get("extension")
            return Path(result["path"]), False
        if mode == "proquest":
            if self.proquest is None:
                raise ValueError("ProQuest is not configured")
            job_id = target.get("job_id")
            stage_root = self.downloads / ".proquest-staging" / str(job_id or uuid.uuid4().hex)
            stage_root.mkdir(parents=True, exist_ok=True)
            target["path"] = target["stage"] = stage_root
            self.proquest.check_download_admission(params["id"], confirm=params.get("confirm", False))
            job_progress.emit("resolving", 0, 0, "Preparing ProQuest download")
            result = self.proquest.download(
                params["id"],
                stage_root,
                client=params.get("client", ""),
                progress_cb=lambda done, total: job_progress.emit("downloading", done, total, "Downloading from ProQuest"),
                should_stop=lambda: self._stopping.is_set() or job_id in self._cancelled,
                owner=job_id,
            )
            params["extension"] = result.get("extension")
            return Path(result["path"]), False
        if mode == "open":
            target_path = open_papers.target_path(params["doi"], folder)
            target["path"] = target_path
            if target_path.is_file() and not target_path.is_symlink():
                return target_path, True
            job_progress.emit("resolving", 0, 0, "Checking open-access locations")
            return open_papers.download(params["doi"], folder, self.timeout), False
        if mode == "scimag":
            hits = scimag.lookup(params["doi"])
            if len(hits) != 1 or hits[0]["md5"] != params["md5"]:
                raise ValueError("No unique file matching this edition")
            target_path = folder / (params["md5"] + ".pdf")
            target["path"] = target_path
            if target_path.is_file() and not target_path.is_symlink():
                return target_path, True
            job_progress.emit("resolving", 0, 0, "Locating SciMag archive")
            return scimag_fetch.download(params["doi"], folder, self.timeout), False
        if mode == "file":
            digest = params["md5"]
            choices = [
                row
                for row in federation.sources(self.search, digest)
                if str(row.get("source_id")) == params["id"]
            ]
            if len(choices) != 1:
                raise ValueError("No unique local mapping for this edition")
            hit = choices[0]
            target_path = retrieval.destination(hit, folder)
            target["path"] = target_path
            if target_path.is_file() and not target_path.is_symlink():
                return target_path, True
            job_progress.emit("resolving", 0, 0, "Locating torrent manifest")
            manifest = cached_manifest(hit)
            return retrieval.download(manifest, hit, folder, self.timeout), False
        raise ValueError("Unknown retrieval method")

    def _prepare_delivery(self, raw_path, title, params):
        if params["mode"] == "file":
            with raw_path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "md5").hexdigest()
            if digest != params["md5"]:
                raise ValueError(
                    "The local copy no longer matches its catalog MD5. "
                    "Remove that file from downloads and request it again."
                )
        extension = ebook_convert.file_extension(raw_path)
        form = ebook_convert.becomes(extension)
        if not form:
            return raw_path
        job_progress.emit("converting", 0, 0, f"Converting {extension.upper()} to {form.upper()}")
        try:
            with CONVERSIONS:
                return ebook_convert.convert_for_reading(raw_path, title=title, authors=params.get("authors") or "", timeout=self.timeout)
        except ebook_convert.ConverterMissing:
            if form == "pdf":
                return raw_path
            raise

    def made_from(self, job_id):
        with self._lock:
            row = self._row(job_id)
        source = self._validated_path(row.get("source_path")) if row else None
        if source is None or str(source) == row.get("local_path"):
            return None
        try:
            with source.open("rb") as stream:
                sha256, md5 = hashlib.sha256(), hashlib.md5()
                while block := stream.read(1024 * 1024):
                    sha256.update(block)
                    md5.update(block)
        except OSError:
            return None
        return f"{sha256.hexdigest()} {md5.hexdigest()}"

    def _publish(self, staged):
        for turn in itertools.count(1):
            name = staged.name if turn == 1 else f"{staged.stem} ({turn}){staged.suffix}"
            with suppress(FileExistsError):
                fsutil.publish(staged, self.downloads / name)
                return self.downloads / name

    def _on_zlive_progress(self, job_id, text):
        if not job_id:
            return
        match = re.search(r"(\d+)%\s*\(([\d.]+)\s*([KMG]B)\s*/\s*([\d.]+)\s*([KMG]B)\)", text or "", re.I)
        if not match:
            return
        multipliers = {"KB": 1024, "MB": 1024**2, "GB": 1024**3}
        done = int(float(match.group(2)) * multipliers[match.group(3).upper()])
        total = int(float(match.group(4)) * multipliers[match.group(5).upper()])
        job_progress.emit("downloading", done, total, "Downloading from live source")

    def _on_progress(self, job_id, state, stage, done, total, message):
        with self._lock:
            if job_id in self._cancelled:
                raise JobCancelled()
        self._timing_tick(state)
        now = time.monotonic()
        previous_stage = state["stage"]
        if total > 0:
            state["total"] = total
        total = state["total"]
        speed = 0.0
        eta = None
        bytes_done = state["bytes_done"]
        bytes_total = total
        progress = None

        if stage == "resolving":
            status = "resolving"
            progress = 0.0
            message = message or "Preparing download"
            _clear_transfer_speed(state)
        elif stage == "prepared":
            status = "resolving"
            progress = 0.0
            message = message or "Starting transfer"
            state["bytes_done"] = 0
            _clear_transfer_speed(state)
        elif stage == "downloading":
            status = "downloading"
            if previous_stage != "downloading" or not state.get("speed_started_at"):
                _clear_transfer_speed(state)
                state["speed_started_at"] = now
                state["speed_start_bytes"] = done
                state["speed_max_bytes"] = done
                state["speed_last_progress"] = now
                state["last_time"] = now
                state["last_bytes"] = done
                speed = 0.0
            else:
                speed, eta = _update_transfer_speed(state, now, done, total)
            if total > 0:
                bounded = min(done, total)
                progress = min(99.0, round(bounded * 100.0 / total, 1))
                if bounded >= total:
                    eta = 0
            message = message or "Downloading"
            state["bytes_done"] = done
            bytes_done = done
        elif stage == "converting":
            status = "converting"
            progress = 99.0 if total > 0 else None
            bytes_done = state["bytes_done"]
            message = message or "Converting"
            _clear_transfer_speed(state)
        elif stage in ("verifying", "extracting"):
            status = "verifying"
            progress = 99.0 if total > 0 else None
            eta = 0
            bytes_done = total if total > 0 else state["bytes_done"]
            message = message or "Verifying download"
            _clear_transfer_speed(state)
        elif stage == "finalizing":
            status = "converting" if previous_stage == "converting" else "verifying"
            progress = 99.0
            eta = 0
            bytes_done = total if total > 0 else state["bytes_done"]
            message = message or "Finishing up"
            _clear_transfer_speed(state)
        else:
            return

        state["stage"] = stage
        state["timing_bucket"] = (
            "resolve"
            if stage in ("resolving", "prepared")
            else "transfer"
            if stage == "downloading"
            else "postprocess"
        )
        changed = (
            status != state["written_status"]
            or message != state["written_message"]
            or now - state["last_write"] >= 0.25
        )
        if not changed:
            return
        state["written_status"] = status
        state["written_message"] = message
        state["last_write"] = now
        if status != state.get("logged_status"):
            LOG.info("job %s status=%s", job_id[:8], status)
            state["logged_status"] = status
        timings = self._timing_snapshot(state)
        self._update(
            job_id,
            status=status,
            progress=progress,
            bytes_downloaded=bytes_done,
            bytes_total=bytes_total,
            speed_bps=round(speed, 1),
            eta_seconds=eta,
            message=message,
            **timings,
        )

    def _ready(
        self,
        job_id,
        path,
        reused,
        converted=False,
        source_path=None,
        intermediates=(),
        state=None,
    ):
        self._cleanup_intermediates(job_id, intermediates)
        size = path.stat().st_size
        if converted:
            message = "EPUB ready on the library host — ready to send"
        elif reused:
            message = "Already on the library host — ready to send"
        else:
            message = "Ready on the library host"
        now = time.time()
        timings = self._timing_snapshot(state) if state is not None else {}
        self._update(
            job_id,
            status="ready",
            progress=100.0,
            bytes_downloaded=size,
            bytes_total=size,
            speed_bps=0.0,
            eta_seconds=0,
            message=message,
            error=None,
            local_path=str(path),
            source_path=str(source_path) if source_path else None,
            filename=path.name,
            finished_at=now,
            last_downloaded_at=None,
            expires_at=(
                now + self.retention_seconds if self.retention_seconds > 0 else None
            ),
            delivery_count=0,
            fail_stage=None,
            **timings,
        )
        LOG.info(
            "job %s ready: %s (%d bytes)%s",
            job_id[:8],
            path.name,
            size,
            " [already present]" if reused else "",
        )
        self._cleanup()

    def _failure_text(self, reason):
        text = str(reason or "Download failed")
        roots = {str(self.downloads), self.downloads.as_posix()}
        for root in sorted(roots, key=len, reverse=True):
            if root:
                text = re.sub(re.escape(root), "downloads", text, flags=re.I)
        for pattern, replacement in (
            (r"\bSG[-\s]?0?1\b", "Remote"),
            (r"\bSG\b", "Remote"),
            (r"\bUK[-\s]?0?3\b", "library host"),
            (r"\bUK\b", "library host"),
            (r"\bswarmholler-worker\b", "remote worker"),
            (r"\bsg_worker(?:\.py)?\b", "worker"),
            (r"\bthis PC\b", "the library host"),
            (r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "an address"),
        ):
            text = re.sub(pattern, replacement, text, flags=re.I)
        return text[:1000]

    def _fail(self, job_id, reason, *, state=None, fail_stage=None):
        reason = self._failure_text(reason)
        fields = {
            "status": "failed",
            "error": reason,
            "message": "Cancelled" if reason == "Cancelled" else "Download failed",
            "speed_bps": 0.0,
            "eta_seconds": None,
            "finished_at": time.time(),
        }
        if state is not None:
            fields.update(self._timing_snapshot(state))
            if fail_stage is None:
                fail_stage = state.get("timing_bucket")
        if fail_stage is not None:
            fields["fail_stage"] = str(fail_stage)[:32]
        self._update(job_id, **fields)
        LOG.warning("job %s failed: %s", job_id[:8], reason)
        self._cleanup()

    def _cleanup(self):
        with self._lock, self._db() as db:
            db.execute(
                """
                DELETE FROM jobs
                WHERE status IN ('ready','failed','expired') AND id NOT IN (
                    SELECT id FROM jobs
                    ORDER BY CASE WHEN status IN
                        ('queued','resolving','downloading','verifying','converting')
                        THEN 0 ELSE 1 END, updated_at DESC
                    LIMIT 500
                )
                """
            )
            db.execute(
                "DELETE FROM job_clients WHERE job_id NOT IN (SELECT id FROM jobs)"
            )
            db.commit()

    def _path_in_use(self, db, path, exclude_id):
        return (
            db.execute(
                """
                SELECT 1 FROM jobs
                WHERE id != ? AND status IN
                    ('queued','resolving','downloading','verifying','converting','ready')
                  AND (local_path=? OR source_path=?)
                LIMIT 1
                """,
                (exclude_id, str(path), str(path)),
            ).fetchone()
            is not None
        )

    def _legacy_siblings(self, delivered):
        if delivered.suffix.lower() != ".epub":
            return []
        siblings = []
        for extension in [f".{one}" for one in sorted(ebook_convert.CONVERT_TO_EPUB)]:
            candidate = self._validated_path(str(delivered.with_name(delivered.stem + extension)))
            if candidate is not None:
                siblings.append(candidate)
        return siblings

    def _sweep_expired(self, now=None):
        if self.retention_seconds <= 0:
            return 0
        now = time.time() if now is None else float(now)
        expired = 0
        with self._lock, self._db() as db:
            rows = db.execute(
                """
                SELECT * FROM jobs
                WHERE status='ready' AND expires_at IS NOT NULL AND expires_at <= ?
                """,
                (now,),
            ).fetchall()
            for raw_row in rows:
                row = dict(raw_row)
                job_id = row["id"]
                if self._serving.get(job_id):
                    continue
                delivered = self._validated_path(row.get("local_path"))
                source = self._validated_path(row.get("source_path"))
                candidates = [path for path in (delivered, source) if path is not None]
                if delivered is not None and source is None and not row.get("source_path"):
                    candidates.extend(self._legacy_siblings(delivered))
                unique = []
                for path in candidates:
                    if path not in unique and not self._path_in_use(db, path, job_id):
                        unique.append(path)
                delivered_blocked = False
                for path in unique:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as exc:
                        LOG.warning(
                            "job %s could not auto-remove %s: %s",
                            job_id[:8],
                            path.name,
                            exc,
                        )
                        if path == delivered:
                            delivered_blocked = True
                if delivered_blocked and delivered is not None and delivered.exists():
                    continue
                stamp = time.time()
                db.execute(
                    """
                    UPDATE jobs SET status='expired', local_path=NULL, source_path=NULL,
                        filename=NULL, error=NULL, speed_bps=0, eta_seconds=NULL,
                        message=?, updated_at=?
                    WHERE id=? AND status='ready'
                    """,
                    (
                        "Removed from this PC after "
                        + _retention_label(self.retention_seconds),
                        stamp,
                        job_id,
                    ),
                )
                expired += 1
                LOG.info(
                    "job %s expired: %s removed after %s",
                    job_id[:8],
                    row.get("filename") or "file",
                    _retention_label(self.retention_seconds),
                )
            db.commit()
        if expired:
            self._cleanup()
        return expired

    def _cleaner_loop(self):
        last_orphans = time.monotonic()
        while not self._stopping.wait(self.cleanup_interval):
            try:
                self._sweep_expired()
                if time.monotonic() - last_orphans >= 3600.0:
                    self._sweep_orphan_files()
                    last_orphans = time.monotonic()
            except Exception:
                traceback.print_exc()

    def shutdown(self):
        self._stopping.set()
        for _ in self._workers:
            self._queue.put(None)
        if self._live_queue is not None:
            self._live_queue.put(None)
        if self._cleaner is not None:
            self._cleaner.join(timeout=2)
        workers = list(self._workers)
        if self._live_worker is not None:
            workers.append(self._live_worker)
        for worker in workers:
            worker.join(timeout=2)
        if any(worker.is_alive() for worker in workers):
            LOG.warning(
                "shutdown requested while a job worker is still running; "
                "the instance lock stays held until process exit"
            )
            return
        with self._connections_lock:
            connections = list(self._connections)
            self._connections.clear()
        for connection in connections:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        if hasattr(self._local, "db"):
            del self._local.db
        if getattr(self, "_instance_lock", None) is not None:
            instance_lock.release(self._instance_lock)
            self._instance_lock = None
