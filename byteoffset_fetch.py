"""Fetch one catalogued PDF by MD5 from its verified torrent byte offset."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import byteoffset_index
import fsutil
import job_progress
import retrieval

PDF_LENGTH = re.compile(rb"/L\s+(\d{1,12})")


def _candidate_lengths(data, hint=0):
    candidates = []
    if data and data[-1:] == b"\x00":
        candidates.append(len(data.rstrip(b"\x00")))
    for match in list(PDF_LENGTH.finditer(data[:32768]))[:4]:
        candidates.append(int(match.group(1)))
    if hint and 0 < int(hint) <= len(data):
        candidates.append(int(hint))
    for marker in (b"PK\x03\x04", b"PK\x01\x02", b"PK\x05\x06"):
        pos = data.find(marker, 1)
        if pos > 0:
            candidates.append(pos)
    for match in re.finditer(b"%%EOF", data):
        end = match.end()
        if data[end : end + 2] == b"\r\n":
            end += 2
        elif data[end : end + 1] in (b"\n", b"\r"):
            end += 1
        candidates.append(end)
    return candidates


def verified_length(data, digest, hint=0):
    seen = set()
    for length in _candidate_lengths(data, hint):
        if length in seen or not (8 <= length <= len(data)):
            continue
        seen.add(length)
        if hashlib.md5(data[:length]).hexdigest() == digest:
            return length
    return None


def fetch_file(md5, manifest, btih, target, stage, timeout, hint_size=0):
    """Return a published target, or None when no verified offset result exists."""
    located = byteoffset_index.locate(md5)
    if not located or located["btih"] != btih:
        return None
    window = located.get("window")
    if not window or window <= 0:
        window = (int(hint_size) + 65536) if hint_size else 8 * 1024 * 1024
    stage = Path(stage)
    data_file = retrieval.transfer_range(
        manifest,
        located["index"],
        located["offset"],
        int(window),
        stage,
        timeout,
    )
    data = data_file.read_bytes()
    actual = verified_length(data, md5, hint=hint_size)
    if not actual:
        return None
    payload = stage / "paper"
    payload.write_bytes(data[:actual])
    payload.chmod(0o600)
    if hashlib.md5(payload.read_bytes()).hexdigest() != md5:
        return None
    fsutil.publish(payload, target)
    job_progress.emit("finalizing", actual, actual, "File verified from byte-offset range")
    return target


fetch_pdf = fetch_file
