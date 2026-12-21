#!/usr/bin/env python3
"""EXPERIMENTAL qBittorrent-backed worker speaking the sg_worker protocol.

Not deployed. It reads the same request (JSON line + raw .torrent on stdin),
emits the same @@SWARMHOLLER@@ events on stderr, and streams the selected file
on stdout. It drives an already-running qbittorrent-nox daemon over its
loopback Web API. Env: QBT_URL, QBT_USER, QBT_PASS, QBT_WORK_ROOT.
"""
from __future__ import annotations

import hashlib
import http.cookiejar
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

EVENT_PREFIX = "@@SWARMHOLLER@@ "


def emit(event, **fields):
    sys.stderr.write(EVENT_PREFIX + json.dumps({"event": event, **fields}, separators=(",", ":")) + "\n")
    sys.stderr.flush()


def bencode(v):
    if isinstance(v, int):
        return b"i" + str(v).encode() + b"e"
    if isinstance(v, bytes):
        return str(len(v)).encode() + b":" + v
    if isinstance(v, str):
        return bencode(v.encode())
    if isinstance(v, list):
        return b"l" + b"".join(bencode(x) for x in v) + b"e"
    if isinstance(v, dict):
        return b"d" + b"".join(bencode(k) + bencode(v[k]) for k in sorted(v)) + b"e"
    raise TypeError(type(v))


def bdecode(data, i=0):
    c = data[i : i + 1]
    if c == b"i":
        j = data.index(b"e", i)
        return int(data[i + 1 : j]), j + 1
    if c == b"l":
        i += 1
        out = []
        while data[i : i + 1] != b"e":
            v, i = bdecode(data, i)
            out.append(v)
        return out, i + 1
    if c == b"d":
        i += 1
        out = {}
        while data[i : i + 1] != b"e":
            k, i = bdecode(data, i)
            v, i = bdecode(data, i)
            out[k] = v
        return out, i + 1
    if c.isdigit():
        j = data.index(b":", i)
        n = int(data[i:j])
        return data[j + 1 : j + 1 + n], j + 1 + n
    raise ValueError("bad bencode")


class Qbt:
    def __init__(self, base, user, password):
        self.base = base.rstrip("/")
        cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        data = urllib.parse.urlencode({"username": user, "password": password}).encode()
        with self.op.open(urllib.request.Request(self.base + "/api/v2/auth/login", data=data), timeout=10) as r:
            if r.read().strip() != b"Ok.":
                raise RuntimeError("qBittorrent login failed")

    def get(self, path, **params):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        with self.op.open(url, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))

    def get_text(self, path):
        with self.op.open(self.base + path, timeout=10) as r:
            return r.read().decode("utf-8", "replace")

    def post(self, path, fields):
        data = urllib.parse.urlencode({k: str(v) for k, v in fields.items()}).encode()
        req = urllib.request.Request(self.base + path, data=data, method="POST")
        with self.op.open(req, timeout=10) as r:
            return r.read().decode("utf-8", "replace")

    def add(self, blob, savepath):
        boundary = "----swarmholler" + uuid.uuid4().hex
        chunks = []
        for k, v in (("savepath", str(savepath)), ("autoTMM", "false"), ("paused", "true"), ("root_folder", "true")):
            chunks.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            )
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="torrents"; filename="job.torrent"\r\n'
                "Content-Type: application/x-bittorrent\r\n\r\n"
            ).encode()
        )
        chunks.append(blob)
        chunks.append(f"\r\n--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            self.base + "/api/v2/torrents/add",
            data=b"".join(chunks),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with self.op.open(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")


def _request():
    header = sys.stdin.buffer.readline(4 * 1024 * 1024)
    if not header:
        raise ValueError("Missing tunnel request")
    req = json.loads(header.decode("utf-8"))
    if req.get("mode") != "torrent":
        raise ValueError("prototype supports torrent mode only")
    length = int(req.get("manifest_len") or 0)
    if not 0 < length <= 64 * 1024 * 1024:
        raise ValueError("Invalid manifest length")
    blob = bytearray()
    while len(blob) < length:
        chunk = sys.stdin.buffer.read(min(1024 * 1024, length - len(blob)))
        if not chunk:
            raise ValueError("Tunnel request ended before manifest complete")
        blob.extend(chunk)
    return req, bytes(blob)


def _stream(path):
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            sys.stdout.buffer.write(chunk)
    sys.stdout.buffer.flush()


def _find_existing(q, ih):
    for t in q.get("/api/v2/torrents/info"):
        if str(t.get("hash", "")).lower() == ih:
            return t
    return None


def _resolve_path(work, info, f):
    candidates = [
        work / f["name"],
        work / str(info.get("name", "")) / f["name"],
        Path(str(info.get("content_path", ""))) / f["name"],
    ]
    cp = info.get("content_path")
    if cp:
        candidates.insert(0, Path(str(cp)))
    for c in candidates:
        try:
            if c.is_file() and c.stat().st_size == int(f["size"]):
                return c
        except OSError:
            pass
    return None


def main():
    work = None
    q = None
    ih = None
    created_work = False
    try:
        req, blob = _request()
        timeout = float(req.get("timeout") or 0)
        if not (0 < timeout < 1e7):
            raise ValueError("Invalid timeout")
        index = int(req.get("index"))
        root = bdecode(blob)[0]
        info = root[b"info"]
        ih = hashlib.sha1(bencode(info)).hexdigest()
        target = index - 1
        work_root = Path(os.environ.get("QBT_WORK_ROOT", "/var/tmp/qbt-bench/qbt-work"))
        work_root.mkdir(parents=True, exist_ok=True)
        q = Qbt(
            os.environ.get("QBT_URL", "http://127.0.0.1:18083"),
            os.environ.get("QBT_USER", "admin"),
            os.environ["QBT_PASS"],
        )
        existing = _find_existing(q, ih)
        if existing is not None:
            work = Path(str(existing.get("save_path") or ""))
            if not work.is_dir():
                raise RuntimeError("Existing torrent has no save path")
        else:
            work = work_root / ("qbt-" + uuid.uuid4().hex[:8])
            work.mkdir(mode=0o700)
            created_work = True
            status, body = q.add(blob, work)
            if status != 200:
                raise RuntimeError(f"qBittorrent add failed: HTTP {status} {body[:120]}")
            deadline_add = time.monotonic() + 10
            while _find_existing(q, ih) is None:
                if time.monotonic() > deadline_add:
                    raise RuntimeError("qBittorrent did not register the torrent")
                time.sleep(0.1)
            files = q.get("/api/v2/torrents/files", hash=ih)
            if not 0 <= target < len(files):
                raise RuntimeError("Invalid file index")
            for i in range(len(files)):
                q.post("/api/v2/torrents/filePrio", {"hash": ih, "id": i, "priority": 1 if i == target else 0})
            # qBittorrent 5.x replaced resume/pause with start/stop (Web API 2.11+).
            try:
                q.post("/api/v2/torrents/start", {"hashes": ih})
            except urllib.error.HTTPError:
                q.post("/api/v2/torrents/resume", {"hashes": ih})

        deadline = time.monotonic() + timeout
        last_emit = 0.0
        complete = False
        while time.monotonic() < deadline:
            files = q.get("/api/v2/torrents/files", hash=ih)
            if not 0 <= target < len(files):
                raise RuntimeError("Torrent disappeared from qBittorrent")
            f = files[target]
            size = int(f.get("size") or 0)
            prog = float(f.get("progress") or 0.0)
            done = int(f.get("amount_completed", round(size * prog)))
            done = max(0, min(size, done))
            now = time.monotonic()
            if size and prog >= 1.0 - 1e-9:
                complete = True
                emit("complete", size=size)
                info = _find_existing(q, ih) or {}
                path = _resolve_path(work, info, f)
                if path is None:
                    raise RuntimeError("Completed file not found on disk")
                _stream(path)
                break
            if now - last_emit >= 0.2:
                emit("progress", done=done)
                last_emit = now
            time.sleep(0.2)
        if not complete:
            emit("error", kind="timeout", message="qBittorrent prototype timed out")
            return 124
        return 0
    except BrokenPipeError:
        return 1
    except Exception as exc:  # noqa: BLE001
        emit("error", kind="worker", message=str(exc) or type(exc).__name__)
        return 1
    finally:
        # On SIGTERM the default action terminates immediately: this block does
        # not run, so the daemon keeps the torrent for a later resume.
        if q is not None and ih is not None:
            try:
                q.post("/api/v2/torrents/delete", {"hashes": ih, "deleteFiles": "true"})
            except Exception:
                pass
        if created_work and work is not None:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
