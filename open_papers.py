"""Resolve one DOI to a freely accessible PDF through OpenAlex."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import job_progress
import fsutil
import net
import sg_tunnel

MAX_PDF = 64 * 1024**2


def normalize(doi):
    value = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi.strip().lower())
    if not re.fullmatch(r"10\.\d{4,9}/[^\s\x00-\x1f]{1,512}", value) or any(
        p in {".", ".."} for p in value.split("/")
    ):
        raise ValueError("Expected a DOI such as 10.21105/joss.00024")
    return value


def _remaining(deadline):
    delay = deadline - time.monotonic()
    if delay <= 0:
        raise TimeoutError("Paper retrieval timed out")
    return delay


def _fetch(url, path, limit, deadline):
    if sg_tunnel.enabled():
        return _fetch_tunnel(url, path, limit, deadline)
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
        command = [
            "curl",
            "-q",
            "-gsS",
            "--proto",
            "=https",
            "--max-time",
            str(round(delay, 3)),
            "--max-filesize",
            str(limit),
            "--output",
            str(path),
            "--write-out",
            "%{http_code} %{redirect_url}",
            url,
        ]
        try:
            if job_progress._reporter.get() is None:
                result = subprocess.run(
                    command, capture_output=True, timeout=delay
                )
                stdout, returncode = result.stdout, result.returncode
            else:
                # curl writes the body as it arrives. Watching that file gives a
                # live byte count even before the total length is known.
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                end = time.monotonic() + delay
                try:
                    while process.poll() is None:
                        try:
                            current = path.stat().st_size
                        except OSError:
                            current = 0
                        job_progress.emit(
                            "downloading", current, 0, "Downloading open-access PDF"
                        )
                        if time.monotonic() >= end:
                            raise subprocess.TimeoutExpired(process.args, delay)
                        time.sleep(0.2)
                    stdout, _ = process.communicate()
                    returncode = process.returncode
                except BaseException:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                    raise
        except subprocess.TimeoutExpired as e:
            raise TimeoutError("Paper retrieval timed out") from e
        if returncode:
            raise OSError(f"Fetch failed for {parts.hostname} (curl {returncode})")
        status, _, url = stdout.decode().partition(" ")
        if status == "200" and path.stat().st_size <= limit:
            return
        if not status.startswith("3") or not url:
            raise OSError(f"{parts.hostname} returned HTTP {status}")
    raise ValueError("Too many redirects")


def _fetch_tunnel(url, path, limit, deadline):
    """Fetch an HTTPS resource through the dedicated SG-01 tunnel."""
    return net.fetch_https(url, path, limit, deadline)


def _validate(path, deadline):
    with path.open("rb") as f:
        if not f.read(8).startswith(b"%PDF-"):
            raise ValueError("Expected a PDF")
        f.seek(max(0, path.stat().st_size - 4096))
        if b"%%EOF" not in f.read():
            raise ValueError("Incomplete PDF")
    if shutil.which("pdfinfo"):
        try:
            subprocess.run(
                ["pdfinfo", str(path.resolve())],
                check=True,
                timeout=min(10, _remaining(deadline)),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.SubprocessError as e:
            raise ValueError("PDF did not pass pdfinfo validation") from e


def target_path(doi, folder):
    """Return the deterministic local filename for an open-access DOI."""
    doi = normalize(doi)
    slug = re.sub(r"[^a-z0-9.-]", "_", doi)[:125]
    return Path(folder) / (
        slug + "-" + hashlib.sha256(doi.encode()).hexdigest()[:12] + ".pdf"
    )


def download(doi, folder, timeout=60):
    """Download the first working OpenAlex OA copy, returning its local path."""
    deadline = time.monotonic() + timeout
    doi = normalize(doi)
    folder = Path(folder)
    target = target_path(doi, folder)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Already exists: {target}")
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < MAX_PDF + 128 * 1024**2:
        raise OSError("Low disk space")
    with tempfile.TemporaryDirectory(
        dir=folder, prefix=".swarmholler-open-", ignore_cleanup_errors=True
    ) as temp:
        job_progress.emit("resolving", 0, 0, "Checking open-access locations")
        meta = Path(temp) / "metadata"
        _fetch(
            "https://api.openalex.org/works/https://doi.org/"
            + quote(doi, safe="/")
            + "?select=doi,locations",
            meta,
            2 * 1024**2,
            deadline,
        )
        record = json.loads(meta.read_bytes())
        if not isinstance(record, dict) or normalize(record.get("doi") or "") != doi:
            raise ValueError("OpenAlex DOI mismatch")
        urls = dict.fromkeys(
            l["pdf_url"]
            for l in record.get("locations") or []
            if isinstance(l, dict)
            and l.get("is_oa") is True
            and isinstance(l.get("pdf_url"), str)
            and l["pdf_url"].startswith("https://")
        )
        if not urls:
            raise ValueError(f"No open PDF location in OpenAlex for {doi}")
        for url in list(urls)[:4]:
            pdf = Path(temp) / "paper"
            pdf.unlink(missing_ok=True)
            try:
                _fetch(url, pdf, MAX_PDF, deadline)
                _validate(pdf, deadline)
                job_progress.emit(
                    "verifying", pdf.stat().st_size, 0, "Validating PDF"
                )
            except (OSError, ValueError) as exc:
                problem = str(exc)
                continue
            pdf.chmod(0o600)
            fsutil.publish(pdf, target)
            job_progress.emit("finalizing", pdf.stat().st_size, 0, "PDF verified")
            return target
        raise OSError(f"No usable open PDF for {doi}. Last error: {problem}")
