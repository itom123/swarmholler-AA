"""Retrieve one DOI from a scimag ZIP. Only the digest-matched PDF is published."""

import hashlib
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import archive_map
import byteoffset_index
import fsutil
import gather_manifests
import job_progress
import net
import retrieval
import scimag
import sg_tunnel
import ziprange
from manifests import verify

RESERVE = 512 * 1024**2


def select(path, btih, zip_name):
    listing = verify(path, btih)
    matches = re.findall(
        rb"^ *([0-9]+)\|\./(?:[^\r\n]+/)?"
        + re.escape(zip_name.encode())
        + rb"\r?\n *\|[^\r\n]*\(([0-9,]+)\)\r?$",
        listing,
        re.M,
    )
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous scimag ZIP in manifest")
    idx, size = matches[0]
    return int(idx), int(size.replace(b",", b""))


def _member(zf, digest):
    # Scan untrusted member bytes without ever using their names as filesystem paths.
    for info in zf.infolist():
        if info.is_dir():
            continue
        with zf.open(info) as data:
            head = data.read(1024)
            if b"%PDF-" not in head:
                continue
            md5 = hashlib.md5(head)
            while block := data.read(1024 * 1024):
                md5.update(block)
            if md5.hexdigest() == digest:
                return info
    raise ValueError("No PDF matched this scimag MD5")


def _publish(archive, target, digest):
    payload = archive.parent / "paper"
    try:
        with ZipFile(archive) as zf:
            info = _member(zf, digest)
            if shutil.disk_usage(target.parent).free < info.file_size + RESERVE:
                raise OSError("Insufficient disk space for PDF")
            with zf.open(info) as data, payload.open("xb") as out:
                shutil.copyfileobj(data, out, length=1024 * 1024)
    except (BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ValueError("Unreadable scimag ZIP") from exc
    with payload.open("rb") as f:
        if hashlib.file_digest(f, "md5").hexdigest() != digest:
            raise ValueError("Extracted PDF hash mismatch")
    payload.chmod(0o600)
    fsutil.publish(payload, target)
    return target


def _manifest(hit):
    record = archive_map.inventory(scimag.ROOT / "torrents.json").get(hit["name"])
    if record is None or record[2] != "scihub":
        raise ValueError("No unique matching scimag release")
    btih, name, _, url = record
    path = scimag.ROOT / name
    if not path.exists():
        gather_manifests.CACHE.mkdir(exist_ok=True)
        path = gather_manifests.CACHE / (btih + ".torrent")
        if not path.exists():
            if sg_tunnel.enabled():
                net.fetch_manifest_tunnel(url, path, btih)
            else:
                gather_manifests.fetch({"url": url}, path, "20261210000000")
    return path, btih


def _download_ranged(doi, hit, manifest, btih, index, size, target, stage, budget):
    """Fetch only central-directory/member pieces; return None to allow fallback."""
    deadline = time.monotonic() + budget
    try:
        entries = ziprange.directory(
            manifest, index, size, btih, max(1.0, deadline - time.monotonic())
        )
        picks = ziprange.candidate_members(
            entries, doi=doi, expected_size=hit.get("filesize") or None
        )
        for entry in picks[:3]:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            data, _crc = ziprange.fetch_member(
                manifest,
                index,
                size,
                entry,
                stage,
                max(1.0, remaining),
            )
            if hashlib.md5(data).hexdigest() != hit["md5"]:
                continue
            if not data.startswith(b"%PDF-"):
                continue
            payload = stage / "paper"
            payload.write_bytes(data)
            payload.chmod(0o600)
            fsutil.publish(payload, target)
            job_progress.emit("finalizing", len(data), len(data), "PDF verified from ranged member")
            return target
    except Exception:
        return None
    return None


def _download_byteoffset(hit, manifest, btih, target, stage, budget):
    """Direct range fetch when the byte-offset metadata locates this exact PDF."""
    length = int(hit.get("filesize") or 0)
    if length <= 0:
        return None
    try:
        located = byteoffset_index.locate(hit["md5"])
        if not located or located["btih"] != btih:
            return None
        remaining = budget
        retrieval.transfer_range(
            manifest,
            located["index"],
            located["offset"],
            length,
            stage,
            remaining,
        )
        data = (stage / "book").read_bytes()
        if len(data) != length or hashlib.md5(data).hexdigest() != hit["md5"]:
            return None
        if not data.startswith(b"%PDF-"):
            return None
        payload = stage / "paper"
        payload.write_bytes(data)
        payload.chmod(0o600)
        fsutil.publish(payload, target)
        job_progress.emit("finalizing", length, length, "PDF verified from byte-offset range")
        return target
    except Exception:
        return None


def download(doi, folder, timeout=600):
    hits = [h for h in scimag.lookup(doi) if re.fullmatch("[a-f0-9]{32}", h["md5"])]
    if len(hits) != 1:
        raise ValueError("No unique scimag record with a known MD5")
    hit = hits[0]
    target = Path(folder) / (hit["md5"] + ".pdf")
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    if timeout <= 0:
        raise ValueError("Timeout must be positive")
    path, btih = _manifest(hit)
    idx, size = select(path, btih, hit["zip_name"])
    budget = retrieval.torrent_timeout(size, timeout)
    job_progress.emit("prepared", 0, size, "SciMag archive selected")
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(
        tempfile.mkdtemp(dir=target.parent, prefix=".swarmholler-")
    ).resolve()
    try:
        if sg_tunnel.enabled() and os.environ.get("SWARMHOLLER_RANGE_FETCH", "1") != "0":
            job_progress.emit("downloading", 0, size, "Checking byte-offset map")
            direct = _download_byteoffset(hit, path, btih, target, stage, budget)
            if direct is not None:
                return direct
            job_progress.emit("downloading", 0, size, "Reading ZIP directory and selected member")
            ranged = _download_ranged(
                doi, hit, path, btih, idx, size, target, stage, budget
            )
            if ranged is not None:
                return ranged
        if shutil.disk_usage(target.parent).free < size + RESERVE:
            raise OSError("Insufficient disk space for scimag ZIP")
        archive = stage / "book"
        # The archive is an intermediate, never the device download. Register it
        # before transfer so the job manager can also remove a partial archive
        # if this worker is interrupted.
        job_progress.register_intermediate(archive, size)
        archive = retrieval.transfer(
            path, idx, stage, budget, expected_size=size
        )
        if (
            archive.is_symlink()
            or not archive.is_file()
            or archive.stat().st_size != size
        ):
            raise ValueError("Selected ZIP missing or wrong size")
        job_progress.emit("verifying", size, size, "Extracting the hash-matched PDF")
        published = _publish(archive, target, hit["md5"])
        job_progress.emit("finalizing", size, size, "Removing source archive")
    finally:
        fsutil.remove_with_retry(stage, total_seconds=30.0)
    if stage.exists():
        raise OSError("Source archive staging directory was not removed")
    job_progress.emit("finalizing", size, size, "PDF verified on the library host")
    return published
