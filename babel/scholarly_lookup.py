from __future__ import annotations

import html
import os
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote

import catalogue
import metadata_quality

_JOURNAL_TYPES = {"journal-article", "proceedings-article", "posted-content"}


def _norm(value) -> str:
    text = html.unescape(str(value or ""))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _title_score(payload: dict, candidate: str) -> float:
    candidate_norm = _norm(candidate)
    if not candidate_norm:
        return 0.0
    title = str(payload.get("title") or "")
    subtitle = str(payload.get("subtitle") or "")
    targets = [_norm(title), _norm(f"{title} {subtitle}")]
    return max((SequenceMatcher(None, candidate_norm, target).ratio() for target in targets if target), default=0.0)


def _surnames(names) -> set[str]:
    found: set[str] = set()
    for raw in names or []:
        words = [word for word in re.split(r"[^A-Za-z]+", str(raw)) if len(word) > 1]
        if words:
            found.add(_norm(words[-1] if "," not in str(raw) else words[0]))
    return {name for name in found if name}


def _record_authors(record: dict) -> set[str]:
    return {_norm(author.get("family")) for author in record.get("author") or [] if isinstance(author, dict) and author.get("family")}


def _record_year(record: dict) -> int | None:
    for key in ("published-print", "published-online", "issued", "created"):
        try:
            year = int(record[key]["date-parts"][0][0])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if 1000 <= year <= 2100:
            return year
    return None


def _first(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _is_short_form(printed: str, registered: str) -> bool:
    ours, theirs = _norm(printed).split(), _norm(registered).split()
    if not ours or not theirs or len(" ".join(ours)) >= len(" ".join(theirs)):
        return False
    if len(ours) == 1 and ours[0] == "".join(word[0] for word in theirs if word not in ("of", "the", "and", "for", "in")):
        return True
    place = 0
    for word in ours:
        while place < len(theirs) and not theirs[place].startswith(word):
            place += 1
        if place == len(theirs):
            return False
        place += 1
    return True


def _same_year(payload: dict, record: dict) -> bool:
    known, found = payload.get("year"), _record_year(record)
    return not known or not found or abs(int(known) - found) <= 1


def merge_crossref(payload: dict, record: dict, item_kind: str = "journal") -> dict:
    fixed = dict(payload)
    if item_kind != "journal" or record.get("type") not in _JOURNAL_TYPES:
        return fixed
    before = {field: fixed.get(field) for field in (
        "title", "authors", "year", "journal_name", "issn", "volume", "issue", "pages", "doi",
    )}
    registered_name = re.sub(r"\s+", " ", html.unescape(str(_first(record.get("container-title")) or ""))).strip()
    if registered_name and (not fixed.get("journal_name") or _is_short_form(fixed["journal_name"], registered_name)):
        fixed["journal_name"] = registered_name
    if not fixed.get("issn"):
        issn = re.sub(r"[^0-9Xx]", "", str(_first(record.get("ISSN")) or "")).upper()
        if len(issn) == 8:
            fixed["issn"] = f"{issn[:4]}-{issn[4:]}"
    if not fixed.get("volume"):
        fixed["volume"] = _first(record.get("volume"))
    if not fixed.get("issue"):
        fixed["issue"] = _first(record.get("issue"))
    if not fixed.get("pages"):
        fixed["pages"] = _first(record.get("page"))
    if not fixed.get("doi") and record.get("DOI"):
        fixed["doi"] = str(record["DOI"]).strip().lower()
    if not fixed.get("year"):
        fixed["year"] = _record_year(record)
    if not fixed.get("authors"):
        authors = []
        for author in record.get("author") or []:
            if not isinstance(author, dict):
                continue
            name = " ".join(part for part in (str(author.get("given") or "").strip(), str(author.get("family") or "").strip()) if part)
            if name:
                authors.append(name)
        if authors:
            fixed["authors"] = authors[:50]
    filled = {field for field, value in before.items() if not value and fixed.get(field)}
    if filled:
        confidence = dict(fixed.get("confidence") or {})
        confidence.setdefault("identifiers", 0.0)
        if filled & {"doi", "issn"}:
            confidence["identifiers"] = max(0.9, float(confidence.get("identifiers") or 0))
        if "year" in filled:
            confidence["year"] = max(0.85, float(confidence.get("year") or 0))
        if "authors" in filled:
            confidence["authors"] = max(0.85, float(confidence.get("authors") or 0))
        fixed["confidence"] = confidence
        warnings = metadata_quality.clean_warnings(fixed.get("warnings"))
        if fixed.get("journal_name") or fixed.get("doi") or fixed.get("issn"):
            warnings = [warning for warning in warnings if warning != "missing_journal_masthead"]
        if fixed.get("year"):
            warnings = [warning for warning in warnings if warning not in {"no_publication_year_printed", "filename_hint_year_unverified"}]
        fixed["warnings"] = warnings
    return fixed


def _registered_article(doi: str) -> dict | None:
    url = os.environ.get("BABEL_CROSSREF_URL", "https://api.crossref.org/works").rstrip("/")
    try:
        record = (catalogue.ask(f"{url}/{quote(doi, safe='')}") or {}).get("message")
    except Exception:
        return None
    return record if isinstance(record, dict) else None


_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.I)


def article_by_printed_doi(text: str) -> dict | None:
    for found in _DOI.findall(text)[:3]:
        record = _registered_article(found.rstrip(".,;)]"))
        title = html.unescape(str(_first((record or {}).get("title")) or "")).strip()
        if record and record.get("type") in _JOURNAL_TYPES and len(_norm(title)) >= 8 and _norm(title) in _norm(text):
            subtitle = html.unescape(str(_first(record.get("subtitle")) or "")).strip() or None
            return merge_crossref({"title": title, "subtitle": subtitle, "authors": [], "confidence": {}, "warnings": []}, record)
    return None


def _tidy_numbers(payload: dict) -> dict:
    fixed = dict(payload)
    for field in ("volume", "issue"):
        if re.fullmatch(r"0+\d+", str(fixed.get(field) or "")):
            fixed[field] = str(fixed[field]).lstrip("0") or None
    if re.search(r"[-–]\s*$", str(fixed.get("pages") or "")):
        fixed["pages"] = None
    return fixed


def enrich_with_crossref(payload: dict, item_kind: str = "journal") -> dict:
    if item_kind != "journal" or os.environ.get("BABEL_CROSSREF_ENABLED", "1").lower() in ("0", "false", "no"):
        return payload
    payload = _tidy_numbers(payload)
    if payload.get("doi"):
        registered = _registered_article(str(payload["doi"]))
        if registered and (not payload.get("title") or max((_title_score(payload, str(name)) for name in registered.get("title") or [""]), default=0.0) >= 0.8):
            return merge_crossref(payload, registered, item_kind)
    title = str(payload.get("title") or "").strip()
    if len(_norm(title)) < 8:
        return payload
    subtitle = str(payload.get("subtitle") or "").strip()
    author_hint = ""
    if payload.get("authors"):
        author_hint = str(payload["authors"][0])
    query = " ".join(part for part in (title, subtitle if subtitle and subtitle.lower() not in title.lower() else "", author_hint) if part)
    url = os.environ.get("BABEL_CROSSREF_URL", "https://api.crossref.org/works")
    try:
        records = (catalogue.ask(url, **{"query.bibliographic": query, "rows": 5}) or {}).get("message", {}).get("items", [])
    except Exception:
        return payload
    ours = _surnames(payload.get("authors") or [])
    best = None
    best_score = 0.0
    for record in records:
        if not isinstance(record, dict) or record.get("type") not in _JOURNAL_TYPES:
            continue
        titles = [str(value) for value in record.get("title") or [] if value]
        score = max((_title_score(payload, title) for title in titles), default=0.0)
        theirs = _record_authors(record)
        if ours and theirs and not (ours & theirs):
            score -= 0.15
        if score > best_score:
            best, best_score = record, score
    if best is not None and best_score >= 0.86 and _same_year(payload, best):
        return merge_crossref(payload, best, item_kind)
    return payload
