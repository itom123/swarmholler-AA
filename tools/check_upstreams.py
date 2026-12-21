#!/usr/bin/env python3
"""Check pinned upstreams for drift and verify the vendored Liquid Glass copy.

Exit codes:
  0  everything current (or --refresh-lock wrote the lock successfully)
  1  an update is available, the installed CLI differs, or vendored files drifted
  2  the upstream could not be queried
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = ROOT / "upstreams.lock.json"
API = "https://api.github.com"
UA = "swarmholler-upstream-check/1"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def github_json(path: str, token: str | None = None, timeout: int = 25) -> Any:
    req = urllib.request.Request(
        API + path,
        headers={
            "User-Agent": UA,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def git_blob_sha(data: bytes) -> str:
    """Git blob object id for LF-normalised bytes (matches GitHub tree entries)."""
    data = data.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def parse_version(text: str) -> str | None:
    match = re.search(r"v?(\d+\.\d+(?:\.\d+){0,2})", text)
    return ("v" + match.group(1)) if match else None


def detect_local_zlib(entry: dict[str, Any]) -> tuple[str | None, str | None]:
    candidates: list[str] = []
    if os.environ.get("SWARMHOLLER_ZLIB_BIN"):
        candidates.append(os.environ["SWARMHOLLER_ZLIB_BIN"])
    found = shutil.which("zlib")
    if found:
        candidates.append(found)
    if platform.system() == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(str(Path(local) / "Microsoft" / "WinGet" / "Links" / "zlib.exe"))
    for exe in candidates:
        if not Path(exe).exists():
            continue
        try:
            out = subprocess.run(
                [exe, "--version"], capture_output=True, text=True, timeout=15,
                encoding="utf-8", errors="replace",
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        blob = (out.stdout or "") + "\n" + (out.stderr or "")
        version = parse_version(blob)
        if version:
            return version, exe
    return None, None


def verify_vendor(lock: dict[str, Any], fetch: Callable[[str], Any]) -> dict[str, Any]:
    entry = lock["upstreams"]["bilalgursen/liquid-glass"]
    tree = fetch("/repos/bilalgursen/liquid-glass/git/trees/%s?recursive=1" % entry["pinned_commit"])
    if tree.get("truncated"):
        raise RuntimeError("upstream tree listing was truncated")
    prefix = "src/components/liquid-glass/"
    blobs = {
        node["path"][len(prefix):]: node["sha"]
        for node in tree["tree"]
        if node["type"] == "blob" and node["path"].startswith(prefix)
    }
    license_sha = next(
        (node["sha"] for node in tree["tree"] if node["type"] == "blob" and node["path"] == "LICENSE"), None
    )
    result: dict[str, Any] = {"ok": True, "copies": [], "upstream_files": len(blobs)}
    if not blobs or license_sha is None:
        return {"ok": False, "error": "pinned tree has no glass files or LICENSE", "copies": [], "upstream_files": len(blobs)}
    for rel_dir in entry["paths"]:
        base = ROOT / rel_dir
        local = {
            p.relative_to(base).as_posix(): p
            for p in base.rglob("*") if p.is_file()
        } if base.is_dir() else {}
        missing = sorted(set(blobs) - set(local))
        extra = sorted(set(local) - set(blobs))
        changed = sorted(name for name in (set(blobs) & set(local)) if git_blob_sha(local[name].read_bytes()) != blobs[name])
        copy = {"path": rel_dir, "local_files": len(local), "missing": missing, "extra": extra, "changed": changed, "license_ok": False}
        lic = base.parent / "liquid-glass.LICENSE"
        copy["license_ok"] = lic.is_file() and git_blob_sha(lic.read_bytes()) == license_sha
        if missing or extra or changed or not copy["license_ok"]:
            result["ok"] = False
        result["copies"].append(copy)
    return result


def build_report(
    lock: dict[str, Any],
    fetch: Callable[[str], Any] = github_json,
    detect: Callable[[dict[str, Any]], tuple[str | None, str | None]] = detect_local_zlib,
) -> dict[str, Any]:
    rows: dict[str, Any] = {}
    actions: list[str] = []

    z = lock["upstreams"]["heartleo/zlib"]
    release = fetch("/repos/heartleo/zlib/releases/latest")
    main = fetch("/repos/heartleo/zlib/commits/main")
    installed = z["installed"]["version"]
    local_version, local_path = detect(z)
    latest = release["tag_name"]
    main_sha = main["sha"]
    main_message = main["commit"]["message"].splitlines()[0]
    main_date = main["commit"]["committer"]["date"]
    release_current = installed == latest
    local_ok = local_version is None or local_version == installed
    if not release_current:
        actions.append("heartleo/zlib: release %s is available (installed %s)" % (latest, installed))
    if not local_ok:
        actions.append("heartleo/zlib: local CLI is %s but lock says %s" % (local_version, installed))
    rows["heartleo/zlib"] = {
        "installed": installed,
        "local_cli_version": local_version,
        "local_cli_path": local_path,
        "local_cli_matches_lock": local_ok,
        "latest_release": latest,
        "latest_release_published_at": release.get("published_at"),
        "release_current": release_current,
        "main_commit": main_sha,
        "main_commit_date": main_date,
        "main_commit_message": main_message,
        "recorded_main_commit": z["watch"]["main_commit"],
        "main_moved_since_record": main_sha != z["watch"]["main_commit"],
        "verdict": "CURRENT" if release_current and local_ok else "UPDATE",
        "observed": {
            "latest_release": latest,
            "latest_release_published_at": release.get("published_at"),
            "main_commit": main_sha,
            "main_commit_date": main_date,
        },
    }

    g = lock["upstreams"]["bilalgursen/liquid-glass"]
    gmain = fetch("/repos/bilalgursen/liquid-glass/commits/main")
    gmain_sha = gmain["sha"]
    pinned_current = g["pinned_commit"] == gmain_sha
    if not pinned_current:
        actions.append("bilalgursen/liquid-glass: upstream main moved %s -> %s" % (g["pinned_commit"][:7], gmain_sha[:7]))
    vendor = verify_vendor(lock, fetch)
    if not vendor["ok"]:
        actions.append("bilalgursen/liquid-glass: vendored files differ from pinned commit")
    rows["bilalgursen/liquid-glass"] = {
        "version": g.get("version"),
        "pinned_commit": g["pinned_commit"],
        "pinned_tree": g.get("pinned_tree"),
        "upstream_main_commit": gmain_sha,
        "upstream_main_date": gmain["commit"]["committer"]["date"],
        "upstream_main_message": gmain["commit"]["message"].splitlines()[0],
        "recorded_main_commit": g["watch"]["main_commit"],
        "main_moved_since_record": gmain_sha != g["watch"]["main_commit"],
        "pinned_is_current_main": pinned_current,
        "vendor": vendor,
        "verdict": "CURRENT" if pinned_current and vendor["ok"] else "UPDATE",
        "observed": {
            "main_commit": gmain_sha,
            "main_commit_date": gmain["commit"]["committer"]["date"],
        },
    }
    return {"checked_at": utc_now(), "upstreams": rows, "actions": actions, "needs_attention": bool(actions)}


def refresh_lock(lock: dict[str, Any], report: dict[str, Any]) -> None:
    lock["checked_at"] = report["checked_at"]
    for name, row in report["upstreams"].items():
        lock["upstreams"][name]["watch"].update(row["observed"])


def print_human(report: dict[str, Any]) -> None:
    print("Upstream check %s" % report["checked_at"])
    z = report["upstreams"]["heartleo/zlib"]
    print("\nheartleo/zlib  [%s]" % z["verdict"])
    print("  installed (lock) : %s" % z["installed"])
    print("  installed (local): %s%s" % (
        z["local_cli_version"] or "not found",
        ("  (%s)" % z["local_cli_path"]) if z["local_cli_path"] else "",
    ))
    print("  latest release   : %s  published %s" % (z["latest_release"], z["latest_release_published_at"]))
    print("  upstream main    : %s  %s  %s" % (z["main_commit"][:7], z["main_commit_date"], z["main_commit_message"]))
    if z["main_moved_since_record"]:
        print("  note             : main moved since lock was recorded (%s)" % z["recorded_main_commit"][:7])
    g = report["upstreams"]["bilalgursen/liquid-glass"]
    print("\nbilalgursen/liquid-glass  [%s]" % g["verdict"])
    print("  vendored         : v%s @ %s" % (g["version"], g["pinned_commit"][:7]))
    print("  upstream main    : %s  %s  %s" % (g["upstream_main_commit"][:7], g["upstream_main_date"], g["upstream_main_message"]))
    for copy in g["vendor"]["copies"]:
        print("  vendor copy      : %s  %d/%d files  license=%s  missing=%d extra=%d changed=%d" % (
            copy["path"], copy["local_files"] - len(copy["missing"]) - len(copy["changed"]),
            g["vendor"]["upstream_files"], "ok" if copy["license_ok"] else "DRIFT",
            len(copy["missing"]), len(copy["extra"]), len(copy["changed"]),
        ))
        for key in ("missing", "extra", "changed"):
            if copy[key]:
                print("    %s: %s" % (key, ", ".join(copy[key][:8]) + (" ..." if len(copy[key]) > 8 else "")))
    print("\nSummary: %s" % ("ACTION NEEDED" if report["needs_attention"] else "all current"))
    for item in report["actions"]:
        print("  - %s" % item)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    parser.add_argument("--refresh-lock", action="store_true", help="record observed upstream heads/releases in upstreams.lock.json")
    parser.add_argument("--lock", type=Path, default=LOCK_PATH, help="path to upstreams.lock.json")
    args = parser.parse_args(argv)
    try:
        lock = json.loads(args.lock.read_text(encoding="utf-8"))
        report = build_report(lock)
        if args.refresh_lock:
            refresh_lock(lock, report)
            args.lock.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            report = build_report(lock)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError, ValueError, RuntimeError) as exc:
        print("upstream check failed: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_human(report)
    if args.refresh_lock:
        return 0
    return 1 if report["needs_attention"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
