#!/usr/bin/env python3
"""One-shot download worker for SG-01. It is driven over an SSH tunnel.

Protocol: one JSON request line on stdin (followed by raw manifest bytes for
BitTorrent), progress/completion events on stderr, and the finished file bytes
on stdout. Every job uses a private temporary directory that is removed on exit.
"""

from __future__ import annotations

import json
import hashlib
import ipaddress
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

EVENT_PREFIX = "@@SWARMHOLLER@@ "
STALE_SECONDS = 24 * 60 * 60
RESERVE = 512 * 1024**2
MAX_MANIFEST = 64 * 1024**2
MIN_FREE_BYTES = 256 * 1024**2
MAX_WORKERS = 4
ALWAYS_OPEN = 2
MEMORY_FOR_MORE = 192 * 1024**2
DISK_QUEUE = 64 * 1024**2
QUIET_SECONDS = 30.0
TRACKER = ("tracker.opentrackr.org", 1337)
TRACKER_GREETING = 0x41727101980
TRACKER_TRIES = 4
TRACKER_WAIT = 5.0
TRACKER_SESSION = 55.0
SEEDS_AT_ONCE = 70
MAX_RELEASES = 100_000


def emit(event, **fields):
    line = json.dumps({"event": event, **fields}, separators=(",", ":"))
    sys.stderr.write(EVENT_PREFIX + line + "\n")
    sys.stderr.flush()


def _read_exact(stream, size):
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(min(1024 * 1024, remaining))
        if not chunk:
            raise ValueError("Tunnel request ended before the manifest was complete")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _public_address(host, port=443, family=0):
    """Resolve once and refuse any non-public answer; return the pinned address."""
    try:
        infos = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Could not resolve public HTTPS host {host}: {exc}") from exc
    addresses = []
    for family, _, _, _, sockaddr in infos:
        address = str(sockaddr[0]).split("%", 1)[0]
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError as exc:
            raise ValueError(f"Invalid resolved address for {host}") from exc
        if not parsed.is_global:
            raise ValueError(f"HTTPS host {host} resolves to a non-public address")
        addresses.append(address)
    if not addresses:
        raise ValueError(f"HTTPS host {host} has no public address")
    return addresses[0]


def _curl_resolve(host, address):
    rendered = f"[{address}]" if ":" in address else address
    return f"{host}:443:{rendered}"


def _self_hash():
    try:
        return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    except OSError:
        return ""


def _request():
    header = sys.stdin.buffer.readline(1024 * 1024)
    if not header:
        raise ValueError("Missing tunnel request")
    request = json.loads(header.decode("utf-8"))
    if not isinstance(request, dict):
        raise ValueError("Tunnel request must be a JSON object")
    version = int(request.get("v") or 0)
    if version not in (0, 1):
        raise ValueError(f"Unsupported tunnel protocol version {version}")
    mode = request.get("mode")
    if mode in ("torrent", "range"):
        length = int(request.get("manifest_len") or 0)
        if not 0 < length <= MAX_MANIFEST:
            raise ValueError("Invalid manifest length")
        request["manifest"] = _read_exact(sys.stdin.buffer, length)
        index = int(request.get("index"))
        if index < 0:
            raise ValueError("Invalid torrent file index")
        if mode == "range":
            offset = int(request.get("offset") or -1)
            wanted = int(request.get("length") or 0)
            if offset < 0 or not 0 < wanted <= 512 * 1024**2:
                raise ValueError("Invalid byte range")
    elif mode == "metadata":
        btih = str(request.get("btih") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{40}", btih):
            raise ValueError("Invalid infohash")
        request["btih"] = btih
    elif mode == "seeds":
        count = int(request.get("count") or 0)
        if not 0 < count <= MAX_RELEASES:
            raise ValueError("Invalid number of releases")
        request["hashes"] = _read_exact(sys.stdin.buffer, count * 20)
    elif mode == "http":
        url = request.get("url")
        parts = urlsplit(url) if isinstance(url, str) else None
        if (
            parts is None
            or parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.port not in (None, 443)
        ):
            raise ValueError("Tunnel HTTP mode accepts public HTTPS URLs only")
        hostname = parts.hostname
        if not re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", hostname):
            raise ValueError("Tunnel HTTP mode requires a public DNS hostname")
        request["_resolved_address"] = _public_address(hostname)
        limit = int(request.get("max_filesize") or 0)
        if limit <= 0:
            raise ValueError("Invalid maximum file size")
    else:
        raise ValueError("Unknown tunnel mode")
    timeout = float(request.get("timeout") or 0)
    if not (0 < timeout < 1e7):
        raise ValueError("Invalid timeout")
    try:
        stall_seconds = float(request.get("stall_seconds") or 0)
        expected_size = int(request.get("expected_size") or 0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Invalid stall or expected-size setting") from exc
    if not (0 <= stall_seconds < 1e7) or expected_size < 0:
        raise ValueError("Invalid stall or expected-size setting")
    request["stall_seconds"] = stall_seconds
    request["expected_size"] = expected_size
    return request


def _work_root():
    configured = os.environ.get("SWARMHOLLER_WORKER_TMP")
    if configured:
        return configured
    if os.name != "nt" and os.path.isdir("/var/tmp"):
        return "/var/tmp"
    return tempfile.gettempdir()


def _sweep_stale(root):
    cutoff = time.time() - STALE_SECONDS
    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith("swarmholler-") or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
            if info.st_uid == os.getuid() and info.st_mtime < cutoff:
                shutil.rmtree(entry.path, ignore_errors=True)
        except OSError:
            pass


def _free_memory(source="/proc/meminfo"):
    try:
        lines = Path(source).read_text(encoding="ascii").splitlines()
        return next(int(line.split()[1]) * 1024 for line in lines if line.startswith("MemAvailable:"))
    except (OSError, StopIteration, ValueError, IndexError):
        return 0


def _acquire_slot(root):
    """Take one of the non-blocking worker slots; None on non-POSIX tests."""
    try:
        import fcntl
    except ImportError:
        return None
    for index in range(1, MAX_WORKERS + 1):
        if index > ALWAYS_OPEN and _free_memory() < MEMORY_FOR_MORE:
            break
        path = Path(root) / f".swarmholler-slot-{index}.lock"
        stream = path.open("a+", encoding="ascii")
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            continue
        stream.seek(0)
        stream.truncate()
        stream.write(str(os.getpid()))
        stream.flush()
        return stream
    raise RuntimeError("worker is busy: no place is free for one more transfer")


def _polite(command):
    """Lower CPU and I/O priority when the platform helpers are installed."""
    prefix = []
    for name, args in (("nice", ["-n", "10"]), ("ionice", ["-c3"])):
        found = shutil.which(name)
        if found:
            prefix.extend([found, *args])
    return [*prefix, *command]


def _tail(path, limit=1200):
    try:
        text = Path(path).read_bytes()[-limit:].decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.replace("\r", "\n").splitlines() if line.strip()]
    return " | ".join(lines[-4:])[:1000]


def _stream_file(path):
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            sys.stdout.buffer.write(chunk)
    sys.stdout.buffer.flush()


def _run_range(request, work, stop):
    """Fetch only pieces overlapping one byte range of one file via libtorrent."""
    try:
        import libtorrent as lt
    except ImportError:
        emit("error", kind="worker", message="libtorrent is not installed on the worker")
        return 1
    manifest = work / "manifest.torrent"
    manifest.write_bytes(request.pop("manifest"))
    manifest.chmod(0o600)
    payload = work / "payload"
    storage = work / "range"
    storage.mkdir()
    session = None
    handle = None
    try:
        info = lt.torrent_info(str(manifest))
        files = info.files()
        index = int(request["index"]) - 1
        if index < 0 or index >= info.num_files():
            emit("error", kind="transfer", message="Selected file index is outside the torrent")
            return 1
        file_size = files.file_size(index)
        offset = int(request["offset"])
        wanted = int(request["length"])
        if offset < 0 or offset >= file_size or wanted <= 0:
            emit("error", kind="transfer", message="Requested byte range is outside the selected file")
            return 1
        wanted = min(wanted, file_size - offset)
        file_offset = files.file_offset(index)
        piece_len = info.piece_length()
        absolute_start = file_offset + offset
        absolute_end = absolute_start + wanted
        first_piece = absolute_start // piece_len
        last_piece = (absolute_end - 1) // piece_len
        required = list(range(first_piece, last_piece + 1))
        params = lt.add_torrent_params()
        params.ti = info
        params.save_path = str(storage)
        params.storage_mode = lt.storage_mode_t.storage_mode_sparse
        params.flags &= ~lt.torrent_flags.auto_managed
        params.flags |= lt.torrent_flags.paused
        priorities = [0] * info.num_files()
        priorities[index] = 4
        params.file_priorities = priorities
        params.piece_priorities = [7 if first_piece <= piece <= last_piece else 0 for piece in range(info.num_pieces())]
        load = sum(info.piece_size(piece) for piece in required)
        settings = {
            "listen_interfaces": "0.0.0.0:51413-51420",
            "enable_dht": True,
            "enable_lsd": False,
            "enable_upnp": False,
            "enable_natpmp": False,
            "allow_multiple_connections_per_ip": True,
            "max_queued_disk_bytes": DISK_QUEUE,
            "upload_rate_limit": int(os.environ.get("SWARMHOLLER_LT_UPLOAD", str(1024**2))),
        }
        session = lt.session(settings)
        handle = session.add_torrent(params)
        for piece in required:
            try:
                handle.set_piece_deadline(piece, 500 + (piece - first_piece) * 25)
            except Exception:
                pass
        handle.resume()
        deadline = time.monotonic() + float(request["timeout"])
        stall_seconds = float(request.get("stall_seconds") or 0)
        last_loaded = -1
        last_change = last_start = time.monotonic()
        last_emit = 0.0
        last_touch = last_change
        last_space = last_change
        while True:
            if stop["signal"] is not None:
                emit("error", kind="interrupted", message=f"Tunnel worker received signal {stop['signal']}")
                return 143
            now = time.monotonic()
            if now >= deadline:
                emit("error", kind="timeout", message="SG-01 ranged transfer timed out")
                return 124
            is_done = all(handle.have_piece(piece) for piece in required)
            loaded = load if is_done else min(load, handle.status().total_wanted_done)
            if loaded > last_loaded:
                last_loaded = loaded
                last_change = now
            if loaded and not is_done and now - max(last_change, last_start) >= QUIET_SECONDS:
                handle.pause()
                handle.resume()
                last_start = now
            if stall_seconds > 0 and now - last_change >= stall_seconds and not is_done:
                emit("error", kind="stalled", message="No data arrived before the stall window elapsed")
                return 125
            if now - last_space >= 1.0:
                if shutil.disk_usage(work.parent).free < MIN_FREE_BYTES:
                    emit("error", kind="disk", message="SG-01 worker is low on free disk space")
                    return 1
                last_space = now
            if now - last_touch >= 60.0:
                try:
                    os.utime(work, None)
                except OSError:
                    pass
                last_touch = now
            if now - last_emit >= 0.25:
                emit("progress", done=wanted if is_done else min(wanted - 1, wanted * loaded // load), total=wanted)
                last_emit = now
            if is_done:
                break
            time.sleep(0.2)
        part = storage / files.file_path(index)
        if not part.is_file():
            found = [str(p.relative_to(storage)) for p in storage.rglob("*") if p.is_file()]
            emit(
                "error",
                kind="transfer",
                message=f"Ranged storage missing {files.file_path(index)}; found {found[:5]}",
            )
            return 1
        with part.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(wanted)
        if len(data) != wanted:
            emit("error", kind="size", message=f"Ranged read produced {len(data)} bytes; expected {wanted}")
            return 1
        payload.write_bytes(data)
        payload.chmod(0o600)
        emit("complete", size=len(data))
        _stream_file(payload)
        return 0
    finally:
        if session is not None and handle is not None:
            try:
                session.remove_torrent(handle)
            except Exception:
                pass
        session = None


def _run_metadata(request, work, stop):
    """Fetch only a torrent descriptor through DHT/peer metadata exchange."""
    executable = os.environ.get("SWARMHOLLER_ARIA2") or shutil.which("aria2c")
    if not executable:
        raise RuntimeError("aria2c is not installed on the tunnel worker")
    command = _polite(
        [
            executable,
            "--no-conf",
            "--bt-metadata-only=true",
            "--bt-save-metadata=true",
            "--enable-dht=true",
            "--disable-ipv6=true",
            "--seed-time=0",
            "--summary-interval=0",
            "--console-log-level=warn",
            "--listen-port=51413-51420",
            "--dht-listen-port=51413-51420",
            "--dir=" + str(work),
            "magnet:?xt=urn:btih:" + request["btih"],
        ]
    )
    log_path = work / "metadata.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        deadline = time.monotonic() + float(request["timeout"])
        try:
            while process.poll() is None:
                if stop["signal"] is not None:
                    process.terminate()
                    emit("error", kind="interrupted", message="Metadata fetch interrupted")
                    return 143
                if time.monotonic() >= deadline:
                    process.terminate()
                    try:
                        process.wait(5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    emit("error", kind="timeout", message="Peer metadata lookup timed out")
                    return 124
                time.sleep(0.2)
            if process.returncode:
                emit(
                    "error",
                    kind="transfer",
                    message="Peer metadata lookup failed: " + _tail(log_path),
                )
                return 1
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    found = [path for path in work.glob("*.torrent") if path.is_file()]
    if len(found) != 1:
        emit("error", kind="size", message="Peer metadata lookup produced no unique descriptor")
        return 1
    payload = work / "payload"
    payload.write_bytes(found[0].read_bytes())
    payload.chmod(0o600)
    emit("complete", size=payload.stat().st_size)
    _stream_file(payload)
    return 0


class _Tracker:
    def __init__(self, address):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.connect(address)
        self.session = b""
        self.until = 0.0

    def close(self):
        self.socket.close()

    def _ask(self, head, action, body=b""):
        ticket = os.urandom(4)
        self.socket.send(head + struct.pack("!i", action) + ticket + body)
        deadline = time.monotonic() + TRACKER_WAIT
        while (left := deadline - time.monotonic()) > 0:
            self.socket.settimeout(left)
            reply = self.socket.recv(4096)
            if len(reply) >= 8 and reply[4:8] == ticket:
                if struct.unpack("!i", reply[:4])[0] != action:
                    raise ConnectionError("The tracker refused the request")
                return reply[8:]
        raise TimeoutError

    def counts(self, hashes):
        for _ in range(TRACKER_TRIES):
            try:
                if time.monotonic() >= self.until:
                    self.session = self._ask(struct.pack("!q", TRACKER_GREETING), 0)[:8]
                    self.until = time.monotonic() + TRACKER_SESSION
                reply = self._ask(self.session, 2, b"".join(hashes))
            except OSError:
                self.until = 0.0
                continue
            if len(reply) >= 12 * len(hashes):
                return list(struct.iter_unpack("!iii", reply[: 12 * len(hashes)]))
        return None


def _run_seeds(request, work, stop):
    blob = request.pop("hashes")
    hashes = [blob[at : at + 20] for at in range(0, len(blob), 20)]
    address = (_public_address(*TRACKER, socket.AF_INET), TRACKER[1])
    deadline = time.monotonic() + float(request["timeout"])
    found = {}
    tracker = _Tracker(address)
    try:
        for at in range(0, len(hashes), SEEDS_AT_ONCE):
            if stop["signal"] is not None:
                emit("error", kind="interrupted", message="Seed counts interrupted")
                return 143
            if time.monotonic() >= deadline:
                emit("error", kind="timeout", message="Seed counts timed out")
                return 124
            some = hashes[at : at + SEEDS_AT_ONCE]
            counts = tracker.counts(some)
            if counts is None:
                emit("error", kind="transfer", message="The tracker does not answer")
                return 1
            found.update(zip((name.hex() for name in some), counts))
            emit("progress", done=len(found), total=len(hashes))
    finally:
        tracker.close()
    payload = work / "payload"
    payload.write_text(json.dumps(found, separators=(",", ":")), encoding="ascii")
    payload.chmod(0o600)
    emit("complete", size=payload.stat().st_size)
    _stream_file(payload)
    return 0


def _run(request, work):
    log_path = work / "worker.log"
    payload = work / "payload"
    stop = {"signal": None}

    def stopped(signum, _frame):
        stop["signal"] = signum

    old_handlers = {}
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):
        signum = getattr(signal, name, None)
        if signum is not None:
            old_handlers[signum] = signal.signal(signum, stopped)

    mode = request["mode"]
    timeout = float(request["timeout"])
    expected_size = int(request.get("expected_size") or 0)
    if shutil.disk_usage(work.parent).free < RESERVE + expected_size:
        raise RuntimeError("SG-01 worker has insufficient free disk space")
    if mode == "range":
        return _run_range(request, work, stop)
    if mode == "metadata":
        return _run_metadata(request, work, stop)
    if mode == "seeds":
        return _run_seeds(request, work, stop)
    if mode == "torrent":
        manifest = work / "manifest.torrent"
        manifest.write_bytes(request.pop("manifest"))
        manifest.chmod(0o600)
        executable = os.environ.get("SWARMHOLLER_ARIA2") or shutil.which("aria2c")
        if not executable:
            raise RuntimeError("aria2c is not installed on the tunnel worker")
        command = [
            executable,
            "--no-conf",
            "--file-allocation=none",
            "--seed-time=0",
            "--allow-overwrite=false",
            "--auto-file-renaming=false",
            "--bt-enable-lpd=false",
            "--follow-torrent=false",
            "--follow-metalink=false",
            "--enable-mmap=false",
            "--disable-ipv6=true",
            "--enable-dht=true",
            "--listen-port=51413-51420",
            "--dht-listen-port=51413-51420",
            "--bt-max-peers=128",
            "--bt-max-open-files=256",
            "--bt-request-peer-speed-limit=10M",
            "--bt-tracker-interval=30",
            "--summary-interval=15",
            "--dir=" + str(work),
            "--select-file=" + str(int(request["index"])),
            "--index-out=" + str(int(request["index"])) + "=payload",
            str(manifest),
        ]
        upload_limit = os.environ.get("SWARMHOLLER_ARIA2_MAX_UPLOAD", "1M").strip()
        download_limit = os.environ.get("SWARMHOLLER_ARIA2_MAX_DOWNLOAD", "").strip()
        if upload_limit:
            command.insert(1, "--max-overall-upload-limit=" + upload_limit)
        if download_limit:
            command.insert(1, "--max-overall-download-limit=" + download_limit)
        command = _polite(command)
        label = "torrent"
    else:
        executable = os.environ.get("SWARMHOLLER_CURL") or shutil.which("curl")
        if not executable:
            raise RuntimeError("curl is not installed on the tunnel worker")
        url_host = urlsplit(request["url"]).hostname
        resolved = request.pop("_resolved_address")
        command = [
            executable,
            "-q",
            "-gsS",
            "--proto",
            "=https",
            "--noproxy",
            "*",
            "--max-redirs",
            "0",
            "--resolve",
            _curl_resolve(url_host, resolved),
            "--max-time",
            str(round(timeout, 3)),
            "--max-filesize",
            str(int(request["max_filesize"])),
            "--output",
            str(payload),
            "--write-out",
            "%{http_code} %{redirect_url}",
            request["url"],
        ]
        command = _polite(command)
        label = "http"

    deadline = time.monotonic() + timeout
    # Force cleanup of an old orphan rather than leaving it for the next job.
    for leftover in work.glob("payload*"):
        if leftover.is_file():
            leftover.unlink(missing_ok=True)
    with log_path.open("wb") as log:
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            raise RuntimeError(f"Could not start {label} worker: {exc}") from exc
        problem = None
        last_emit = 0.0
        last_done = 0
        last_change = time.monotonic()
        last_touch = last_change
        last_space = last_change
        stall_seconds = float(request.get("stall_seconds") or 0)
        max_filesize = int(request.get("max_filesize") or 0)
        try:
            while process.poll() is None:
                if stop["signal"] is not None:
                    problem = ("interrupted", f"Tunnel worker received signal {stop['signal']}")
                    break
                now = time.monotonic()
                if now >= deadline:
                    problem = ("timeout", "SG-01 download timed out")
                    break
                try:
                    info = payload.stat()
                    apparent = info.st_size
                    if mode == "torrent":
                        blocks = getattr(info, "st_blocks", 0) or 0
                        done = min(apparent, blocks * 512) if blocks else apparent
                    else:
                        done = apparent
                except OSError:
                    apparent = done = 0
                done = max(last_done, done)
                if done > last_done:
                    last_done = done
                    last_change = now
                if mode == "http" and apparent > max_filesize:
                    problem = ("limit", "HTTPS response exceeded the maximum file size")
                    break
                if expected_size and done > expected_size:
                    problem = ("size", "Transfer produced more bytes than the selected file")
                    break
                if (
                    stall_seconds > 0
                    and now - last_change >= stall_seconds
                    and (expected_size <= 0 or last_done < expected_size)
                ):
                    problem = ("stalled", "No data arrived before the stall window elapsed")
                    break
                if now - last_space >= 1.0:
                    if shutil.disk_usage(work.parent).free < MIN_FREE_BYTES:
                        problem = ("disk", "SG-01 worker is low on free disk space")
                        break
                    last_space = now
                if now - last_touch >= 60.0:
                    try:
                        os.utime(work, None)
                    except OSError:
                        pass
                    last_touch = now
                if now - last_emit >= 0.25:
                    emit("progress", done=done)
                    last_emit = now
                time.sleep(0.2)
            if problem is not None:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                emit("error", kind=problem[0], message=problem[1])
                if problem[0] == "stalled":
                    return 125
                return 124 if problem[0] == "timeout" else 143 if problem[0] == "interrupted" else 1
            if process.returncode:
                detail = _tail(log_path)
                emit(
                    "error",
                    kind="transfer",
                    message=f"SG-01 {label} transfer failed (exit {process.returncode})"
                    + (f": {detail}" if detail else ""),
                )
                return 1
        finally:
            # The SSH channel can disappear while aria2c is still healthy (the
            # local watchdog kills ssh on timeout). emit() then raises
            # BrokenPipeError; without this cleanup the detached aria2c child
            # would survive as an orphan, keep downloading into a deleted
            # directory, and compete with live jobs for seed slots.
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for signum, handler in old_handlers.items():
                signal.signal(signum, handler)

    if payload.is_symlink() or not payload.is_file():
        emit("error", kind="transfer", message="SG-01 transfer produced no output file")
        return 1
    size = payload.stat().st_size
    if expected_size and size != expected_size:
        emit(
            "error",
            kind="size",
            message=f"SG-01 transfer produced {size} bytes; expected {expected_size}",
        )
        return 1
    complete = {"size": size}
    if mode == "http":
        # curl keeps --write-out on stdout, which is redirected to worker.log.
        raw = log_path.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        lines = [line.strip() for line in text.replace("\r", "\n").splitlines() if line.strip()]
        candidates = [line for line in lines if line.split(" ", 1)[0].isdigit()]
        status_text = candidates[-1] if candidates else ""
        status, _, redirect = status_text.strip().partition(" ")
        complete["status"] = status
        complete["redirect_url"] = redirect.strip()
    emit("complete", **complete)
    try:
        _stream_file(payload)
    except BrokenPipeError:
        return 1
    return 0


def main():
    work = None
    slot = None
    try:
        request = _request()
        root = _work_root()
        os.makedirs(root, exist_ok=True)
        _sweep_stale(root)
        try:
            slot = None if request["mode"] == "seeds" else _acquire_slot(root)
        except RuntimeError as exc:
            emit("error", kind="busy", message=str(exc))
            return 1
        free = shutil.disk_usage(root).free
        if free < RESERVE + int(request.get("expected_size") or 0):
            raise RuntimeError("SG-01 worker has insufficient free disk space")
        work = Path(tempfile.mkdtemp(prefix="swarmholler-", dir=root))
        emit("hello", v=1, sha256=_self_hash(), free=free)
        return _run(request, work)
    except Exception as exc:
        emit("error", kind="worker", message=str(exc) or type(exc).__name__)
        return 1
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
        if slot is not None:
            try:
                slot.close()
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
