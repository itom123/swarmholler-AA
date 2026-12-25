from __future__ import annotations

import collections
import json
import math
import os
import re
import unicodedata
from pathlib import Path, PurePosixPath

import chicago_style
import metadata_quality

VOLUME_STEM = re.compile(r"(?i)^vol(?:ume)?\.?\s*(\d+|[ivxlcdm]+)\b\s*(?:[-–—:]\s*)?(.*)$")
VOLUME_DIR = re.compile(r"(?i)^vol(?:ume)?\.?\s*(?:\d+|[ivxlcdm]+)$")
YEAR_EVIDENCE = re.compile(r"(?i)(?:printed(?:\s+on)?|copyright|©|\(c\)|first\s+published|published\s+by)\D{0,45}\b(1[5-9]\d{2}|20\d{2})\b")
HEADER_SKIP = re.compile(r"(?i)^(?:contents|introduction|conclusion|conclusions|section|chapter|annex|part|volume|vol\.?)\b")
ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
ROLE_AUTHOR = re.compile(r"(?i)^(?:pre|post|non|anti|pro|mid|early|late)[- ]")
SERIES_SOURCE = "ocr-running-header-v1"
ACRONYM_STOP = {"THE", "AND", "FOR", "OF", "TO", "IN", "ON", "AT", "BY", "WITH", "FROM", "OR", "NOR", "BUT", "AS", "IS", "ARE", "WAS", "WERE"}
ACRONYM_KEEP = {"NASA", "NATO", "UNESCO", "OECD", "OPEC", "ISIS", "ISIL", "UAE", "USSR", "NAACP", "IEEE", "ACM"}


def normalise_text(value) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).replace("\ufffd", "").replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2011", "-")
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def clean_header_line(raw: str) -> str:
    line = re.sub(r"^\s*\d{1,4}\s+|\s+\d{1,4}\s*$", "", str(raw or "")).strip()
    return re.sub(r"\s+", " ", line)


def clean_filename_text(value: str) -> str:
    text = unicodedata.normalize("NFC", str(value or "")).replace("\ufffd", "").replace("\u00a0", " ")
    text = text.replace("_s ", "'s ").replace("_s.", "'s.").replace("_t ", "'t ").replace("_", " ")
    return re.sub(r"\s+", " ", text).strip()


def header_candidate(line: str) -> bool:
    if not (6 <= len(line) <= 140):
        return False
    if len(re.findall(r"[A-Za-z]", line)) < 4:
        return False
    if len(re.findall(r"\d", line)) > len(line) / 3:
        return False
    if HEADER_SKIP.match(line):
        return False
    if "http://" in line.lower() or "https://" in line.lower() or "doi.org" in line.lower():
        return False
    return bool(normalise_text(line))


def repeated_lines(page_texts: list[str]) -> tuple[set[str], dict[str, str]]:
    counts: collections.Counter = collections.Counter()
    display: dict[str, str] = {}
    forms: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for text in page_texts:
        seen: set[str] = set()
        for raw in str(text or "").splitlines():
            line = clean_header_line(raw)
            if not header_candidate(line):
                continue
            key = normalise_text(line)
            if key and key not in seen:
                seen.add(key)
                counts[key] += 1
                forms[key][line] += 1
    threshold = max(2, math.ceil(len(page_texts) / 2))
    for key, count in counts.items():
        if count >= threshold:
            display[key] = forms[key].most_common(1)[0][0]
    return set(display), display


def pdf_evidence(path: Path, page_limit: int = 8) -> dict:
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    total = len(reader.pages)
    texts: list[str] = []
    for index in range(min(total, page_limit)):
        try:
            texts.append(reader.pages[index].extract_text() or "")
        except Exception:
            texts.append("")
    headers, display = repeated_lines(texts)
    return {"headers": headers, "display": display, "text": "\n".join(texts[: min(3, len(texts))]), "pages": total}


def pdf_front_text(path: Path, pages: int = 3) -> str:
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    texts: list[str] = []
    for index in range(min(len(reader.pages), pages)):
        try:
            texts.append(reader.pages[index].extract_text() or "")
        except Exception:
            continue
    return "\n".join(texts)


def volume_number(token: str) -> int | None:
    token = str(token or "").strip().upper()
    if token.isdigit():
        return int(token)
    if not token or any(ch not in ROMAN for ch in token):
        return None
    total = 0
    previous = 0
    for ch in reversed(token):
        value = ROMAN[ch]
        total += -value if value < previous else value
        previous = max(previous, value)
    return total or None


def volume_match(value: str):
    return VOLUME_STEM.match(str(value or "").strip())


def group_folder(relative_path: str) -> str:
    parts = list(PurePosixPath(str(relative_path or "").replace("\\", "/")).parts)
    directories = parts[:-1]
    while directories and VOLUME_DIR.match(directories[-1]):
        directories.pop()
    return "/".join(directories)


def choose_series_title(evidence: dict[str, dict]) -> str | None:
    documents = len(evidence)
    if documents < 2:
        return None
    coverage: collections.Counter = collections.Counter()
    displays: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for item in evidence.values():
        for key in item["headers"]:
            coverage[key] += 1
            displays[key][item["display"].get(key, key)] += 1
    minimum = max(2, math.ceil(documents / 2))
    candidates = []
    for key, count in coverage.items():
        if count < minimum:
            continue
        if re.search(r"\b(?:vol|volume|section|chapter|annex|part|contents|introduction|conclusions?)\b", key):
            continue
        if len(key.split()) < 2:
            continue
        candidates.append((count, len(key), key))
    if not candidates:
        return None
    _, _, key = max(candidates)
    raw = displays[key].most_common(1)[0][0]
    styled, _ = chicago_style.style_title(raw, None, "en")
    return styled or raw


def group_publication_year(texts: list[str]) -> int | None:
    years: collections.Counter = collections.Counter()
    for text in texts:
        for match in YEAR_EVIDENCE.finditer(str(text or "")):
            try:
                year = int(match.group(1))
            except ValueError:
                continue
            if 1000 <= year <= 2100:
                years[year] += 1
    return years.most_common(1)[0][0] if years else None


def clean_part_title(value: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip(" ._-–—:")
    text = re.sub(r"^0\s*[-–—:]\s*Intro(?:duction)?\s*[-–—:]\s*", "Introduction: ", text, flags=re.I)
    text = re.sub(r"^(\d+(?:\.\d+)*)\s+\1(?=\s|$)", r"\1", text)
    text = re.sub(r"^((?:\d+(?:\.\d+)*)\s+)?(Annex\s+\d+|Conclusions|Reconstruction|Introduction)\s*[-–—]\s*", lambda m: (m.group(1) or "") + m.group(2) + ": ", text, flags=re.I)
    text = re.sub(r"\s+[-–—]\s+", ": ", text, count=1)
    text = re.sub(r"(?i)\bDe-Ba athification\b", "De-Ba'athification", text)
    acronyms = {token for token in re.findall(r"\b[A-Z]{2,5}\b", text) if token not in ACRONYM_STOP and (len(token) <= 3 or token in ACRONYM_KEEP)}
    segments = []
    for segment in text.split(": "):
        styled = chicago_style.style_title(segment, None, "en")[0] or segment
        for acronym in acronyms:
            styled = re.sub(rf"(?i)\b{re.escape(acronym)}\b", acronym, styled)
        styled = re.sub(r"^(\d+(?:\.\d+)*\s+)([a-z])", lambda match: match.group(1) + match.group(2).upper(), styled)
        segments.append(styled)
    return ": ".join(segments)


def clean_series_authors(authors) -> list[str]:
    result = []
    for author in authors or []:
        if ROLE_AUTHOR.match(str(author or "").strip()):
            continue
        result.append(str(author).strip())
    return result


def series_title_for(item: dict, series: str, year: int | None, group_rows: list[dict]) -> tuple[str, dict]:
    extra = item["extra"] if isinstance(item["extra"], dict) else {}
    previous = extra.get("series") if isinstance(extra.get("series"), dict) else None
    volume = None
    part = ""
    match = volume_match(clean_filename_text(Path(item["original_filename"]).stem)) or volume_match(item["title"])
    if match:
        volume = volume_number(match.group(1))
        part = clean_part_title(match.group(2))
    elif previous and previous.get("source") == SERIES_SOURCE:
        volume = int(previous["volume"]) if str(previous.get("volume") or "").isdigit() else None
        part = str(previous.get("part") or "")
    else:
        title_key = normalise_text(item["title"])
        series_key = normalise_text(series)
        if title_key.startswith(series_key):
            tail = re.sub(r"^\s*" + re.escape(series) + r"\s*[-–—:]?\s*", "", str(item["title"]), count=1, flags=re.I)
            part = clean_part_title(tail)
        elif item["id"] == next((row["id"] for row in group_rows if row["title"].lower().startswith(series.lower())), None):
            part = clean_part_title(item["title"])
        else:
            return item["title"], {"title": series, "volume": None, "part": None, "source": SERIES_SOURCE, "year": year}
    label = f"{series}, Volume {volume}" if volume else series
    full = f"{label}: {part}" if part and normalise_text(part) != normalise_text(label) else label
    return full, {"title": series, "volume": str(volume) if volume else None, "part": part or None, "source": SERIES_SOURCE, "year": year}


def _path_for(root: Path, relative_path: str) -> Path:
    path = Path(root) / str(relative_path).replace("/", os.sep)
    if os.name == "nt" and len(str(path)) >= 240 and not str(path).startswith("\\\\?\\"):
        return Path("\\\\?\\" + str(path))
    return path


def repair_series_metadata(conn, root: Path | str, prompt_version: str, dry_run: bool = False, max_samples: int = 20) -> dict:
    import reading_room
    root_path = Path(root)
    stats = {"groups_seen": 0, "series_groups": 0, "updated": 0, "unchanged": 0, "skipped_edited": 0, "missing_files": 0}
    rows = conn.execute(
        """
        SELECT i.*, s.payload, s.confidence AS suggestion_confidence, s.prompt_version, s.accepted_at, s.source AS suggestion_source,
               a.asset_id, a.relative_path, a.original_filename, a.collection, a.extension
        FROM reading_room_assets a
        JOIN items i ON i.id=a.item_id
        JOIN enrichment_suggestions s ON s.item_id=i.id
        WHERE a.source='local_manifest' AND a.extension='pdf' AND i.deleted_at IS NULL AND i.metadata_state='ready'
          AND s.source='local' AND s.accepted_at IS NULL
        ORDER BY a.relative_path
        """
    ).fetchall()
    groups: dict[str, list] = collections.defaultdict(list)
    for row in rows:
        try:
            row_extra = json.loads(row["extra"] or "{}")
        except Exception:
            row_extra = {}
        item = dict(row)
        item["extra"] = row_extra if isinstance(row_extra, dict) else {}
        groups[group_folder(row["relative_path"])].append(item)
    stamp = reading_room.now_iso()
    for folder, group_rows in groups.items():
        pool = [row for row in group_rows if volume_match(clean_filename_text(Path(row["original_filename"]).stem)) or volume_match(row["title"])]
        if len(pool) < 2:
            continue
        stats["groups_seen"] += 1
        if all(isinstance(row["extra"].get("series"), dict) and row["extra"]["series"].get("source") == SERIES_SOURCE for row in group_rows):
            continue
        if len(pool) > max_samples:
            step = len(pool) / max_samples
            pool = [pool[int(index * step)] for index in range(max_samples)]
        if not dry_run:
            conn.commit()
        evidence: dict[str, dict] = {}
        for row in pool:
            path = _path_for(root_path, row["relative_path"])
            if not path.is_file():
                stats["missing_files"] += 1
                continue
            try:
                evidence[row["id"]] = pdf_evidence(path)
            except Exception:
                continue
        series = choose_series_title(evidence)
        if not series:
            continue
        stats["series_groups"] += 1
        texts = [item["text"] for item in evidence.values()]
        for row in group_rows:
            if row["id"] in evidence:
                continue
            path = _path_for(root_path, row["relative_path"])
            if not path.is_file():
                continue
            try:
                texts.append(pdf_front_text(path, 3))
            except Exception:
                continue
        year = group_publication_year(texts)
        for row in group_rows:
            match = volume_match(clean_filename_text(Path(row["original_filename"]).stem)) or volume_match(row["title"])
            title_has_series = normalise_text(series) in normalise_text(row["title"])
            if not match and not title_has_series:
                continue
            try:
                old = json.loads(row["payload"])
            except Exception:
                stats["skipped_edited"] += 1
                continue
            if not isinstance(old, dict) or not reading_room._unchanged_since_import(row, old):
                stats["skipped_edited"] += 1
                continue
            title, series_info = series_title_for(row, series, year, group_rows)
            authors = clean_series_authors(json.loads(row["authors"] or "[]"))
            new_year = year if year is not None else row["year"]
            extra = dict(row["extra"])
            extra["series"] = series_info
            if title == row["title"] and authors == json.loads(row["authors"] or "[]") and new_year == row["year"] and row["extra"].get("series") == series_info:
                stats["unchanged"] += 1
                continue
            if dry_run:
                stats["updated"] += 1
                continue
            payload = dict(old)
            payload["title"] = title
            payload["subtitle"] = None
            payload["authors"] = authors
            payload["year"] = new_year
            confidence = dict(payload.get("confidence") or {})
            confidence["title"] = max(0.95, float(confidence.get("title") or 0))
            if new_year is not None:
                confidence["year"] = max(0.9, float(confidence.get("year") or 0))
            if authors:
                confidence["authors"] = max(0.9, float(confidence.get("authors") or 0))
            payload["confidence"] = confidence
            payload["warnings"] = metadata_quality.clean_warnings([*(payload.get("warnings") or []), "series_title_from_ocr"])
            conn.execute(
                "UPDATE items SET title=?,subtitle=NULL,authors=?,year=?,extra=?,updated_at=? WHERE id=?",
                (title, json.dumps(authors, ensure_ascii=False), new_year, json.dumps(extra, ensure_ascii=False), stamp, row["id"]),
            )
            conn.execute(
                "UPDATE enrichment_suggestions SET payload=?,confidence=?,prompt_version=?,generated_at=?,accepted_at=NULL WHERE item_id=?",
                (json.dumps(payload, ensure_ascii=False), json.dumps(confidence, ensure_ascii=False), prompt_version, stamp, row["id"]),
            )
            stats["updated"] += 1
    if stats["updated"] and not dry_run:
        conn.execute("INSERT INTO items_fts(items_fts) VALUES('rebuild')")
    return stats
