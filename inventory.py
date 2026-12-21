"""Small live summary of the local catalogs. No network requests."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import aa_dois
import federation
import mirror_manifests
import native_aa
import scimag

ROOT = Path(__file__).resolve().parent
_COUNT_CACHE = {}
_SHARD_CACHE = {}


def _stamp(path):
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns


def _catalog_count(kind, path, table):
    key = _stamp(path)
    if key not in _COUNT_CACHE:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            _COUNT_CACHE[key] = db.execute(
                f"SELECT count(*) FROM {table}"
            ).fetchone()[0]
    return _COUNT_CACHE[key]


def _shard_counts(path):
    key = _stamp(path)
    if key not in _SHARD_CACHE:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            _SHARD_CACHE[key] = dict(db.execute("select name,records from shards"))
    return _SHARD_CACHE[key]


def progress():
    info = []
    for source in ("journals.log", "first-book.log", "sync.log"):
        candidates = [ROOT / "aa-index" / source]
        if source == "sync.log":
            candidates.extend([ROOT / "sync.log", ROOT / "aa_sync.log"])
        else:
            candidates.append(ROOT / source)
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is None:
            continue
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 65536))
            text = stream.read().decode("utf8", "replace")
        if source == "sync.log":
            steps = re.findall(
                r"^(aarecords[^ ]+) (\d+) new records pending commit", text, re.M
            )
            if steps and "Traceback" not in text:
                name, n = steps[-1]
                info.append((name, "importing", int(n)))
            if "Traceback" in text or "Paused before" in text:
                info.append(("sync.log", "check log", 0))
        if "Status Legend:" in text:
            text = text.rsplit("Status Legend:", 1)[1]
        steps = re.findall(
            r"\((\d+)%\) CN:[^\n]*\nFILE: [^\n]*?/(aarecords[^/\s]+[.]json[.]gz)",
            text,
            re.S,
        )
        if steps:
            info.append((steps[-1][1], "download", int(steps[-1][0])))
    return info


def report():
    data = {}
    for k in federation.installed():
        if k == "native":
            continue
        table = "papers" if k in ("arxiv", "iacr") else "books"
        data[k] = _catalog_count(k, federation.DATABASES[k], table)
    shards = {}
    for file in native_aa.databases():
        shards.update(_shard_counts(file))
    if shards:
        data["native"] = sum(shards.values())
    return dict(
        catalogs=data,
        manifests=mirror_manifests.status(),
        progress=[row for row in progress() if row[0] not in shards],
        shards=shards,
        scimag=scimag.status()["count"],
        scihub=aa_dois.status().get("indexed", 0),
    )


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
