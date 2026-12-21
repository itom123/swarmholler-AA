#!/usr/bin/env python3
"""Read-only snapshot of file-mapping infrastructure and policy counts."""

from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import aacid_index  # noqa: E402
import archive_map  # noqa: E402
import byteoffset_index  # noqa: E402
import mirror_manifests  # noqa: E402
from release_policy import SNAPSHOT_DATE  # noqa: E402


def main():
    result = {
        "manifests": mirror_manifests.status(),
        "release_stats": None,
        "aacid": aacid_index.status(),
        "byteoffsets": byteoffset_index.status(),
    }
    if Path(archive_map.DB).is_file():
        try:
            with closing(sqlite3.connect(archive_map.DB.as_uri() + "?mode=ro", uri=True)) as db:
                result["release_stats"] = {
                    "releases": db.execute("select count(*) from release_stats").fetchone()[0],
                    "seeded": db.execute("select count(*) from release_stats where seeders>0").fetchone()[0],
                    "unseeded": db.execute("select count(*) from release_stats where seeders=0").fetchone()[0],
                    "parked_after_snapshot": db.execute(
                        "select count(*) from release_stats where added_at>? and seeders=0",
                        (SNAPSHOT_DATE,),
                    ).fetchone()[0],
                }
        except sqlite3.Error as exc:
            result["release_stats"] = {"error": str(exc)}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
