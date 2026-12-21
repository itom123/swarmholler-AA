"""Second-pass recovery for inventory manifests that returned 404 at the pinned
annas-archive.gl replay URL. Some releases were archived under an older frontend
host (annas-archive.pk, .gd, .li, .org, .se). This asks those hosts only, through
the same verified fetch()/archive_map.add() path, and leaves already-verified
releases untouched.

    python tools/recover_manifests.py            # try every missing release
    python tools/recover_manifests.py --limit 50 # bounded batch
    python tools/recover_manifests.py --status   # count only
"""

import argparse
import shutil
import sqlite3
import sys
import time
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import archive_map  # noqa: E402
import fsutil  # noqa: E402
import mirror_manifests as mirror  # noqa: E402
from gather_manifests import CACHE, write_backoff  # noqa: E402
from release_policy import is_parked  # noqa: E402


def verified(records):
    """Read-only verification set: indexed releases with a cached manifest."""
    if not archive_map.DB.is_file():
        indexed = set()
    else:
        try:
            with closing(
                sqlite3.connect(archive_map.DB.as_uri() + "?mode=ro", uri=True)
            ) as db:
                indexed = {h for (h,) in db.execute("select btih from releases")}
        except sqlite3.Error:
            indexed = set()
    return indexed & mirror.cache_files(CACHE) & set(records)


def _global_until(db):
    row = db.execute("select until from backoff where key='*'").fetchone()
    return row[0] if row else 0


def _run_locked(records, hosts, args):
    with closing(sqlite3.connect(archive_map.DB, timeout=60)) as db:
        archive_map.build(mirror.INVENTORY, [])
        db.execute(
            "create table if not exists backoff (key text primary key, until real)"
        )
        done = mirror.prepare(db, records, mirror.INVENTORY, cache=CACHE)
        if getattr(args, "hashes_file", None):
            wanted = [line.strip().lower() for line in args.hashes_file.read_text().splitlines() if line.strip()]
            missing = [h for h in wanted if h in records and h not in done]
        else:
            # r_collection was added after the catalog snapshot and Wayback has
            # no captures for it; other post-snapshot unseeded releases wait too.
            missing = [
                h
                for h, row in records.items()
                if h not in done
                and row.get("group_name") != "r_collection"
                and not is_parked(row)
            ]
        if not getattr(args, "allow_r_collection", False):
            allowed = [
                h
                for h in missing
                if records[h].get("group_name") != "r_collection"
                and not is_parked(records[h])
            ]
            if len(allowed) != len(missing):
                print(
                    "parked or r_collection skipped",
                    len(missing) - len(allowed),
                    flush=True,
                )
            missing = allowed
        if args.reverse:
            missing.reverse()
        state_path = ROOT / "recovery_state.txt"
        seen = set()
        if state_path.is_file():
            seen = {line.strip() for line in state_path.read_text().splitlines() if line.strip()}
        if seen and not getattr(args, "ignore_state", False):
            missing = [h for h in missing if h not in seen]
        print("missing", len(missing), "hosts", hosts, flush=True)
        recovered = failures = processed = 0
        for h in missing:
            if args.limit is not None and processed >= args.limit:
                break
            now = time.time()
            until = _global_until(db)
            if until > now:
                print(
                    f"Wayback backoff active for {int(until - now) + 1} seconds; stopping.",
                    flush=True,
                )
                break
            processed += 1
            row = records[h]
            target = CACHE / (h + ".torrent")
            if target.exists():
                # Cached earlier but not in the reverse index: index it directly.
                try:
                    count = archive_map.add(
                        db, target, (h, row["display_name"], row["group_name"], row["url"])
                    )
                except ValueError as exc:
                    print("INVALID CACHED", h, str(exc)[:80], flush=True)
                    target.unlink(missing_ok=True)
                else:
                    recovered += 1
                    print("INDEXED", h, count or 0, flush=True)
                    continue
            ok = False
            for host_index, host in enumerate(hosts):
                now = time.time()
                until = _global_until(db)
                if until > now:
                    print(
                        f"Wayback backoff active for {int(until - now) + 1} seconds; stopping.",
                        flush=True,
                    )
                    break
                if shutil.disk_usage(CACHE).free < mirror.RESERVE:
                    raise SystemExit("Paused below reserve. Rerun to resume.")
                alt = {
                    **row,
                    "url": row["url"].replace("annas-archive.gl", host, 1),
                }
                ok_host = False
                for attempt in range(3):
                    try:
                        mirror.fetch(alt, target, "20261210000000")
                        ok_host = True
                        break
                    except HTTPError as exc:
                        code = exc.code
                        pause = (
                            mirror.retry_seconds(exc.headers.get("Retry-After"))
                            if exc.headers
                            else 0
                        )
                        exc.close()
                        if code in (404, 410):
                            break
                        if code in (403, 429, 503):
                            wait = max(pause, 60)
                            with db:
                                write_backoff(db, "*", time.time() + wait)
                            print(
                                f"Server asked us to slow down for {int(wait)} seconds.",
                                flush=True,
                            )
                            break
                        if attempt == 2:
                            break
                        time.sleep(4 * (attempt + 1))
                    except ValueError as exc:
                        # capture exists but is not a valid torrent for this infohash
                        print("INVALID", h, host, str(exc)[:80], flush=True)
                        break
                    except (OSError, HTTPException) as exc:
                        if attempt == 2:
                            print("FAIL", h, host, repr(exc)[:80], flush=True)
                            break
                        time.sleep(4 * (attempt + 1))
                if ok_host:
                    count = archive_map.add(
                        db,
                        target,
                        (h, row["display_name"], row["group_name"], row["url"]),
                    )
                    recovered += 1
                    ok = True
                    print(
                        "RECOVERED",
                        h,
                        host,
                        row["display_name"],
                        count or 0,
                        flush=True,
                    )
                if args.interval:
                    time.sleep(args.interval)
                if ok:
                    break
            if not ok:
                failures += 1
                with state_path.open("a", encoding="ascii") as state:
                    state.write(h + "\n")
                print("NOCAPTURE", h, row["group_name"], row["display_name"], flush=True)
        print(
            "processed",
            processed,
            "recovered",
            recovered,
            "unresolved",
            failures,
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--interval", type=float, default=1.5)
    parser.add_argument(
        "--hosts",
        default="annas-archive.pk,annas-archive.gd,annas-archive.li,annas-archive.org,annas-archive.se",
    )
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--reverse", action="store_true", help="walk the missing list from the end")
    parser.add_argument("--hashes-file", type=Path, help="process only these infohashes, one per line, in order")
    parser.add_argument(
        "--allow-r-collection",
        action="store_true",
        help="override the parking policy for a deliberate r_collection recovery audit",
    )
    parser.add_argument("--ignore-state", action="store_true")
    args = parser.parse_args()
    hosts = [h for h in args.hosts.split(",") if h and h != "annas-archive.gl"]
    records = mirror.releases(mirror.INVENTORY)
    if args.status:
        done = verified(records)
        print({"verified": len(done), "missing": len(records) - len(done)})
        return
    CACHE.mkdir(exist_ok=True)
    fsutil.cleanup_stale_temp(CACHE)
    if not shutil.which("aria2c"):
        raise SystemExit("aria2c is required for manifest verification (not found on PATH).")
    try:
        with fsutil.manifest_lock(CACHE / "mirror.lock"):
            fsutil.cleanup_stale_temp(CACHE)
            _run_locked(records, hosts, args)
    except fsutil.ManifestLocked:
        raise SystemExit("Another manifest tool is running.")


if __name__ == "__main__":
    main()
