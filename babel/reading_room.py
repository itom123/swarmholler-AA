from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import chicago_style
import plain_title

ROOT = Path(__file__).resolve().parent
DEFAULT_READING_ROOM_ROOT = Path(os.environ.get("BABEL_READING_ROOM_ROOT", r"I:\The Reading Room"))
MANIFEST_RELATIVE = Path("00_Manifests") / "asset_manifest.csv"
PARSER_VERSION = "reading-room-filename-v3"

BOOK_EXTENSIONS = {"pdf", "epub", "mobi", "azw3", "fb2", "djvu", "txt"}
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "tif", "tiff", "gif", "webp", "heic", "svg"}
MEDIA_EXTENSIONS = {"mp4", "mov", "m4a", "mp3", "wav", "avi", "mkv", "webm", "flac", "ogg"}
DOCUMENT_EXTENSIONS = {"doc", "docx", "ppt", "pptx", "xls", "xlsx", "key", "dotx", "odt", "rtf", "pages", "numbers", "webloc", "skp"}

MIME_BY_EXT = {
    "pdf": "application/pdf",
    "epub": "application/epub+zip",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
    "fb2": "application/x-fictionbook+xml",
    "djvu": "image/vnd.djvu",
    "txt": "text/plain; charset=utf-8",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "key": "application/vnd.apple.keynote",
    "odt": "application/vnd.oasis.opendocument.text",
    "rtf": "application/rtf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "gif": "image/gif",
    "webp": "image/webp",
    "heic": "image/heic",
    "svg": "image/svg+xml",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "avi": "video/x-msvideo",
    "mkv": "video/x-matroska",
    "webm": "video/webm",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "webloc": "application/x-plist",
    "skp": "application/vnd.sketchup.skp",
}

_SKIP_AUTHOR_FOLDER_WORDS = (
    "handbook", "admin", "phd", "mfa", "hiccups", "entanglement", "data loam",
    "decolonialism", "deepfakes", "painting", "fascism", "fictioning", "reading room",
    "recordings", "misc", "archive", "synthetic encounters", "autumn term", "books and articles",
)
_TITLE_WORDS = {
    "the", "a", "an", "on", "of", "in", "how", "what", "why", "when", "where", "who",
    "entanglement", "hiccups", "lecture", "lectures", "synthetic", "reading", "phd", "mfa",
    "notes", "index", "introduction", "towards", "toward", "between", "after", "before",
    "against", "beyond", "inside", "outside", "art", "media", "data", "from", "for", "to",
}
_ROLE_SUFFIX = re.compile(r"\((?:eds?\.?|editors?|trans\.?|translators?|comp\.?)\)\s*$", re.I)
_YEAR = re.compile(r"(?<!\d)(1[5-9]\d{2}|20\d{2}|2100)(?!\d)")
_MONTH_OR_RANGE = re.compile(
    r"(?i)\b(?:january|february|march|april|may|june|july|august|september|october|november|december|to|through|until|from)\b[^a-z]*$"
)
_AUTHOR_PAREN = re.compile(r"\s*\(([^()]{2,80})\)\s*$")
_NUMBER_PREFIX = re.compile(r"^\s*(?:\d{1,3}|[IVXLC]{1,6})[.)]\s+", re.I)
_BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_COPY_PREFIX = re.compile(r"(?i)^(?:copy(?:\s+\d+)?\s+of\s+)+")
_DOWNLOAD_TAG = re.compile(r"(?i)^(?:.*(?:z-?lib(?:rary)?(?:\.\w+)?|libgen(?:\.\w+)?|pdfdrive|pdf\s*drive|anna'?s archive|1lib(?:\.\w+)?)).*$")
_TRAILING_TAG = re.compile(r"\s*(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*$")
_TRAILING_BY = re.compile(r"(?i)\s+by\s+([^()]{2,80})$")
_LEADING_AUTHOR_DOT = re.compile(r"^\s*([^.]{2,80})\.\s+(.+)$")


def mime_for_ext(extension: str) -> str:
    ext = str(extension or "").lower().lstrip(".")
    return MIME_BY_EXT.get(ext, "application/octet-stream")


def kind_for_extension(extension: str) -> str:
    ext = str(extension or "").lower().lstrip(".")
    if ext in BOOK_EXTENSIONS:
        return "book"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in MEDIA_EXTENSIONS:
        return "media"
    return "document"


def clean_display_text(value: Any) -> str:
    text = unicodedata.normalize("NFC", str(value or "")).replace("\u00a0", " ").replace("\ufffd", "")
    text = text.replace("_s ", "'s ").replace("_s.", "'s.").replace("_t ", "'t ")
    text = text.replace("_", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" ._-")


def clean_source_title(value: Any) -> str:
    text = clean_display_text(value)
    text = _COPY_PREFIX.sub("", text).strip()
    while True:
        match = _TRAILING_TAG.search(text)
        if not match:
            break
        tag = (match.group(1) or match.group(2) or "").strip()
        if not _DOWNLOAD_TAG.match(tag) and tag.lower() not in {"pdfdrive", "z-lib", "z-lib.org", "libgen", "epub"}:
            break
        text = text[: match.start()].rstrip(" ._-")
    text = re.sub(r"(?i)\s*[-_.]\s*(?:z-?lib(?:rary)?(?:\.\w+)?|libgen(?:\.\w+)?|pdfdrive|anna'?s archive|1lib(?:\.\w+)?)\s*$", "", text).strip(" ._-")
    return text


def strip_extension(name: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]{1,8}$", "", str(name or ""))


def split_title_subtitle(title: str) -> tuple[str, str | None]:
    value = clean_display_text(title)
    if ": " in value:
        head, tail = value.split(": ", 1)
        if head.strip() and tail.strip():
            return head.strip(), tail.strip()
    return value, None


def parse_people(value: str) -> list[str]:
    value = re.sub(r"\b([DdLl])_(?=[^\W\d_])", r"\1'", value)
    text = clean_display_text(re.sub(r"(?<=\w)_(?=\s)", ";", value) if "," in value.split("_")[0] else value)
    text = _ROLE_SUFFIX.sub("", text).strip(" ,;")
    if not text:
        return []
    names: list[str] = []
    for part in re.split(r"\s*;\s*", text):
        part = part.strip(" ,")
        if not part:
            continue
        chunks = [chunk.strip() for chunk in re.split(r",\s*", part) if chunk.strip()]
        if len(chunks) == 1:
            styled = chicago_style.style_author(chunks[0])
            if styled:
                names.append(styled)
        elif len(chunks) == 2:
            styled = chicago_style.style_author(part)
            if styled:
                names.append(styled)
        elif len(chunks) == 3 and chunks[2].lower().strip(".") in ("jr", "sr", "ii", "iii", "ed", "eds"):
            styled = chicago_style.style_author(part)
            if styled:
                names.append(styled)
        elif len(chunks) >= 3 and all(len(chunk.split()) == 1 for chunk in chunks):
            for chunk in chunks:
                styled = chicago_style.style_author(chunk)
                if styled:
                    names.append(styled)
        elif all(len(chunk.split()) >= 2 for chunk in chunks):
            for chunk in chunks:
                styled = chicago_style.style_author(chunk)
                if styled:
                    names.append(styled)
        else:
            styled = chicago_style.style_author(part)
            if styled:
                names.append(styled)
    return list(dict.fromkeys(names))


def _looks_like_person_folder(folder: str) -> bool:
    text = clean_display_text(folder)
    if not text or text.startswith(("-", "_")) or text[:1].isdigit():
        return False
    if any(ch in text for ch in ("_", "(", ")", "[", "]", "–", "—")) or " - " in text:
        return False
    low = text.casefold()
    if any(word in low for word in _SKIP_AUTHOR_FOLDER_WORDS):
        return False
    if "," in text or ";" in text:
        return len(text.split()) <= 5
    words = [w for w in text.split() if w]
    if not (1 <= len(words) <= 4):
        return False
    generic = {"studies", "research", "lab", "press", "series", "reader", "handbook", "guide", "volume", "vol", "journal", "review", "library", "room", "recordings", "archive", "collection", "projects", "papers", "theory", "philosophy", "the", "of", "and", "to", "a", "in", "for", "on", "at", "with", "from"}
    if any(word.casefold() in generic for word in words):
        return False
    return all(word[:1].isupper() for word in words if word[:1].isalpha())


def authors_from_collection(collection: str, relative_path: str) -> list[str]:
    parts = PurePosixPath(str(relative_path or "")).parts
    folder = ""
    if len(parts) >= 4 and parts[0] == "Academic Library" and parts[1] == "The Reading Room":
        for candidate in reversed(parts[2:-1]):
            cleaned = clean_display_text(candidate)
            if _looks_like_person_folder(cleaned):
                folder = cleaned
                break
    elif len(parts) >= 3 and parts[0] == "Academic Library" and parts[1] == "Books and articles":
        folder = ""
    if not folder:
        folder = clean_display_text(collection)
    if not folder or folder.startswith(("-", "_")):
        return []
    low = folder.casefold()
    if folder[:1].isdigit() or any(word in low for word in _SKIP_AUTHOR_FOLDER_WORDS):
        return []
    if low in ("anon", "anonymous"):
        return ["Anonymous"]
    if "," in folder or ";" in folder:
        return parse_people(folder)
    if 1 <= len(folder.split()) <= 4 and folder[:1].isupper():
        return parse_people(folder)
    return []


def looks_like_author_prefix(value: str) -> bool:
    text = value.strip()
    if not text or len(text) > 120 or re.search(r"\d", text):
        return False
    if "," in text or ";" in text:
        return True
    words = [w for w in text.split() if w]
    if not (2 <= len(words) <= 3):
        return False
    first = words[0].strip(".,").casefold()
    if first in _TITLE_WORDS:
        return False
    return all(w[:1].isupper() for w in words if w[:1].isalpha())


def extract_title_authors(relative_path: str, collection: str, original_filename: str) -> dict[str, Any]:
    base = clean_source_title(strip_extension(Path(relative_path).name or original_filename))
    folder_authors = authors_from_collection(collection, relative_path)
    authors: list[str] = list(folder_authors)
    title = base
    author_from_filename = False
    separator = next((sep for sep in (" - ", " – ", " — ") if sep in base), None)
    if separator:
        left, right = base.split(separator, 1)
        left, right = left.strip(), right.strip()
        if right and looks_like_author_prefix(left):
            parsed = parse_people(left)
            if parsed:
                authors = parsed
                title = right
                author_from_filename = True
        elif right and authors:
            token = _ascii_lower(left.split()[-1] if left.split() else "")
            surnames = {token for name in authors for token in re.findall(r"[A-Za-zÀ-ɏ]+", name.lower()) if len(token) > 2}
            if token and (token in surnames or token in {"wittgenstein", "heidegger", "kant", "hegel", "lyotard", "adorno", "bataille", "foucault", "derrida", "deleuze", "benjamin", "blanchot", "nietzsche", "spinoza"}):
                title = right
    if not authors:
        match = _LEADING_AUTHOR_DOT.match(title)
        if match and looks_like_author_prefix(match.group(1)):
            parsed = parse_people(match.group(1))
            if parsed:
                authors = parsed
                title = match.group(2).strip()
                author_from_filename = True
    if not authors:
        match = _TRAILING_BY.search(title)
        if match and looks_like_author_prefix(match.group(1)):
            parsed = parse_people(match.group(1))
            if parsed:
                authors = parsed
                title = title[: match.start()].strip(" -_")
                author_from_filename = True
    if not authors:
        match = _AUTHOR_PAREN.search(title)
        if match:
            candidate = match.group(1).strip()
            low = candidate.casefold()
            if (
                looks_like_author_prefix(candidate)
                and not re.search(r"\b(ed|eds|vol|vols|edition|updated|final|copy|draft|scan|pdf|epub|part|vol\.?)\b", low)
                and not _YEAR.search(candidate)
            ):
                parsed = parse_people(candidate)
                if parsed:
                    authors = parsed
                    title = title[:match.start()].strip(" -_")
                    author_from_filename = True
    title, is_part = plain_title.plain(_NUMBER_PREFIX.sub("", title).strip(" ._-"), authors)
    return {
        "title": title or base or "Untitled",
        "is_part": is_part,
        "authors": authors,
        "author_from_filename": author_from_filename,
        "authors_from_collection": bool(folder_authors) and not author_from_filename,
    }


def safe_filename(value: str, max_length: int = 180) -> str:
    text = unicodedata.normalize("NFC", str(value or ""))
    text = _BAD_FILENAME_CHARS.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:max_length].rstrip(" .") or "Untitled"


def title_from_relative_path(relative_path: str) -> str:
    return clean_display_text(strip_extension(Path(relative_path).name))


_OF_THE_TITLE = re.compile(r"(?i)(?:\d{4}\s*[-–—_/]+|\b(?:after|since|before|until|from|to))\s*$")


def publication_year_from_name(value: str) -> int | None:
    text = clean_source_title(strip_extension(Path(value).name))
    match = re.search(r"(?<!\d)(1[5-9]\d{2}|20\d{2}|2100)\s*[\)\]]?\s*$", text)
    if not match:
        return None
    before = text[: match.start()].rstrip()
    if _OF_THE_TITLE.search(before):
        return None
    bracketed = before.endswith(("(", "[")) or match.group(0).rstrip().endswith((")", "]"))
    if not bracketed and _MONTH_OR_RANGE.search(before):
        return None
    try:
        year = int(match.group(1))
    except ValueError:
        return None
    return year if 1000 <= year <= 2100 else None


def analyze_asset(relative_path: str, collection: str, original_filename: str, extension: str) -> dict[str, Any]:
    ext = str(extension or Path(relative_path).suffix.lstrip(".")).lower()
    kind = kind_for_extension(ext)
    parsed = extract_title_authors(relative_path, collection, original_filename)
    raw_title = parsed["title"]
    raw_subtitle = None
    if ": " in raw_title:
        raw_title, raw_subtitle = split_title_subtitle(raw_title)
    authors = parsed["authors"]
    year = publication_year_from_name(Path(relative_path).name or original_filename)
    if year is not None:
        raw_title = re.sub(rf"\s*[\(\[]\s*{year}\s*[\)\]]\s*$", "", raw_title).strip(" ._-")
    keywords: list[str] = [plain_title.EXCERPT] if parsed["is_part"] else []
    subjects: list[str] = []
    raw = {
        "schema_version": "1.0",
        "detected_kind": kind,
        "title": raw_title,
        "subtitle": raw_subtitle,
        "authors": authors,
        "language": None,
        "year": year,
        "publisher": None,
        "isbn": None,
        "journal_name": None,
        "issn": None,
        "volume": None,
        "issue": None,
        "pages": None,
        "doi": None,
        "abstract": None,
        "description": None,
        "keywords": keywords,
        "subjects": subjects,
    }
    suggested = chicago_style.apply(raw)
    working = {key: suggested.get(key) for key in (
        "title", "subtitle", "authors", "language", "year", "publisher", "isbn", "journal_name",
        "issn", "volume", "issue", "pages", "doi", "abstract", "description", "keywords", "subjects",
    )}
    title_conf = 0.88 if (parsed["author_from_filename"] or parsed["authors_from_collection"]) else 0.72
    authors_conf = 0.9 if parsed["author_from_filename"] else (0.82 if parsed["authors_from_collection"] else 0.2)
    confidence = {
        "kind": 0.95,
        "title": title_conf,
        "authors": authors_conf,
        "language": 0.2,
        "year": 0.72 if year else 0.15,
        "identifiers": 0.05,
        "subjects": 0.55 if subjects else 0.15,
    }
    warnings = ["filename_derived_metadata", "no_full_text_read"]
    if parsed["authors_from_collection"]:
        warnings.append("authors_inferred_from_collection")
    if not authors:
        warnings.append("authors_not_found")
    suggested["confidence"] = confidence
    suggested["warnings"] = warnings
    author_part = suggested["authors"][0] if suggested["authors"] else ""
    title_part = suggested["title"] or raw_title
    suggested_name = f"{author_part} - {title_part}" if author_part else title_part
    ext_suffix = f".{ext}" if ext else ""
    recommended_filename = safe_filename(suggested_name + ext_suffix, 180)
    namer_extra = {
        "parser": PARSER_VERSION,
        "suggested_filename": recommended_filename,
        "recommended": {
            "title": suggested["title"],
            "subtitle": suggested["subtitle"],
            "authors": suggested["authors"],
        },
        "confidence": confidence,
        "warnings": warnings,
    }
    return {"kind": kind, "working": working, "suggestion": suggested, "naming": namer_extra, "extension": ext, "mime": mime_for_ext(ext)}


def reading_room_row_relative(row: dict[str, Any]) -> str:
    relative = str(row.get("relative_path") or "").replace("\\", "/").lstrip("/")
    if relative:
        return relative
    return str(row.get("original_filename") or "unknown")


def read_manifest(root: Path) -> list[dict[str, str]]:
    manifest = Path(root) / MANIFEST_RELATIVE
    with manifest.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def deterministic_uuid(prefix: str, value: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{prefix}:{value.casefold()}"))


def now_iso() -> str:
    current = datetime.now(timezone.utc)
    return current.strftime("%Y-%m-%dT%H:%M:%S.") + f"{current.microsecond // 1000:03d}Z"


def build_item_record(row: dict[str, str], asset_id: str, item_id: str, file_id: str) -> dict[str, Any]:
    rel = reading_room_row_relative(row)
    collection = str(row.get("collection") or "").strip()
    original_filename = str(row.get("original_filename") or Path(rel).name)
    extension = str(row.get("extension") or Path(rel).suffix.lstrip(".")).lower()
    analysis = analyze_asset(rel, collection, original_filename, extension)
    working = analysis["working"]
    naming = analysis["naming"]
    extra = {
        "source": "reading-room",
        "collection_id": "reading-room",
        "asset_id": asset_id,
        "drive_file_id": None,
        "relative_path": rel,
        "original_filename": original_filename,
        "asset_role": str(row.get("role") or ""),
        "source_container": str(row.get("source_container") or ""),
        "source_member": str(row.get("source_member") or ""),
        "notes": str(row.get("notes") or ""),
        "media_duration_s": row.get("media_duration_s") or None,
        "media_created_utc": row.get("media_created_utc") or None,
        "mtime_utc": row.get("mtime_utc") or None,
        "naming": naming,
    }
    return {
        "item_id": item_id,
        "file_id": file_id,
        "asset_id": asset_id,
        "relative_path": rel,
        "collection": collection,
        "original_filename": original_filename,
        "extension": extension,
        "mime": analysis["mime"],
        "kind": analysis["kind"],
        "bytes": int(row.get("bytes") or 0),
        "sha256": str(row.get("sha256") or "").lower(),
        "working": working,
        "suggestion": analysis["suggestion"],
        "extra": extra,
        "asset_role": str(row.get("role") or ""),
        "source_container": str(row.get("source_container") or ""),
        "source_member": str(row.get("source_member") or ""),
    }


NON_BOOK_TOP_FOLDERS = {
    "____PAINTING HANDBOOK 26-27",
    "____PHD - Official Admin [handbook, PHD forms etc]",
    "___MFA - Synthetic Encounters 2023-24",
    "Gramsci_s Democratic Theory",
    "The Stack",
}
NON_BOOK_PATH_MARKERS = ("/POSTER/", "/Screenshots/", "/Player splits_master/")
NON_BOOK_FRAGMENT_SUFFIXES = {
    "abstract", "acknowledgements", "acknowledgments", "back cover", "bibliography",
    "contents", "credits", "copyright", "cover", "foreword", "front matter", "glossary",
    "imprint", "index", "introduction", "notes", "preface", "references",
    "series foreword", "table of contents", "title page",
}
LEGACY_DUPLICATE_LOSERS = {
    "DL00146": "DL01981",
    "DL00151": "DL02541",
    "DL00167": "DL01907",
    "DL00194": "DL02817",
    "DL00248": "DL00247",
    "DL00256": "DL00257",
    "DL00388": "DL00406",
    "DL00507": "DL00501",
    "DL00770": "DL00767",
    "DL01000": "DL01002",
    "DL01203": "Data Loam cover",
    "DL01390": "DL01391",
    "DL01438": "DL01437",
    "DL01451": "DL01453",
    "DL01490": "DL01465",
    "DL01535": "DL01534",
    "DL01536": "DL01534",
    "DL01626": "DL01627",
    "DL01635": "DL01644",
    "DL01636": "DL01644",
    "DL01638": "DL01646",
    "DL01664": "DL01639",
    "DL01671": "DL01644",
    "DL01701": "DL01726",
    "DL01702": "DL01726",
    "DL01705": "DL01730",
    "DL01727": "DL01726",
    "DL01728": "DL01726",
    "DL01729": "DL01726",
    "DL01738": "DL01740",
    "DL01863": "DL01869",
    "DL01923": "DL01924",
    "DL02238": "DL02239",
    "DL02619": "DL02298",
    "DL02622": "DL02618",
    "DL02626": "DL02621",
    "DL02715": "DL02539",
    "DL02716": "DL00003",
    "DL02718": "DL02798",
    "DL02746": "DL02747",
}


def _ascii_lower(value: Any) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return text.lower()


def normalize_work_title(value: Any) -> str:
    text = _ascii_lower(value).replace("&", " and ")
    for _ in range(3):
        text = re.sub(r"^\s*(?:a\s+)?copy\s+of\s+", "", text)
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text)
    text = re.sub(r"^\s*(?:\d{1,3}|[ivxlcdm]{1,6})[.)]\s*", "", text)
    text = re.sub(r"[\-–—]*\s*(?:\d+\s*)?copy\s*\d*\s*$", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = text.split()
    while words and words[0] in ("the", "a", "an"):
        words = words[1:]
    return " ".join(words)


def _key_surnames(authors: list[str], relative_path: str) -> set[str]:
    names = [str(a) for a in (authors or []) if str(a).strip()]
    if not names:
        names = authors_from_collection("", relative_path)
    out: set[str] = set()
    for name in names:
        cleaned = re.sub(r"(?i)^(?:trans\.?|translated by|edited by|ed\.?|by)\s*", "", name).strip(" ,")
        if not cleaned or re.search(r"(?i)\btrans\b|translated", cleaned):
            continue
        tokens = re.findall(r"[A-Za-zÀ-ɏ][A-Za-zÀ-ɏ'’.-]*", cleaned)
        tokens = [t for t in tokens if t.lower().strip(".") not in ("ed", "eds", "jr", "sr", "ii", "iii", "iv")]
        if tokens:
            surname = re.sub(r"[^a-z]", "", _ascii_lower(tokens[-1]))
            if surname:
                out.add(surname)
    return out


def work_key(record: dict[str, Any]) -> tuple[str, str]:
    title = record.get("working", {}).get("title") or record.get("title") or ""
    authors = record.get("working", {}).get("authors") or record.get("authors") or []
    surnames = _key_surnames(authors, str(record.get("relative_path") or ""))
    words = normalize_work_title(title).split()
    for surname in surnames:
        if words and words[0] == surname:
            words = words[1:]
        if words and words[-1] == surname:
            words = words[:-1]
    return (" ".join(words), min(surnames) if surnames else "")


def is_indexable_asset(relative_path: str, title: str, extension: str, collection: str = "") -> tuple[bool, str]:
    ext = str(extension or Path(str(relative_path)).suffix.lstrip(".")).lower().lstrip(".")
    if ext not in BOOK_EXTENSIONS:
        return False, "non_book_file_type"
    rel = str(relative_path or "").replace("\\", "/")
    parts = PurePosixPath(rel).parts
    if parts and parts[0] == "Media":
        return False, "media_collection"
    for folder in NON_BOOK_TOP_FOLDERS:
        if folder in parts:
            return False, "non_book_collection"
    if "_DATA LOAM - SOMETIMES HARD, USUALLY SOFT" in parts and "complete book" not in _ascii_lower(title):
        return False, "book_front_or_back_matter"
    if "_Entanglement recordings" in rel and any(marker.lower() in f"/{rel}/".lower() for marker in NON_BOOK_PATH_MARKERS):
        return False, "recording_or_poster_material"
    raw_candidates = [clean_display_text(title).lower(), strip_extension(Path(rel).name).lower()]
    candidates = [normalize_work_title(title), normalize_work_title(strip_extension(Path(rel).name))]
    for text in candidates:
        if not text:
            continue
        if re.search(r"\bresearch\s+(?:questions?|proposals?)\b", text):
            return False, "research_proposal_or_questions"
        if re.search(r"\b(?:attendees\s+for|pptx\s+by|zoom\s+link|presenting\s+order|minor\s+workshop|please\s+read\s+me|read\s+me\s+indexing|conflicted\s+copy|lexicographic\s*entanglement)\b", text):
            return False, "non_book_document"
        if (text.endswith(" thesis") and "how to write a thesis" not in text) or text == "thesis":
            return False, "thesis"
        if text in NON_BOOK_FRAGMENT_SUFFIXES:
            return False, "book_fragment"
        if "stack on software and sovereignty" in text and ("contents" in text or "preface" in text or "foreword" in text or "glossary" in text or "acknowledgments" in text or "credits" in text or "the models" in text or "the layers" in text or "the projects" in text):
            return False, "split_book_chapter"
    markers = "|".join(sorted(re.escape(item).replace("\\ ", r"\s+") for item in NON_BOOK_FRAGMENT_SUFFIXES))
    trailing_marker = re.compile(rf"(?:(?:^|\d+[\.\)]|[\-–—_:.(])\s*(?:{markers})\s*\)?|\(\s*(?:{markers})\s*\))\s*$", re.I)
    for raw in raw_candidates:
        if trailing_marker.search(raw):
            return False, "book_fragment"
    return True, ""


def score_copy(record: dict[str, Any]) -> float:
    import math
    rel = str(record.get("relative_path") or "").replace("\\", "/")
    path = rel.casefold()
    parts = PurePosixPath(rel).parts
    ext = str(record.get("extension") or "").lower()
    size = int(record.get("bytes") or 0)
    score = {"pdf": 100.0, "epub": 90.0, "txt": 80.0}.get(ext, 40.0)
    if path.startswith("academic library/the reading room/"):
        score += 10.0
        if len(parts) >= 4 and not parts[2].startswith(("_", "-")):
            score += 5.0
    if "/readings thus far/" in path or "/past recordings" in path:
        score -= 25.0
    if "/_decolonialism materials/" in path:
        score -= 15.0
    base = parts[-1].casefold() if parts else ""
    if "copy of" in base or re.search(r"\(\d+\)", base):
        score -= 25.0
    if re.search(r"conflicted copy|introduction missing|selections|cover|imprint|contents|index|abstract|notes$|foreword|preface|acknowledg", base):
        score -= 40.0
    surnames = _key_surnames(record.get("working", {}).get("authors") or [], rel)
    if len(parts) >= 4 and surnames:
        folder = _ascii_lower(parts[2])
        if any(surname and surname in folder for surname in surnames):
            score += 10.0
    try:
        score += min(20.0, math.log10(max(1, size)) * 2.0)
    except Exception:
        pass
    return score


def dedupe_records(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any], str]]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        title_key, _ = work_key(record)
        if not title_key:
            continue
        buckets.setdefault(title_key, []).append(record)
    winners: list[dict[str, Any]] = []
    losers: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    processed: set[int] = set()

    def surnames(record: dict[str, Any]) -> set[str]:
        return _key_surnames(record.get("working", {}).get("authors") or [], str(record.get("relative_path") or ""))

    for bucket in buckets.values():
        clusters: list[list[dict[str, Any]]] = []
        for record in bucket:
            sn = surnames(record)
            placed = False
            for cluster in clusters:
                cluster_surnames: set[str] = set().union(*(surnames(item) for item in cluster))
                if not sn or not cluster_surnames or (sn & cluster_surnames):
                    cluster.append(record)
                    placed = True
                    break
            if not placed:
                clusters.append([record])
        for cluster in clusters:
            winner = max(cluster, key=lambda item: (score_copy(item), str(item.get("asset_id") or "")))
            winners.append(winner)
            for item in cluster:
                processed.add(id(item))
                if item is not winner:
                    losers.append((item, winner, "same_work"))
    for record in records:
        if id(record) not in processed:
            winners.append(record)
    return winners, losers


def insert_item(conn, record: dict[str, Any], owner_id: int, stamp: str, storage_key: str, source: str = "local_manifest", drive_file_id: str | None = None, waits: bool = False) -> None:
    working = record["working"]
    extra = {**record["extra"], "drive_file_id": drive_file_id, **({"arrival": "waiting"} if waits else {})}
    visibility, state = ("private", "queued") if waits else ("public", "ready")
    conn.execute(
        """
        INSERT INTO items(id,owner_id,kind,title,subtitle,authors,language,year,publisher,isbn,journal_name,issn,volume,issue,pages,doi,abstract,keywords,subjects,description,extra,visibility,metadata_state,published_at,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            record["item_id"], owner_id, record["kind"], working.get("title"), working.get("subtitle"),
            json.dumps(working.get("authors") or [], ensure_ascii=False), working.get("language"), working.get("year"),
            working.get("publisher"), working.get("isbn"), working.get("journal_name"), working.get("issn"),
            working.get("volume"), working.get("issue"), working.get("pages"), working.get("doi"), working.get("abstract"),
            json.dumps(working.get("keywords") or [], ensure_ascii=False), json.dumps(working.get("subjects") or [], ensure_ascii=False),
            working.get("description"), json.dumps(extra, ensure_ascii=False), visibility, state, None if waits else stamp, stamp, stamp,
        ),
    )
    conn.execute(
        "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (record["file_id"], record["item_id"], storage_key, record["original_filename"], record["extension"], record["mime"], record["bytes"], record["sha256"], stamp),
    )
    suggestion = record["suggestion"]
    conn.execute(
        "INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at,accepted_at) VALUES(?,NULL,?,?,'local',NULL,?,?,NULL)",
        (record["item_id"], json.dumps(suggestion, ensure_ascii=False), json.dumps(suggestion.get("confidence") or {}), PARSER_VERSION, stamp),
    )
    conn.execute(
        "INSERT INTO reading_room_assets(asset_id,item_id,source,drive_file_id,relative_path,original_filename,collection,asset_role,extension,bytes,sha256,md5,source_container,source_member,remote_modified_time,remote_version,imported_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            record["asset_id"], record["item_id"], source, drive_file_id, record["relative_path"], record["original_filename"],
            record["collection"], record["asset_role"], record["extension"], record["bytes"], record["sha256"], None,
            record["source_container"], record["source_member"], None, None, stamp, stamp,
        ),
    )
    if waits:
        conn.execute(
            "INSERT INTO enrichment_jobs(item_id,status,phase,progress,attempts,max_attempts,available_at,created_at) VALUES(?,'queued','extract',0,0,3,?,?)",
            (record["item_id"], stamp, stamp),
        )


def import_manifest(conn, root: Path | str = DEFAULT_READING_ROOM_ROOT, owner_id: int | None = None, limit: int | None = None, dry_run: bool = False, refresh: bool = False) -> dict[str, Any]:
    root_path = Path(root)
    manifest = root_path / MANIFEST_RELATIVE
    if not manifest.is_file():
        raise FileNotFoundError(f"Reading Room manifest not found: {manifest}")
    if owner_id is None:
        row = conn.execute("SELECT id FROM users WHERE role='admin' AND status='active' ORDER BY id LIMIT 1").fetchone()
        if not row:
            raise RuntimeError("No active admin account exists for imported Reading Room items.")
        owner_id = int(row["id"])
    rows = read_manifest(root_path)
    if limit is not None:
        rows = rows[: max(0, int(limit))]
    stats = {"seen": 0, "imported": 0, "skipped_existing": 0, "skipped_duplicate": 0, "filtered_non_book": 0, "missing_file": 0, "invalid": 0, "filter_reasons": {}, "by_kind": {}, "by_extension": {}, "bytes": 0}
    stamp = now_iso()
    prepared: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        stats["seen"] += 1
        rel = reading_room_row_relative(row)
        asset_id = str(row.get("asset_id") or f"RR{index + 1:06d}")
        sha = str(row.get("sha256") or "").lower()
        size = int(row.get("bytes") or 0)
        if not rel or len(sha) != 64 or size <= 0:
            stats["invalid"] += 1
            continue
        if asset_id in LEGACY_DUPLICATE_LOSERS:
            stats["skipped_duplicate"] += 1
            continue
        record = build_item_record(row, asset_id, deterministic_uuid("reading-room-item", asset_id), deterministic_uuid("reading-room-file", asset_id))
        ok, reason = is_indexable_asset(record["relative_path"], record["working"]["title"], record["extension"], record["collection"])
        if not ok:
            stats["filtered_non_book"] += 1
            stats["filter_reasons"][reason] = stats["filter_reasons"].get(reason, 0) + 1
            continue
        if record["bytes"] <= 0 or len(record["sha256"]) != 64:
            stats["invalid"] += 1
            continue
        prepared.append(record)
    winners, losers = dedupe_records(prepared)
    stats["skipped_duplicate"] += len(losers)
    winner_ids = {str(record["asset_id"]) for record in winners}
    for record in winners:
        if record["asset_id"] not in winner_ids:
            continue
        rel = record["relative_path"]
        asset_id = record["asset_id"]
        existing = conn.execute("SELECT asset_id,item_id,drive_file_id FROM reading_room_assets WHERE asset_id=? OR relative_path=?", (asset_id, rel)).fetchone()
        if existing and not refresh:
            stats["skipped_existing"] += 1
            continue
        if existing and existing["drive_file_id"]:
            record["extra"]["drive_file_id"] = existing["drive_file_id"]
        item_id = str(existing["item_id"]) if existing else deterministic_uuid("reading-room-item", asset_id)
        file_id = deterministic_uuid("reading-room-file", asset_id)
        record["item_id"] = item_id
        record["file_id"] = file_id
        disk_path = os.path.join(str(root_path), rel.replace("/", os.sep))
        if os.name == "nt" and len(disk_path) >= 240 and not disk_path.startswith("\\\\?\\"):
            disk_path = "\\\\?\\" + disk_path
        if not dry_run and not os.path.isfile(disk_path):
            stats["missing_file"] += 1
            continue
        stats["by_kind"][record["kind"]] = stats["by_kind"].get(record["kind"], 0) + 1
        stats["by_extension"][record["extension"]] = stats["by_extension"].get(record["extension"], 0) + 1
        stats["bytes"] += record["bytes"]
        if dry_run:
            stats["imported"] += 1
            continue
        storage_key = f"reading-room/{rel}"
        if existing:
            conn.execute(
                "UPDATE items SET kind=?,title=?,subtitle=?,authors=?,language=?,year=?,publisher=?,isbn=?,journal_name=?,issn=?,volume=?,issue=?,pages=?,doi=?,abstract=?,keywords=?,subjects=?,description=?,extra=?,updated_at=? WHERE id=?",
                (
                    record["kind"], record["working"].get("title"), record["working"].get("subtitle"),
                    json.dumps(record["working"].get("authors") or [], ensure_ascii=False), record["working"].get("language"), record["working"].get("year"),
                    record["working"].get("publisher"), record["working"].get("isbn"), record["working"].get("journal_name"), record["working"].get("issn"),
                    record["working"].get("volume"), record["working"].get("issue"), record["working"].get("pages"), record["working"].get("doi"),
                    record["working"].get("abstract"), json.dumps(record["working"].get("keywords") or [], ensure_ascii=False),
                    json.dumps(record["working"].get("subjects") or [], ensure_ascii=False), record["working"].get("description"),
                    json.dumps(record["extra"], ensure_ascii=False), stamp, item_id,
                ),
            )
            conn.execute("UPDATE item_files SET storage_key=?,original_filename=?,extension=?,mime_type=?,size_bytes=?,sha256=? WHERE item_id=?", (storage_key, record["original_filename"], record["extension"], record["mime"], record["bytes"], record["sha256"], item_id))
            conn.execute("UPDATE enrichment_suggestions SET payload=?,confidence=?,generated_at=?,accepted_at=NULL WHERE item_id=?", (json.dumps(record["suggestion"], ensure_ascii=False), json.dumps(record["suggestion"].get("confidence") or {}), stamp, item_id))
        else:
            insert_item(conn, record, owner_id, stamp, storage_key, source="local_manifest")
        stats["imported"] += 1
    if not dry_run and stats["imported"]:
        conn.execute(
            "INSERT INTO audit_log(actor_user_id,action,target_type,target_id,detail_json,created_at) VALUES(?,?,?,?,?,?)",
            (owner_id, "database.write", "reading_room", "manifest", json.dumps({"imported": stats["imported"], "seen": stats["seen"], "filtered_non_book": stats["filtered_non_book"], "skipped_duplicate": stats["skipped_duplicate"], "parser": PARSER_VERSION}, ensure_ascii=False), stamp),
        )
    return stats


_REFRESH_FIELDS = (
    "title", "subtitle", "authors", "language", "year", "publisher", "isbn", "journal_name", "issn",
    "volume", "issue", "pages", "doi", "abstract", "description", "keywords", "subjects",
)
SCAN_DETAILS = "scan_details"
_REFRESH_LISTS = {"authors", "keywords", "subjects"}


def _stored_field(row, field: str):
    value = row[field]
    if field not in _REFRESH_LISTS:
        return value
    try:
        parsed = json.loads(value or "[]")
    except Exception:
        return []
    return parsed if isinstance(parsed, list) else []


def _suggested_field(payload: dict, field: str):
    value = payload.get(field)
    if field in _REFRESH_LISTS:
        return value if isinstance(value, list) else []
    return value if value not in ("", None) else None


def details_from_scan(row) -> dict[str, Any]:
    extra = row["extra"]
    if not isinstance(extra, dict):
        try:
            extra = json.loads(extra or "{}")
        except ValueError:
            extra = {}
    details = extra.get(SCAN_DETAILS) if isinstance(extra, dict) else None
    return details if isinstance(details, dict) else {}


def _unchanged_since_import(row, old: dict) -> bool:
    scanned = details_from_scan(row)
    for field in _REFRESH_FIELDS:
        if field in ("title", "subtitle"):
            continue
        if field in scanned and _stored_field(row, field) == scanned[field]:
            continue
        if _stored_field(row, field) != _suggested_field(old, field):
            return False
    raw_same = (
        (row["title"] or None) == _suggested_field(old, "title")
        and (row["subtitle"] or None) == _suggested_field(old, "subtitle")
    )
    styled = chicago_style.style_title(row["title"], row["subtitle"], row["language"])
    styled_same = styled[0] == _suggested_field(old, "title") and styled[1] == _suggested_field(old, "subtitle")
    return raw_same or styled_same


def refresh_derived_metadata(conn, dry_run: bool = False, root: Path | str | None = None) -> dict[str, int]:
    stats = {"seen": 0, "updated": 0, "unchanged": 0, "skipped_edited": 0}
    rows = conn.execute(
        """
        SELECT i.*, s.payload, s.prompt_version, s.accepted_at, s.source AS suggestion_source,
               a.asset_id, a.relative_path, a.original_filename, a.collection, a.extension
        FROM reading_room_assets a
        JOIN items i ON i.id=a.item_id
        JOIN enrichment_suggestions s ON s.item_id=i.id
        WHERE a.source='local_manifest' AND i.deleted_at IS NULL AND i.metadata_state='ready'
          AND s.source='local' AND s.accepted_at IS NULL
        ORDER BY a.asset_id
        """
    ).fetchall()
    stamp = now_iso()
    for row in rows:
        stats["seen"] += 1
        if row["prompt_version"] == PARSER_VERSION:
            stats["unchanged"] += 1
            continue
        try:
            old = json.loads(row["payload"])
        except Exception:
            stats["skipped_edited"] += 1
            continue
        if not isinstance(old, dict) or not _unchanged_since_import(row, old):
            stats["skipped_edited"] += 1
            continue
        analysis = analyze_asset(row["relative_path"], row["collection"] or "", row["original_filename"], row["extension"])
        working = {**analysis["working"], **details_from_scan(row)}
        suggestion = analysis["suggestion"]
        if dry_run:
            stats["updated"] += 1
            continue
        try:
            extra = json.loads(row["extra"] or "{}")
        except Exception:
            extra = {}
        if not isinstance(extra, dict):
            extra = {}
        extra["naming"] = analysis["naming"]
        conn.execute(
            """
            UPDATE items SET kind=?,title=?,subtitle=?,authors=?,language=?,year=?,publisher=?,isbn=?,journal_name=?,
                issn=?,volume=?,issue=?,pages=?,doi=?,abstract=?,keywords=?,subjects=?,description=?,extra=?,updated_at=?
            WHERE id=?
            """,
            (
                analysis["kind"], working.get("title"), working.get("subtitle"),
                json.dumps(working.get("authors") or [], ensure_ascii=False), working.get("language"), working.get("year"),
                working.get("publisher"), working.get("isbn"), working.get("journal_name"), working.get("issn"),
                working.get("volume"), working.get("issue"), working.get("pages"), working.get("doi"),
                working.get("abstract"), json.dumps(working.get("keywords") or [], ensure_ascii=False),
                json.dumps(working.get("subjects") or [], ensure_ascii=False), working.get("description"),
                json.dumps(extra, ensure_ascii=False), stamp, row["id"],
            ),
        )
        conn.execute(
            "UPDATE enrichment_suggestions SET payload=?,confidence=?,prompt_version=?,generated_at=? WHERE item_id=?",
            (
                json.dumps(suggestion, ensure_ascii=False),
                json.dumps(suggestion.get("confidence") or {}),
                PARSER_VERSION, stamp, row["id"],
            ),
        )
        conn.execute("UPDATE reading_room_assets SET updated_at=? WHERE asset_id=?", (stamp, row["asset_id"]))
        stats["updated"] += 1
    try:
        from series_ocr import repair_series_metadata
        room_root = Path(root) if root is not None else Path(os.environ.get("BABEL_READING_ROOM_ROOT", str(DEFAULT_READING_ROOM_ROOT)))
        series = repair_series_metadata(conn, room_root, PARSER_VERSION, dry_run=dry_run)
        stats["series_groups_seen"] = int(series.get("groups_seen", 0))
        stats["series_groups_detected"] = int(series.get("series_groups", 0))
        stats["series_updated"] = int(series.get("updated", 0))
        stats["series_unchanged"] = int(series.get("unchanged", 0))
        stats["series_skipped_edited"] = int(series.get("skipped_edited", 0))
        stats["series_missing_files"] = int(series.get("missing_files", 0))
    except Exception:
        stats["series_error"] = 1
    if (stats["updated"] or stats.get("series_updated")) and not dry_run:
        conn.execute("INSERT INTO items_fts(items_fts) VALUES('rebuild')")
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Import the Reading Room manifest and refresh filename, OCR series and FTS metadata.")
    parser.add_argument("--root", default=str(DEFAULT_READING_ROOM_ROOT))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--refresh-derived", action="store_true")
    parser.add_argument("--report", default=str(ROOT / "data" / "reading-room-import-report.json"))
    args = parser.parse_args()
    import server
    server.load_env_file()
    server.init_db()
    conn = server.db()
    try:
        if args.refresh_derived:
            derived = refresh_derived_metadata(conn, dry_run=args.dry_run)
            if not args.dry_run:
                conn.commit()
            print(json.dumps({"derived": derived}, ensure_ascii=False, indent=2))
            return 0
        stats = import_manifest(conn, args.root, limit=args.limit, dry_run=args.dry_run, refresh=args.refresh)
        if not args.dry_run:
            conn.commit()
        if args.report and not args.dry_run:
            report = Path(args.report)
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps({"at": server.now_iso(), "root": str(Path(args.root)), "stats": stats}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
