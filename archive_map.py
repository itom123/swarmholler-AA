"""Incrementally index MD5-named files in an Anna's Archive torrent inventory.

    python3 archive_map.py import torrents.json aa-index/
    python3 archive_map.py lookup 0048693a3b241bf744f8b4d36e21dc5b

Only local files are read. A name containing a hash is a candidate until the
actual downloaded bytes have also been verified.
"""

import functools
import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

from data_home import data_root
import fsutil

ROOT = data_root()
DB = ROOT / "archive_map.db"
LOCK = ROOT / "manifests" / "mirror.lock"
INVENTORY = ROOT / "aa-index" / "torrents.json"
HASH = re.compile(rb"(?<![0-9a-f])([0-9a-f]{32})(?![0-9a-f])", re.IGNORECASE)
FILE = re.compile(rb"^ *([0-9]+)\|\./(.+)$")
SIZE = re.compile(rb"^ *\|[^\r\n]*\(([0-9,]+)\)$")


def entries(path, btih):
    with subprocess.Popen(
        ["aria2c", "--no-conf", "--show-files=true", str(path.resolve())],
        env={**os.environ, "LC_ALL": "C"},
        stdout=subprocess.PIPE,
    ) as proc:
        timed_out = threading.Event()

        def expire():
            timed_out.set()
            if proc.poll() is None:
                proc.kill()

        timer = threading.Timer(45.0, expire)
        timer.daemon = True
        timer.start()
        try:
            seen = False
            index = 0
            for raw in proc.stdout:
                line = raw.rstrip(b"\r\n")
                if line.startswith(b"Info Hash: "):
                    if seen or line[11:].lower() != btih.encode():
                        raise ValueError("Torrent infohash mismatch")
                    seen = True
                    continue
                match = FILE.fullmatch(line)
                if not match:
                    continue
                index += 1
                if not seen or int(match[1]) != index:
                    raise ValueError("Invalid torrent file order")
                size = SIZE.fullmatch(next(proc.stdout, b"").rstrip(b"\r\n"))
                if not size:
                    raise ValueError("Missing torrent file length")
                name = match[2].rsplit(b"/", 1)[-1]
                candidates = HASH.findall(name)
                if len(candidates) != 1:
                    continue
                ext = re.search(rb"[.]([a-zA-Z0-9]{1,12})$", name)
                yield (
                    index,
                    int(size[1].replace(b",", b"")),
                    candidates[0].decode().lower(),
                    ext[1].decode().lower() if ext else "",
                )
            if timed_out.is_set():
                raise TimeoutError("Torrent listing timed out after 45 seconds")
            if proc.wait() or not seen or not index:
                raise ValueError("Incomplete torrent listing")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            try:
                proc.wait(timeout=5)
            except (subprocess.TimeoutExpired, TypeError):
                pass


def select(path, hit):
    found = None
    for idx, size, digest, _ in entries(path, hit["btih"]):
        if (idx, size, digest) == (hit["index"], hit["size"], hit["md5"]):
            found = (idx, size)
    if not found:
        raise ValueError("Manifest does not match selected file")
    return found


def lookup(md5):
    if not DB.is_file() or not re.fullmatch("[a-fA-F0-9]{32}", md5):
        return []
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in db.execute(
                """
            select releases.btih as btih,releases.name as name,idx as "index",size,lower(hex(md5)) as md5,
            releases.group_name as group_name,releases.url as url,files.extension as extension
            ,coalesce(s.seeders,0) as seeders,coalesce(s.embargo,0) as embargo,
            coalesce(s.added_at,'') as added_at,coalesce(s.obsolete,0) as obsolete
            from files join releases on releases.id=files.release
            left join release_stats s on s.btih=releases.btih
            where md5=? order by coalesce(s.seeders,0) desc,name,idx
        """,
                (bytes.fromhex(md5),),
            )
        ]


def inventory(path):
    mapping = {}
    for r in json.loads(path.read_bytes()):
        h = r["btih"].lower()
        if not re.fullmatch("[0-9a-f]{40}", h):
            raise ValueError("Bad inventory infohash")
        for key in (
            r["display_name"],
            h + ".torrent",
            r["url"].split("/torrents/")[-1],
            (r["group_name"], r["display_name"]),
        ):
            ref = (h, r["display_name"], r["group_name"], r["url"])
            if mapping.setdefault(key, ref) != ref:
                mapping[key] = None
    return mapping


STATS_SCHEMA = """
create table if not exists release_stats(
    btih text primary key,
    display_name text not null default '',
    group_name text not null default '',
    seeders integer not null default 0,
    leechers integer not null default 0,
    completed integer not null default 0,
    embargo integer not null default 0,
    obsolete integer not null default 0,
    partially_broken integer not null default 0,
    added_at text not null default '',
    stats_scraped_at text not null default '',
    data_size integer not null default 0,
    num_files integer not null default 0
);
create index if not exists release_stats_seeders on release_stats(seeders);
"""


def sync_stats(inventory_path=INVENTORY, db_path=DB):
    records = json.loads(Path(inventory_path).read_bytes())
    with closing(sqlite3.connect(db_path, timeout=30)) as db:
        db.execute("pragma journal_mode=wal")
        db.executescript(STATS_SCHEMA)
        with db:
            db.executemany(
                """insert into release_stats(btih,display_name,group_name,seeders,leechers,
                       completed,embargo,obsolete,partially_broken,added_at,stats_scraped_at,
                       data_size,num_files)
                   values(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   on conflict(btih) do update set display_name=excluded.display_name,
                       group_name=excluded.group_name,seeders=excluded.seeders,
                       leechers=excluded.leechers,completed=excluded.completed,
                       embargo=excluded.embargo,obsolete=excluded.obsolete,
                       partially_broken=excluded.partially_broken,added_at=excluded.added_at,
                       stats_scraped_at=excluded.stats_scraped_at,
                       data_size=excluded.data_size,num_files=excluded.num_files""",
                [
                    (
                        str(r["btih"]).lower(),
                        str(r.get("display_name") or ""),
                        str(r.get("group_name") or ""),
                        int(r.get("seeders") or 0),
                        int(r.get("leechers") or 0),
                        int(r.get("completed") or 0),
                        1 if r.get("embargo") else 0,
                        1 if r.get("obsolete") else 0,
                        1 if r.get("partially_broken") else 0,
                        str(r.get("added_to_torrents_list_at") or "")[:10],
                        str(r.get("stats_scraped_at") or ""),
                        int(r.get("data_size") or 0),
                        int(r.get("num_files") or 0),
                    )
                    for r in records
                ],
            )
    return len(records)


def size(md5):
    if not DB.is_file() or not re.fullmatch("[a-fA-F0-9]{32}", md5):
        return 0
    try:
        with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("select size from files where md5=? limit 1", (bytes.fromhex(md5),)).fetchone()
    except sqlite3.Error:
        return 0
    return row[0] if row else 0


def _state_of(path):
    found = []
    for name in (path, path.with_name(path.name + "-wal")):
        try:
            stat = name.stat()
        except OSError:
            found.append(None)
        else:
            found.append((stat.st_mtime_ns, stat.st_size))
    return tuple(found)


@functools.lru_cache(maxsize=30_000)
def _release_meta(btih, path, _state):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("select * from release_stats where btih=?", (btih,)).fetchone()
    return dict(row) if row else None


def release_meta(btih, db_path=DB):
    if not btih:
        return None
    path = Path(db_path).resolve()
    if not path.is_file():
        return None
    try:
        found = _release_meta(str(btih).lower(), path, _state_of(path))
    except sqlite3.Error:
        return None
    return dict(found) if found else None


def is_parked_btih(btih, db_path=DB):
    from release_policy import is_parked

    meta = release_meta(btih, db_path)
    return bool(meta and is_parked(meta))


def add(db, path, ref):
    rows = [
        (bytes.fromhex(digest), idx, size, ext)
        for idx, size, digest, ext in entries(path, ref[0])
    ]
    with db:
        cursor = db.execute(
            "insert or ignore into releases(btih,name,group_name,url) values(?,?,?,?)",
            ref,
        )
        if not cursor.rowcount:
            return None
        release = cursor.lastrowid
        return db.executemany(
            "insert into files values(?,?,?,?,?)",
            ((digest, release, idx, size, ext) for digest, idx, size, ext in rows),
        ).rowcount


def build(source, paths):
    names = inventory(source)
    errors = 0
    with closing(sqlite3.connect(DB, timeout=30)) as db:
        db.execute("pragma journal_mode=wal")
        db.executescript("""
            create table if not exists releases(id integer primary key,btih text unique,name text,group_name text,url text);
            create table if not exists files(md5 blob,release integer,idx integer,size integer,extension text,primary key(md5,release,idx)) without rowid;
        """)
        db.executescript(STATS_SCHEMA)
        for arg in paths:
            for path in arg.rglob("*.torrent") if arg.is_dir() else [arg]:
                ref = names.get(path.name)
                try:
                    if not ref:
                        raise ValueError("Name absent or ambiguous in inventory")
                    count = add(db, path, ref)
                    if count is not None:
                        print(path, count, flush=True)
                except (ValueError, OSError) as exc:
                    errors += 1
                    print(path, exc, file=sys.stderr)
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    cmd = subs.add_parser("import")
    cmd.add_argument("inventory", type=Path)
    cmd.add_argument("paths", nargs="+", type=Path)
    subs.add_parser("lookup").add_argument("md5")
    cmd = subs.add_parser("stats")
    cmd.add_argument("inventory", type=Path, nargs="?", default=INVENTORY)
    args = parser.parse_args()
    if args.action == "lookup":
        print(json.dumps(lookup(args.md5), indent=2))
    elif args.action == "stats":
        print("synced release stats", sync_stats(args.inventory))
    else:
        try:
            with fsutil.manifest_lock(LOCK):
                errors = build(args.inventory, args.paths)
        except BlockingIOError:
            print("Another manifest tool is running.", file=sys.stderr)
            sys.exit(1)
        sys.exit(int(bool(errors)))
