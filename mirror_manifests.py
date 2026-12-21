"""Resumable, rate-limited mirror of the pinned .torrent inventory only."""

import argparse
import heapq
import json
import os
import re
import shutil
import sqlite3
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError

import archive_map
import fsutil
from gather_manifests import CACHE, fetch, retry_seconds, write_backoff
from releases import INVENTORY

WORKERS = 2
INTERVAL = 4
RESERVE = 24 * 1024**3


try_lock = fsutil.try_lock


def releases(path):
    records = json.loads(path.read_bytes())
    by_hash = {row["btih"].lower(): row for row in records}
    if len(records) != len(by_hash) or any(
        not re.fullmatch("[0-9a-f]{40}", h) for h in by_hash
    ):
        raise ValueError("Expected distinct v1 infohashes")
    return by_hash


def cache_files(cache=None):
    cache = CACHE if cache is None else Path(cache)
    return {
        p.stem for p in cache.glob("*.torrent") if re.fullmatch("[a-f0-9]{40}", p.stem)
    }


def status(path=INVENTORY):
    if not path.is_file() or not archive_map.DB.exists():
        return None
    records = releases(path)
    with closing(sqlite3.connect(archive_map.DB.as_uri() + "?mode=ro", uri=True)) as db:
        indexed = {h for (h,) in db.execute("select btih from releases")}
    done = indexed & cache_files() & records.keys()
    return dict(
        verified=len(done),
        total=len(records),
        active=sum(not records[h]["obsolete"] for h in done),
        active_total=sum(not r["obsolete"] for r in records.values()),
        bytes=sum(records[h]["torrent_size"] for h in done),
    )


def prepare(db, records, path, cache=None):
    cache = CACHE if cache is None else Path(cache)
    done = {h for (h,) in db.execute("select btih from releases")}
    cached = cache_files(cache)
    for h, r in records.items():
        name = r["display_name"]
        if h not in cached and Path(name).name == name:
            saved = path.parent / name
            if saved.is_file():
                try:
                    for _ in archive_map.entries(saved, h):
                        pass
                except ValueError:
                    continue
                fsutil.fsync_path(saved)
                os.link(saved, cache / (h + ".torrent"))
                cached.add(h)
    # A release in the reverse index need not still have a cached manifest.
    return done & cached


def queue(records, done, cached, deferred, skip=()):
    from release_policy import is_parked

    tasks = []
    position = Counter()
    for h, row in records.items():
        if h in done or h in skip or is_parked(row):
            continue
        when = 0 if h in cached else deferred.get(h, 0)
        # Rotate through collections rather than starving the largest files.
        group = (row["obsolete"], row["group_name"])
        priority = (
            h not in cached,
            row["obsolete"],
            -int(row.get("seeders") or 0),
            position[group],
            row["torrent_size"],
            h,
        )
        position[group] += 1
        tasks.append((when, priority, 0))
    heapq.heapify(tasks)
    return tasks


def run(path):
    CACHE.mkdir(exist_ok=True)
    fsutil.cleanup_stale_temp(CACHE)
    if not shutil.which("aria2c"):
        raise SystemExit("aria2c is required for manifest verification (not found on PATH).")
    records = releases(path)
    try:
        with fsutil.manifest_lock(CACHE / "mirror.lock"):
            fsutil.cleanup_stale_temp(CACHE)
            return _run_locked(path, records)
    except fsutil.ManifestLocked:
        raise SystemExit("Another manifest tool is running.")


def _run_locked(path, records):
    with closing(sqlite3.connect(archive_map.DB, timeout=60)) as db:
        archive_map.build(path, [])
        archive_map.sync_stats(path, archive_map.DB)
        if Path(archive_map.DB).resolve() == (archive_map.ROOT / "archive_map.db").resolve():
            import aacid_index

            aacid_index.build(path, CACHE, aacid_index.DB)
        db.execute(
            "create table if not exists backoff (key text primary key, until real)"
        )
        deferred = dict(
            db.execute("select key,until from backoff where until>?", (time.time(),))
        )
        until = deferred.pop("*", 0)
        # Long backoffs are missing Wayback captures already recorded for a day.
        # Leave them out of this pass so it can finish instead of idling on them;
        # the recovery helper retries them against alternate frontend hosts.
        skip = {k for k, v in deferred.items() if v - time.time() > 3600}
        deferred = {k: v for k, v in deferred.items() if k not in skip}
        done = prepare(db, records, path)
        tasks = queue(records, done, cache_files(), deferred, skip)
        print(
            "Starting with", len(done), "verified;", len(tasks), "remaining", flush=True
        )

        def cooldown(key, deadline):
            with db:
                write_backoff(db, key, deadline)

        active = {}
        verification_retried = set()
        consecutive = 0
        next_start = 0
        with ThreadPoolExecutor(WORKERS) as pool:
            while tasks or active:
                now = time.time()
                delay = (
                    max(0, next_start - now, until - now, tasks[0][0] - now)
                    if tasks
                    else 60
                )
                if tasks and len(active) < WORKERS and delay == 0:
                    if shutil.disk_usage(CACHE).free < RESERVE:
                        raise SystemExit("Paused below 24 GiB free. Rerun to resume.")
                    _, priority, attempt = heapq.heappop(tasks)
                    h = priority[-1]
                    target = CACHE / (h + ".torrent")
                    if not target.exists():
                        next_start = now + INTERVAL
                    active[pool.submit(get, records[h], target)] = (priority, attempt)
                    continue
                if not active:
                    time.sleep(min(delay, 60))
                    continue
                ready, _ = wait(
                    active,
                    timeout=60 if len(active) == WORKERS else min(60, delay),
                    return_when=FIRST_COMPLETED,
                )
                for job in ready:
                    priority, attempt = active.pop(job)
                    h = priority[-1]
                    row = records[h]
                    try:
                        target = job.result()
                        count = archive_map.add(
                            db,
                            target,
                            (h, row["display_name"], row["group_name"], row["url"]),
                        )
                        with db:
                            db.execute("delete from backoff where key=?", (h,))
                        done.add(h)
                        print(
                            time.strftime("%FT%T"),
                            len(done),
                            row["display_name"],
                            h,
                            count or 0,
                            flush=True,
                        )
                        consecutive = 0
                    except (OSError, ValueError, HTTPException, sqlite3.Error) as exc:
                        code = exc.code if isinstance(exc, HTTPError) else 0
                        pause = 0
                        if isinstance(exc, HTTPError):
                            pause = retry_seconds(exc.headers.get("Retry-After"))
                            exc.close()
                        if (
                            isinstance(exc, ValueError)
                            and target.exists()
                            and h not in verification_retried
                            and attempt < 2
                        ):
                            try:
                                target.unlink()
                            except OSError:
                                pass
                            else:
                                verification_retried.add(h)
                                heapq.heappush(tasks, (time.time(), priority, attempt))
                                print(
                                    "Removed unverifiable cached manifest; retrying once",
                                    h,
                                    flush=True,
                                )
                                continue
                        if code in (404, 410):
                            consecutive = 0
                        elif not isinstance(exc, (ValueError, sqlite3.Error)):
                            consecutive += 1
                        if code in (403, 429, 503) or pause or consecutive >= 3:
                            # Simultaneous connection failures are one outage.
                            if until <= time.time() or pause:
                                cooldown_seconds = max(pause, 120)
                                until = max(until, time.time() + cooldown_seconds)
                                print("Waiting until", time.ctime(until), flush=True)
                                cooldown("*", until)
                            # A 404 tail never produces the success that used to
                            # reset this; do not let stray 503s escalate the pause.
                            consecutive = 0
                        delay = 86400 if code in (404, 410) else 300 * (attempt + 1)
                        retry = time.time() + delay
                        cooldown(h, retry)
                        print("Deferred", h, str(exc), flush=True)
                        if (
                            attempt < 2
                            and code not in (404, 410)
                            and not isinstance(exc, (ValueError, sqlite3.Error))
                        ):
                            heapq.heappush(tasks, (retry, priority, attempt + 1))
        print(
            "Finished pass:",
            len(done),
            "verified;",
            len(records) - len(done),
            "unresolved",
            flush=True,
        )


# Wayback sometimes captured a manifest under an older Anna's Archive frontend
# host even though the pinned .gl URL has no replay. Only consulted after a 404,
# and only in a recovery pass: trying them inline slows the main mirror.
ALTERNATE_HOSTS = ()


def candidates(row):
    yield row
    for host in ALTERNATE_HOSTS:
        if row["url"].startswith("https://annas-archive.gl/"):
            yield {**row, "url": "https://" + host + "/" + row["url"].split("/", 3)[3]}


def get(row, target):
    if target.exists():
        return target
    # A refused or reset connection is usually a single dead Wayback frontend;
    # retry the same replay a couple of times before deferring the release.
    missing = None
    for candidate in candidates(row):
        for attempt in range(2):
            try:
                fetch(candidate, target, "20261210000000")
                return target
            except HTTPError as exc:
                if exc.code in (404, 410):
                    missing = exc
                    exc.close()
                    break  # try the next frontend host
                if attempt == 1 or exc.code in (403, 429, 503):
                    raise
                exc.close()
                time.sleep(2 * (attempt + 1))
            except ValueError:
                # A capture of some other frontend can be an HTML landing page.
                if attempt == 1 or candidate is row:
                    raise
                break
            except (OSError, HTTPException):
                if attempt == 1:
                    raise
                time.sleep(2 * (attempt + 1))
    if missing is not None:
        raise missing
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if args.status:
        print(json.dumps(status()))
    else:
        run(INVENTORY)
