from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import reading_room
import server
import vault

EXTRA_NON_BOOK_ASSETS = {
    "DL00179": "non-book event lexicon",
}


def _db_record(row) -> dict[str, Any]:
    try:
        authors = json.loads(row["authors"] or "[]")
    except Exception:
        authors = []
    analysis = reading_room.analyze_asset(
        str(row["relative_path"]),
        str(row["collection"] or ""),
        str(row["original_filename"] or Path(str(row["relative_path"])).name),
        str(row["extension"] or ""),
    )
    working = analysis["working"]
    if not working.get("title"):
        working = {"title": row["title"] or "", "authors": authors if isinstance(authors, list) else []}
    return {
        "asset_id": str(row["asset_id"]),
        "item_id": str(row["item_id"]),
        "relative_path": str(row["relative_path"]),
        "extension": str(row["extension"]),
        "bytes": int(row["bytes"] or 0),
        "sha256": str(row["sha256"] or ""),
        "drive_file_id": row["drive_file_id"],
        "source": row["source"],
        "working": working,
    }


def plan_cleanup(conn) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT a.asset_id,a.item_id,a.source,a.drive_file_id,a.relative_path,a.extension,a.bytes,a.sha256,a.collection,a.original_filename,i.title,i.authors "
        "FROM reading_room_assets a JOIN items i ON i.id=a.item_id WHERE i.deleted_at IS NULL"
    ).fetchall()
    records = [_db_record(row) for row in rows]
    by_id = {record["asset_id"]: record for record in records}
    removals: list[dict[str, Any]] = []
    eligible: list[dict[str, Any]] = []
    for record in records:
        if record["asset_id"] in EXTRA_NON_BOOK_ASSETS:
            removals.append({"record": record, "reason": EXTRA_NON_BOOK_ASSETS[record["asset_id"]], "winner": None})
            continue
        ok, reason = reading_room.is_indexable_asset(record["relative_path"], record["working"]["title"], record["extension"])
        if not ok:
            removals.append({"record": record, "reason": reason, "winner": None})
            continue
        if record["asset_id"] in reading_room.LEGACY_DUPLICATE_LOSERS:
            winner = reading_room.LEGACY_DUPLICATE_LOSERS[record["asset_id"]]
            removals.append({"record": record, "reason": f"duplicate_of:{winner}", "winner": winner})
            continue
        eligible.append(record)
    winners, losers = reading_room.dedupe_records(eligible)
    for item, winner, reason in losers:
        removals.append({"record": item, "reason": f"duplicate_of:{winner['asset_id']}", "winner": winner["asset_id"]})
    final_keep = {record["asset_id"] for record in winners}
    for removal in removals:
        winner = removal.get("winner")
        if winner and winner not in final_keep and winner in by_id:
            replacement = by_id[winner]
            removal["reason"] = f"{removal['reason']};winner_not_kept:{winner}"
    return {
        "total": len(records),
        "eligible_before_dedupe": len(eligible),
        "keep": len(final_keep),
        "winners": sorted(final_keep),
        "removals": removals,
        "by_reason": _count_reasons(removals),
        "removed_bytes": sum(item["record"]["bytes"] for item in removals),
    }


def _count_reasons(removals: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in removals:
        reason = str(item["reason"]).split(";", 1)[0]
        if reason.startswith("duplicate_of:"):
            reason = "duplicate"
        counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))


def apply_cleanup(conn, plan: dict[str, Any]) -> dict[str, Any]:
    for item in plan["removals"]:
        vault.let_go(server, conn, item["record"]["item_id"])
    stamp = server.now_iso()
    deleted_items = 0
    for item in plan["removals"]:
        record = item["record"]
        note = ("ignored_duplicate_of:" if item["reason"].startswith("duplicate_of:") else "ignored_") + item["reason"][:300]
        if record.get("drive_file_id"):
            conn.execute(
                "UPDATE reading_room_remote_files SET state='baseline', last_error=?, last_synced_at=?, local_asset_id=NULL WHERE drive_file_id=?",
                (note, stamp, record["drive_file_id"]),
            )
        conn.execute(
            "UPDATE reading_room_remote_files SET state='baseline', last_error=?, last_synced_at=?, local_asset_id=NULL WHERE local_asset_id=?",
            (note, stamp, record["asset_id"]),
        )
        conn.execute("DELETE FROM reading_room_assets WHERE asset_id=?", (record["asset_id"],))
        cur = conn.execute("DELETE FROM items WHERE id=?", (record["item_id"],))
        deleted_items += cur.rowcount
    conn.execute(
        "INSERT INTO audit_log(actor_user_id,action,target_type,target_id,detail_json,created_at) VALUES(?,?,?,?,?,?)",
        (
            None,
            "database.write",
            "reading_room",
            "cleanup",
            json.dumps({"removed_items": deleted_items, "by_reason": plan["by_reason"], "removed_bytes": plan["removed_bytes"]}, ensure_ascii=False),
            stamp,
        ),
    )
    return {"deleted_items": deleted_items, "at": stamp}


def main() -> int:
    parser = argparse.ArgumentParser(description="Remove non-book/non-journal Reading Room items and duplicate copies from Babel.")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--report", default=None)
    parser.add_argument("--list", type=int, default=20)
    args = parser.parse_args()
    server.load_env_file()
    server.init_db()
    conn = server.db()
    try:
        plan = plan_cleanup(conn)
        if args.apply:
            applied = apply_cleanup(conn, plan)
            conn.commit()
            result = {"applied": applied, "summary": {k: plan[k] for k in ("total", "eligible_before_dedupe", "keep", "removed_bytes", "by_reason")}}
        else:
            conn.rollback()
            result = {
                "dry_run": True,
                "summary": {k: plan[k] for k in ("total", "eligible_before_dedupe", "keep", "removed_bytes", "by_reason")},
                "sample_removals": [
                    {"asset_id": item["record"]["asset_id"], "title": item["record"]["working"]["title"], "path": item["record"]["relative_path"], "reason": item["reason"]}
                    for item in plan["removals"][: max(0, args.list)]
                ],
            }
        if args.report:
            report = Path(args.report)
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps({"result": result, "removals": [{"asset_id": item["record"]["asset_id"], "path": item["record"]["relative_path"], "reason": item["reason"]} for item in plan["removals"]]}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
