"""MD5 -> torrent byte-offset map from Anna's Archive byte-offset metadata."""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import bencode_stream
from data_home import data_root
import fsutil

ROOT = data_root()
DB = ROOT / "byteoffset_map.db"
INVENTORY = ROOT / "aa-index" / "torrents.json"
CACHE = ROOT / "manifests"
TAR_HEADER = 512


def records(path):
    from compression.zstd import ZstdFile

    with Path(path).open("rb") as raw, ZstdFile(raw, "rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            metadata = item.get("metadata") or {}
            digest = str(metadata.get("md5") or "").lower()
            torrent = str(metadata.get("torrent_filename") or "")
            start = metadata.get("byte_start")
            if (
                re.fullmatch(r"[0-9a-f]{32}", digest)
                and torrent
                and isinstance(start, int)
                and start >= 0
            ):
                yield digest, torrent, start


def build(metadata_path, inventory_path=INVENTORY, db_path=DB, limit=None):
    inventory = json.loads(Path(inventory_path).read_bytes())
    by_name = {
        str(row.get("display_name") or ""): str(row["btih"]).lower()
        for row in inventory
        if row.get("display_name") and row.get("btih")
    }
    final = Path(db_path).resolve()
    final.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=final.parent) as folder:
        tmp = Path(folder) / "build.db"
        with closing(sqlite3.connect(tmp)) as db:
            db.executescript(
                """pragma journal_mode=off; pragma synchronous=off; pragma temp_store=memory;
                   pragma cache_size=-262144;
                   create table byteoffsets(
                       md5 blob primary key,
                       btih blob not null,
                       byte_start integer not null
                   ) without rowid;
                   create table meta(k text primary key, v text);"""
            )
            db.execute(
                "create index offset_torrent on byteoffsets(btih,byte_start)"
            )
            batch = []
            count = unmatched = seen = 0
            started = time.monotonic()
            for digest, torrent, start in records(metadata_path):
                seen += 1
                if limit and seen > limit:
                    break
                btih = by_name.get(torrent)
                if not btih or not re.fullmatch(r"[0-9a-f]{40}", btih):
                    unmatched += 1
                    continue
                batch.append((bytes.fromhex(digest), bytes.fromhex(btih), int(start)))
                if len(batch) >= 50000:
                    with db:
                        db.executemany(
                            "insert or ignore into byteoffsets(md5,btih,byte_start) values(?,?,?)",
                            batch,
                        )
                    count += len(batch)
                    batch.clear()
                    if count % 1000000 < 50000:
                        print(
                            f"{count:,} offsets, {unmatched:,} unmatched, "
                            f"{time.monotonic() - started:.1f}s",
                            flush=True,
                        )
            if batch:
                with db:
                    db.executemany(
                        "insert or ignore into byteoffsets(md5,btih,byte_start) values(?,?,?)",
                        batch,
                    )
                count += len(batch)
            total = db.execute("select count(*) from byteoffsets").fetchone()[0]
            with db:
                db.executemany(
                    "insert or replace into meta values(?,?)",
                    [
                        ("count", str(total)),
                        ("seen", str(seen)),
                        ("unmatched", str(unmatched)),
                        ("source", str(Path(metadata_path).name)),
                    ],
                )
            db.commit()
        fsutil.fsync_path(tmp)
        fsutil.replace_with_retry(tmp, final)
    return {"count": total, "seen": seen, "unmatched": unmatched}


def _connect(db_path=DB):
    path = Path(db_path).resolve()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def lookup(md5, db_path=DB):
    if not re.fullmatch(r"[0-9a-fA-F]{32}", str(md5 or "")):
        return None
    path = Path(db_path)
    if not path.is_file():
        return None
    try:
        with closing(_connect(path)) as db:
            row = db.execute(
                "select lower(hex(md5)) as md5,lower(hex(btih)) as btih,byte_start from byteoffsets where md5=?",
                (bytes.fromhex(md5),),
            ).fetchone()
        return dict(row) if row else None
    except sqlite3.Error:
        return None


def size(md5, db_path=DB):
    if not re.fullmatch(r"[0-9a-fA-F]{32}", md5) or not Path(db_path).is_file():
        return 0
    try:
        with closing(_connect(db_path)) as db:
            row = db.execute(
                "select (select min(n.byte_start) from byteoffsets n where n.btih=b.btih and n.byte_start>b.byte_start)"
                "-b.byte_start from byteoffsets b where b.md5=?",
                (bytes.fromhex(md5),),
            ).fetchone()
    except sqlite3.Error:
        return 0
    return max(0, (row and row[0] or 0) - TAR_HEADER)


@lru_cache(maxsize=512)
def _layout(btih, torrent_path, mtime_ns, size):
    name, files = bencode_stream.read_torrent(torrent_path)
    starts = []
    cursor = 0
    for _, length in files:
        starts.append(cursor)
        cursor += int(length)
    return tuple(starts), cursor


def locate(md5, cache_dir=CACHE, db_path=DB):
    row = lookup(md5, db_path)
    if not row:
        return None
    btih = row["btih"]
    torrent_path = Path(cache_dir) / (btih + ".torrent")
    if not torrent_path.is_file():
        return None
    stat = torrent_path.stat()
    starts, total = _layout(btih, str(torrent_path), stat.st_mtime_ns, stat.st_size)
    start = int(row["byte_start"])
    if start < 0 or start >= total:
        return None
    index = bisect.bisect_right(starts, start) - 1
    next_row = None
    try:
        with closing(_connect(Path(db_path))) as db:
            next_row = db.execute(
                "select min(byte_start) from byteoffsets where btih=? and byte_start>?",
                (bytes.fromhex(btih), start),
            ).fetchone()[0]
    except sqlite3.Error:
        next_row = None
    return {
        "md5": row["md5"],
        "btih": btih,
        "byte_start": start,
        "index": index + 1,
        "offset": start - starts[index],
        "next_start": next_row,
        "window": (int(next_row) - start) if next_row is not None else None,
    }


@lru_cache(maxsize=512)
def _piece_length(torrent_path, mtime_ns, size):
    return bencode_stream.piece_length(torrent_path)


def load(md5, cache_dir=CACHE, db_path=DB, hint=0):
    located = locate(md5, cache_dir, db_path)
    if not located:
        return 0
    path = Path(cache_dir) / (located["btih"] + ".torrent")
    try:
        stat = path.stat()
        length = _piece_length(str(path), stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError):
        return 0
    last = located["byte_start"] + max(1, int(located["window"] or hint or 1)) - 1
    return (last // length - located["byte_start"] // length + 1) * length


def status(db_path=DB):
    path = Path(db_path)
    if not path.is_file():
        return {"ready": False}
    try:
        with closing(_connect(path)) as db:
            meta = dict(db.execute("select k,v from meta").fetchall())
            count = db.execute("select count(*) from byteoffsets").fetchone()[0]
        return {"ready": True, "count": count, **{k: v for k, v in meta.items() if k != "count"}}
    except sqlite3.Error as exc:
        return {"ready": False, "error": str(exc)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    cmd = sub.add_parser("build")
    cmd.add_argument("metadata", type=Path)
    cmd.add_argument("--inventory", type=Path, default=INVENTORY)
    cmd.add_argument("--db", type=Path, default=DB)
    cmd.add_argument("--limit", type=int)
    sub.add_parser("status").add_argument("--db", type=Path, default=DB)
    cmd = sub.add_parser("lookup")
    cmd.add_argument("md5")
    cmd.add_argument("--db", type=Path, default=DB)
    args = parser.parse_args()
    if args.action == "build":
        print(json.dumps(build(args.metadata, args.inventory, args.db, args.limit), indent=2))
    elif args.action == "status":
        print(json.dumps(status(args.db), indent=2))
    else:
        print(json.dumps(locate(args.md5, CACHE, args.db), indent=2))
