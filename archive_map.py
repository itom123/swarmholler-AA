"""Incrementally index MD5-named files in an Anna's Archive torrent inventory.

    python3 archive_map.py import torrents.json aa-index/
    python3 archive_map.py lookup 0048693a3b241bf744f8b4d36e21dc5b

Only local files are read. A name containing a hash is a candidate until the
actual downloaded bytes have also been verified.
"""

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

import fsutil

DB = Path(__file__).resolve().with_name("archive_map.db")
LOCK = Path(__file__).resolve().parent / "manifests" / "mirror.lock"
HASH = re.compile(rb"(?<![0-9a-f])([0-9a-f]{32})(?![0-9a-f])", re.IGNORECASE)
FILE = re.compile(rb"^ *([0-9]+)\|\./(.+)$")
SIZE = re.compile(rb"^ *\|[^\r\n]*\(([0-9,]+)\)$")


def entries(path, btih):
    """Stream aria2's own one-based selection order. Consume through EOF."""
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
            select btih,name,idx as "index",size,lower(hex(md5)) as md5,group_name,url,extension
            from files join releases on releases.id=files.release
            where md5=? order by name,idx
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
    args = parser.parse_args()
    if args.action == "lookup":
        print(json.dumps(lookup(args.md5), indent=2))
    else:
        try:
            with fsutil.manifest_lock(LOCK):
                errors = build(args.inventory, args.paths)
        except BlockingIOError:
            print("Another manifest tool is running.", file=sys.stderr)
            sys.exit(1)
        sys.exit(int(bool(errors)))
