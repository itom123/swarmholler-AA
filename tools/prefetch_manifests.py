"""Warm the manifest cache for every mapped Z-Library 2 / 3 release, politely.

The normal lookup path (releases.cached_manifest -> gather_manifests.fetch) asks
Wayback one release at a time when you first try to download a file. Each new
release can take 15-40 s. This script asks for the same releases ahead of time
through the same verified fetch(), with one request at a time, a pause between
requests and the backoff table shared with gather_manifests/mirror_manifests.
An interrupted run resumes: releases already in the cache are skipped.

    python tools/prefetch_manifests.py              # all mapped releases
    python tools/prefetch_manifests.py --limit 20   # bounded batch
    python tools/prefetch_manifests.py --status
"""

import argparse
import json
import shutil
import sqlite3
import sys
import time
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import archive_map  # noqa: E402
import fsutil  # noqa: E402
from gather_manifests import (  # noqa: E402
    CACHE,
    fetch,
    retry_seconds,
    write_backoff,
)
from releases import INVENTORY, inventory  # noqa: E402

SNAPSHOT = "20261210000000"


def mapped_releases():
    """Every torrent that a local search hit can resolve to a download."""
    entries = []
    if (ROOT / "releases.db").is_file():
        with closing(sqlite3.connect(ROOT / "releases.db")) as db:
            for name, btih in db.execute("select name,btih from releases"):
                entries.append(("books", name, btih))
    if (ROOT / "zlib3_files.db").is_file():
        with closing(sqlite3.connect(ROOT / "zlib3_files.db")) as db:
            for name, btih in db.execute("select name,btih from releases"):
                entries.append(("zlib3", name, btih))
    seen = set()
    unique = []
    for kind, name, btih in entries:
        if btih not in seen:
            seen.add(btih)
            unique.append((kind, name, btih))
    return unique


def cached(btih):
    return (CACHE / (btih + ".torrent")).is_file()


def status():
    rows = mapped_releases()
    done = [r for r in rows if cached(r[2])]
    by_kind = {}
    for kind, _, _ in rows:
        by_kind.setdefault(kind, [0, 0])
        by_kind[kind][1] += 1
    for kind, _, btih in done:
        by_kind[kind][0] += 1
    return {"cached": len(done), "total": len(rows), "by_kind": by_kind}


def _run_locked(limit, interval):
    rows = mapped_releases()
    inv = inventory()
    CACHE.mkdir(exist_ok=True)
    archive_map.DB.parent.mkdir(exist_ok=True)
    archive_map.build(INVENTORY, [])
    with closing(sqlite3.connect(archive_map.DB, timeout=30)) as db:
        db.execute("create table if not exists backoff (key text primary key, until real)")
        done = [r for r in rows if cached(r[2])]
        pending = [r for r in rows if not cached(r[2])]
        print(f"{len(done)} of {len(rows)} mapped releases cached; {len(pending)} to fetch", flush=True)
        fetched = skipped = 0
        stop = False
        for kind, name, btih in pending:
            if limit is not None and fetched >= limit:
                break
            ref = inv.get(btih + ".torrent")
            if not ref or ref[0] != btih:
                print("not in inventory:", name, btih, flush=True)
                skipped += 1
                continue
            active = dict(
                db.execute(
                    "select key,until from backoff where key in ('*', ?) and until>?",
                    (btih, time.time()),
                ).fetchall()
            )
            if "*" in active:
                print(
                    f"backoff active for {int(active['*'] - time.time())} s; stopping. Rerun later.",
                    flush=True,
                )
                break
            if btih in active:
                print(
                    f"{name}: release backoff active for {int(active[btih] - time.time())} s; skipping.",
                    flush=True,
                )
                skipped += 1
                continue
            row = {"url": ref[3], "btih": btih, "display_name": name, "group_name": ref[2]}
            target = CACHE / (btih + ".torrent")
            started = time.monotonic()
            attempted = False
            try:
                attempted = True
                fetch(row, target, SNAPSHOT)
                count = archive_map.add(db, target, ref)
                fetched += 1
                print(
                    f"{time.strftime('%H:%M:%S')} {fetched} {len(done) + fetched}/{len(rows)} "
                    f"{kind} {name} cached in {time.monotonic() - started:.1f}s, {count or 0} MD5 paths",
                    flush=True,
                )
            except HTTPError as exc:
                code = exc.code
                pause = retry_seconds(exc.headers.get("Retry-After")) if exc.headers else 0
                exc.close()
                with db:
                    if code in (403, 429, 503) or pause:
                        write_backoff(db, "*", time.time() + max(60, pause))
                    write_backoff(
                        db,
                        btih,
                        time.time() + (86400 if code in (404, 410) else 3600),
                    )
                print(f"{name}: HTTP {code}. Recorded in backoff; continuing with the next release.", flush=True)
                skipped += 1
                if code in (403, 429, 503) or pause:
                    print("Server asked us to slow down; stopping for now. Rerun later.", flush=True)
                    stop = True
            except (
                HTTPException,
                URLError,
                TimeoutError,
                ConnectionError,
                OSError,
                sqlite3.Error,
            ) as exc:
                with db:
                    write_backoff(db, btih, time.time() + 300)
                print(f"{name}: {exc!r}. Recorded in backoff; continuing.", flush=True)
                skipped += 1
            except ValueError as exc:
                with db:
                    write_backoff(db, btih, time.time() + 3600)
                print(f"{name}: {exc}. Recorded in backoff; continuing.", flush=True)
                skipped += 1
            finally:
                if attempted and interval:
                    time.sleep(interval)
            if stop:
                break
        final = status()
        print(f"Finished pass: {final['cached']} of {final['total']} mapped releases cached ({skipped} skipped this pass)", flush=True)


def run(limit, interval):
    CACHE.mkdir(exist_ok=True)
    fsutil.cleanup_stale_temp(CACHE)
    if not shutil.which("aria2c"):
        raise SystemExit("aria2c is required for manifest verification (not found on PATH).")
    try:
        with fsutil.manifest_lock(CACHE / "mirror.lock"):
            fsutil.cleanup_stale_temp(CACHE)
            return _run_locked(limit, interval)
    except fsutil.ManifestLocked:
        raise SystemExit("Another manifest tool is running.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--interval", type=float, default=3.0, help="seconds between archive requests (default 3)")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if args.status:
        print(json.dumps(status(), indent=2))
    else:
        run(args.limit, max(0.0, args.interval))
