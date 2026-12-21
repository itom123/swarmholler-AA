#!/usr/bin/env python3
"""One bounded peer-metadata pass for missing, seeded, non-parked descriptors."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import aacid_index  # noqa: E402
import archive_map  # noqa: E402
import fsutil  # noqa: E402
import sg_tunnel  # noqa: E402
from gather_manifests import CACHE  # noqa: E402
from manifests import verify  # noqa: E402
from mirror_manifests import releases  # noqa: E402
from release_policy import is_parked  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=archive_map.INVENTORY)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()
    records = releases(args.inventory)
    cached = {p.stem for p in CACHE.glob("*.torrent") if len(p.stem) == 40}
    candidates = [
        row
        for h, row in records.items()
        if h not in cached
        and row.get("group_name") != "r_collection"
        and not is_parked(row)
    ]
    if args.limit:
        candidates = candidates[: args.limit]
    print("peer metadata candidates", len(candidates), flush=True)
    recovered = failed = 0
    with fsutil.manifest_lock(CACHE / "mirror.lock"):
        with closing(sqlite3.connect(archive_map.DB, timeout=60)) as db:
            archive_map.build(args.inventory, [])
            archive_map.sync_stats(args.inventory, archive_map.DB)
            for row in candidates:
                btih = row["btih"].lower()
                target = CACHE / (btih + ".torrent")
                with tempfile.TemporaryDirectory(prefix=".swarmholler-build-", dir=CACHE) as tmp:
                    staged = Path(tmp) / (btih + ".torrent")
                    try:
                        sg_tunnel.fetch_metadata(btih, staged, args.timeout)
                        verify(staged, btih)
                        fsutil.fsync_path(staged)
                        fsutil.publish(staged, target)
                        archive_map.add(
                            db,
                            target,
                            (btih, row["display_name"], row["group_name"], row["url"]),
                        )
                        with closing(aacid_index._connect()) as aacid_db:
                            aacid_index.index_release(
                                aacid_db, CACHE, {**row, "btih": btih}
                            )
                        recovered += 1
                        print("RECOVERED", btih, row["group_name"], flush=True)
                    except Exception as exc:
                        failed += 1
                        print("MISSED", btih, row["group_name"], str(exc)[:180], flush=True)
                time.sleep(1.0)
    print("peer metadata pass complete: recovered", recovered, "failed", failed)
    return 0 if recovered else 1


if __name__ == "__main__":
    raise SystemExit(main())
