#!/usr/bin/env python3
"""Build the final manifest, duplicate register, tree summary and README."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


ROOT = Path(r"I:\Downloads")
MANIFEST_DIR = ROOT / "00_Manifests"
FFPROBE = r"C:\ffmpeg\bin\ffprobe.exe"


def ext(path: Path | str) -> str:
    s = os.path.abspath(str(path))
    if s.startswith("\\\\?\\"):
        return s
    return "\\\\?\\" + s


def read_csv(name: str) -> list[dict[str, str]]:
    p = MANIFEST_DIR / name
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(ext(path), "rb") as f:
        while True:
            b = f.read(8 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def probe_media(path: Path, timeout: int = 30) -> dict[str, object]:
    if path.suffix.lower() not in (".mp4", ".mov", ".m4v", ".m4a", ".mp3", ".mkv"):
        return {}
    try:
        r = subprocess.run(
            [
                FFPROBE,
                "-v",
                "error",
                "-show_entries",
                "format=duration:format_tags=creation_time",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        data = json.loads(r.stdout or "{}")
        fmt = data.get("format", {})
        tags = fmt.get("tags", {})
        return {
            "duration_s": round(float(fmt["duration"]), 3)
            if fmt.get("duration") not in (None, "N/A")
            else "",
            "created_utc": tags.get("creation_time", ""),
            "probe_error": "" if r.returncode == 0 else r.stderr.strip()[:300],
        }
    except Exception as exc:  # noqa: BLE001
        return {"duration_s": "", "created_utc": "", "probe_error": str(exc)[:300]}


def classify(rel: str) -> tuple[str, str, str, bool]:
    """Return role, collection, index_action, is_content."""
    p = rel.replace("\\", "/")
    if p.startswith("00_Manifests/"):
        return "manifest", "Manifests", "exclude", False
    if p.startswith("Archives/The Reading Room - Takeout Source Parts/"):
        return "source_archive", "The Reading Room", "exclude", False
    if p.startswith("Archives/Nested Source Archives/"):
        return "nested_source_archive", "The Reading Room", "exclude", False
    if p.startswith("Archives/Verified Duplicate Sources/"):
        return "verified_duplicate_source", "Duplicates", "exclude", False
    if p.startswith("Needs Review/Incomplete downloads/"):
        return "incomplete_download", "Incomplete downloads", "exclude", False
    if p.startswith("Media/The Reading Room - Recordings/Entanglement Research Lab/"):
        return "loose_media", "Entanglement Research Lab", "index_primary", True
    if p.startswith("Media/The Reading Room - Recordings/Lectures and Talks/"):
        return "loose_media", "Lectures and Talks", "index_primary", True
    if p.startswith("Media/The Reading Room - Recordings/Hiccups/"):
        return "loose_media", "Hiccups", "index_primary", True
    if p.startswith("Academic Library/The Reading Room/"):
        return "collection_file", "The Reading Room", "index_primary", True
    if p.startswith("Academic Library/Books and articles/"):
        return "standalone_book", "Books and articles", "index_primary", True
    return "other", "Unclassified", "index_primary", True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--skip-source-archive-hashes", action="store_true")
    args = ap.parse_args()

    manifests = ROOT / "00_Manifests"
    manifests.mkdir(parents=True, exist_ok=True)
    extraction = {r["organized_relpath"].replace("\\", "/"): r for r in read_csv("extraction_manifest.csv")}
    nested = {r["organized_relpath"].replace("\\", "/"): r for r in read_csv("nested_extraction_manifest.csv")}
    stage2 = {
        Path(r["organized_path"]).relative_to(ROOT).as_posix(): r
        for r in read_csv("stage2_loose_moves.csv")
    }
    stage1 = {
        Path(r["organized_path"]).relative_to(ROOT).as_posix(): r
        for r in read_csv("stage1_archive_moves.csv")
    }
    sha_cache = {
        r["relative_path"]: r["sha256"]
        for r in read_csv("asset_manifest.csv")
        if len(r.get("sha256", "")) == 64
    }

    rows: list[dict[str, object]] = []
    for dirpath, dirnames, filenames in os.walk(ext(ROOT)):
        if os.path.abspath(dirpath) == os.path.abspath(ext(ROOT)):
            dirnames[:] = [d for d in dirnames if d != "00_Manifests"]
        rel_dir = os.path.relpath(dirpath, ext(ROOT)).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""
        dirnames.sort()
        for fn in sorted(filenames):
            if not rel_dir and fn == "README.md":
                continue
            if ".part-" in fn:
                raise RuntimeError(f"temporary part file remains: {rel_dir}/{fn}")
            rel = f"{rel_dir}/{fn}".lstrip("/")
            p = ROOT / Path(rel)
            st = p.stat()
            role, collection, action, is_content = classify(rel)
            sha = ""
            source_container = ""
            source_member = ""
            original_name = fn
            notes = ""
            if rel in extraction:
                src = extraction[rel]
                sha = src.get("sha256", "")
                source_container = src.get("archive", "")
                source_member = src.get("member", "")
            elif rel in nested:
                src = nested[rel]
                sha = src.get("sha256", "")
                source_container = src.get("source_archive", "")
                source_member = src.get("member", "")
            elif rel in stage2:
                original_name = Path(stage2[rel]["original_path"]).name
                if original_name.endswith(".crdownload"):
                    notes = "Partial MP4; FFmpeg reported missing picture/partial file. Kept excluded from indexing."
            if not sha and rel in sha_cache:
                sha = sha_cache[rel]
            rows.append(
                {
                    "asset_id": "",
                    "relative_path": rel,
                    "top_level": rel.split("/", 1)[0],
                    "collection": collection,
                    "role": role,
                    "extension": p.suffix.lower().lstrip("."),
                    "bytes": st.st_size,
                    "sha256": sha,
                    "suggested_index_action": action,
                    "duplicate_group": "",
                    "duplicate_of": "",
                    "original_filename": original_name,
                    "source_container": source_container,
                    "source_member": source_member,
                    "mtime_utc": dt.datetime.fromtimestamp(
                        st.st_mtime, tz=dt.timezone.utc
                    ).isoformat(timespec="seconds"),
                    "media_duration_s": "",
                    "media_created_utc": "",
                    "notes": notes,
                }
            )

    # Hash any files not already hashed by the extraction stages.
    need_hash = []
    for r in rows:
        role = str(r["role"])
        if r["sha256"]:
            continue
        if args.skip_source_archive_hashes and role == "source_archive":
            r["sha256"] = ""
            r["notes"] = "Source-archive hash skipped by request."
            continue
        need_hash.append(r)

    def hash_one(r: dict[str, object]) -> tuple[str, str]:
        return str(r["relative_path"]), sha256_file(ROOT / Path(str(r["relative_path"])))

    if need_hash:
        print(f"Hashing {len(need_hash)} files not covered by extraction manifest", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(hash_one, r): r for r in need_hash}
            done = 0
            for fut in concurrent.futures.as_completed(futures):
                rel, digest = fut.result()
                r = futures[fut]
                r["sha256"] = digest
                done += 1
                print(f"HASHED {done}/{len(need_hash)} {rel}", flush=True)

    # Media metadata probes (parallel, read-only).
    media_rows = [r for r in rows if r["extension"] in ("mp4", "mov", "m4a", "mp3", "m4v")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(probe_media, ROOT / str(r["relative_path"])): r for r in media_rows}
        for fut in concurrent.futures.as_completed(futures):
            r = futures[fut]
            info = fut.result()
            r["media_duration_s"] = info.get("duration_s", "")
            r["media_created_utc"] = info.get("created_utc", "")
            if info.get("probe_error"):
                r["notes"] = (str(r["notes"]) + " " + str(info["probe_error"])).strip()

    rows.sort(key=lambda r: str(r["relative_path"]).casefold())
    for i, r in enumerate(rows, 1):
        r["asset_id"] = f"DL{i:05d}"

    # Exact duplicate register over indexable content only.
    groups: dict[str, list[dict[str, object]]] = {}
    for r in rows:
        if r["role"] in ("collection_file", "loose_media", "standalone_book") and r["sha256"]:
            groups.setdefault(str(r["sha256"]), []).append(r)
    duplicate_rows: list[dict[str, object]] = []
    group_counter = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda r: (len(str(r["relative_path"])), str(r["relative_path"]).casefold()))
        group_counter += 1
        group_id = f"TMPDUP{group_counter:04d}"
        canonical = members[0]
        for j, r in enumerate(members):
            r["duplicate_group"] = group_id
            r["suggested_index_action"] = "index_primary" if j == 0 else "skip_exact_duplicate"
            if j:
                r["duplicate_of"] = canonical["asset_id"]
            duplicate_rows.append(
                {
                    "duplicate_group": group_id,
                    "sha256": r["sha256"],
                    "bytes": r["bytes"],
                    "asset_id": r["asset_id"],
                    "relative_path": r["relative_path"],
                    "is_canonical": "yes" if j == 0 else "no",
                    "duplicate_of_asset_id": "" if j == 0 else canonical["asset_id"],
                    "duplicate_of_path": "" if j == 0 else canonical["relative_path"],
                }
            )
    # Reassign clean sequential group ids and rebuild the duplicate register.
    gid_map = {g: f"DUP{i:04d}" for i, g in enumerate(sorted({str(r["duplicate_group"]) for r in rows if r["duplicate_group"]}), 1)}
    for r in rows:
        if r["duplicate_group"]:
            r["duplicate_group"] = gid_map[str(r["duplicate_group"])]
    for r in duplicate_rows:
        r["duplicate_group"] = gid_map[str(r["duplicate_group"])]

    # The verified loose-video duplicate lives outside indexable content.
    johnny_hash = "09d2d5d707025f543f3ca66c996d5d31f21a65f87fb9cd7ab21725888d271841"
    canonical_johnny = next(
        (
            r
            for r in rows
            if r["role"] == "loose_media"
            and r["sha256"] == johnny_hash
            and "Courage to Matter" in str(r["relative_path"])
        ),
        None,
    )
    loose_dup = next(
        (r for r in rows if r["role"] == "verified_duplicate_source" and r["sha256"] == johnny_hash),
        None,
    )
    if loose_dup and canonical_johnny:
        loose_dup["duplicate_group"] = canonical_johnny["duplicate_group"] or "DUP-LOOSE-01"
        loose_dup["duplicate_of"] = canonical_johnny["asset_id"]
        loose_dup["suggested_index_action"] = "exclude"
        loose_dup["notes"] = (
            "SHA-256 identical to canonical lecture copy; kept as source duplicate, excluded from index."
        )
        duplicate_rows.append(
            {
                "duplicate_group": loose_dup["duplicate_group"],
                "sha256": loose_dup["sha256"],
                "bytes": loose_dup["bytes"],
                "asset_id": loose_dup["asset_id"],
                "relative_path": loose_dup["relative_path"],
                "is_canonical": "no",
                "duplicate_of_asset_id": canonical_johnny["asset_id"],
                "duplicate_of_path": canonical_johnny["relative_path"],
            }
        )

    asset_fields = [
        "asset_id",
        "relative_path",
        "top_level",
        "collection",
        "role",
        "extension",
        "bytes",
        "sha256",
        "suggested_index_action",
        "duplicate_group",
        "duplicate_of",
        "original_filename",
        "source_container",
        "source_member",
        "mtime_utc",
        "media_duration_s",
        "media_created_utc",
        "notes",
    ]
    with (manifests / "asset_manifest.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=asset_fields)
        w.writeheader()
        w.writerows(rows)
    with (manifests / "duplicate_register.csv").open("w", encoding="utf-8-sig", newline="") as f:
        fields = [
            "duplicate_group",
            "sha256",
            "bytes",
            "asset_id",
            "relative_path",
            "is_canonical",
            "duplicate_of_asset_id",
            "duplicate_of_path",
        ]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(duplicate_rows)

    # Source inventory (original root files and where they went).
    source_rows = []
    by_org = {str(r["relative_path"]): r for r in rows}
    for rel, src in sorted({**stage1, **stage2}.items()):
        original = src["original_path"]
        for candidate in (Path(original).name,):
            if candidate not in original:
                pass
        r = by_org.get(rel)
        source_rows.append(
            {
                "original_path": original,
                "organized_path": str(ROOT / Path(rel)),
                "bytes": src["bytes"],
                "sha256": r["sha256"] if r else "",
                "disposition": "moved",
            }
        )
    with (manifests / "source_inventory.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["original_path", "organized_path", "bytes", "sha256", "disposition"],
        )
        w.writeheader()
        w.writerows(source_rows)

    # Directory summary by top two levels.
    summary: dict[str, dict[str, int]] = {}
    for r in rows:
        parts = str(r["relative_path"]).split("/")
        key = "/".join(parts[:2]) if len(parts) > 2 else parts[0]
        entry = summary.setdefault(key, {"files": 0, "bytes": 0})
        entry["files"] += 1
        entry["bytes"] += int(r["bytes"])
    with (manifests / "directory_summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["directory", "files", "bytes", "GB"])
        for k, v in sorted(summary.items()):
            w.writerow([k, v["files"], v["bytes"], f"{v['bytes']/1e9:.3f}"])

    # Compact text tree, depth 3.
    lines = [str(ROOT)]
    tree_root = ext(ROOT)
    for dirpath, dirnames, filenames in os.walk(tree_root):
        rel = os.path.relpath(dirpath, tree_root)
        depth = 0 if rel == "." else len(Path(rel).parts)
        if depth > 3:
            dirnames[:] = []
            continue
        dirnames.sort()
        if depth > 0:
            indent = "  " * (depth - 1)
            nfiles = len(filenames)
            lines.append(f"{indent}{Path(dirpath).name}/  [{nfiles} files]")
        if depth == 3:
            dirnames[:] = []
    (manifests / "tree_depth3.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    outer_report_path = manifests / "extraction_report.json"
    outer_report = json.loads(outer_report_path.read_text(encoding="utf-8")) if outer_report_path.exists() else {}
    nested_report_path = manifests / "nested_archive_report.json"
    nested_report = json.loads(nested_report_path.read_text(encoding="utf-8")) if nested_report_path.exists() else {}
    roles: dict[str, dict[str, int]] = {}
    for r in rows:
        e = roles.setdefault(str(r["role"]), {"files": 0, "bytes": 0})
        e["files"] += 1
        e["bytes"] += int(r["bytes"])
    actions: dict[str, int] = {}
    for r in rows:
        actions[str(r["suggested_index_action"])] = actions.get(str(r["suggested_index_action"]), 0) + 1
    report = {
        "built_at": dt.datetime.now().isoformat(timespec="seconds"),
        "root": str(ROOT),
        "file_rows": len(rows),
        "total_bytes": sum(int(r["bytes"]) for r in rows),
        "roles": roles,
        "suggested_index_actions": actions,
        "duplicate_groups": len({str(r["duplicate_group"]) for r in duplicate_rows if r["duplicate_group"]}),
        "duplicate_file_rows": len(duplicate_rows),
        "outer_extraction": outer_report,
        "nested_extraction": nested_report,
    }
    (manifests / "build_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    def gb(n: int) -> str:
        return f"{n / 1e9:,.2f} GB"

    col_rows = []
    for top in ("Academic Library", "Media", "Archives", "Needs Review", "00_Manifests"):
        subset = [r for r in rows if r["top_level"] == top]
        col_rows.append(
            (top, len(subset), sum(int(r["bytes"]) for r in subset))
        )
    indexable = [r for r in rows if r["suggested_index_action"] == "index_primary"]
    readme = [
        "# I:\\Downloads — Prepared Content Tree",
        "",
        f"Prepared: {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (local)",
        "",
        "## What is here",
        "",
        "This is the unpacked, catalogued form of the 2026-12-22 Downloads batch.",
        "All 23 Google Takeout ZIP parts were extracted into one `The Reading Room` tree.",
        "The original ZIP parts are retained under `Archives`; they are not part of the indexable content.",
        "",
        "## Directory map",
        "",
        "```text",
        "I:\\Downloads\\",
        "├── Academic Library\\",
        "│   ├── The Reading Room\\        merged, normalized Takeout content",
        "│   └── Books and articles\\      standalone EPUBs",
        "├── Media\\",
        "│   └── The Reading Room - Recordings\\",
        "│       ├── Entanglement Research Lab\\",
        "│       ├── Lectures and Talks\\",
        "│       └── Hiccups\\",
        "├── Archives\\",
        "│   ├── The Reading Room - Takeout Source Parts\\  original 23 ZIPs",
        "│   ├── Nested Source Archives\\                  unpacked inner ZIPs",
        "│   └── Verified Duplicate Sources\\               exact duplicate lecture copy",
        "├── Needs Review\\",
        "│   └── Incomplete downloads\\    partial .crdownload, excluded",
        "├── 00_Manifests\\                CSV/JSON manifests and logs",
        "└── README.md                     this document",
        "```",
        "",
        "## Counts",
        "",
        "| Top-level area | Files | Size |",
        "|---|---:|---:|",
    ]
    for top, count, size in col_rows:
        readme.append(f"| {top} | {count:,} | {gb(size)} |")
    readme += [
        "",
        f"- Total files represented: **{len(rows):,}** ({gb(sum(int(r['bytes']) for r in rows))}).",
        f"- Index-primary candidates: **{len(indexable):,}**.",
        f"- Exact-duplicate groups inside indexable content: **{len({str(r['duplicate_group']) for r in rows if r['duplicate_group'] and r['role'] in ('collection_file','loose_media','standalone_book')})}**.",
        f"- Outer archive members verified and extracted: **{len(extraction):,}** files.",
        "- The 23 outer ZIPs had zero CRC or size failures at extraction time.",
        f"- Nested containers: **{nested_report.get('valid_nested_archives', 0)}** valid ZIPs unpacked to **{nested_report.get('extracted_files', 0)}** files ({gb(int(nested_report.get('extracted_bytes', 0)))}); one 0-byte placeholder was skipped.",
        "",
        "## Handling decisions",
        "",
        "- Archive member paths were normalized for Windows: trailing spaces and dots were stripped from each component, and the shared `The Reading Room ` wrapper became `The Reading Room`. No member collided after normalization.",
        "- Original archive member paths remain in `asset_manifest.csv` (`source_container`, `source_member`).",
        "- Exact duplicates found inside the Takeout tree were left at their original relative paths. The duplicate register marks one canonical copy per SHA-256 group and suggests skipping the rest during indexing.",
        "- The two loose `Copy of Johnny Golding...` files are byte-identical. One is the canonical lecture copy; the other is in `Archives\\Verified Duplicate Sources` and is excluded.",
        "- Loose recordings have cleaned filenames: downloader suffixes such as `-029`, `_default`, `Copy of`, and the duplicate `(1)` were removed. The original filename is in `asset_manifest.csv`.",
        "- `Unconfirmed 130013.crdownload` is an incomplete MP4. FFmpeg reported `Invalid NAL unit size`, `missing picture in access unit`, and `partial file`. It remains with its `.crdownload` extension under `Needs Review` and is excluded from indexing.",
        "- The one 0-byte `MARL_CARNIVAL_RCA_2018.zip` is an invalid/placeholder container, not a real archive. It is left in place and recorded in `nested_archive_report.json`.",
        "- The EPUB that arrived during processing at 20:24 (`Claude AI Bible...`, 407,286 bytes) is included under `Academic Library\\Books and articles`.",
        "",
        "## Indexation entry points",
        "",
        "1. Read `asset_manifest.csv` and filter `suggested_index_action == index_primary` for first-pass indexing.",
        "2. Use `duplicate_register.csv` to link duplicate rows back to canonical assets.",
        "3. Skip `Archives`, `Needs Review`, and `00_Manifests` for the content index.",
        "4. `source_inventory.csv` maps every original root file to its current location and checksum.",
        "",
        "## Manifest files",
        "",
        "- `asset_manifest.csv` — complete file-level register with SHA-256, provenance, and index action",
        "- `duplicate_register.csv` — exact duplicate groups and canonical paths",
        "- `source_inventory.csv` — original root files → organized destinations",
        "- `directory_summary.csv` — counts and bytes by top-two-level directory",
        "- `tree_depth3.txt` — compact directory tree",
        "- `extraction_manifest.csv` — one row per outer ZIP member",
        "- `extraction_report.json` — extraction totals and failures",
        "- `nested_extraction_manifest.csv` / `nested_archive_report.json` — inner archive results",
        "- `build_report.json` — final manifest totals",
        "",
    ]
    (ROOT / "README.md").write_text("\n".join(readme), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False)[:4000], flush=True)


if __name__ == "__main__":
    main()
