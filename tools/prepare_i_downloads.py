#!/usr/bin/env python3
"""Unpack and normalize the 2026-12-22 I:\\Downloads batch.

The script is resumable at the archive level. Source archives are moved into
I:\\Downloads\\Archives\\The Reading Room - Takeout Source Parts before
extraction; extracted files are CRC-verified by zipfile and SHA-256 hashed on
the way out. No source file is overwritten.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import threading
import time
import zipfile
import zlib


ROOT = Path(r"I:\Downloads")
MANIFEST_DIR = ROOT / "00_Manifests"
ARCHIVE_DIR = ROOT / "Archives" / "The Reading Room - Takeout Source Parts"
LIBRARY_DIR = ROOT / "Academic Library" / "The Reading Room"

WRITE_LOCK = threading.Lock()


def ext(path: Path | str) -> str:
    """Return a Windows extended-length path."""
    s = os.path.abspath(str(path))
    if s.startswith("\\\\?\\"):
        return s
    if s.startswith("\\\\"):
        return "\\\\?\\UNC\\" + s.lstrip("\\")
    return "\\\\?\\" + s


def clean_component(part: str) -> str:
    part = part.strip(" ").rstrip(" .")
    part = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part)
    if re.fullmatch(
        r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?", part
    ):
        part = "_" + part
    return part


def normalize_member(name: str) -> tuple[str, PurePosixPath]:
    raw_parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", "/")]
    parts = [clean_component(p) for p in raw_parts]
    if not parts:
        raise ValueError(f"empty member name: {name!r}")
    if parts[0].casefold() != "the reading room":
        raise ValueError(f"unexpected archive root: {name!r}")
    parts[0] = "The Reading Room"
    rel = PurePosixPath(*parts[1:]) if len(parts) > 1 else PurePosixPath(".")
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"unsafe member path: {name!r}")
    return "/".join(parts), rel


def move_without_overwrite(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(ext(dst)):
        raise FileExistsError(f"destination already exists: {dst}")
    shutil.move(str(src), str(dst))


def archive_sort_key(p: Path) -> tuple[int, str]:
    m = re.search(r"-(\d{3})\.zip$", p.name)
    return (int(m.group(1)) if m else 9999, p.name)


def stage_archives() -> list[tuple[str, str, int, float]]:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    sources = sorted(ROOT.glob("The Reading Room -*.zip"), key=archive_sort_key)
    moved: list[tuple[str, str, int, float]] = []
    for src in sources:
        dst = ARCHIVE_DIR / src.name
        stat = src.stat()
        if os.path.exists(dst):
            if ext(src) == ext(dst):
                moved.append((str(src), str(dst), stat.st_size, stat.st_mtime))
                continue
            raise FileExistsError(f"both source and destination exist: {src} -> {dst}")
        move_without_overwrite(src, dst)
        moved.append((str(src), str(dst), stat.st_size, stat.st_mtime))
    return moved


def already_extracted_rows() -> dict[str, dict[str, str]]:
    path = MANIFEST_DIR / "extraction_manifest.csv"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return {row["organized_relpath"]: row for row in csv.DictReader(f)}


def extract_archive(
    archive: Path,
    previous: dict[str, dict[str, str]],
    log_path: Path,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        for index, info in enumerate(infos, 1):
            norm, rel = normalize_member(info.filename)
            if info.is_dir():
                if rel != PurePosixPath("."):
                    os.makedirs(ext(LIBRARY_DIR / str(rel)), exist_ok=True)
                continue
            out_path = LIBRARY_DIR / str(rel)
            organized_rel = out_path.relative_to(ROOT).as_posix()
            os.makedirs(ext(out_path.parent), exist_ok=True)
            if out_path.exists():
                st = out_path.stat()
                old = previous.get(organized_rel)
                if st.st_size != info.file_size:
                    raise FileExistsError(
                        f"unexpected existing output ({st.st_size} bytes): {out_path}"
                    )
                if old and old.get("sha256"):
                    digest = old["sha256"]
                else:
                    h = hashlib.sha256()
                    with open(ext(out_path), "rb") as existing:
                        while True:
                            chunk = existing.read(4 * 1024 * 1024)
                            if not chunk:
                                break
                            h.update(chunk)
                    digest = h.hexdigest()
                rows.append(
                    {
                        "archive": archive.name,
                        "member": info.filename,
                        "normalized_member": norm,
                        "organized_relpath": organized_rel,
                        "bytes": info.file_size,
                        "sha256": digest,
                        "zip_crc32": f"{info.CRC:08X}",
                        "zip_method": info.compress_type,
                        "zip_modified": "%04d-%02d-%02dT%02d:%02d:%02d"
                        % info.date_time,
                        "status": "already_present",
                    }
                )
                continue
            temp_path = out_path.parent / (
                out_path.name + f".part-{os.getpid()}-{threading.get_ident()}"
            )
            sha = hashlib.sha256()
            crc = 0
            written = 0
            # ZipFile.open performs the CRC check when the stream reaches EOF.
            with zf.open(info, "r") as src, open(ext(temp_path), "wb") as dst_f:
                while True:
                    chunk = src.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    dst_f.write(chunk)
                    sha.update(chunk)
                    crc = zlib.crc32(chunk, crc)
                    written += len(chunk)
            crc &= 0xFFFFFFFF
            if written != info.file_size:
                os.unlink(ext(temp_path))
                raise IOError(
                    f"size mismatch for {info.filename}: {written} != {info.file_size}"
                )
            if crc != (info.CRC & 0xFFFFFFFF):
                os.unlink(ext(temp_path))
                raise IOError(
                    f"CRC mismatch for {info.filename}: {crc:08X} != {info.CRC:08X}"
                )
            os.replace(ext(temp_path), ext(out_path))
            try:
                stamp = dt.datetime(*info.date_time).timestamp()
                os.utime(ext(out_path), (stamp, stamp))
            except (OSError, OverflowError, ValueError):
                pass
            rows.append(
                {
                    "archive": archive.name,
                    "member": info.filename,
                    "normalized_member": norm,
                    "organized_relpath": organized_rel,
                    "bytes": info.file_size,
                    "sha256": sha.hexdigest(),
                    "zip_crc32": f"{info.CRC:08X}",
                    "zip_method": info.compress_type,
                    "zip_modified": "%04d-%02d-%02dT%02d:%02d:%02d"
                    % info.date_time,
                    "status": "extracted",
                }
            )
            if index % 25 == 0 or index == len(infos):
                with WRITE_LOCK, log_path.open("a", encoding="utf-8") as log:
                    log.write(
                        f"{time.strftime('%H:%M:%S')} {archive.name}: "
                        f"{index}/{len(infos)}\n"
                    )
    return rows


def run_extract(workers: int) -> None:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    moved = stage_archives()
    if moved:
        moves_path = MANIFEST_DIR / "stage1_archive_moves.csv"
        with moves_path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["original_path", "organized_path", "bytes", "mtime_epoch"])
            w.writerows(moved)
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    archives = sorted(ARCHIVE_DIR.glob("*.zip"), key=archive_sort_key)
    previous = already_extracted_rows()
    log_path = MANIFEST_DIR / "extraction.log"
    all_rows: list[dict[str, object]] = []
    failures: list[tuple[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(extract_archive, a, previous, log_path): a for a in archives
        }
        for fut in concurrent.futures.as_completed(futures):
            a = futures[fut]
            try:
                rows = fut.result()
                all_rows.extend(rows)
                new_count = sum(r["status"] == "extracted" for r in rows)
                existing_count = len(rows) - new_count
                print(
                    f"OK {a.name}: {new_count} extracted, "
                    f"{existing_count} already present",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001 - reported and persisted
                failures.append((a.name, f"{type(exc).__name__}: {exc}"))
                print(f"FAIL {a.name}: {type(exc).__name__}: {exc}", flush=True)
    all_rows.sort(key=lambda r: (str(r["archive"]), str(r["member"])))
    fields = [
        "archive",
        "member",
        "normalized_member",
        "organized_relpath",
        "bytes",
        "sha256",
        "zip_crc32",
        "zip_method",
        "zip_modified",
        "status",
    ]
    manifest_path = MANIFEST_DIR / "extraction_manifest.csv"
    tmp = manifest_path.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(all_rows)
    os.replace(tmp, manifest_path)
    report = {
        "archives": len(archives),
        "file_entries": len(all_rows),
        "bytes": sum(int(r["bytes"]) for r in all_rows),
        "failures": failures,
        "finished_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (MANIFEST_DIR / "extraction_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2), flush=True)
    if failures:
        sys.exit(2)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("extract")
    p.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.command == "extract":
        run_extract(args.workers)


if __name__ == "__main__":
    main()
