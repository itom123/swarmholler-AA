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
import sys
import time
import traceback
import uuid
import zipfile
from pathlib import Path

import httpx
import jsonschema

import server

server.load_env_file()
VERSION = "babel-worker 0.2.0"
WORKER_ID = f"worker-{uuid.uuid4().hex[:10]}"
MODEL_LABEL = os.environ.get("BABEL_LLM_MODEL", "deepseek-flash")
SCHEMA = json.loads((server.ROOT / "enrichment.schema.json").read_text(encoding="utf-8"))


def heartbeat(conn, state: str, job_id=None):
    conn.execute(
        "INSERT INTO worker_heartbeats(worker_id,version,model_label,last_seen,state,current_job_id,updated_at) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(worker_id) DO UPDATE SET version=excluded.version, model_label=excluded.model_label, last_seen=excluded.last_seen, state=excluded.state, current_job_id=excluded.current_job_id, updated_at=excluded.updated_at",
        (WORKER_ID, VERSION, MODEL_LABEL, server.now_iso(), state, job_id, server.now_iso()),
    )


def extract_pdf(path: Path):
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    pages = len(reader.pages)
    info = reader.metadata or {}
    title = str(info.get("/Title") or "").strip()
    author = str(info.get("/Author") or "").strip()
    authors = [a.strip() for a in re.split(r";|,(?![^(]*\))| and ", author) if a.strip()] if author else []
    chunks, total = [], 0
    for i, page in enumerate(reader.pages):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        total += len(txt)
        if len(chunks) < 12 and txt.strip():
            chunks.append(txt)
        if sum(len(c) for c in chunks) > 90000:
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
    max_chars = int(os.environ.get("BABEL_LLM_MAX_INPUT_CHARS", "60000"))
    text = (extracted.get("text") or "")[:max_chars]
    prompt = (server.ROOT / "worker-system-prompt.md").read_text(encoding="utf-8")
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
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(base + "/chat/completions", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=payload)
    if resp.status_code == 429: raise RuntimeError("llm_rate_limited")
    if resp.status_code in (401, 403): raise RuntimeError("llm_auth")
    if resp.status_code >= 500: raise RuntimeError("llm_unavailable")
    if resp.status_code >= 400: raise RuntimeError("llm_unavailable")
    data = resp.json()
    content = (data["choices"][0]["message"].get("content") or "").strip()
    if not content:
        raise RuntimeError("model_output_invalid")
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    result = json.loads(content)
    # Normalise optional identifiers that the schema sometimes demands as null rather than "".
    for k in ("title","subtitle","language","publisher","isbn","journal_name","issn","volume","issue","pages","doi","abstract","description"):
        if result.get(k) == "": result[k] = None
    if result.get("year") in ("", 0): result["year"] = None
    jsonschema.validate(result, SCHEMA)
    return result


def finish_job(conn, item_id: str, job_id: int, payload: dict, source: str, model: str | None, status: str, page_count=None):
    payload = dict(payload)
    conf = payload.get("confidence") or {}
    now = server.now_iso()
    conn.execute("INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET job_id=excluded.job_id,payload=excluded.payload,confidence=excluded.confidence,source=excluded.source,model=excluded.model,prompt_version=excluded.prompt_version,generated_at=excluded.generated_at,accepted_at=NULL", (item_id, job_id, json.dumps(payload, ensure_ascii=False), json.dumps(conf), source, model, "metadata-v1", now))
    state = "ready" if status == "succeeded" else ("review" if status == "needs_review" else "failed")
    conn.execute("UPDATE enrichment_jobs SET status=?, progress=100, phase='extract', finished_at=?, last_heartbeat_at=?, last_error_code=NULL, last_error_text=NULL, model=?, prompt_version='metadata-v1' WHERE id=?", (status, now, now, model, job_id))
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
        try:
            extracted = local_extract(path, f["extension"])
        except ValueError as e:
            code = str(e)
            if code not in ("unsupported_format", "no_text_layer", "extract_empty"):
                code = "extract_empty"
            now = server.now_iso()
            conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code=?, last_error_text=? WHERE id=?", (now, code, {"no_text_layer": "This file has no readable text. You can add details manually.", "unsupported_format": "This file type could not be read automatically."}.get(code, "This file has no readable text."), job_id))
            conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, item_id)); conn.commit(); return
        text = (extracted.get("text") or "").strip()
        if len(text) < 20 and not extracted.get("title"):
            now = server.now_iso()
            conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code='no_text_layer', last_error_text='This file has no readable text. You can add details manually.' WHERE id=?", (now, job_id))
            conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, item_id)); conn.commit(); return
        conn.execute("UPDATE enrichment_jobs SET progress=45, phase='extract', last_heartbeat_at=? WHERE id=?", (server.now_iso(), job_id)); conn.commit()
        payload = None; source = "local"; model = None; status = "needs_review"
        if llm_enabled(conn):
            conn.execute("UPDATE enrichment_jobs SET phase='enrich', progress=60, last_heartbeat_at=? WHERE id=?", (server.now_iso(), job_id)); conn.commit()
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
                payload["title"] = server.title_from_filename(f["original_filename"])
                payload["confidence"]["title"] = 0.35
            status = "needs_review"
        finish_job(conn, item_id, job_id, payload, source, model, status, extracted.get("page_count"))
        conn.commit()
    except Exception:
        sys.stderr.write(traceback.format_exc())
        try:
            now = server.now_iso()
            conn.execute("UPDATE enrichment_jobs SET status='failed', progress=100, finished_at=?, last_error_code='timeout', last_error_text='Details could not be fetched automatically.' WHERE id=?", (now, job_id))
            conn.execute("UPDATE items SET metadata_state='failed', updated_at=? WHERE id=?", (now, item_id)); conn.commit()
        except Exception:
            pass


def main():
    from logsetup import setup as setup_logs  # rotating logs/worker.log
    setup_logs("worker")
    server.load_env_file(); server.init_db()
    conn = server.db()
    print(f"{VERSION} {WORKER_ID} polling {server.DB_PATH}", flush=True)
    while True:
        try:
            heartbeat(conn, "idle", None); conn.commit()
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
