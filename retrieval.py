import hashlib
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import job_progress
import fsutil
import sg_tunnel
from manifests import verify


TORRENT_BASE_SECONDS = 300
TORRENT_SECONDS_PER_MIB = 60
SLOWEST_LOAD = 256 * 1024
MAX_TRANSFER_SECONDS = 6 * 3600


def _max_transfer_seconds():
    raw = os.environ.get("SWARMHOLLER_MAX_TRANSFER_SECONDS", "").strip()
    if not raw:
        return MAX_TRANSFER_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return MAX_TRANSFER_SECONDS
    return value if value > 0 else MAX_TRANSFER_SECONDS


def torrent_timeout(size, configured):
    configured = max(1, int(configured))
    size = max(0, int(size or 0))
    mib = math.ceil(size / (1024 * 1024))
    scaled = max(configured, TORRENT_BASE_SECONDS + mib * TORRENT_SECONDS_PER_MIB)
    return min(scaled, _max_transfer_seconds())


def select(path, hit):
    if hit.get("archive_index") and hit.get("index") and hit.get("size"):
        return int(hit["index"]), int(hit["size"])
    if hit.get("match_hash"):
        from archive_map import entries

        matches = [
            (i, size)
            for i, size, digest, _ in entries(path, hit["btih"])
            if digest == hit["md5"]
        ]
        if len(matches) != 1:
            raise ValueError("No unique MD5 in this release")
        return matches[0]
    if hit.get("native_file"):
        listing = verify(path, hit["btih"])
        filename = re.escape(hit["native_file"].removeprefix("./").encode())
        matches = re.findall(
            rb"^ *([0-9]+)\|\./(?:[^\r\n]*/)?"
            + filename
            + rb"\r?\n *\|[^\r\n]*\(([0-9,]+)\)\r?$",
            listing,
            re.M,
        )
        if len(matches) != 1:
            raise ValueError("No unique native filename in release")
        return int(matches[0][0]), int(matches[0][1].replace(b",", b""))
    if "group_name" in hit:
        from archive_map import select as select_hash

        return select_hash(path, hit)
    listing = verify(path, hit["btih"])
    source_id = (
        re.escape(hit["file_aacid"].encode())
        if hit.get("file_aacid")
        else str(int(hit["source_id"])).encode()
    )
    matches = re.findall(
        rb"^ *([0-9]+)\|\./[^\r\n]*/"
        + source_id
        + rb"\r?\n *\|[^\r\n]*\(([0-9,]+)\)\r?$",
        listing,
        re.M,
    )
    if len(matches) != 1:
        raise ValueError(
            "No unique file path for this source ID. Refusing to download a whole release."
        )
    index, length = matches[0]
    return int(index), int(length.replace(b",", b""))


def destination(hit, folder):
    md5 = hit["md5"]
    if not re.fullmatch("[0-9a-f]{32}", md5):
        raise ValueError("Invalid catalog MD5")
    ext = (hit.get("format") or "").lower()
    if ext not in {
        "pdf",
        "epub",
        "mobi",
        "djvu",
        "djv",
        "fb2",
        "fb2.zip",
        "azw",
        "azw3",
        "txt",
        "rtf",
        "lit",
        "cbz",
        "cbr",
        "zip",
        "doc",
        "docx",
        "chm",
        "odt",
    }:
        ext = "bin"
    return folder / (md5 + "." + ext)


def transfer(path, index, stage, timeout, local=False, expected_size=None):
    stage = stage.resolve()
    payload = stage / "book"
    if not local:
        host = sg_tunnel.tunnel_host()
        if host:
            sg_tunnel.fetch_torrent_file(
                path,
                index,
                payload,
                timeout,
                host,
                expected_size=expected_size,
            )
            return payload
    options = (
        [
            "--disable-ipv6=true",
            "--enable-dht=false",
            "--enable-dht6=false",
            "--enable-peer-exchange=false",
            "--interface=127.0.0.1",
        ]
        if local
        else ["--enable-dht=true"]
    )
    command = [
        "aria2c",
        "--no-conf",
        "--file-allocation=none",
        "--seed-time=0",
        "--allow-overwrite=false",
        "--auto-file-renaming=false",
        "--bt-enable-lpd=false",
        "--follow-torrent=false",
        "--follow-metalink=false",
        "--enable-mmap=false",
        "--summary-interval=15",
        f"--dir={stage}",
        f"--select-file={index}",
        f"--index-out={index}=book",
        *options,
        str(path.resolve()),
    ]
    if job_progress._reporter.get() is None:
        subprocess.run(command, check=True, timeout=timeout)
        return payload
    with (stage / "aria2.log").open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                try:
                    done = payload.stat().st_size
                except OSError:
                    done = 0
                job_progress.emit("downloading", done, 0, "Downloading from available peers")
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(0.25)
            if process.returncode:
                raise subprocess.CalledProcessError(
                    process.returncode, command, output=log.name
                )
        except BaseException:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise
    return payload


def transfer_range(path, index, offset, length, stage, timeout):
    stage = stage.resolve()
    payload = stage / "book"
    host = sg_tunnel.tunnel_host()
    if not host:
        raise ValueError("Ranged piece transfer requires the remote worker tunnel")
    sg_tunnel.fetch_torrent_range(
        path, index, offset, length, payload, timeout, host
    )
    return payload


def download(path, hit, folder, timeout=600, *, local=False):
    target = destination(hit, folder)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Already exists: {target}")
    if hit.get("byteoffset"):
        size = int(hit.get("size") or 0)
        import byteoffset_index

        load = byteoffset_index.load(hit["md5"], hint=size)
        budget = min(
            max(
                torrent_timeout(max(size, 8 * 1024 * 1024), timeout),
                TORRENT_BASE_SECONDS + load // SLOWEST_LOAD,
            ),
            _max_transfer_seconds(),
        )
        job_progress.emit("prepared", 0, size, "Torrent byte range selected")
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < size + 512 * 1024**2:
            raise OSError("Insufficient space for this file and 512 MiB of headroom")
        with fsutil.staging(folder, ".swarmholler-") as stage:
            import byteoffset_fetch

            published = byteoffset_fetch.fetch_file(
                hit["md5"],
                path,
                hit["btih"],
                target,
                stage,
                budget,
                hint_size=size,
            )
            if published is None:
                raise ValueError("Byte-offset range did not yield the catalogued PDF")
            job_progress.emit("verifying", size, size, "Checking size and catalog hash")
            job_progress.emit("finalizing", size, size, "Transfer verified")
        return target
    index, size = select(path, hit)
    budget = torrent_timeout(size, timeout)
    job_progress.emit("prepared", 0, size, "Torrent selected")
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < size + 512 * 1024**2:
        raise OSError("Insufficient space for this file and 512 MiB of headroom")
    with fsutil.staging(folder, ".swarmholler-") as stage:
        payload = transfer(path, index, stage, budget, local, expected_size=size)
        job_progress.emit("verifying", size, size, "Checking size and catalog hash")
        if (
            payload.is_symlink()
            or not payload.is_file()
            or payload.stat().st_size != size
        ):
            raise ValueError("Selected file missing or wrong size")
        with payload.open("rb") as stream:
            digest = hashlib.file_digest(stream, "md5").hexdigest()
        if digest != hit["md5"]:
            raise ValueError("Catalog MD5 mismatch. Download discarded.")
        payload.chmod(0o600)
        fsutil.publish(payload, target)
        job_progress.emit("finalizing", size, size, "Transfer verified")
    return target
