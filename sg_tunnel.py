"""Dedicated per-job SSH tunnel to the SG-01 download worker.

The local process never contacts trackers, peers, or open-access hosts for a
job sent through this module. It writes a request and (for BitTorrent) the
manifest into one encrypted SSH channel, reads progress events from stderr, and
writes the returned file bytes from stdout. SG-01 runs aria2c/curl inside a
private temporary directory and removes it when the channel closes.
"""

from __future__ import annotations

import json
import hashlib
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import job_progress

LOG = logging.getLogger(__name__)
DEFAULT_HOST = "swarmholler-worker"
REMOTE_WORKER = "/usr/local/lib/swarmholler/sg_worker.py"
REMOTE_USER = "swarmholler"
EVENT_PREFIX = "@@SWARMHOLLER@@ "
_DIRECT = {"", "local", "direct", "off", "none", "0"}
_HEALTH_LOCK = threading.Lock()
_HEALTH = {"last_ok": None, "last_error": None}

# Tunnel wording reaches job cards and /api/health. Never carry endpoint, region, account or
# role names into it: call them by what they do instead. Specific codes go before bare SG / UK.
_PRIVATE_WORDING = (
    (re.compile(r"\bSG[-\s]?0?1\b", re.I), "Remote"),
    (re.compile(r"\bSG\b", re.I), "Remote"),
    (re.compile(r"\bUK[-\s]?0?3\b", re.I), "library host"),
    (re.compile(r"\bUK\b", re.I), "library host"),
    (re.compile(r"\bswarmholler-worker\b", re.I), "remote worker"),
    (re.compile(r"\bsg_worker(?:\.py)?\b", re.I), "worker"),
    (re.compile(r"\bthis PC\b", re.I), "the library host"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "an address"),
)


def public_wording(text, host=""):
    """Return error text that is safe to show readers: no location or infrastructure names."""
    out = str(text or "")
    if host:
        out = re.sub(re.escape(str(host)), "remote worker", out, flags=re.I)
    for pattern, replacement in _PRIVATE_WORDING:
        out = pattern.sub(replacement, out)
    return out


class TunnelUnavailable(subprocess.SubprocessError):
    """The SSH process could not start or exited before doing any work."""


class WorkerError(subprocess.SubprocessError):
    """The remote worker reported a non-timeout error."""

    def __init__(self, kind, message):
        self.kind = kind
        super().__init__(message)


class TransferStalled(TimeoutError):
    """The worker received no new bytes for the configured stall window."""


def _mark_ok():
    with _HEALTH_LOCK:
        _HEALTH["last_ok"] = time.time()
        _HEALTH["last_error"] = None


def _mark_error(message):
    with _HEALTH_LOCK:
        _HEALTH["last_error"] = str(message)[:500]


def health():
    with _HEALTH_LOCK:
        state = dict(_HEALTH)
    return {
        "mode": "remote" if enabled() else "local",
        "last_ok": state["last_ok"],
        "last_error": state["last_error"],
    }


def _local_worker_hash():
    try:
        data = Path(__file__).with_name("sg_worker.py").read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha256(data).hexdigest()
    except OSError:
        return ""


def tunnel_host():
    value = os.environ.get("SWARMHOLLER_TUNNEL_HOST", DEFAULT_HOST).strip()
    return "" if value.lower() in _DIRECT else value


def enabled():
    return bool(tunnel_host())


def _ssh_executable():
    configured = os.environ.get("SWARMHOLLER_SSH")
    if configured:
        return configured
    found = shutil.which("ssh") or shutil.which("ssh.exe")
    if found:
        return found
    if os.name == "nt":
        return r"C:\Windows\System32\OpenSSH\ssh.exe"
    return "ssh"


def worker_argv(host):
    """Command line that starts the SG-01 worker over its dedicated SSH tunnel."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", str(host)):
        raise ValueError("Invalid SSH host alias")
    base = [
        _ssh_executable(),
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=15",
        "--",
        host,
    ]
    if host == "swarmholler-worker" or os.environ.get(
        "SWARMHOLLER_WORKER_FORCED", ""
    ).lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return base
    return [
        *base,
        "runuser",
        "-u",
        REMOTE_USER,
        "--",
        "python3",
        "-u",
        REMOTE_WORKER,
    ]


def _run_request(header, blob, output_path, message, timeout, host):
    command = worker_argv(host)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        text = f"Could not start the remote download tunnel: {exc}"
        _mark_error(text)
        raise TunnelUnavailable(text) from exc

    copy_errors = []

    def receive_file():
        try:
            with output_path.open("wb") as out:
                while True:
                    chunk = process.stdout.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                out.flush()
        except BaseException as exc:  # Surface receiver failures to the caller.
            copy_errors.append(exc)
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass

    receiver = threading.Thread(
        target=receive_file, name="swarmholler-tunnel-file", daemon=True
    )
    receiver.start()

    timed_out = threading.Event()

    def watchdog():
        timed_out.set()
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    timer = threading.Timer(max(1.0, float(timeout)) + 10.0, watchdog)
    timer.daemon = True
    timer.start()

    state = {"complete": None, "error": None, "hello": None}
    diagnostics = []
    returncode = None
    try:
        try:
            process.stdin.write(
                json.dumps(header, separators=(",", ":")).encode("utf-8") + b"\n"
            )
            if blob:
                process.stdin.write(blob)
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        job_progress.emit("downloading", 0, 0, message)
        while True:
            raw = process.stderr.readline(65536)
            if not raw:
                break
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith(EVENT_PREFIX):
                try:
                    event = json.loads(line[len(EVENT_PREFIX) :])
                except ValueError:
                    continue
                kind = event.get("event")
                if kind == "progress":
                    if state["complete"] is None and state["error"] is None:
                        job_progress.emit(
                            "downloading",
                            max(0, int(event.get("done") or 0)),
                            0,
                            message,
                        )
                elif kind == "error":
                    state["error"] = event
                elif kind == "complete":
                    state["complete"] = event
                elif kind == "hello":
                    state["hello"] = event
            elif line.strip():
                diagnostics.append(line.strip())
                del diagnostics[:-20]
        returncode = process.wait()
        receiver.join(timeout=20)
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
            process.wait()
        if receiver.is_alive():
            receiver.join(timeout=2)
        for pipe in (process.stdin, process.stdout, process.stderr):
            try:
                pipe.close()
            except OSError:
                pass

    if timed_out.is_set() and state["error"] is None:
        text = "Remote download tunnel timed out"
        _mark_error(text)
        raise TimeoutError(text)
    error = state["error"]
    if error:
        text = public_wording(error.get("message") or "Remote download failed", host)
        kind = str(error.get("kind") or "")
        _mark_error(text)
        if kind == "timeout":
            raise TimeoutError(text)
        if kind == "stalled":
            raise TransferStalled(text)
        raise WorkerError(kind or "worker", text)
    if returncode:
        detail = " | ".join(diagnostics[-3:]) if diagnostics else ""
        text = f"Remote download tunnel exited with code {returncode}" + (
            f": {public_wording(detail, host)}" if detail else ""
        )
        _mark_error(text)
        raise TunnelUnavailable(text)
    if copy_errors:
        error = copy_errors[0]
        _mark_error(str(error))
        if isinstance(error, OSError):
            raise error
        raise OSError(f"Could not write tunnel output: {error}")
    complete = state["complete"]
    if not isinstance(complete, dict):
        text = "Remote download tunnel ended without a completion event"
        _mark_error(text)
        raise TunnelUnavailable(text)
    expected = complete.get("size")
    if expected is not None and output_path.stat().st_size != int(expected):
        text = "Remote download tunnel output was truncated"
        _mark_error(text)
        raise subprocess.SubprocessError(text)
    hello = state.get("hello")
    if isinstance(hello, dict):
        remote_hash = str(hello.get("sha256") or "")
        local_hash = _local_worker_hash()
        LOG.info(
            "worker hello: protocol=%s free=%s sha256=%s",
            hello.get("v"),
            hello.get("free"),
            remote_hash[:12],
        )
        if remote_hash and local_hash and remote_hash != local_hash:
            LOG.warning(
                "worker hash mismatch: remote=%s local=%s",
                remote_hash[:12],
                local_hash[:12],
            )
    _mark_ok()
    return complete


def fetch_torrent_file(
    manifest_path,
    index,
    output_path,
    timeout,
    host=None,
    stall_seconds=None,
    expected_size=None,
):
    """Download one selected torrent file through SG-01 into output_path."""
    host = host or tunnel_host()
    if not host:
        raise ValueError("No remote download tunnel host configured")
    blob = Path(manifest_path).read_bytes()
    if stall_seconds is None:
        try:
            stall_seconds = float(os.environ.get("SWARMHOLLER_STALL_SECONDS", "900"))
        except ValueError:
            stall_seconds = 900.0
    header = {
        "v": 1,
        "mode": "torrent",
        "index": int(index),
        "timeout": float(timeout),
        "manifest_len": len(blob),
        "stall_seconds": max(0.0, float(stall_seconds)),
    }
    if expected_size is not None:
        header["expected_size"] = max(0, int(expected_size))
    return _run_request(
        header,
        blob,
        output_path,
        f"Downloading via {host} tunnel",
        timeout,
        host,
    )


def fetch_torrent_range(
    manifest_path,
    index,
    offset,
    length,
    output_path,
    timeout,
    host=None,
    stall_seconds=None,
):
    """Fetch only pieces overlapping one relative byte range of one file."""
    host = host or tunnel_host()
    if not host:
        raise ValueError("No SG tunnel host configured")
    blob = Path(manifest_path).read_bytes()
    if stall_seconds is None:
        try:
            stall_seconds = float(os.environ.get("SWARMHOLLER_STALL_SECONDS", "900"))
        except ValueError:
            stall_seconds = 900.0
    header = {
        "v": 1,
        "mode": "range",
        "index": int(index),
        "offset": int(offset),
        "length": int(length),
        "timeout": float(timeout),
        "manifest_len": len(blob),
        "stall_seconds": max(0.0, float(stall_seconds)),
    }
    return _run_request(
        header,
        blob,
        output_path,
        f"Downloading ranged piece via {host} tunnel",
        timeout,
        host,
    )


def fetch_metadata(btih, output_path, timeout, host=None):
    """Ask the worker to exchange only a torrent descriptor via DHT/peers."""
    host = host or tunnel_host()
    if not host:
        raise ValueError("No SG tunnel host configured")
    header = {"v": 1, "mode": "metadata", "btih": str(btih).lower(), "timeout": float(timeout)}
    return _run_request(
        header,
        b"",
        output_path,
        f"Looking up descriptor via {host} tunnel",
        timeout,
        host,
    )


def fetch_http(url, output_path, max_filesize, timeout, host=None):
    """Fetch one HTTPS URL through SG-01; return curl status/redirect and size."""
    host = host or tunnel_host()
    if not host:
        raise ValueError("No remote download tunnel host configured")
    header = {
        "v": 1,
        "mode": "http",
        "url": url,
        "max_filesize": int(max_filesize),
        "timeout": float(timeout),
    }
    return _run_request(
        header,
        b"",
        output_path,
        f"Downloading via {host} tunnel",
        timeout,
        host,
    )
