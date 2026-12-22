#!/usr/bin/env python3
"""Append one raw Z-Library profile sample per account to reports/quota_refresh_probe.jsonl.

Read-only against Z-Library: runs `zlib profile --json` with each account's
isolated ZLIB_DATA_DIR and records the server-reported daily counters.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACCOUNTS = ROOT / "data" / "zlib-accounts" / "accounts"
OUT = ROOT / "reports" / "quota_refresh_probe.jsonl"


def find_binary() -> str:
    override = os.environ.get("SWARMHOLLER_ZLIB_BIN", "").strip()
    if override:
        return override
    found = shutil.which("zlib")
    if found:
        return found
    link = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "zlib.exe"
    if link.is_file():
        return str(link)
    raise FileNotFoundError("zlib executable not found")


def main() -> int:
    binary = find_binary()
    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    records: list[dict] = []
    for account_dir in sorted(p for p in ACCOUNTS.iterdir() if p.is_dir()):
        alias = account_dir.name
        if not (account_dir / "session.json").is_file():
            continue
        env = os.environ.copy()
        env["ZLIB_DATA_DIR"] = str(account_dir.resolve())
        rec: dict = {"ts_utc": stamp, "account": alias}
        try:
            cp = subprocess.run(
                [binary, "profile", "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=env, timeout=35,
            )
            rec["exit"] = cp.returncode
            if cp.returncode == 0:
                try:
                    payload = json.loads(cp.stdout)
                except Exception as exc:  # noqa: BLE001
                    rec["error"] = f"invalid json: {exc}"
                    rec["stdout"] = cp.stdout[-500:]
                else:
                    for key in ("quota_known", "daily_amount", "daily_allowed", "daily_remaining", "premium"):
                        rec[key] = payload.get(key)
            else:
                rec["error"] = (cp.stderr or cp.stdout or "").strip()[-500:]
        except Exception as exc:  # noqa: BLE001
            rec["error"] = f"{type(exc).__name__}: {exc}"
        records.append(rec)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    for rec in records:
        if "error" in rec:
            print(f"{rec['account']:<7} ERROR {rec['error']}")
        else:
            print(
                f"{rec['account']:<7} used={rec.get('daily_amount')} "
                f"allowed={rec.get('daily_allowed')} remaining={rec.get('daily_remaining')} "
                f"premium={rec.get('premium')}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
