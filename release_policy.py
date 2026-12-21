"""Release-age policy shared by mapping, mirroring, recovery and search."""

from __future__ import annotations

SNAPSHOT_DATE = "2026-02-08"


def added_date(record):
    value = record.get("added_to_torrents_list_at") or record.get("added_at") or ""
    return str(value)[:10]


def is_post_snapshot(record, snapshot=SNAPSHOT_DATE):
    value = added_date(record)
    return bool(value and value > snapshot)


def is_parked(record, snapshot=SNAPSHOT_DATE):
    """Post-snapshot releases stay out until at least one seeder exists."""
    return is_post_snapshot(record, snapshot) and int(record.get("seeders") or 0) <= 0
