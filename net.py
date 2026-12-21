"""Shared HTTPS fetches routed through the configured worker tunnel."""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import sg_tunnel


def _remaining(deadline):
    delay = deadline - time.monotonic()
    if delay <= 0:
        raise TimeoutError("Paper retrieval timed out")
    return delay


def fetch_https(url, path, limit, deadline):
    """Fetch an HTTPS resource through SG-01, following at most four redirects."""
    host = sg_tunnel.tunnel_host()
    for _ in range(5):
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.port not in (None, 443)
            or not re.fullmatch(r"[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", parts.hostname)
        ):
            raise ValueError("Expected a public HTTPS URL")
        delay = _remaining(deadline)
        try:
            result = sg_tunnel.fetch_http(url, path, limit, delay, host)
        except subprocess.SubprocessError as exc:
            raise OSError(f"Fetch failed for {parts.hostname}: {exc}") from exc
        status = str(result.get("status") or "")
        redirect = str(result.get("redirect_url") or "")
        size = path.stat().st_size if path.exists() else 0
        if status == "200" and size <= limit:
            return
        if status == "200":
            raise ValueError("Fetched resource exceeds size limit")
        if not status.startswith("3") or not redirect:
            raise OSError(f"{parts.hostname} returned HTTP {status or '000'}")
        url = redirect
    raise ValueError("Too many redirects")


def fetch_manifest_tunnel(
    source_url, target, btih, snapshot="20261210000000", timeout=90, limit=128 * 1024**2
):
    """Fetch one archived manifest through the worker and verify its infohash."""
    from gather_manifests import replay_url
    from manifests import verify
    import fsutil

    replay = replay_url(source_url, snapshot)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=target.parent, prefix=".swarmholler-build-"
    ) as folder:
        tmp = Path(folder) / target.name
        fetch_https(replay, tmp, limit, time.monotonic() + timeout)
        verify(tmp, btih)
        fsutil.fsync_path(tmp)
        try:
            fsutil.publish(tmp, target)
        except FileExistsError:
            pass
    return target
