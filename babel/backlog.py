from __future__ import annotations

import json
import sqlite3

import catalogue
import metadata_quality

COMPLETE = "complete"
EXPORT_MARKS = "export_marks"
RECIPE_KEY, RECIPE = "gaps_recipe", 2
MOST_AT_ONCE = 2000
NEEDED = {"book": ("authors", "year", "publisher"), "journal": ("authors", "year", "journal_name")}
SHOWN_AS = {"journal_name": "journalName"}
PASSING_TROUBLE = ("llm_timeout", "llm_rate_limited", "llm_unavailable")
WHY_FAILED = {"no_text_layer": "no_text", "extract_empty": "no_text", "unsupported_format": "format", "file_missing": "file"}


def extra_of(item) -> dict:
    try:
        extra = json.loads(item["extra"] or "{}")
    except ValueError:
        return {}
    return extra if isinstance(extra, dict) else {}


def is_whole_issue(item) -> bool:
    name, title = catalogue.folded(item["journal_name"]), catalogue.folded(item["title"])
    return item["kind"] == "journal" and len(name) >= 4 and name.removeprefix("the ") in title


def missing(item) -> list[str]:
    needed = NEEDED.get(item["kind"], ())
    return [field for field in needed if item[field] in (None, "", "[]") and not (field == "authors" and is_whole_issue(item))]


def warnings_of(suggestion) -> set[str]:
    try:
        return set(metadata_quality.clean_warnings(json.loads(suggestion["payload"]).get("warnings"))) if suggestion else set()
    except (ValueError, AttributeError):
        return set()


def state_of(item, job) -> str:
    status = job["status"]
    if status in ("needs_review", "failed") and item["metadata_state"] == "ready":
        return "succeeded"
    if status == "running":
        return "extracting" if job["phase"] == "extract" else "enriching"
    return status if status in ("queued", "succeeded", "needs_review", "failed") else "queued"


def attention(item, state: str, error: str | None, suggestion) -> dict | None:
    if item["deleted_at"] or state in ("queued", "extracting", "enriching"):
        return None
    if state == "failed":
        return {"why": WHY_FAILED.get(error or "", "service"), "missing": []}
    if state == "needs_review":
        return {"why": "service" if warnings_of(suggestion) & set(PASSING_TROUBLE) else "title", "missing": []}
    if extra_of(item).get(COMPLETE):
        return None
    if extra_of(item).get(EXPORT_MARKS):
        return {"why": "pages", "missing": []}
    lacks = missing(item)
    return {"why": "missing", "missing": [SHOWN_AS.get(field, field) for field in lacks]} if lacks else None


def queue(conn: sqlite3.Connection, item_id: str, now: str) -> bool:
    if conn.execute("SELECT 1 FROM enrichment_jobs WHERE item_id=? AND status IN ('queued','running')", (item_id,)).fetchone():
        return False
    latest = conn.execute("SELECT id FROM enrichment_jobs WHERE item_id=? ORDER BY id DESC LIMIT 1", (item_id,)).fetchone()
    if latest:
        conn.execute(
            "UPDATE enrichment_jobs SET status='queued', phase='extract', progress=0, attempts=0, worker_id=NULL, lease_expires_at=NULL, last_heartbeat_at=NULL, available_at=?, "
            "last_error_code=NULL, last_error_text=NULL, started_at=NULL, finished_at=NULL WHERE id=?", (now, latest["id"]))
    else:
        conn.execute("INSERT INTO enrichment_jobs(item_id,status,phase,progress,attempts,max_attempts,available_at,created_at) VALUES(?,'queued','extract',0,0,3,?,?)", (item_id, now, now))
    conn.execute("UPDATE items SET metadata_state='queued', extra=CASE WHEN json_valid(extra) THEN json_remove(extra,?) ELSE extra END, updated_at=? WHERE id=?", (f"$.{COMPLETE}", now, item_id))
    return True


def set_export_marks(conn: sqlite3.Connection, item_id: str) -> None:
    conn.execute("UPDATE items SET extra=json_set(CASE WHEN json_valid(extra) THEN extra ELSE '{}' END,?,json('true')) WHERE id=?", (f"$.{EXPORT_MARKS}", item_id))


def set_complete(conn: sqlite3.Connection, item_id: str, on: bool, now: str) -> bool:
    item = conn.execute("SELECT * FROM items WHERE id=? AND deleted_at IS NULL", (item_id,)).fetchone()
    if not item or conn.execute("SELECT 1 FROM enrichment_jobs WHERE item_id=? AND status IN ('queued','running')", (item_id,)).fetchone():
        return False
    extra = {**extra_of(item), COMPLETE: True} if on else {name: value for name, value in extra_of(item).items() if name != COMPLETE}
    conn.execute("UPDATE items SET extra=?, metadata_state='ready', updated_at=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), now, item_id))
    return True


def with_old_trouble(conn: sqlite3.Connection, before: str, since: str) -> list[str]:
    rows = conn.execute(
        "SELECT j.item_id, j.last_error_code, s.payload FROM enrichment_jobs j JOIN items i ON i.id=j.item_id LEFT JOIN enrichment_suggestions s ON s.item_id=j.item_id "
        "WHERE i.deleted_at IS NULL AND i.metadata_state IN ('review','failed') AND j.status IN ('needs_review','failed') AND j.finished_at<? AND j.created_at>? "
        "AND j.id=(SELECT MAX(id) FROM enrichment_jobs WHERE item_id=j.item_id)", (before, since))
    return [row["item_id"] for row in rows if row["last_error_code"] in ("timeout", "file_missing") or not row["last_error_code"] and warnings_of(row) & set(PASSING_TROUBLE)]
