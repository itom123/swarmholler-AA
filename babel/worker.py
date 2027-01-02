from __future__ import annotations

import contextlib
import io
import html
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import uuid
import zipfile
from pathlib import Path

import httpx
import jsonschema

import backlog
import book_pages_lane
import box_lane
import catalogue
import chicago_style
import cover_lane
import cover_search
import covers
import cut_lane
import details
import doors_lane
import excerpts
import format_lane
import full_text
import growth_lane
import intake
import jackets
import metadata_quality
import ocr_engine
import ocr_queue
import original_pages
import page_range
import pages_lane
import paper_index
import plain_title
import reading_room_scans
import remarkable
import repository_lane
import scholarly_lookup
import traffic
from imprint import imprint
from watchdog import Watchdog
import server
from epub_source import Epub, Unreadable

server.load_env_file()
VERSION = "babel-worker 0.12.0"
WORKER_ID = f"worker-{uuid.uuid4().hex[:10]}"
MODEL_LABEL = os.environ.get("BABEL_LLM_MODEL", "deepseek-flash")
SCHEMA = json.loads((server.ROOT / "enrichment.schema.json").read_text(encoding="utf-8"))
PROMPT_VERSION = "metadata-v4"
PULSE_SECONDS = 5.0
ORPHAN_SECONDS = 90
EXTRACT_TIMEOUT = float(os.environ.get("BABEL_WORKER_EXTRACT_TIMEOUT", "90"))
PDF_SCAN_PAGES = 30
PDF_TEXT_PAGES = 15
BACK_PAGES = 4
LAST_PAGES = 3
FIRST_PAGES_CHARS = 8000
EPUB_TEXT_PARTS = 25
CONVERTED = ("mobi", "azw3", "djvu")
CONVERT_TIMEOUT = 240.0
TEXT_CHARS = 60000
MOST_LANES = 4
RETRY_SECONDS = (60, 300)
MOST_PAGES_OF_AN_ARTICLE = 80
PASSING_TROUBLE = backlog.PASSING_TROUBLE
UNREAD = {"scan_not_read", "no_extractable_text"}
ILLEGIBLE = re.compile(r"illegible|unreadable|garbled|encoding")
INTERRUPTED = "extract_interrupted"
REFUSED = "content exists risk"
FIRST_WORDS_CHARS = 3000
UNOPENED = {"title": None, "authors": [], "page_count": PDF_SCAN_PAGES, "unopened": True, "text": "", "text_chars": 0, "language": None, "year": None}
OCR = False
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060\ufeff]")


def heartbeat(conn, state: str, job_id=None):
    conn.execute(
        "INSERT INTO worker_heartbeats(worker_id,version,model_label,last_seen,state,current_job_id,updated_at) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(worker_id) DO UPDATE SET version=excluded.version, model_label=excluded.model_label, last_seen=excluded.last_seen, state=excluded.state, current_job_id=excluded.current_job_id, updated_at=excluded.updated_at",
        (WORKER_ID, VERSION, MODEL_LABEL, server.now_iso(), state, job_id, server.now_iso()),
    )


_JUNK_TITLE = re.compile(r"(?i)^(microsoft (word|powerpoint)|untitled|document|scan(ned)?|img|image|adobe|acrobat|pdf|title|book|ebook|unknown|none|null)(\b|\d|_)|^\d+$|\.(docx?|pdf|odt|rtf|txt|indd|tex)$")


def clean_document_text(value) -> str:
    text = unicodedata.normalize("NFC", str(value or ""))
    text = html.unescape(text)
    text = text.replace("&dquo;", "”").replace("&lsquo;", "‘").replace("&rsquo;", "’")
    text = text.replace("\u00ad", "").replace("\u00a0", " ")
    text = _CONTROL.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def truncate_document_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind("\n\n", 0, limit)
    if cut < int(limit * 0.7):
        cut = text.rfind("\n", 0, limit)
    if cut < int(limit * 0.7):
        cut = limit
    return text[:cut].rstrip()


def clean_meta_title(title) -> str | None:
    value = re.sub(r"\s+", " ", str(title or "")).strip()
    if len(value) < 3 or _JUNK_TITLE.search(value):
        return None
    return value


def split_authors(value) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    names = []
    for piece in re.split(r";|\s+&\s+|\s+and\s+", text):
        piece = piece.strip(" ,")
        if not piece:
            continue
        left, _, right = piece.partition(",")
        given_words = [w for w in right.split() if not re.fullmatch(r"[A-Za-z]\.?", w)]
        if piece.count(",") == 1 and not (len(left.split()) >= 2 and len(given_words) >= 2):
            names.append(piece)
        else:
            names.extend(part.strip() for part in re.split(r",(?![^(]*\))", piece) if part.strip())
    return names[:20]


def extract_pdf(path: Path):
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    pages = len(reader.pages)
    info = reader.metadata or {}
    title = clean_meta_title(info.get("/Title")) or ""
    author = str(info.get("/Author") or "").strip()
    authors = split_authors(author)
    chunks, total = [], 0
    for i in range(min(pages, PDF_SCAN_PAGES)):
        try:
            txt = reader.pages[i].extract_text() or ""
        except Exception:
            txt = ""
        if txt.strip():
            chunks.append(txt)
            total += len(txt)
        if len(chunks) >= PDF_TEXT_PAGES or total >= TEXT_CHARS:
            break
    back = []
    for i in range(max(PDF_SCAN_PAGES, pages - BACK_PAGES), pages):
        try:
            back.append(reader.pages[i].extract_text() or "")
        except Exception:
            continue
    last_pages = []
    for i in range(max(0, pages - LAST_PAGES), pages):
        try:
            last_pages.append(page_range.edge(reader.pages[i].extract_text() or ""))
        except Exception:
            last_pages.append(page_range.edge(""))
    text = clean_document_text("\n\n".join(chunks))
    return {"title": title or None, "authors": authors[:20], "page_count": pages, "last_pages": last_pages, "imprint": imprint([*chunks, *back]), "text": text, "text_chars": len(text), "language": None, "year": None}


def extract_epub(path: Path):
    texts, parts = [], []
    with Epub(path) as book:
        def meta(name):
            return [mark.text.strip() for mark in book.find(name) if mark.text]
        titles = meta("title"); creators = meta("creator"); langs = meta("language"); dates = [mark.text.strip() for mark in book.find("date") if mark.text and "modification" not in mark.attrib.values()]
        packed = [f"{label}: {value}" for label, name in (("Publisher", "publisher"), ("Identifier", "identifier"), ("Date", "date")) for value in (dates if name == "date" else meta(name))]
        with contextlib.suppress(Unreadable):
            parts = [words for name in book.documents if (words := book.plain_text(name))]
    for t in parts[:EPUB_TEXT_PARTS]:
        texts.append(t)
        if sum(len(t) for t in texts) > 90000:
            break
    printed = "\n\n".join(part for part in (imprint(parts), "File package data, less reliable than a printed line:\n" + "\n".join(packed) if packed else "") if part)
    year = None
    for d in dates:
        m = re.search(r"(1[0-9]{3}|20[0-9]{2}|2100)", d)
        if m: year = int(m.group(1)); break
    text = clean_document_text("\n\n".join(texts))
    return {"title": titles[0] if titles else None, "authors": creators[:20], "page_count": None, "imprint": printed, "text": text, "text_chars": len(text), "language": langs[0] if langs else None, "year": year}


def extract_txt(path: Path):
    raw = path.read_bytes()[:400000]
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc); break
        except Exception:
            continue
    text = clean_document_text(text)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    title = clean_meta_title(lines[0][:200]) if lines else None
    return {"title": title, "authors": [], "page_count": None, "text": text[:200000], "text_chars": len(text), "language": None, "year": None}


def extract_fb2(path: Path):
    import xml.etree.ElementTree as ET
    data = path.read_bytes()[:2000000]
    root = ET.fromstring(data)
    ns = {"a": "http://www.gribuser.ru/xml/fictionbook/2.0"}
    def g(tag):
        el = root.find(f".//a:{tag}", ns)
        return el.text.strip() if el is not None and el.text else None
    authors = []
    for a in root.findall(".//a:title-info/a:author", ns):
        first = a.findtext("a:first-name", default="", namespaces=ns); last = a.findtext("a:last-name", default="", namespaces=ns)
        name = (first + " " + last).strip()
        if name: authors.append(name)
    body = clean_document_text(" ".join(t.strip() for t in root.itertext() if t and t.strip()))
    return {"title": g("book-title"), "authors": authors, "page_count": None, "text": body[:200000], "text_chars": len(body), "language": g("lang"), "year": g("date")}


def extract_converted(path: Path, ext: str):
    import ebook_convert
    program = ebook_convert.converter_path()
    if not program:
        raise ValueError("unsupported_format")
    with tempfile.TemporaryDirectory(prefix="babel-convert-", ignore_cleanup_errors=True) as folder:
        target = Path(folder) / "book.epub"
        environment = {**ocr_engine.bare_environment(), "CALIBRE_CONFIG_DIRECTORY": folder}
        try:
            subprocess.run([program, str(path), str(target)], env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=CONVERT_TIMEOUT - 20, check=True, creationflags=ocr_engine.hidden())
        except subprocess.SubprocessError:
            raise ValueError("no_text_layer" if ext == "djvu" else "extract_empty") from None
        return extract_epub(target)


def local_extract(path: Path, ext: str):
    if ext == "pdf": return extract_pdf(path)
    if ext == "epub": return extract_epub(path)
    if ext == "txt": return extract_txt(path)
    if ext == "fb2": return extract_fb2(path)
    if ext in CONVERTED: return extract_converted(path, ext)
    raise ValueError("unsupported_format")


def extract_isolated(path: Path, ext: str, timeout: float | None = None) -> dict:
    timeout = timeout or (CONVERT_TIMEOUT if ext in CONVERTED else EXTRACT_TIMEOUT)
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    if exe.name.lower() == "pythonw.exe" and console.is_file():
        exe = console
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        done = subprocess.run(
            [str(exe), str(Path(__file__).resolve()), "--extract", str(path), ext],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, cwd=str(server.ROOT), creationflags=flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("extract_timeout") from exc
    try:
        answer = json.loads(done.stdout.decode("utf-8"))
    except Exception:
        tail = done.stderr.decode("utf-8", "replace")[-400:]
        raise ValueError(INTERRUPTED) from RuntimeError(f"extractor exit {done.returncode}: {tail}")
    if answer.get("error"):
        raise ValueError(str(answer["error"]))
    return answer["result"]


def _extract_child(path: str, ext: str) -> int:
    try:
        answer = {"result": local_extract(Path(path), ext)}
    except ValueError as exc:
        answer = {"error": str(exc)}
    except (MemoryError, OSError):
        answer = {"error": INTERRUPTED}
    except Exception:
        answer = {"error": "extract_empty"}
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False, default=str).encode("utf-8"))
    sys.stdout.flush()
    return 0


class Pulse:
    held: set[int] = set()

    def __init__(self, job_id: int):
        self.job_id = job_id
        self.progress: int | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"pulse-{job_id}", daemon=True)

    def __enter__(self):
        self.held.add(self.job_id)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=PULSE_SECONDS * 2)
        self.held.discard(self.job_id)
        return False

    def _run(self):
        conn = server.db()
        try:
            while not self._stop.wait(PULSE_SECONDS):
                try:
                    now = server.now_iso()
                    lease = server.iso_after(seconds=int(os.environ.get("BABEL_WORKER_LEASE_SECONDS", "300")))
                    heartbeat(conn, "running", self.job_id)
                    conn.execute("UPDATE enrichment_jobs SET last_heartbeat_at=?, lease_expires_at=? WHERE id=? AND status='running'", (now, lease, self.job_id))
                    conn.commit()
                except Exception:
                    try: conn.rollback()
                    except Exception: pass
        finally:
            conn.close()


def reclaim_orphans(conn, silent_seconds: float = ORPHAN_SECONDS) -> int:
    now = server.now_iso()
    stale = server.iso_after(seconds=-silent_seconds)
    rows = conn.execute(
        "SELECT id,item_id,attempts,max_attempts FROM enrichment_jobs WHERE status='running' AND (last_heartbeat_at IS NULL OR last_heartbeat_at<?)",
        (stale,),
    ).fetchall()
    rows = [row for row in rows if row["id"] not in Pulse.held]
    for row in rows:
        if row["attempts"] < row["max_attempts"]:
            conn.execute("UPDATE enrichment_jobs SET status='queued', phase='extract', progress=0, worker_id=NULL, lease_expires_at=NULL, available_at=? WHERE id=? AND status='running'", (now, row["id"]))
            conn.execute("UPDATE items SET metadata_state='queued', updated_at=? WHERE id=?", (now, row["item_id"]))
        else:
            conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code='timeout', last_error_text='Details could not be fetched automatically. You can add them yourself.' WHERE id=? AND status='running'", (now, row["id"]))
            conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, row["item_id"]))
    if rows:
        conn.commit()
        print(f"reclaimed {len(rows)} orphaned job(s)", flush=True)
    return len(rows)


def _progress(conn, job_id: int, progress: int, phase: str = "extract"):
    conn.execute("UPDATE enrichment_jobs SET progress=?, phase=?, last_heartbeat_at=? WHERE id=? AND status='running'", (progress, phase, server.now_iso(), job_id))
    conn.commit()


def system_prompt() -> str:
    doc = (server.ROOT / "worker-system-prompt.md").read_text(encoding="utf-8")
    parts = re.split(r"\n-{3,}\n", doc)
    prompt = (parts[1] if len(parts) >= 3 else doc).strip()
    return prompt + "\n\nJSON Schema:\n" + json.dumps(SCHEMA, separators=(",", ":"))


def repair_model_output(result: dict, member_kind: str = "book") -> dict:
    props = SCHEMA["properties"]
    fixed: dict = {}
    for key, spec in props.items():
        value = result.get(key)
        types = spec.get("type")
        types = types if isinstance(types, list) else [types]
        if key == "confidence":
            continue
        if "array" in types:
            items = value if isinstance(value, list) else ([] if value in (None, "") else [value])
            limit = spec.get("items", {}).get("maxLength", 1000)
            fixed[key] = [str(v).strip()[:limit] for v in items if v not in (None, "") and str(v).strip()][: spec.get("maxItems", 50)]
        elif "integer" in types:
            try:
                fixed[key] = int(str(value).strip()[:4]) if value not in (None, "", 0) else None
            except ValueError:
                fixed[key] = None
        else:
            text = None if value in (None, "") else str(value).strip()
            if text and spec.get("maxLength"):
                text = text[: spec["maxLength"]]
            fixed[key] = text or None
    if fixed.get("year") is not None and not (1000 <= fixed["year"] <= 2100):
        fixed["year"] = None
    isbn = re.sub(r"[^0-9Xx]", "", fixed.get("isbn") or "")
    fixed["isbn"] = isbn.upper() if re.fullmatch(props["isbn"]["pattern"], isbn) else None
    issn = re.sub(r"[^0-9Xx]", "", fixed.get("issn") or "")
    fixed["issn"] = f"{issn[:4]}-{issn[4:]}" if len(issn) == 8 else None
    if fixed.get("doi"):
        fixed["doi"] = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", fixed["doi"], flags=re.I).lower()
    fixed["schema_version"] = props["schema_version"].get("const", "1.0")
    kind_guess_ok = fixed.get("detected_kind") in props["detected_kind"]["enum"]
    if not kind_guess_ok:
        fixed["detected_kind"] = member_kind if member_kind in props["detected_kind"]["enum"] else "book"
    raw = result.get("confidence") if isinstance(result.get("confidence"), dict) else {}
    def score(*names):
        found = [raw[n] for n in names if isinstance(raw.get(n), (int, float))]
        return max(0.0, min(1.0, float(max(found)))) if found else None
    conf_props = props["confidence"]["properties"]
    confidence = {
        "kind": score("kind", "detected_kind"), "title": score("title"), "authors": score("authors"),
        "language": score("language"), "year": score("year"),
        "identifiers": score("identifiers", "isbn", "issn", "doi"), "subjects": score("subjects", "keywords"),
    }
    required = props["confidence"].get("required", [])
    fixed["confidence"] = {k: (v if v is not None else 0.5) for k, v in confidence.items() if k in conf_props and (v is not None or k in required)}
    if not kind_guess_ok:
        fixed["confidence"]["kind"] = min(fixed["confidence"]["kind"], 0.4)
    fixed["warnings"] = metadata_quality.clean_warnings(fixed.get("warnings"))
    return metadata_quality.normalise_kind_fields(fixed, fixed["detected_kind"])


def llm_enabled(conn) -> bool:
    return bool(setting_bool := server.setting(conn, "llm_enabled", True)) and bool(os.environ.get("BABEL_LLM_API_KEY")) and not str(os.environ.get("BABEL_LLM_API_KEY", "")).startswith("<") and bool(os.environ.get("BABEL_LLM_BASE_URL")) and not str(os.environ.get("BABEL_LLM_BASE_URL", "")).startswith("<")


def build_local_suggestion(kind: str, extracted: dict, model_used: bool) -> dict:
    title = (extracted.get("title") or "").strip() or None
    authors = [a for a in (extracted.get("authors") or []) if a][:50]
    language = extracted.get("language") or None
    year = extracted.get("year")
    try:
        year = int(year) if year is not None and str(year).strip() else None
    except Exception:
        year = None
    if year is not None and not (1000 <= year <= 2100): year = None
    payload = {
        "schema_version": "1.0", "detected_kind": kind, "title": title[:1000] if title else None, "subtitle": None,
        "authors": authors, "language": str(language)[:64] if language else None, "year": year,
        "publisher": None, "isbn": None, "journal_name": None, "issn": None, "volume": None, "issue": None, "pages": None, "doi": None,
        "abstract": None, "description": None, "keywords": [], "subjects": [],
        "confidence": {
            "kind": 0.55, "title": 0.78 if title else 0.3, "authors": 0.72 if authors else 0.2, "language": 0.6 if language else 0.2,
            "year": 0.65 if year else 0.2, "identifiers": 0.1, "subjects": 0.1,
        },
        "warnings": ["local_metadata_only"],
    }
    return payload


def without_model(kind: str, extracted: dict) -> tuple[dict, dict[str, str]] | None:
    own = clean_document_text(extracted.get("imprint") or "")
    text = f"{extracted.get('text') or ''}\n{own}"
    try:
        article = scholarly_lookup.article_by_printed_doi(text[:FIRST_PAGES_CHARS])
        book = None if article else catalogue.book_by_printed_isbn(text, own)
    except Exception:
        return None
    found = article or book
    if not found:
        return None
    payload = build_local_suggestion("journal" if article else "book", extracted, False)
    payload.update({field: found[field] for field in payload if field not in ("confidence", "warnings") and found.get(field)})
    payload["confidence"].update({"kind": 0.9, "title": 0.95, "authors": 0.9, "year": 0.9 if payload["year"] else 0.2, "identifiers": 0.95})
    payload["warnings"] = ["model_declined_details_from_catalogue"]
    source = "crossref" if article else book["source"]
    return repair_model_output(payload, kind), {field: source for field in details.FIELDS if found.get(field)}


def call_model(conn, kind: str, filename: str, extracted: dict) -> dict:
    base = os.environ["BABEL_LLM_BASE_URL"].rstrip("/")
    key = os.environ["BABEL_LLM_API_KEY"]
    max_chars = int(os.environ.get("BABEL_LLM_MAX_INPUT_CHARS", "60000"))
    raw_text = extracted.get("text") or ""
    imprint_text = clean_document_text(extracted.get("imprint") or imprint(raw_text.split("\f")))
    full_text = clean_document_text(raw_text)
    text = truncate_document_text(full_text, max_chars)
    prompt = system_prompt()
    prompt += "\n\nReturn one JSON object with exactly these keys: " + ", ".join(SCHEMA["properties"].keys()) + ". All are required; use null or [] when unknown.\n"
    user = json.dumps({"member_selected_kind": kind, "filename_hint": filename, "local_candidates": {"title": extracted.get("title"), "authors": extracted.get("authors") or [], "language": extracted.get("language"), "year": extracted.get("year"), "page_count": extracted.get("page_count")}, "imprint_text": "<<<UNTRUSTED_DOCUMENT_TEXT>>>\n" + imprint_text + "\n<<<END_UNTRUSTED_DOCUMENT_TEXT>>>", "document_text": "<<<UNTRUSTED_DOCUMENT_TEXT>>>\n" + text + "\n<<<END_UNTRUSTED_DOCUMENT_TEXT>>>"}, ensure_ascii=False)
    payload = {
        "model": MODEL_LABEL,
        "temperature": float(os.environ.get("BABEL_LLM_TEMPERATURE", "0.1")),
        "max_tokens": int(os.environ.get("BABEL_LLM_MAX_OUTPUT_TOKENS", "4096")),
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
    }
    timeout = float(os.environ.get("BABEL_LLM_TIMEOUT_SECONDS", "90"))
    resp = None
    for attempt, pause in enumerate((0, 3, 8)):
        if pause:
            time.sleep(pause)
        try:
            with httpx.Client(timeout=httpx.Timeout(timeout, connect=15)) as client:
                resp = client.post(base + "/chat/completions", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=payload)
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == 2: raise
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == 2: break
            continue
        break
    if resp.status_code == 429: raise RuntimeError("llm_rate_limited")
    if resp.status_code in (401, 403): raise RuntimeError("llm_auth")
    if resp.status_code >= 500: raise RuntimeError("llm_unavailable")
    if resp.status_code >= 400: raise RuntimeError("content_filtered" if REFUSED in resp.text.lower() else "llm_unavailable")
    data = resp.json()
    if data["choices"][0].get("finish_reason") == "content_filter":
        raise RuntimeError("content_filtered")
    content = (data["choices"][0]["message"].get("content") or "").strip()
    if not content:
        raise RuntimeError("model_output_invalid")
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    result = repair_model_output(json.loads(content), kind)
    for k in ("title","subtitle","language","publisher","isbn","journal_name","issn","volume","issue","pages","doi","abstract","description"):
        if result.get(k) == "": result[k] = None
    if result.get("year") in ("", 0): result["year"] = None
    cut = result.get("pages") if page_range.is_cut_short(result.get("pages"), extracted.get("page_count"), full_text) else None
    if cut:
        result["pages"] = None
    result = scholarly_lookup.enrich_with_crossref(result, result.get("detected_kind") or kind, extracted)
    if cut and not result.get("pages"):
        result["pages"] = page_range.from_last_page(page_range.ends(cut)[0], extracted["page_count"], extracted.get("last_pages") or [])
    jsonschema.validate(result, SCHEMA)
    return result


def title_from_filename(name: str) -> str:
    base = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name or "")
    base = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]\s*$", "", base)
    base = re.sub(r"(?i)\b(z-?lib(rary)?(\.org)?|libgen(\.\w+)?|anna'?s archive|ebook|retail)\b", " ", base)
    for separator in (" - ", " – ", " — "):
        if separator not in base:
            continue
        left, right = base.split(separator, 1)
        if filename_looks_like_author(left):
            base = right
            break
    if " " not in base.strip():
        base = re.sub(r"[-_]+", " ", base)
    base = re.sub(r"_+", " ", base)
    base = re.sub(r"\s{2,}", ": ", base.strip(), count=1)
    base = re.sub(r"\s+", " ", base).strip(" -_.:")
    return plain_title.plain(base)[0] or server.title_from_filename(name)


def filename_looks_like_author(value: str) -> bool:
    from reading_room import looks_like_author_prefix
    return looks_like_author_prefix(value)


def authors_from_filename(name: str) -> list[str]:
    base = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name or "")
    base = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]\s*$", "", base)
    base = re.sub(r"(?i)\b(z-?lib(rary)?(\.org)?|libgen(\.\w+)?|anna'?s archive|ebook|retail)\b", " ", base)
    for separator in (" - ", " – ", " — "):
        if separator not in base:
            continue
        left, right = base.split(separator, 1)
        if right.strip() and filename_looks_like_author(left):
            from reading_room import parse_people
            styled = [chicago_style.style_author(a) for a in parse_people(left)]
            return [a for a in styled if a][:20]
    return []


def retry_later(conn, job, item_id: str) -> bool:
    attempt = job["attempts"] + 1
    if attempt >= job["max_attempts"]:
        return False
    now = server.now_iso()
    wait = RETRY_SECONDS[min(attempt - 1, len(RETRY_SECONDS) - 1)]
    conn.execute("UPDATE enrichment_jobs SET status='queued', phase='extract', progress=0, worker_id=NULL, lease_expires_at=NULL, available_at=? WHERE id=? AND status='running'", (server.iso_after(seconds=wait), job["id"]))
    conn.execute("UPDATE items SET metadata_state='queued', updated_at=? WHERE id=?", (now, item_id))
    conn.commit()
    return True


def asked_model(conn, kind: str, filename: str, extracted: dict) -> dict:
    try:
        return call_model(conn, kind, filename, extracted)
    except RuntimeError as refusal:
        first = (extracted.get("text") or "")[:FIRST_WORDS_CHARS]
        if str(refusal) != "content_filtered" or first == extracted.get("text"):
            raise
        return call_model(conn, kind, filename, {**extracted, "text": first})


def wants_pictures(conn, item_id: str, extension: str, extracted: dict, payload: dict) -> bool:
    if not OCR or extension != "pdf" or ocr_queue.entry(conn, item_id):
        return False
    is_illegible = any(ILLEGIBLE.search(code) for code in metadata_quality.clean_warnings(payload.get("warnings")))
    has_no_imprint = payload.get("detected_kind") == "book" and not (extracted.get("imprint") or "").strip() and not (payload.get("year") and payload.get("publisher"))
    return is_illegible or has_no_imprint


def with_pictures(extracted: dict, read: str, is_unread: bool) -> dict:
    pages, printed = clean_document_text(read), imprint(read.split("\f"))
    if is_unread:
        return {**extracted, "imprint": printed, "text": pages} if len(read) > len(extracted["text"]) else extracted
    return {**extracted, "imprint": printed or extracted.get("imprint"), "text": f"{pages}\n\n{extracted['text']}"}


def finish_job(conn, item_id: str, job_id: int, payload: dict, source: str, model: str | None, status: str, page_count=None, sources: dict | None = None, is_sure: bool = True):
    payload = chicago_style.apply(payload)
    payload = metadata_quality.normalise_kind_fields(payload, payload.get("detected_kind") or "book")
    conf = payload.get("confidence") or {}
    now = server.now_iso()
    conn.execute("INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET job_id=excluded.job_id,payload=excluded.payload,confidence=excluded.confidence,source=excluded.source,model=excluded.model,prompt_version=excluded.prompt_version,generated_at=excluded.generated_at,accepted_at=NULL", (item_id, job_id, json.dumps(payload, ensure_ascii=False), json.dumps(conf), source, model, PROMPT_VERSION, now))
    state = "ready" if status == "succeeded" else ("review" if status == "needs_review" else "failed")
    conn.execute("UPDATE enrichment_jobs SET status=?, progress=100, phase='extract', finished_at=?, last_heartbeat_at=?, last_error_code=NULL, last_error_text=NULL, model=?, prompt_version=? WHERE id=?", (status, now, now, model, PROMPT_VERSION, job_id))
    conn.execute("UPDATE items SET metadata_state=?, updated_at=? WHERE id=?", (state, now, item_id))
    if status == "succeeded" and is_sure:
        details.use(conn, item_id, payload, sources or {})
    ocr_queue.clear(conn, item_id)
    if page_count is not None:
        conn.execute("UPDATE item_files SET page_count=? WHERE item_id=?", (page_count, item_id))


def process_job(conn, job):
    job_id, item_id = job["id"], job["item_id"]
    try:
        item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        f = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item_id,)).fetchone()
        if not item or not f:
            raise ValueError("file_missing")
        path = Path(server._long_path(server.resolve_storage_path(f["storage_key"])))
        if not path.is_file(): raise ValueError("file_missing")
        heartbeat(conn, "running", job_id); conn.commit()
        with Pulse(job_id):
            _run_job(conn, job, item, f, path)
    except Exception as problem:
        sys.stderr.write(traceback.format_exc())
        code = "file_missing" if str(problem) == "file_missing" else "timeout"
        try:
            now = server.now_iso()
            conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code=?, last_error_text='Details could not be fetched automatically.' WHERE id=?", (now, code, job_id))
            ocr_queue.clear(conn, item_id)
            conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, item_id)); conn.commit()
        except Exception:
            pass


def _run_job(conn, job, item, f, path: Path):
    job_id, item_id = job["id"], job["item_id"]
    _progress(conn, job_id, 15)
    warnings: list[str] = []
    try:
        extracted = extract_isolated(path, f["extension"])
    except TimeoutError:
        extracted = {"title": None, "authors": [], "page_count": None, "text": "", "text_chars": 0, "language": None, "year": None}
        warnings.append("extract_timeout")
    except ValueError as e:
        code = str(e)
        if code == INTERRUPTED and retry_later(conn, job, item_id):
            return
        if code not in ("unsupported_format", "no_text_layer", "extract_empty"):
            code = "extract_empty"
        scan = ocr_queue.entry(conn, item_id)
        unread = not scan or scan["status"] in ("queued", "running") or scan["text"].strip()
        extracted = dict(UNOPENED) if OCR and f["extension"] == "pdf" and code == "extract_empty" and unread else None
    if extracted is None:
        ocr_queue.clear(conn, item_id)
        now = server.now_iso()
        conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code=?, last_error_text=? WHERE id=?", (now, code, {"no_text_layer": "This file has no readable text. You can add details manually.", "unsupported_format": "This file type could not be read automatically."}.get(code, "This file has no readable text."), job_id))
        conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, item_id)); conn.commit(); return
    scan = ocr_queue.entry(conn, item_id)
    is_unread = ocr_queue.needs_reading(f["extension"], extracted, PDF_SCAN_PAGES)
    if not warnings and (scan or is_unread):
        if OCR and (not scan or scan["status"] in ("queued", "running")):
            ocr_queue.park(conn, job_id, item_id)
            return
        if scan and scan["text"].strip():
            extracted = with_pictures(extracted, scan["text"], is_unread)
            warnings.append("text_from_scan")
        elif scan and scan["status"] == "failed":
            warnings.append("scan_not_read")
    if extracted.get("unopened"):
        extracted = {**extracted, "page_count": None}
    text = (extracted.get("text") or "").strip()
    if len(text) < 20 and "extract_timeout" not in warnings:
        warnings.append("no_extractable_text")
    _progress(conn, job_id, 45)
    payload = None; source = "local"; model = None; status = "needs_review"; sources = {}
    if llm_enabled(conn) and len(text) >= 20:
        _progress(conn, job_id, 60, "enrich")
        try:
            payload = asked_model(conn, item["kind"], f["original_filename"], extracted); source = "model"; model = MODEL_LABEL
        except httpx.TimeoutException:
            payload = None; status = "needs_review"; warnings.append("llm_timeout")
        except RuntimeError as e:
            code = str(e)
            payload = None; status = "needs_review"
            warnings.append(code if code in ("llm_rate_limited", "llm_unavailable", "llm_auth", "model_output_invalid", "content_filtered") else "model_output_invalid")
        except Exception:
            payload = None; status = "needs_review"
            warnings.append("model_output_invalid")
    if payload is None:
        if warnings and warnings[-1] in PASSING_TROUBLE and retry_later(conn, job, item_id):
            return
        if "content_filtered" in warnings and (found := without_model(item["kind"], {**extracted, "text": text})):
            payload, sources = found
    if payload is None:
        payload = build_local_suggestion(item["kind"], extracted, False)
        if not payload.get("title"):
            payload["title"] = title_from_filename(f["original_filename"])
            payload["confidence"]["title"] = 0.35
        if not payload.get("authors"):
            inferred = authors_from_filename(f["original_filename"])
            if inferred:
                payload["authors"] = inferred
                payload["confidence"]["authors"] = 0.45
                warnings.append("authors_inferred_from_filename")
        status = "needs_review"
        listed = details.of_an_unread_file(item, f["original_filename"]) if UNREAD & set(warnings) else None
        if listed:
            payload, sources = catalogue.complete(listed, filename=f["original_filename"]) if item["kind"] == "book" else (listed, {})
            status = "succeeded"
    if warnings:
        payload["warnings"] = metadata_quality.clean_warnings([*(payload.get("warnings") or []), *warnings])
    is_sure = True
    if status != "succeeded" and (source == "model" or sources):
        kind, found = details.right_kind(item, f["extension"], payload, extracted), payload.get("detected_kind")
        payload = {**payload, "detected_kind": kind, "warnings": [code for code in metadata_quality.clean_warnings(payload.get("warnings")) if code != "kind_conflict"]}
        if kind == "journal" and found != kind:
            payload = scholarly_lookup.enrich_with_crossref(payload, kind, extracted)
        if kind == "book":
            _progress(conn, job_id, 85, "enrich")
            on_paper = clean_document_text(extracted.get("imprint") or "")
            payload = catalogue.check_against_book(payload, f"{on_paper}\n{text}", on_paper)
            try:
                payload, more = catalogue.complete(payload, last_try=job["attempts"] + 1 >= job["max_attempts"], filename=f["original_filename"])
                if "authors" in more and not catalogue.are_named(payload["authors"], f"{on_paper}\n{text}\n{f['original_filename'].replace('_', ' ')}"):
                    payload, more = {**payload, "authors": []}, {field: source for field, source in more.items() if field != "authors"}
                sources = {**sources, **more}
            except catalogue.Unreachable:
                if retry_later(conn, job, item_id):
                    return
            if not (payload.get("isbn") or payload.get("publisher")) and (extracted.get("page_count") or 0) <= MOST_PAGES_OF_AN_ARTICLE and details.is_of_the_file(item, payload):
                try:
                    article = scholarly_lookup.article_with_the_pages(payload, extracted)
                except catalogue.Unreachable:
                    article = None
                    if retry_later(conn, job, item_id):
                        return
                if article:
                    kind, payload = "journal", article
        if scholarly_lookup.AWAY in payload["warnings"] and not (payload.get("year") and payload.get("journal_name")) and retry_later(conn, job, item_id):
            return
        if wants_pictures(conn, item_id, f["extension"], extracted, payload):
            ocr_queue.park(conn, job_id, item_id)
            return
        status = metadata_quality.job_status(payload, "model")
        if status == "needs_review" and not details.is_placeholder(item["title"], f["original_filename"]):
            status, is_sure = "succeeded", False
        if kind != item["kind"] and status == "succeeded" and is_sure:
            conn.execute("UPDATE items SET kind=? WHERE id=? AND kind=?", (kind, item_id, item["kind"]))
    finish_job(conn, item_id, job_id, payload, source, model, status, extracted.get("page_count"), sources, is_sure)
    conn.commit()


def claim_job(conn):
    now = server.now_iso()
    can_begin = f"AND NOT {format_lane.WAITS_FOR_A_FORM} " if format_lane.is_on() else ""
    can_begin += f"AND NOT {box_lane.WAITS_FOR_ITS_BOOKS} " if box_lane.is_on() else ""
    row = conn.execute(
        f"{server.LAST_SERVED} SELECT j.*, f.sha256 FROM enrichment_jobs j JOIN items i ON i.id=j.item_id LEFT JOIN item_files f ON f.item_id=i.id LEFT JOIN served ON served.owner_id=i.owner_id "
        f"WHERE j.status='queued' AND j.available_at<=? {can_begin}ORDER BY {traffic.WANTED_FIRST.format('f.sha256')}, served.at, j.available_at, j.id LIMIT 1", (now,)).fetchone()
    if not row or not traffic.may_begin(traffic.rank_of(conn, row["sha256"])):
        return None
    lease = server.iso_after(seconds=int(os.environ.get("BABEL_WORKER_LEASE_SECONDS", "300")))
    cur = conn.execute("UPDATE enrichment_jobs SET status='running', phase='extract', progress=5, attempts=attempts+1, worker_id=?, started_at=COALESCE(started_at,?), last_heartbeat_at=?, lease_expires_at=? WHERE id=? AND status='queued'", (WORKER_ID, now, now, lease, row["id"]))
    if cur.rowcount != 1:
        conn.rollback()
        return None
    conn.execute("UPDATE items SET metadata_state='enriching', updated_at=? WHERE id=?", (now, row["item_id"]))
    conn.commit()
    return row


def lanes_wanted(conn) -> int:
    return max(1, min(MOST_LANES, int(server.setting(conn, "worker_concurrency", 1) or 1)))


@traffic.one_piece
def take_one(conn) -> bool:
    row = claim_job(conn)
    if row:
        process_job(conn, row)
    return row is not None


def extra_lane(number: int) -> None:
    conn = server.db()
    while True:
        try:
            if number < lanes_wanted(conn) and take_one(conn):
                continue
        except Exception:
            sys.stderr.write(traceback.format_exc())
            conn.rollback()
        time.sleep(2.0)


def main():
    global OCR
    if len(sys.argv) >= 4 and sys.argv[1] == "--extract":
        sys.exit(_extract_child(sys.argv[2], sys.argv[3]))
    from logsetup import setup as setup_logs
    setup_logs("worker")
    server.load_env_file()
    paper_index.start()
    lock = server.claim_service("worker")
    server.init_db()
    conn = server.db()
    print(f"{VERSION} {WORKER_ID} polling {server.DB_PATH}", flush=True)
    reclaim_orphans(conn, silent_seconds=0)
    OCR = ocr_queue.is_on(conn)
    lanes = {}
    if OCR:
        background = reading_room_scans.Pass(extract_isolated, call_model, llm_enabled, PDF_SCAN_PAGES)
        lanes = {"scan reading": lambda: ocr_queue.make_lane(full_text.Reading(cover_search.Words(remarkable.Scans(background)))), "Reading Room sorting": lambda: reading_room_scans.Sorter(background)}
    if original_pages.is_on():
        lanes["original pages"] = pages_lane.make_lane
    if format_lane.is_on():
        lanes["formats"] = format_lane.make_lane
    if box_lane.is_on():
        lanes["sets"] = box_lane.make_lane
    if cut_lane.is_on():
        lanes["page cutting"] = cut_lane.make_lane
    if full_text.is_on():
        lanes["full text"] = full_text.make_lane
    if remarkable.is_on():
        lanes["reMarkable"] = remarkable.make_lane
    if jackets.is_on():
        lanes["jackets"] = lambda: jackets.Lane(server)
    if covers.is_on():
        lanes["covers"] = cover_lane.make_lane
    if cover_search.is_on():
        lanes["cover search"] = cover_search.make_lane
    if excerpts.is_on():
        lanes["excerpts"] = excerpts.make_lane
    if intake.is_on():
        lanes["intake"] = intake.make_lane
    if book_pages_lane.is_on():
        lanes["book pages"] = book_pages_lane.make_lane
    if doors_lane.is_on():
        lanes["doors"] = doors_lane.make_lane
    if growth_lane.is_on():
        lanes["growth"] = growth_lane.make_lane
    if repository_lane.is_on():
        lanes["repositories"] = repository_lane.Lane
    print("the control of the work is " + traffic.start(server.db, server.DATA_DIR), flush=True)
    if lanes:
        Watchdog(lanes).start()
    print("scan reading is " + ("on" if OCR else "off"), flush=True)
    print("page cutting is " + ("on" if "page cutting" in lanes else "off"), flush=True)
    print("full text is " + ("on" if "full text" in lanes else "off"), flush=True)
    print("reMarkable is " + ("on" if "reMarkable" in lanes else "off"), flush=True)
    print("the search for covers is " + ("on" if "cover search" in lanes else "off"), flush=True)
    print("the search for excerpts is " + ("on" if "excerpts" in lanes else "off"), flush=True)
    print("covers are " + ("on" if "covers" in lanes else "off"), flush=True)
    print("the design of jackets is " + (f"on, with {jackets.model()}" if "jackets" in lanes else "off"), flush=True)
    print("original pages are " + ("on" if original_pages.is_on() else "off"), flush=True)
    print("the search in the pages of books is " + ("on" if "book pages" in lanes else "off"), flush=True)
    print("the search for the works that books mention is " + ("on" if "doors" in lanes else "off"), flush=True)
    print("the search for books to suggest is " + ("on" if "growth" in lanes else "off"), flush=True)
    print("the backup of the repositories is " + ("on" if "repositories" in lanes else "off"), flush=True)
    for number in range(1, MOST_LANES):
        threading.Thread(target=extra_lane, args=(number,), name=f"lane-{number}", daemon=True).start()
    last_reclaim = 0.0
    while True:
        try:
            heartbeat(conn, "idle", None); conn.commit()
            if time.monotonic() - last_reclaim >= 30:
                last_reclaim = time.monotonic()
                reclaim_orphans(conn)
            if not take_one(conn):
                time.sleep(1.0)
        except KeyboardInterrupt:
            try:
                heartbeat(conn, "offline", None); conn.commit()
            except Exception:
                pass
            break
        except Exception:
            sys.stderr.write(traceback.format_exc())
            try: conn.rollback()
            except Exception: pass
            time.sleep(1.0)


if __name__ == "__main__":
    main()
