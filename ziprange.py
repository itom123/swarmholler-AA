"""Partial ZIP access for Sci-Hub container jobs.

Only the ZIP end record, central directory and one selected member's compressed
bytes are fetched through the worker's ranged BitTorrent path.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import struct
import tempfile
import time
import zlib
from contextlib import closing
from pathlib import Path

import sg_tunnel

ROOT = Path(__file__).resolve().parent
DEFAULT_CACHE = ROOT / "zip_cache.db"
TAIL_BYTES = 128 * 1024
MAX_EXTRA_GUESS = 4096


class ZipRangeError(ValueError):
    pass


def cache_path():
    return Path(os.environ.get("SWARMHOLLER_ZIP_CACHE") or DEFAULT_CACHE)


def _connect():
    db = sqlite3.connect(cache_path(), timeout=30)
    db.execute("pragma journal_mode=wal")
    db.execute(
        """create table if not exists directories(
               key text primary key, btih text not null, zip_index integer not null,
               zip_size integer not null, entries_json text not null, created_at real not null)"""
    )
    return db


def _cache_get(key):
    path = cache_path()
    if not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path, timeout=30)) as db:
            row = db.execute("select entries_json from directories where key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None


def _cache_put(key, btih, index, size, entries):
    with closing(_connect()) as db:
        with db:
            db.execute(
                "insert or replace into directories(key,btih,zip_index,zip_size,entries_json,created_at) values(?,?,?,?,?,?)",
                (key, btih, int(index), int(size), json.dumps(entries, separators=(",", ":")), time.time()),
            )


def parse_eocd(tail, tail_offset):
    """Return (central_offset, central_size, entries) for a normal ZIP."""
    pos = tail.rfind(b"PK\x05\x06", max(0, len(tail) - 65557))
    if pos < 0 or len(tail) - pos < 22:
        raise ZipRangeError("ZIP end-of-central-directory record not found")
    fields = struct.unpack_from("<4s4H2IH", tail, pos)
    disks, cd_disk, entries_disk, entries_total, cd_size, cd_offset, comment_len = fields[1:]
    if disks != 0 or cd_disk != 0 or entries_disk != entries_total:
        raise ZipRangeError("multi-disk ZIP is not supported")
    if entries_total == 0xFFFF or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
        raise ZipRangeError("ZIP64 central directory is not supported")
    if cd_offset + cd_size > tail_offset + len(tail):
        raise ZipRangeError("central directory lies beyond ZIP file length")
    return int(cd_offset), int(cd_size), int(entries_total)


def parse_central_directory(data, expected_entries):
    entries = []
    pos = 0
    while pos + 46 <= len(data) and data[pos : pos + 4] == b"PK\x01\x02":
        fields = struct.unpack_from("<4s6H3I5H2I", data, pos)
        (
            _sig,
            made_by,
            needed,
            flags,
            method,
            mtime,
            mdate,
            crc,
            compressed,
            uncompressed,
            name_len,
            extra_len,
            comment_len,
            disk_start,
            internal_attr,
            external_attr,
            local_offset,
        ) = fields
        end = pos + 46 + name_len + extra_len + comment_len
        if end > len(data):
            raise ZipRangeError("truncated central-directory entry")
        raw_name = data[pos + 46 : pos + 46 + name_len]
        name = raw_name.decode("utf-8" if flags & 0x800 else "cp437", "replace")
        extra = data[pos + 46 + name_len : pos + 46 + name_len + extra_len]
        cursor = 0
        while cursor + 4 <= len(extra):
            tag, size = struct.unpack_from("<HH", extra, cursor)
            body = extra[cursor + 4 : cursor + 4 + size]
            cursor += 4 + size
            if tag == 0x0001 and len(body) >= 8:
                values = [struct.unpack_from("<Q", body, i)[0] for i in range(0, len(body) - 7, 8)]
                at = 0
                if uncompressed == 0xFFFFFFFF and at < len(values):
                    uncompressed = values[at]
                    at += 1
                if compressed == 0xFFFFFFFF and at < len(values):
                    compressed = values[at]
                    at += 1
                if local_offset == 0xFFFFFFFF and at < len(values):
                    local_offset = values[at]
        entries.append(
            {
                "name": name,
                "flags": flags,
                "method": method,
                "crc": crc,
                "compressed_size": int(compressed),
                "uncompressed_size": int(uncompressed),
                "local_offset": int(local_offset),
                "directory": name.endswith("/"),
            }
        )
        pos = end
    if expected_entries and len(entries) != expected_entries:
        raise ZipRangeError(
            f"central directory entry count {len(entries)} does not match {expected_entries}"
        )
    return entries


def _key(btih, index, size):
    return f"{str(btih).lower()}:{int(index)}:{int(size)}"


def directory(manifest_path, zip_index, zip_size, btih, timeout, fetch=None):
    """Return parsed central-directory entries, cached on disk by descriptor+index+size."""
    key = _key(btih, zip_index, zip_size)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    fetch = fetch or sg_tunnel.fetch_torrent_range
    tail_len = min(int(zip_size), TAIL_BYTES)
    tail_start = int(zip_size) - tail_len
    with tempfile.TemporaryDirectory(prefix=".ziprange-") as tmp:
        work = Path(tmp)
        tail_file = work / "tail.bin"
        fetch(manifest_path, zip_index, tail_start, tail_len, tail_file, timeout)
        tail = tail_file.read_bytes()
    if len(tail) != tail_len:
        raise ZipRangeError("short ZIP tail read")
    central_offset, central_size, expected = parse_eocd(tail, tail_start)
    if central_offset >= tail_start:
        central = tail[central_offset - tail_start : central_offset - tail_start + central_size]
    else:
        missing_len = tail_start - central_offset
        with tempfile.TemporaryDirectory(prefix=".ziprange-") as tmp:
            prefix_file = Path(tmp) / "cd.bin"
            fetch(manifest_path, zip_index, central_offset, missing_len, prefix_file, timeout)
            prefix = prefix_file.read_bytes()
        if len(prefix) != missing_len:
            raise ZipRangeError("short ZIP central-directory prefix read")
        central = prefix + tail[:central_size - missing_len]
    if len(central) != central_size:
        raise ZipRangeError("central directory is incomplete")
    entries = parse_central_directory(central, expected)
    _cache_put(key, btih, zip_index, zip_size, entries)
    return entries


def _slug(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def candidate_members(entries, doi="", expected_size=None):
    """Rank regular PDF members by DOI-style name, then catalog file size."""
    files = [entry for entry in entries if not entry["directory"]]
    pdfs = [entry for entry in files if entry["name"].lower().endswith(".pdf")]
    pool = pdfs or files
    doi_key = _slug(doi)[:200]
    scored = []
    for entry in pool:
        base = entry["name"].rsplit("/", 1)[-1]
        name_key = _slug(base)
        doi_match = bool(doi_key and len(doi_key) >= 8 and doi_key in name_key)
        size_match = bool(expected_size and entry["uncompressed_size"] == int(expected_size))
        if doi_match:
            rank = 0
        elif size_match:
            rank = 1
        else:
            rank = 2
        size_distance = abs(entry["uncompressed_size"] - int(expected_size)) if expected_size else entry["uncompressed_size"]
        scored.append((rank, size_distance, base.lower(), entry))
    scored.sort(key=lambda row: row[:3])
    return [row[3] for row in scored]


def fetch_member(manifest_path, zip_index, zip_size, entry, target_dir, timeout, fetch=None):
    """Fetch one member's compressed range, decompress, and return (bytes, actual_crc)."""
    if entry.get("flags", 0) & 0x1:
        raise ZipRangeError("encrypted ZIP members are not supported")
    fetch = fetch or sg_tunnel.fetch_torrent_range
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    name_bytes = entry["name"].rsplit("/", 1)[-1].encode("utf-8")
    head_guess = min(30 + len(name_bytes) + MAX_EXTRA_GUESS, max(0, int(zip_size) - entry["local_offset"]))
    first_file = target_dir / "zip-member-head"
    fetch(manifest_path, zip_index, entry["local_offset"], head_guess, first_file, timeout)
    try:
        blob = first_file.read_bytes()
    finally:
        first_file.unlink(missing_ok=True)
    if len(blob) < 30 or blob[:4] != b"PK\x03\x04":
        raise ZipRangeError("member local header missing")
    _fields = struct.unpack_from("<4s5H3I2H", blob, 0)
    filename_len, extra_len = _fields[-2:]
    data_offset = 30 + filename_len + extra_len
    compressed_size = int(entry["compressed_size"])
    if data_offset + compressed_size <= len(blob):
        compressed = blob[data_offset : data_offset + compressed_size]
    else:
        range_file = target_dir / "zip-member-data"
        fetch(manifest_path, zip_index, entry["local_offset"] + data_offset, compressed_size, range_file, timeout)
        try:
            compressed = range_file.read_bytes()
        finally:
            range_file.unlink(missing_ok=True)
    if len(compressed) != compressed_size:
        raise ZipRangeError("short compressed member read")
    if entry["method"] == 0:
        data = compressed
    elif entry["method"] == 8:
        try:
            data = zlib.decompress(compressed, -15)
        except zlib.error as exc:
            raise ZipRangeError("member deflate stream is corrupt") from exc
    else:
        raise ZipRangeError(f"unsupported ZIP compression method {entry['method']}")
    if len(data) != entry["uncompressed_size"]:
        raise ZipRangeError("member size does not match central directory")
    actual_crc = zlib.crc32(data) & 0xFFFFFFFF
    if actual_crc != entry["crc"]:
        raise ZipRangeError("member CRC does not match central directory")
    return data, actual_crc
