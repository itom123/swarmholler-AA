from __future__ import annotations

import json
import re
import sqlite3

import catalogue
import page_range
import plain_title
import reading_room
import reading_room_scans
import server

FIELDS = ("title", "subtitle", "authors", "language", "year", "publisher", "isbn", "journal_name", "issn", "volume", "issue", "pages", "doi", "abstract", "description", "keywords", "subjects")
LISTS = ("authors", "keywords", "subjects")
SURE_OF_KIND = 0.85
MOST_PAGES_OF_A_TEXT = 40
FIRST_PAGE_OF_A_PART = 10
LEAST_CUT = 20
SURE_OF_THE_BOOK = 0.85
JUDGED_BY = {"title": "title", "authors": "authors", "year": "year", "publisher": "title", "isbn": "identifiers"}


def is_placeholder(title: str | None, filename: str) -> bool:
    return not title or title == server.title_from_filename(filename)


def says_nothing(filename: str, title: str) -> bool:
    def parts(value):
        return set(re.findall(r"[^\W\d_]{3,}", value.lower()))

    return not parts(re.sub(r"\.[^.]+$", "", filename)) & parts(title)


def is_cut_off(known: str | None, found: str | None) -> bool:
    ours, theirs = (" ".join(re.findall(r"\w+", str(title or "").casefold())) for title in (known, found))
    return len(ours) >= LEAST_CUT and theirs.startswith(ours) and theirs[len(ours):len(ours) + 1].isalnum()


def asked_for_gaps(item: sqlite3.Row) -> bool:
    return json.loads(item["extra"] or "{}").get("gaps") == "asked"


def is_of_the_file(item: sqlite3.Row, payload: dict) -> bool:
    return reading_room_scans.same_work(f"{item['title']} {item['subtitle'] or ''}", f"{payload.get('title') or ''} {payload.get('subtitle') or ''}")


def may_change_kind(item: sqlite3.Row, kind: str, payload: dict) -> bool:
    return not asked_for_gaps(item) or kind == "journal" and bool(payload.get("journal_name")) and is_of_the_file(item, payload)


def right_kind(item: sqlite3.Row, extension: str, payload: dict, file: dict | None = None) -> str:
    pages, first = (file or {}).get("page_count"), page_range.first_number((file or {}).get("page_count"), (file or {}).get("last_pages") or [])
    known, found = item["kind"], payload.get("detected_kind")
    is_short = bool(pages) and pages <= MOST_PAGES_OF_A_TEXT and not payload.get("isbn")
    if known == "book" and is_short and (first or 0) >= FIRST_PAGE_OF_A_PART and not catalogue.volumes(catalogue.full_title(dict(item))) and extension in server.ALLOWED_EXT["journal"]:
        return "journal"
    if found == known or known not in server.ALLOWED_EXT or extension not in server.ALLOWED_EXT.get(found, ()):
        return known
    sure = (payload.get("confidence") or {}).get("kind") or 0
    if found == "journal" and is_short and is_of_the_file(item, payload):
        return found
    if found == "book" and is_short:
        return known
    return found if sure >= SURE_OF_KIND and may_change_kind(item, found, payload) else known


def of_the_listing(conn: sqlite3.Connection, item: sqlite3.Row, payload: dict, sources: dict[str, str]) -> set[str]:
    row = conn.execute("SELECT details FROM arrivals WHERE item_id=? AND user_id=? ORDER BY changed_at DESC", (item["id"], item["owner_id"])).fetchone()
    listed, sure = json.loads(row["details"]) if row else {}, payload.get("confidence") or {}
    if says_nothing(str(listed.get("title") or ""), str(payload.get("title") or "")):
        return set()
    return {
        field for field, judged_by in JUDGED_BY.items()
        if listed.get(field) and field not in sources and (sure.get(judged_by) or 0) >= SURE_OF_THE_BOOK
        and listed[field] == (json.loads(item[field] or "[]") if field in LISTS else item[field])
    }


def of_an_unread_file(item: sqlite3.Row, filename: str) -> dict | None:
    known = {field: json.loads(item[field] or "[]") if field in LISTS else item[field] for field in FIELDS}
    if is_placeholder(item["title"], filename) or not known["authors"]:
        return None
    return {**{field: value for field, value in known.items() if value}, "detected_kind": item["kind"], "confidence": {}}


def use(conn: sqlite3.Connection, item_id: str, payload: dict, sources: dict[str, str]) -> None:
    item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    stored = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item_id,)).fetchone()
    if not item or not stored:
        return
    is_unnamed = is_placeholder(item["title"], stored["original_filename"])
    if asked_for_gaps(item) and not is_unnamed and not is_of_the_file(item, payload):
        return
    volume = catalogue.volumes(catalogue.full_title(dict(item)))
    if "isbn" in sources and volume and volume != catalogue.volumes(catalogue.full_title(payload)):
        payload = {**payload, "isbn": None}
    listed = of_the_listing(conn, item, payload, sources)
    if asked_for_gaps(item) and not catalogue.words(catalogue.full_title(dict(item))) <= catalogue.words(catalogue.full_title(payload)):
        is_unnamed = False
    fresh_title = is_unnamed or "title" in listed or is_cut_off(item["title"], payload.get("title"))
    title, is_part = plain_title.plain(payload.get("title"), payload.get("authors"))
    words = [*(payload.get("keywords") or [])]
    payload = {**payload, "title": title or None, "keywords": [plain_title.EXCERPT, *words] if is_part and plain_title.EXCERPT not in words else words}
    taken = {}
    for field in FIELDS:
        value = payload.get(field)
        blank = item[field] in (None, "", "[]") and (field != "subtitle" or fresh_title)
        if value and (blank or field in listed or field == "title" and fresh_title):
            taken[field] = value
    extra = json.loads(item["extra"] or "{}")
    if sources:
        extra["details_from"] = {**extra.get("details_from", {}), **{field: source for field, source in sources.items() if field in taken}}
    now = server.now_iso()
    columns = "".join(f"{field}=?, " for field in taken)
    values = [json.dumps(value, ensure_ascii=False) if field in LISTS else value for field, value in taken.items()]
    conn.execute(f"UPDATE items SET {columns}extra=?, updated_at=? WHERE id=?", (*values, json.dumps(extra, ensure_ascii=False), now, item_id))
    conn.execute("UPDATE enrichment_suggestions SET accepted_at=?, accepted_fields=? WHERE item_id=?", (now, json.dumps(sorted(taken)), item_id))
    if "title" in taken and (listed or says_nothing(stored["original_filename"], taken["title"])):
        extra.setdefault("original_filename", stored["original_filename"])
        author = (payload.get("authors") or [""])[0]
        name = reading_room.safe_filename(f"{author} - {taken['title']}" if author else taken["title"])
        conn.execute("UPDATE item_files SET original_filename=? WHERE item_id=?", (f"{name}.{stored['extension']}", item_id))
        conn.execute("UPDATE items SET extra=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), item_id))
