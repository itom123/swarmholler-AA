#!/usr/bin/env python3
"""Recursively unpack valid ZIP containers inside The Reading Room tree."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import time
import zipfile
import zlib


ROOT = Path(r"I:\Downloads")
MANIFEST_DIR = ROOT / "00_Manifests"
LIBRARY_DIR = ROOT / "Academic Library" / "The Reading Room"
NESTED_SOURCE_DIR = ROOT / "Archives" / "Nested Source Archives"


def ext(path: Path | str) -> str:
    s = os.path.abspath(str(path))
    if s.startswith("\\\\?\\"):
        return s
    return "\\\\?\\" + s


def plain(path: str | Path) -> Path:
    s = str(path)
    if s.startswith("\\\\?\\"):
        s = s[4:]
    return Path(s)


def clean_component(part: str) -> str:
    part = part.strip(" ").rstrip(" .")
    part = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part)
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?", part):
        part = "_" + part
    return part


def normalized_parts(name: str) -> list[str]:
    raw = [p for p in name.replace("\\", "/").split("/") if p not in ("", "/")]
    parts = [clean_component(p) for p in raw]
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"unsafe member path: {name!r}")
    return parts


def unpack_one(zip_path: Path) -> tuple[list[dict[str, object]], dict[str, object]]:
    rel_zip = zip_path.relative_to(LIBRARY_DIR).as_posix()
    size = zip_path.stat().st_size
    if not zipfile.is_zipfile(ext(zip_path)):
        return [], {
            "archive_relpath": rel_zip,
            "bytes": size,
            "status": "invalid_or_zero_byte_placeholder",
            "destination": "",
            "files": 0,
        }
    with zipfile.ZipFile(ext(zip_path)) as zf:
        infos = zf.infolist()
        if any(i.flag_bits & 0x1 for i in infos):
            raise RuntimeError(f"encrypted nested archive: {rel_zip}")
        file_parts = [normalized_parts(i.filename) for i in infos if not i.is_dir()]
        if not file_parts:
            return [], {
                "archive_relpath": rel_zip,
                "bytes": size,
                "status": "empty_archive",
                "destination": "",
                "files": 0,
            }
        firsts = {p[0] for p in file_parts}
        common_root = ""
        if len(firsts) == 1 and all(len(p) >= 2 for p in file_parts):
            common_root = next(iter(firsts))
        dest_dir = zip_path.parent / (common_root or zip_path.stem)
        rows: list[dict[str, object]] = []
        for info in infos:
            parts = normalized_parts(info.filename)
            if common_root:
                parts = parts[1:]
            rel_inner = PurePosixPath(*parts)
            out_path = dest_dir.joinpath(*parts)
            if info.is_dir():
                os.makedirs(ext(out_path), exist_ok=True)
                continue
            os.makedirs(ext(out_path.parent), exist_ok=True)
            tmp = out_path.parent / (
                out_path.name + f".part-{os.getpid()}-{time.time_ns()}"
            )
            sha = hashlib.sha256()
            crc = 0
            written = 0
            try:
                with zf.open(info, "r") as src, open(ext(tmp), "wb") as dst:
                    while True:
                        b = src.read(4 * 1024 * 1024)
                        if not b:
                            break
                        dst.write(b)
                        sha.update(b)
                        crc = zlib.crc32(b, crc)
                        written += len(b)
                crc &= 0xFFFFFFFF
                if written != info.file_size or crc != (info.CRC & 0xFFFFFFFF):
                    raise IOError(f"CRC/size mismatch: {info.filename}")
                if os.path.exists(ext(out_path)):
                    raise FileExistsError(f"nested destination exists: {out_path}")
                os.replace(ext(tmp), ext(out_path))
                try:
                    stamp = dt.datetime(*info.date_time).timestamp()
                    os.utime(ext(out_path), (stamp, stamp))
                except (OSError, OverflowError, ValueError):
                    pass
            finally:
                if os.path.exists(ext(tmp)):
                    os.unlink(ext(tmp))
            rows.append(
                {
                    "source_archive": rel_zip,
                    "source_archive_sha256": "",
                    "member": info.filename,
                    "organized_relpath": out_path.relative_to(ROOT).as_posix(),
                    "bytes": info.file_size,
                    "sha256": sha.hexdigest(),
                    "zip_crc32": f"{info.CRC:08X}",
                    "zip_method": info.compress_type,
                    "zip_modified": "%04d-%02d-%02dT%02d:%02d:%02d"
                    % info.date_time,
                    "status": "extracted",
                }
            )
    return rows, {
        "archive_relpath": rel_zip,
        "bytes": size,
        "status": "extracted",
        "destination": dest_dir.relative_to(ROOT).as_posix(),
        "files": len(rows),
        "common_root_stripped": common_root,
    }


def main() -> None:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    valid_zips = []
    zip_paths = []
    for dp, dns, fns in os.walk(ext(LIBRARY_DIR)):
        dns.sort()
        for f in sorted(fns):
            if f.lower().endswith(".zip"):
                zip_paths.append(plain(dp) / f)
    all_rows: list[dict[str, object]] = []
    report = []
    for zp in sorted(zip_paths, key=lambda p: p.as_posix().casefold()):
        rows, item = unpack_one(zp)
        all_rows.extend(rows)
        report.append(item)
        print(item["status"], item["archive_relpath"], item["files"])
        if item["status"] == "extracted":
            valid_zips.append(zp)
    # Move only fully unpacked nested containers out of the content tree.
    for zp in valid_zips:
        dst = NESTED_SOURCE_DIR / zp.relative_to(LIBRARY_DIR)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if os.path.exists(ext(dst)):
            raise FileExistsError(f"nested source archive destination exists: {dst}")
        shutil.move(str(zp), str(dst))
        for r in all_rows:
            if r["source_archive"] == zp.relative_to(LIBRARY_DIR).as_posix():
                r["source_archive_path"] = dst.relative_to(ROOT).as_posix()
                r["source_archive_sha256"] = ""
    # Compute the hashes of the moved source containers too.
    for zp in valid_zips:
        dst = NESTED_SOURCE_DIR / zp.relative_to(LIBRARY_DIR)
        h = hashlib.sha256()
        with open(ext(dst), "rb") as f:
            while True:
                b = f.read(8 * 1024 * 1024)
                if not b:
                    break
                h.update(b)
        for r in all_rows:
            if r.get("source_archive_path") == dst.relative_to(ROOT).as_posix():
                r["source_archive_sha256"] = h.hexdigest()
    fields = [
        "source_archive",
        "source_archive_path",
        "source_archive_sha256",
        "member",
        "organized_relpath",
        "bytes",
        "sha256",
        "zip_crc32",
        "zip_method",
        "zip_modified",
        "status",
    ]
    with (MANIFEST_DIR / "nested_extraction_manifest.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(all_rows)
    out = {
        "scanned_zip_files": len(zip_paths),
        "valid_nested_archives": len(valid_zips),
        "extracted_files": len(all_rows),
        "extracted_bytes": sum(int(r["bytes"]) for r in all_rows),
        "archives": report,
    }
    (MANIFEST_DIR / "nested_archive_report.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(out, indent=2, ensure_ascii=False)[:4000])


if __name__ == "__main__":
    main()
