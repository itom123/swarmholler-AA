"""Import Elasticsearch JSON exports, one atomic shard at a time.

The ``import`` command builds each shard as a separate immutable store.
``add()`` remains for tests and legacy single-store fixtures.

python3 native_aa.py import aarecords__0.json.gz aarecords_journals__0.json.gz
python3 native_aa.py status
"""

import argparse

try:
    from isal import igzip as gzip
except ImportError:
    import gzip
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

import fsutil
from catalog_query import match_expression

try:
    from orjson import loads
except ImportError:
    loads = json.loads


DB = Path(__file__).resolve().with_name("native_aa.db")
SCHEMA = """
CREATE TABLE shards(sha256 TEXT PRIMARY KEY, name TEXT, records INTEGER);
CREATE TABLE items(rid BLOB UNIQUE NOT NULL, title TEXT, author TEXT, year TEXT,
 lang TEXT, format TEXT, content_type TEXT, filesize INTEGER, paths TEXT, doi TEXT, scimag_id INTEGER);
CREATE TABLE dois(doi TEXT COLLATE NOCASE, item INTEGER, PRIMARY KEY(doi,item)) WITHOUT ROWID;
CREATE TABLE releases(path TEXT UNIQUE NOT NULL);
CREATE VIRTUAL TABLE terms USING fts5(title,author,content='items',
 tokenize='unicode61 remove_diacritics 2',detail=column,columnsize=0);
"""


def rows(path):
    """Production dumps are JSONL. Some small development fixtures use arrays."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            if line.lstrip().startswith(b"["):
                yield from json.loads(line + stream.read())
                return
            yield loads(line)


def values(value):
    if not value:
        return []
    return value if isinstance(value, list) else [value]


def release_paths(src, data):
    records = []
    for key in (
        "additional_SLOW_DATA_IMPORTS_FOR_DUMPS",
        "additional_SLOW_DATA_IMPORTS",
        "additional",
    ):
        records = (src.get(key) or {}).get("torrent_paths") or []
        if records:
            break
    if not records:
        records = src.get("torrent_paths") or data.get("torrent_paths") or []
    if not records:
        records = values((data.get("classifications_unified") or {}).get("torrent"))
    for record in records:
        if isinstance(record, str):
            record = {"torrent_path": record}
        if record.get("torrent_path"):
            yield record


def source_links(src, rid):
    """Bind release-specific identifiers only to their verified source hash."""
    scimag = set()
    files = {}
    if not isinstance(rid, bytes):
        return None, files
    digest = rid.hex()
    for row in src.get("source_records") or ():
        kind = row.get("source_type") or ""
        record = row.get("source_record") or {}
        identified = record.get("md5") or (
            record.get("requested_value")
            if record.get("requested_key") == "md5"
            else None
        )
        if not isinstance(identified, str) or identified.lower() != digest:
            continue
        # File references are stored in different source-specific shapes.
        # The parent must match this MD5 and no child may contradict it.
        children = [record.get(k) for k in ("aac_file", "aa_ia_file", "duxiu_file")]
        if kind == "aac_upload":
            children.extend(record.get("files") or [])
        for child in children:
            if not isinstance(child, dict):
                continue
            folder, aacid = child.get("data_folder"), child.get("aacid")
            if not folder or not aacid:
                continue
            md5 = child.get("md5") or (child.get("metadata") or {}).get("md5")
            if md5 and str(md5).lower() != digest:
                continue
            release = folder.rsplit("/", 1)[-1].removesuffix(".torrent") + ".torrent"
            files.setdefault(release, set()).add(aacid)
        if kind == "lgli_file":
            number = record.get("scimag_id")
            if number and str(number).isdigit() and 0 < int(number) < 2**63:
                scimag.add(int(number))
        if (
            kind.startswith("aac_")
            and record.get("file_aacid")
            and record.get("file_data_folder")
        ):
            name = (
                record["file_data_folder"].rsplit("/", 1)[-1].removesuffix(".torrent")
                + ".torrent"
            )
            files.setdefault(name, set()).add(record["file_aacid"])
    return (next(iter(scimag)) if len(scimag) == 1 else None), files


def record_key(key):
    if re.fullmatch(r"(?:md5:)?[a-f0-9]{32}", key, re.I):
        return bytes.fromhex(key[-32:])
    if key.lower().startswith("doi:"):
        return key.lower()
    return key


def ingest(db, path):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if db.execute("SELECT 1 FROM shards WHERE sha256=?", (digest,)).fetchone():
        return 0
    releases = {
        name: key for key, name in db.execute("SELECT rowid,path FROM releases")
    }
    count = 0
    with db:
        for raw in rows(path):
            src = raw.get("_source", raw)
            data = src["file_unified_data"]
            key = src.get("id") or raw.get("_id")
            if not key:
                raise ValueError("Missing Anna's Archive ID")
            rid = record_key(key)
            scimag_id, aac_files = source_links(src, rid)
            paths = []
            for entry in release_paths(src, data):
                name = entry["torrent_path"]
                if name not in releases:
                    releases[name] = db.execute(
                        "INSERT INTO releases VALUES(?)", (name,)
                    ).lastrowid
                extra = {
                    k: v
                    for k, v in entry.items()
                    if k
                    not in ("torrent_path", "collection", "file_level1", "file_level2")
                }
                parts = [
                    releases[name],
                    entry.get("collection", ""),
                    entry.get("file_level1", ""),
                    entry.get("file_level2", ""),
                ]
                if not parts[2] and aac_files:
                    candidates = aac_files.get(name.rsplit("/", 1)[-1], ())
                    if len(candidates) == 1:
                        parts[2] = next(iter(candidates))
                if extra:
                    parts.append(extra)
                paths.append(parts)
            title = data.get("title_best") or ""
            author = data.get("author_best") or ""
            lang = ",".join(
                values(
                    data.get("most_likely_language_codes") or data.get("language_codes")
                )
            )
            dois = values((data.get("identifiers_unified") or {}).get("doi"))
            if key.lower().startswith("doi:"):
                dois = [key[4:], *dois]
            entry = db.execute(
                """INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(rid) DO NOTHING""",
                (
                    rid,
                    title,
                    author,
                    data.get("year_best"),
                    lang,
                    data.get("extension_best"),
                    data.get("content_type_best"),
                    data.get("filesize_best"),
                    json.dumps(paths, ensure_ascii=False, separators=(",", ":"))
                    if paths
                    else None,
                    dois[0] if dois else None,
                    scimag_id,
                ),
            )
            if not entry.rowcount:
                continue
            item = entry.lastrowid
            db.execute(
                "INSERT INTO terms(rowid,title,author) VALUES(?,?,?)",
                (item, title, author),
            )
            for doi in dois:
                db.execute(
                    "INSERT OR IGNORE INTO dois VALUES(?,?)",
                    (doi.strip().lower(), item),
                )
            count += 1
            if count % 100000 == 0:
                print(path.name, count, "new records pending commit", flush=True)
        if not count and not db.execute("SELECT 1 FROM items LIMIT 1").fetchone():
            raise ValueError("No records found")
        db.execute("INSERT INTO shards VALUES(?,?,?)", (digest, path.name, count))
    return count


def databases():
    if DB.exists():
        yield DB
    pattern = re.compile(
        re.escape(DB.name) + r"\.aarecords(?:_journals)?__\d+\.json\.gz\.db"
    )
    for path in sorted(DB.parent.glob(DB.name + ".*.db")):
        if pattern.fullmatch(path.name):
            yield path


def _shard_destination(path):
    return DB if not DB.exists() else DB.with_name(DB.name + "." + path.name + ".db")


def import_shard(path):
    """Keep immutable export shards separate so searches never block a large import."""
    if not re.fullmatch(r"aarecords(?:_journals)?__\d+\.json\.gz", path.name):
        raise ValueError("Unknown native export")
    if _shard_destination(path).exists():
        return 0
    fsutil.cleanup_stale_temp(DB.parent)
    with tempfile.TemporaryDirectory(
        dir=DB.parent, prefix=".swarmholler-build-"
    ) as folder:
        target = Path(folder) / "build.db"
        with closing(sqlite3.connect(target)) as db:
            db.executescript(
                "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-393216;"
                + SCHEMA
            )
            count = ingest(db, path)
            db.execute("INSERT INTO terms(terms,rank) VALUES('integrity-check',1)")
            db.commit()
        dest = _shard_destination(path)
        if dest.exists():
            return 0
        fsutil.cleanup_stale_temp(DB.parent)
        fsutil.fsync_path(target)
        fsutil.publish(target, dest)
    return count


def add(path):
    """Legacy single-store import retained for tests and small fixtures only."""
    path = Path(path)
    if DB.exists():
        with closing(sqlite3.connect(DB, timeout=60)) as db:
            db.execute("PRAGMA cache_size=-131072")
            return ingest(db, path)
    with tempfile.TemporaryDirectory(
        dir=DB.parent, prefix=".swarmholler-build-"
    ) as folder:
        target = Path(folder) / "new.db"
        with closing(sqlite3.connect(target)) as db:
            db.executescript("PRAGMA cache_size=-131072;" + SCHEMA)
            count = ingest(db, path)
        fsutil.fsync_path(target)
        fsutil.publish(target, DB)
        return count


def hit(db, row):
    rid = row["rid"]
    md5 = rid.hex() if isinstance(rid, bytes) else ""
    if md5:
        rid = "md5:" + md5
    paths = []
    for num, collection, first, second, *other in json.loads(row["paths"] or "[]"):
        path = db.execute("SELECT path FROM releases WHERE rowid=?", (num,)).fetchone()[
            0
        ]
        paths.append(
            dict(
                torrent_path=path,
                collection=collection,
                file_level1=first,
                file_level2=second,
                **(other[0] if other else {}),
            )
        )
    return {
        **{
            k: row[k] or ""
            for k in (
                "title",
                "author",
                "lang",
                "format",
                "content_type",
                "year",
                "filesize",
            )
        },
        "source_id": rid,
        "record_id": rid,
        "md5": md5,
        "doi": row["doi"] or "",
        "torrent_paths": paths,
        "scimag_id": row["scimag_id"],
    }


def _interleave(lanes):
    merged = []
    longest = max((len(lane) for lane in lanes), default=0)
    for index in range(longest):
        for lane in lanes:
            if index < len(lane):
                merged.append(lane[index])
    return merged


def search(q="", title="", author="", offset=0, limit=40):
    paths = list(databases())
    if not paths:
        return []
    deadline = time.monotonic() + 2.0
    if limit < 0:
        result = []
        for path in paths:
            result.extend(_query(path, q, title, author, 0, -1, deadline))
        return result
    target = offset + limit
    lanes = [[] for _ in paths]
    exhausted = [False] * len(paths)
    quota = max(1, math.ceil(target / len(paths)))
    while True:
        for index, path in enumerate(paths):
            if exhausted[index]:
                continue
            chunk = _query(
                path,
                q,
                title,
                author,
                len(lanes[index]),
                quota,
                deadline,
            )
            lanes[index].extend(chunk)
            if len(chunk) < quota:
                exhausted[index] = True
        merged = _interleave(lanes)
        if len(merged) >= target or all(exhausted):
            return merged[offset:target]
        quota *= 2


def search_digests(digests):
    """Batch exact record lookups by 32-hex digest, one query per shard chunk."""
    wanted = sorted(
        {
            str(value).lower()
            for value in digests
            if re.fullmatch(r"[0-9a-fA-F]{32}", str(value))
        }
    )
    result = {digest: [] for digest in wanted}
    if not wanted:
        return result
    deadline = time.monotonic() + 2.0
    for path in databases():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
            db.row_factory = sqlite3.Row
            for start in range(0, len(wanted), 400):
                chunk = wanted[start : start + 400]
                marks = ",".join("?" for _ in chunk)
                rows = db.execute(
                    f"SELECT * FROM items WHERE rid IN ({marks})",
                    [bytes.fromhex(value) for value in chunk],
                ).fetchall()
                for row in rows:
                    item = hit(db, row)
                    digest = item.get("md5", "")
                    if digest in result:
                        result[digest].append(item)
    return result


def _query(path, q, title, author, offset, limit, deadline=None):
    term = q.strip()
    identifier = False
    def run(allow_identifier):
        nonlocal term
        clauses = []
        params = []
        outer_offset = offset
        search_term = term
        doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", search_term, flags=re.I)
        if re.fullmatch(r"10\.\d{4,9}/\S+", doi):
            clauses.append("items.rowid IN (SELECT item FROM dois WHERE doi=?)")
            params.append(doi.lower())
            search_term = ""
        elif allow_identifier and re.fullmatch(
            r"(?:md5:)?[a-f0-9]{32}|[a-z0-9_]+:\S+", search_term, re.I
        ):
            clauses.append("rid=?")
            params.append(record_key(search_term))
            search_term = ""
        expression = match_expression(search_term, title, author)
        if expression:
            clauses.append(
                "items.rowid IN (SELECT rowid FROM terms WHERE terms MATCH ? LIMIT ? OFFSET ?)"
            )
            if len(clauses) > 1:
                params.extend([expression, -1, 0])
            else:
                params.extend([expression, limit, offset])
                outer_offset = 0
        if not clauses:
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if deadline is not None:
                db.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM items WHERE " + " AND ".join(clauses) + " LIMIT ? OFFSET ?",
                [*params, limit, outer_offset],
            ).fetchall()
            return [hit(db, row) for row in rows]

    identifier = bool(
        re.fullmatch(r"[a-z0-9_]+:\S+", term, re.I)
        and not re.fullmatch(r"(?:md5:)?[a-f0-9]{32}", term, re.I)
    )
    rows = run(True)
    if rows or not identifier:
        return rows
    return run(False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("import").add_argument("files", nargs="+", type=Path)
    sub.add_parser("status")
    args = parser.parse_args()
    if args.action == "import":
        for path in args.files:
            print(path, import_shard(path), "new records", flush=True)
    else:
        for path in databases():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                for name, count in db.execute("SELECT name,records FROM shards"):
                    print(name, count)
