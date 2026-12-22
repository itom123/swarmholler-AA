"""The Library of Babel - local enrichment worker.

Polls the new user/library SQLite store, extracts metadata locally with open-source libraries,
optionally calls a DeepSeek v4.1 compatible endpoint using operator-supplied env settings, validates
the result against enrichment.schema.json and writes editable suggestions. It never publishes and
never generates cover images (operator decision #11: no OCR, no cover images).
"""
from __future__ import annotations

import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
import zipfile
from pathlib import Path

import httpx
import jsonschema

import chicago_style
import server

server.load_env_file()
VERSION = "babel-worker 0.3.1"
WORKER_ID = f"worker-{uuid.uuid4().hex[:10]}"
MODEL_LABEL = os.environ.get("BABEL_LLM_MODEL", "deepseek-flash")
SCHEMA = json.loads((server.ROOT / "enrichment.schema.json").read_text(encoding="utf-8"))
PROMPT_VERSION = "metadata-v2"
# The server shows the worker offline after 35 s without a heartbeat; pulse well inside that.
PULSE_SECONDS = 5.0
# A running job whose heartbeat is older than this belongs to a worker that stopped (restart, crash).
ORPHAN_SECONDS = 90
# Reading a file runs in a child process with this limit, so a hostile or broken file cannot hang
# or crash the worker itself.
EXTRACT_TIMEOUT = float(os.environ.get("BABEL_WORKER_EXTRACT_TIMEOUT", "90"))
# Catalogue data lives in the front matter (title page, copyright page, contents, opening text).
PDF_SCAN_PAGES = 30
PDF_TEXT_PAGES = 15
TEXT_CHARS = 60000


def heartbeat(conn, state: str, job_id=None):
    conn.execute(
        "INSERT INTO worker_heartbeats(worker_id,version,model_label,last_seen,state,current_job_id,updated_at) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(worker_id) DO UPDATE SET version=excluded.version, model_label=excluded.model_label, last_seen=excluded.last_seen, state=excluded.state, current_job_id=excluded.current_job_id, updated_at=excluded.updated_at",
        (WORKER_ID, VERSION, MODEL_LABEL, server.now_iso(), state, job_id, server.now_iso()),
    )


_JUNK_TITLE = re.compile(r"(?i)^(microsoft (word|powerpoint)|untitled|document|scan(ned)?|img|image|adobe|acrobat|pdf|title|book|ebook|unknown|none|null)(\b|\d|_)|^\d+$|\.(docx?|pdf|odt|rtf|txt|indd|tex)$")


def clean_meta_title(title) -> str | None:
    """Embedded document titles are often software leftovers ("Microsoft Word - draft.docx")."""
    value = re.sub(r"\s+", " ", str(title or "")).strip()
    if len(value) < 3 or _JUNK_TITLE.search(value):
        return None
    return value


def split_authors(value) -> list[str]:
    """Split an embedded author field into people. "Wells, H. G." is one inverted name (styled later);
    "Ann Lee, Bo Ma" or "Lee; Ma" or "Ann Lee and Bo Ma" are several."""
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
            names.append(piece)  # "Wells, H. G." / "Le Guin, Ursula K.": one inverted name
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
    # Only the front matter is read. Extracting every page made a 792-page book take 80 s; the
    # catalogue facts are on the first pages and the rest only cost time.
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
    text = "\n\n".join(chunks)
    return {"title": title or None, "authors": authors[:20], "page_count": pages, "text": text, "text_chars": total, "language": None, "year": None}


def extract_epub(path: Path):
    from ebooklib import epub
    from bs4 import BeautifulSoup
    book = epub.read_epub(str(path), options={"ignore_ncx": True})
    def meta(name):
        try:
            vals = book.get_metadata("DC", name)
            return [str(v[0]).strip() for v in vals if v and v[0]]
        except Exception:
            return []
    titles = meta("title"); creators = meta("creator"); langs = meta("language"); dates = meta("date")
    texts = []
    for item in list(book.get_items())[:25]:
        if item.get_type() == 9 or str(item.file_name).lower().endswith((".html", ".xhtml", ".htm")):
            try:
                soup = BeautifulSoup(item.get_content(), "html.parser")
                t = soup.get_text("\n", strip=True)
                if t: texts.append(t)
            except Exception:
                pass
        if sum(len(t) for t in texts) > 90000:
            break
    year = None
    for d in dates:
        m = re.search(r"(1[0-9]{3}|20[0-9]{2}|2100)", d)
        if m: year = int(m.group(1)); break
    text = "\n\n".join(texts)
    return {"title": titles[0] if titles else None, "authors": creators[:20], "page_count": None, "text": text, "text_chars": len(text), "language": langs[0] if langs else None, "year": year}


def extract_txt(path: Path):
    raw = path.read_bytes()[:400000]
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc); break
        except Exception:
            continue
    text = text or ""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return {"title": lines[0][:200] if lines else None, "authors": [], "page_count": None, "text": text[:200000], "text_chars": len(text), "language": None, "year": None}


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
    body = " ".join(t.strip() for t in root.itertext() if t and t.strip())
    return {"title": g("book-title"), "authors": authors, "page_count": None, "text": body[:200000], "text_chars": len(body), "language": g("lang"), "year": g("date")}


def local_extract(path: Path, ext: str):
    if ext == "pdf": return extract_pdf(path)
    if ext == "epub": return extract_epub(path)
    if ext == "txt": return extract_txt(path)
    if ext == "fb2": return extract_fb2(path)
    if ext in ("mobi", "azw3"): raise ValueError("unsupported_format")
    if ext == "djvu": raise ValueError("no_text_layer")
    raise ValueError("unsupported_format")


def extract_isolated(path: Path, ext: str, timeout: float = EXTRACT_TIMEOUT) -> dict:
    """Run local_extract in a child process with a time limit.

    Returns the extracted dict; raises ValueError(code) for an unreadable file and
    TimeoutError when reading takes longer than `timeout` (the child is killed).
    """
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")  # pythonw has no stdout; the child needs one for its answer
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
        raise ValueError("extract_empty") from RuntimeError(f"extractor exit {done.returncode}: {tail}")
    if answer.get("error"):
        raise ValueError(str(answer["error"]))
    return answer["result"]


def _extract_child(path: str, ext: str) -> int:
    """`worker.py --extract PATH EXT`: print {"result": ...} or {"error": code} as JSON."""
    try:
        answer = {"result": local_extract(Path(path), ext)}
    except ValueError as exc:
        answer = {"error": str(exc)}
    except Exception:
        answer = {"error": "extract_empty"}
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False, default=str).encode("utf-8"))
    sys.stdout.flush()
    return 0


class Pulse:
    """Keeps a running job visibly alive: worker heartbeat plus job lease every PULSE_SECONDS.

    Uses its own database connection on a daemon thread, so slow file reading or a long model
    call never makes the worker look offline, and the lease shows the job is still owned.
    """

    def __init__(self, job_id: int):
        self.job_id = job_id
        self.progress: int | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"pulse-{job_id}", daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=PULSE_SECONDS * 2)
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


def reclaim_orphans(conn) -> int:
    """Requeue (or, after max attempts, fail) running jobs whose worker stopped heart-beating."""
    now = server.now_iso()
    stale = server.iso_after(seconds=-ORPHAN_SECONDS)
    # A live job's Pulse refreshes last_heartbeat_at every few seconds, so a stale one means its
    # worker stopped (restart, crash, power loss) and the job would otherwise stay "running" forever.
    rows = conn.execute(
        "SELECT id,item_id,attempts,max_attempts FROM enrichment_jobs WHERE status='running' AND (worker_id IS NULL OR worker_id<>?) "
        "AND (last_heartbeat_at IS NULL OR last_heartbeat_at<?)",
        (WORKER_ID, stale),
    ).fetchall()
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
    """The system message: the prompt section of worker-system-prompt.md (between the first two
    '---' rules), without the template and example that follow it."""
    doc = (server.ROOT / "worker-system-prompt.md").read_text(encoding="utf-8")
    parts = re.split(r"\n-{3,}\n", doc)
    prompt = (parts[1] if len(parts) >= 3 else doc).strip()
    # The prompt promises the schema "below"; send it, or the model guesses shapes (it returned
    # per-field confidence keys, the answer failed validation and only the file name was used).
    return prompt + "\n\nJSON Schema:\n" + json.dumps(SCHEMA, separators=(",", ":"))


def repair_model_output(result: dict, member_kind: str = "book") -> dict:
    """Fix the small, safe shape slips a model makes so one stray key does not throw away an
    otherwise good answer: missing/extra keys, confidence keyed per field, empty strings,
    hyphenated ISBNs, over-long lists. Content is never invented; doubtful values become null."""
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
    return fixed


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


def call_model(conn, kind: str, filename: str, extracted: dict) -> dict:
    base = os.environ["BABEL_LLM_BASE_URL"].rstrip("/")
    key = os.environ["BABEL_LLM_API_KEY"]
    max_chars = int(os.environ.get("BABEL_LLM_MAX_INPUT_CHARS", "30000"))
    text = (extracted.get("text") or "")[:max_chars]
    prompt = system_prompt()
    # Append the final contract requirements compactly.
    prompt += "\n\nReturn one JSON object with exactly these keys: " + ", ".join(SCHEMA["properties"].keys()) + ". All are required; use null or [] when unknown.\n"
    user = json.dumps({"member_selected_kind": kind, "filename_hint": filename, "local_candidates": {"title": extracted.get("title"), "authors": extracted.get("authors") or [], "page_count": extracted.get("page_count")}, "document_text": "<<<UNTRUSTED_DOCUMENT_TEXT>>>\n" + text + "\n<<<END_UNTRUSTED_DOCUMENT_TEXT>>>"}, ensure_ascii=False)
    payload = {
        "model": MODEL_LABEL,
        "temperature": float(os.environ.get("BABEL_LLM_TEMPERATURE", "0.1")),
        "max_tokens": int(os.environ.get("BABEL_LLM_MAX_OUTPUT_TOKENS", "4096")),
        "response_format": {"type": "json_object"},
        # DeepSeek V4.1 Flash enables thinking by default. Catalogue extraction needs strict,
        # bounded JSON rather than a long chain of thought, so ask for non-thinking mode.
        "thinking": {"type": "disabled"},
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
    }
    timeout = float(os.environ.get("BABEL_LLM_TIMEOUT_SECONDS", "90"))
    # Transient provider trouble (timeout, dropped connection, 429, 5xx) is retried twice with a
    # short backoff instead of dropping straight to filename-only suggestions.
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
    if resp.status_code >= 400: raise RuntimeError("llm_unavailable")
    data = resp.json()
    content = (data["choices"][0]["message"].get("content") or "").strip()
    if not content:
        raise RuntimeError("model_output_invalid")
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    result = repair_model_output(json.loads(content), kind)
    # Normalise optional identifiers that the schema sometimes demands as null rather than "".
    for k in ("title","subtitle","language","publisher","isbn","journal_name","issn","volume","issue","pages","doi","abstract","description"):
        if result.get(k) == "": result[k] = None
    if result.get("year") in ("", 0): result["year"] = None
    jsonschema.validate(result, SCHEMA)
    return result


def title_from_filename(name: str) -> str:
    """A readable title guess from a file name: drop the extension, download-site tags and a
    trailing "(Author, Name ...)" / "[...]" block. Chicago capitalization is applied later."""
    base = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name or "")
    base = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]\s*$", "", base)
    base = re.sub(r"(?i)\b(z-?lib(rary)?(\.org)?|libgen(\.\w+)?|anna'?s archive|ebook|retail)\b", " ", base)
    if " " not in base.strip():
        base = re.sub(r"[-_]+", " ", base)  # a slug: "edward-said-representations" -> words
    base = re.sub(r"_+", " ", base)
    base = re.sub(r"\s{2,}", ": ", base.strip(), count=1)  # a double space usually separates the subtitle
    base = re.sub(r"\s+", " ", base).strip(" -_.:")
    return base or server.title_from_filename(name)


def finish_job(conn, item_id: str, job_id: int, payload: dict, source: str, model: str | None, status: str, page_count=None):
    # Every suggestion, from the model or local, leaves in one Chicago-style form (CMOS 18).
    payload = chicago_style.apply(payload)
    conf = payload.get("confidence") or {}
    now = server.now_iso()
    conn.execute("INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET job_id=excluded.job_id,payload=excluded.payload,confidence=excluded.confidence,source=excluded.source,model=excluded.model,prompt_version=excluded.prompt_version,generated_at=excluded.generated_at,accepted_at=NULL", (item_id, job_id, json.dumps(payload, ensure_ascii=False), json.dumps(conf), source, model, PROMPT_VERSION, now))
    state = "ready" if status == "succeeded" else ("review" if status == "needs_review" else "failed")
    conn.execute("UPDATE enrichment_jobs SET status=?, progress=100, phase='extract', finished_at=?, last_heartbeat_at=?, last_error_code=NULL, last_error_text=NULL, model=?, prompt_version=? WHERE id=?", (status, now, now, model, PROMPT_VERSION, job_id))
    conn.execute("UPDATE items SET metadata_state=?, updated_at=? WHERE id=?", (state, now, item_id))
    if page_count is not None:
        conn.execute("UPDATE item_files SET page_count=? WHERE item_id=?", (page_count, item_id))


def process_job(conn, job):
    job_id, item_id = job["id"], job["item_id"]
    try:
        item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        f = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item_id,)).fetchone()
        if not item or not f:
            raise ValueError("file_missing")
        path = (server.VAULT / f["storage_key"]).resolve()
        if not path.is_file(): raise ValueError("file_missing")
        heartbeat(conn, "running", job_id); conn.commit()
        with Pulse(job_id):
            _run_job(conn, job, item, f, path)
    except Exception:
        sys.stderr.write(traceback.format_exc())
        try:
            now = server.now_iso()
            conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code='timeout', last_error_text='Details could not be fetched automatically.' WHERE id=?", (now, job_id))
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
        # The file took too long to read: keep the upload, suggest from the file name, let the member edit.
        extracted = {"title": None, "authors": [], "page_count": None, "text": "", "text_chars": 0, "language": None, "year": None}
        warnings.append("extract_timeout")
    except ValueError as e:
        code = str(e)
        if code not in ("unsupported_format", "no_text_layer", "extract_empty"):
            code = "extract_empty"
        now = server.now_iso()
        conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code=?, last_error_text=? WHERE id=?", (now, code, {"no_text_layer": "This file has no readable text. You can add details manually.", "unsupported_format": "This file type could not be read automatically."}.get(code, "This file has no readable text."), job_id))
        conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, item_id)); conn.commit(); return
    text = (extracted.get("text") or "").strip()
    if len(text) < 20 and not warnings:
        warnings.append("no_extractable_text")  # image-only file: suggest from metadata or file name
    _progress(conn, job_id, 45)
    payload = None; source = "local"; model = None; status = "needs_review"
    if llm_enabled(conn) and len(text) >= 20:
        _progress(conn, job_id, 60, "enrich")
        try:
            payload = call_model(conn, item["kind"], f["original_filename"], extracted); source = "model"; model = MODEL_LABEL
            c = payload["confidence"]
            status = "succeeded" if (c.get("title", 0) >= 0.55 and c.get("kind", 0) >= 0.6 and payload.get("detected_kind") == item["kind"]) else "needs_review"
        except httpx.TimeoutException:
            payload = None; status = "needs_review"
        except RuntimeError as e:
            code = str(e)
            if code in ("llm_rate_limited", "llm_unavailable", "llm_auth"):
                # Transient/provider failures fall back to local suggestions but remain editable.
                payload = None; status = "needs_review"
            else:
                payload = None; status = "needs_review"
        except Exception:
            payload = None; status = "needs_review"
    if payload is None:
        payload = build_local_suggestion(item["kind"], extracted, False)
        # Merge any existing user title? suggestions only; do not overwrite.
        if not payload.get("title"):
            payload["title"] = title_from_filename(f["original_filename"])
            payload["confidence"]["title"] = 0.35
        status = "needs_review"
    if warnings:
        payload["warnings"] = list(dict.fromkeys([*(payload.get("warnings") or []), *warnings]))
    finish_job(conn, item_id, job_id, payload, source, model, status, extracted.get("page_count"))
    conn.commit()


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--extract":
        sys.exit(_extract_child(sys.argv[2], sys.argv[3]))
    from logsetup import setup as setup_logs  # rotating logs/worker.log
    setup_logs("worker")
    server.load_env_file(); server.init_db()
    conn = server.db()
    print(f"{VERSION} {WORKER_ID} polling {server.DB_PATH}", flush=True)
    last_reclaim = 0.0
    while True:
        try:
            heartbeat(conn, "idle", None); conn.commit()
            if time.monotonic() - last_reclaim >= 30:
                last_reclaim = time.monotonic()
                reclaim_orphans(conn)
            row = conn.execute("SELECT * FROM enrichment_jobs WHERE status='queued' AND (available_at IS NULL OR available_at<=?) ORDER BY available_at, id LIMIT 1", (server.now_iso(),)).fetchone()
            if not row:
                time.sleep(1.0); continue
            now = server.now_iso()
            cur = conn.execute("UPDATE enrichment_jobs SET status='running', phase='extract', progress=5, attempts=attempts+1, worker_id=?, started_at=COALESCE(started_at,?), last_heartbeat_at=?, lease_expires_at=? WHERE id=? AND status='queued'", (WORKER_ID, now, now, server.iso_after(seconds=int(os.environ.get("BABEL_WORKER_LEASE_SECONDS", "300"))), row["id"]))
            if cur.rowcount != 1:
                conn.rollback(); continue
            conn.execute("UPDATE items SET metadata_state='enriching', updated_at=? WHERE id=?", (now, row["item_id"]))
            conn.commit()
            process_job(conn, row)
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
