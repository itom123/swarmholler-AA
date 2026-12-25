from __future__ import annotations

import re

BLOCKING_WARNINGS = {
    "kind_conflict",
    "conflicting_metadata",
    "multiple_candidates",
}

JOURNAL_ONLY_FIELDS = ("journal_name", "issn", "volume", "issue")
BOOK_ONLY_FIELDS = ("isbn", "description")


def warning_code(value) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    return text[:300]


def clean_warnings(value) -> list[str]:
    items = value if isinstance(value, list) else ([] if value in (None, "") else [value])
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        code = warning_code(item)
        if code and code not in seen:
            seen.add(code)
            result.append(code)
        if len(result) == 20:
            break
    return result


def normalise_kind_fields(payload: dict, item_kind: str) -> dict:
    fixed = dict(payload)
    if item_kind == "journal":
        for field in BOOK_ONLY_FIELDS:
            fixed[field] = None
    elif item_kind == "book":
        for field in JOURNAL_ONLY_FIELDS:
            fixed[field] = None
    fixed["warnings"] = clean_warnings(fixed.get("warnings"))
    return fixed


def model_is_ready(payload: dict, item_kind: str) -> bool:
    confidence = payload.get("confidence") if isinstance(payload.get("confidence"), dict) else {}
    if payload.get("detected_kind") != item_kind:
        return False
    if not str(payload.get("title") or "").strip():
        return False
    try:
        title_confidence = float(confidence.get("title", 0))
        kind_confidence = float(confidence.get("kind", 0))
    except (TypeError, ValueError):
        return False
    if title_confidence < 0.55 or kind_confidence < 0.6:
        return False
    blocking = {str(code).lower() for code in clean_warnings(payload.get("warnings"))}
    return not bool(blocking & BLOCKING_WARNINGS)


def job_status(payload: dict, item_kind: str, source: str) -> str:
    if source != "model":
        return "needs_review"
    return "succeeded" if model_is_ready(payload, item_kind) else "needs_review"
