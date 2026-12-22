"""AACID file-name reverse index built from cached, verified torrent descriptors."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import bencode_stream
from data_home import data_root
import fsutil
from release_policy import SNAPSHOT_DATE, is_parked

ROOT = data_root()
DB = ROOT / "aacid_map.db"
INVENTORY = ROOT / "aa-index" / "torrents.json"
CACHE = ROOT / "manifests"
AACID_GROUPS = {"upload", "hathitrust", "wikilib", "academia_edu", "r_collection"}


def _connect(path=None):
    db = sqlite3.connect(Path(path or DB), timeout=30)
    db.execute("pragma journal_mode=wal")
    db.execute("pragma synchronous=normal")
    db.executescript(
        """
        create table if not exists releases(
            id integer primary key,
            btih text unique not null,
            name text not null,
            group_name text not null,
            seeders integer not null default 0,
            embargo integer not null default 0,
            obsolete integer not null default 0,
            added_at text not null default '',
            indexed_at real not null
        );
        create table if not exists files(
            name text primary key,
            release integer not null,
            idx integer not null,
            size integer not null,
            extension text not null default ''
        ) without rowid;
        create index if not exists files_release on files(release, idx);
        """
    )
    return db


def _extension(name):
    base = name.rsplit("/", 1)[-1]
    if "." not in base:
        return ""
    tail = base.rsplit(".", 1)[-1].lower()
    return tail if 1 <= len(tail) <= 12 and tail.isalnum() else ""


def index_release(db, cache, record):
    btih = str(record["btih"]).lower()
    if db.execute("select 1 from releases where btih=?", (btih,)).fetchone():
        return 0
    path = Path(cache) / (btih + ".torrent")
    if not path.is_file():
        return 0
    _, files = bencode_stream.read_torrent(path)
    now = time.time()
    with db:
        cursor = db.execute(
            """insert or ignore into releases(btih,name,group_name,seeders,embargo,
                   obsolete,added_at,indexed_at) values(?,?,?,?,?,?,?,?)""",
            (
                btih,
                str(record.get("display_name") or ""),
                str(record.get("group_name") or ""),
                int(record.get("seeders") or 0),
                1 if record.get("embargo") else 0,
                1 if record.get("obsolete") else 0,
                str(record.get("added_to_torrents_list_at") or "")[:10],
                now,
            ),
        )
        if not cursor.rowcount:
            return 0
        release = cursor.lastrowid
        rows = []
        for idx, (name, size) in enumerate(files, 1):
            base = name.rsplit("/", 1)[-1]
            if not base.startswith("aacid__"):
                continue
            rows.append((base, release, idx, int(size), _extension(base)))
        if rows:
            db.executemany(
                "insert or ignore into files(name,release,idx,size,extension) values(?,?,?,?,?)",
                rows,
            )
        return len(rows)


def build(inventory=INVENTORY, cache=CACHE, db_path=DB, snapshot=SNAPSHOT_DATE, limit=None):
    records = json.loads(Path(inventory).read_bytes())
    cached = {
        path.stem
        for path in Path(cache).glob("*.torrent")
        if len(path.stem) == 40
    }
    eligible = []
    for record in records:
        btih = str(record.get("btih") or "").lower()
        if (
            btih in cached
            and record.get("group_name") in AACID_GROUPS
            and not is_parked(record, snapshot)
        ):
            eligible.append(record)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    indexed = 0
    with closing(_connect(db_path)) as db:
        for position, record in enumerate(eligible, 1):
            if limit and indexed >= limit:
                break
            count = index_release(db, cache, record)
            if count:
                indexed += 1
            if position % 50 == 0 or position == len(eligible):
                print(
                    f"{position}/{len(eligible)} descriptors; "
                    f"{db.execute('select count(*) from files').fetchone()[0]:,} AACID names",
                    flush=True,
                )
    return indexed


def lookup(name, db_path=DB):
    path = Path(db_path).resolve()
    if not path.is_file() or not str(name).startswith("aacid__"):
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            """select f.name,f.release,r.btih,r.name as torrent_name,r.group_name,
                      f.idx,f.size,f.extension,r.seeders,r.embargo,r.obsolete,r.added_at
               from files f join releases r on r.id=f.release where f.name=?""",
            (str(name),),
        ).fetchone()
    return dict(row) if row else None


def status(db_path=DB):
    path = Path(db_path).resolve()
    if not path.is_file():
        return {"ready": False}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return {
            "ready": True,
            "releases": db.execute("select count(*) from releases").fetchone()[0],
            "files": db.execute("select count(*) from files").fetchone()[0],
            "seeded_files": db.execute(
                "select count(*) from files f join releases r on r.id=f.release where r.seeders>0"
            ).fetchone()[0],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    cmd = sub.add_parser("build")
    cmd.add_argument("--inventory", type=Path, default=INVENTORY)
    cmd.add_argument("--cache", type=Path, default=CACHE)
    cmd.add_argument("--db", type=Path, default=DB)
    cmd.add_argument("--snapshot", default=SNAPSHOT_DATE)
    cmd.add_argument("--limit", type=int)
    sub.add_parser("status").add_argument("--db", type=Path, default=DB)
    lookup_cmd = sub.add_parser("lookup")
    lookup_cmd.add_argument("name")
    lookup_cmd.add_argument("--db", type=Path, default=DB)
    args = parser.parse_args()
    if args.action == "build":
        count = build(args.inventory, args.cache, args.db, args.snapshot, args.limit)
        print("indexed releases", count)
    elif args.action == "status":
        print(json.dumps(status(args.db), indent=2))
    else:
        print(json.dumps(lookup(args.name, args.db), indent=2))
