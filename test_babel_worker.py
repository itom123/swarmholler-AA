from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-worker-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_CONGRESS_URL"] = "http://127.0.0.1:9"
os.environ["BABEL_LLM_API_KEY"] = ""

import chicago_style  # noqa: E402
import scholarly_lookup  # noqa: E402
import server  # noqa: E402

server.init_db()
os.environ["BABEL_LLM_API_KEY"] = ""
import worker  # noqa: E402

os.environ["BABEL_LLM_API_KEY"] = ""


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class ChicagoStyleTests(unittest.TestCase):
    def test_title_case_rules(self):
        cases = {
            "the hitch hikers guide to the galaxy": "The Hitch Hikers Guide to the Galaxy",
            "gone with the wind": "Gone with the Wind",
            "why drones are the future of e-commerce.": "Why Drones Are the Future of E-Commerce",
            "a history of the chicago lying-in hospital": "A History of the Chicago Lying-In Hospital",
            "under-the-counter transactions and out-of-fashion initiatives": "Under-the-Counter Transactions and Out-of-Fashion Initiatives",
            "anti-intellectual pursuits": "Anti-Intellectual Pursuits",
            "Learning iPhone programming with NASA data": "Learning iPhone Programming with NASA Data",
            "World War II and the politics of memory": "World War II and the Politics of Memory",
            "moby-dick; or, the whale": "Moby-Dick; or, The Whale",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(chicago_style.style_title(raw, None, "en")[0], expected)

    def test_subtitle_split_and_capital(self):
        self.assertEqual(
            chicago_style.style_title("manuals of style: guidelines, not strangleholds", None, "en"),
            ("Manuals of Style", "Guidelines, Not Strangleholds"),
        )
        self.assertEqual(
            chicago_style.style_title("REPRESENTATIONS OF THE INTELLECTUAL: THE 1993 REITH LECTURES", None, None),
            ("Representations of the Intellectual", "The 1993 Reith Lectures"),
        )
        self.assertEqual(chicago_style.style_title("The war of the worlds: a novel", "a novel", "en"), ("The War of the Worlds", "A Novel"))

    def test_other_languages_are_not_title_cased(self):
        self.assertEqual(chicago_style.style_title("la condition humaine", None, "fr"), ("La condition humaine", None))
        self.assertEqual(chicago_style.style_title("FDE模式行业观察与实践", None, "zh"), ("FDE模式行业观察与实践", None))

    def test_author_names(self):
        cases = {
            "Adams, Douglas, 1952-2001": "Douglas Adams",
            "EDWARD W SAID": "Edward W. Said",
            "J.R.R. Tolkien": "J. R. R. Tolkien",
            "Harry S Truman": "Harry S. Truman",
            "Le Guin, Ursula K.": "Ursula K. Le Guin",
            "MCCARTHY, CORMAC": "Cormac McCarthy",
            "John Smith (ed.)": "John Smith",
            "Tencent Research Institute, Beijing": "Tencent Research Institute, Beijing",
            "腾讯研究院": "腾讯研究院",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(chicago_style.style_author(raw), expected)
        self.assertEqual(chicago_style.style_authors(["P D James", "P. D. James"]), ["P. D. James"])

    def test_publisher_short_form(self):
        cases = {
            "The MIT Press": "MIT Press",
            "Houghton Mifflin Co.": "Houghton Mifflin",
            "Little, Brown & Co.": "Little, Brown",
            "PENGUIN BOOKS LTD": "Penguin Books",
            "Vintage Books": "Vintage Books",
            "Farrar, Straus and Giroux": "Farrar, Straus and Giroux",
            "Free Press": "Free Press",
            "W. W. Norton & Company": "W. W. Norton",
            "Dodd, Mead and Company, Inc.": "Dodd, Mead",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(chicago_style.style_publisher(raw), expected)


def make_pdf(path: Path, pages: int, title: str | None = None):
    from pypdf import PdfWriter
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if title:
        writer.add_metadata({"/Title": title, "/Author": "WELLS, H. G."})
    with path.open("wb") as stream:
        writer.write(stream)


def model_answer(kind: str, **overrides):
    answer = {
        "schema_version": "1.0", "detected_kind": kind, "title": "A Confident Title", "subtitle": None,
        "authors": ["A. Writer"], "language": "en", "year": None, "publisher": None, "isbn": None,
        "journal_name": None, "issn": None, "volume": None, "issue": None, "pages": None, "doi": None,
        "abstract": None, "description": None, "keywords": [], "subjects": [],
        "confidence": {"kind": 0.91, "title": 0.93, "authors": 0.9, "language": 0.9, "year": 0.2, "identifiers": 0.2, "subjects": 0.3},
        "warnings": [],
    }
    answer.update(overrides)
    return answer


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.conn.execute("INSERT OR IGNORE INTO users(id,username,email,display_name,password_hash) VALUES(1,'member','m@example.invalid','Member','x')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def add_job(self, filename: str, data: bytes | None = None, *, kind: str = "book", pdf_pages: int = 0, pdf_title: str | None = None, status="queued", worker_id=None, heartbeat=None, attempts=0):
        item_id = str(uuid.uuid4())
        key = f"uploads/{item_id}.{filename.rsplit('.', 1)[-1]}"
        target = server.VAULT / key
        target.parent.mkdir(parents=True, exist_ok=True)
        if pdf_pages:
            make_pdf(target, pdf_pages, pdf_title)
        else:
            target.write_bytes(data or b"x")
        body = target.read_bytes()
        now = server.now_iso()
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,metadata_state,created_at,updated_at) VALUES(?,1,?,NULL,'[]','private','queued',?,?)", (item_id, kind, now, now))
        self.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,?,?,?)", (str(uuid.uuid4()), item_id, key, filename, filename.rsplit('.', 1)[-1], "application/octet-stream", len(body), hashlib.sha256(body).hexdigest()))
        cur = self.conn.execute("INSERT INTO enrichment_jobs(item_id,status,phase,progress,attempts,max_attempts,available_at,created_at,worker_id,last_heartbeat_at,started_at) VALUES(?,?,'extract',5,?,3,?,?,?,?,?)", (item_id, status, attempts, now, now, worker_id, heartbeat, now if status == "running" else None))
        self.conn.commit()
        return item_id, cur.lastrowid

    def job(self, job_id):
        return self.conn.execute("SELECT * FROM enrichment_jobs WHERE id=?", (job_id,)).fetchone()

    def suggestion(self, item_id):
        row = self.conn.execute("SELECT payload FROM enrichment_suggestions WHERE item_id=?", (item_id,)).fetchone()
        return json.loads(row["payload"]) if row else None

    def run_job(self, job_id):
        row = self.job(job_id)
        self.conn.execute("UPDATE enrichment_jobs SET status='running', worker_id=?, last_heartbeat_at=? WHERE id=?", (worker.WORKER_ID, server.now_iso(), job_id))
        self.conn.commit()
        worker.process_job(self.conn, row)

    def test_long_pdf_reads_front_matter_only_and_styles_metadata(self):
        item_id, job_id = self.add_job("war.pdf", pdf_pages=400, pdf_title="THE WAR OF THE WORLDS")
        started = time.monotonic()
        self.run_job(job_id)
        elapsed = time.monotonic() - started
        job = self.job(job_id)
        self.assertEqual(job["status"], "needs_review")
        payload = self.suggestion(item_id)
        self.assertEqual(payload["title"], "The War of the Worlds")
        self.assertEqual(payload["authors"], ["H. G. Wells"])
        self.assertIn("no_extractable_text", payload["warnings"])
        self.assertLess(elapsed, 30)
        page_count = self.conn.execute("SELECT page_count FROM item_files WHERE item_id=?", (item_id,)).fetchone()[0]
        self.assertEqual(page_count, 400)

    def test_scanned_pdf_without_title_gets_a_file_name_suggestion(self):
        item_id, job_id = self.add_job("The hitch hikers guide to the galaxy  a trilogy in five parts (Adams, Douglas, 1952-2001 etc.).pdf", pdf_pages=3)
        self.run_job(job_id)
        payload = self.suggestion(item_id)
        self.assertEqual(self.job(job_id)["status"], "needs_review")
        self.assertEqual((payload["title"], payload["subtitle"]), ("The Hitch Hikers Guide to the Galaxy", "A Trilogy in Five Parts"))

    def test_junk_embedded_title_is_ignored(self):
        item_id, job_id = self.add_job("edward-said-representations-of-the-intellectual.pdf", pdf_pages=2, pdf_title="Microsoft Word - draft.docx")
        self.run_job(job_id)
        self.assertEqual(self.suggestion(item_id)["title"], "Edward Said Representations of the Intellectual")

    def test_extraction_has_a_time_limit(self):
        _, job_id = self.add_job("slow.pdf", pdf_pages=2)
        path = next(server.VAULT.glob("uploads/*.pdf"))
        with self.assertRaises(TimeoutError):
            worker.extract_isolated(path, "pdf", timeout=0.01)

    def test_broken_file_fails_cleanly_without_killing_the_worker(self):
        item_id, job_id = self.add_job("broken.pdf", b"%PDF-1.4 not really a pdf")
        self.run_job(job_id)
        job = self.job(job_id)
        self.assertIn(job["status"], ("failed", "needs_review"))
        self.assertNotEqual(job["status"], "running")

    def test_pulse_keeps_worker_and_job_alive(self):
        _, job_id = self.add_job("pulse.pdf", pdf_pages=1, status="running", worker_id=worker.WORKER_ID, heartbeat="2000-01-01T00:00:00.000Z")
        original = worker.PULSE_SECONDS
        worker.PULSE_SECONDS = 0.1
        try:
            with worker.Pulse(job_id):
                time.sleep(0.5)
        finally:
            worker.PULSE_SECONDS = original
        job = self.job(job_id)
        self.assertGreater(job["last_heartbeat_at"], "2026")
        beat = self.conn.execute("SELECT state,current_job_id FROM worker_heartbeats WHERE worker_id=?", (worker.WORKER_ID,)).fetchone()
        self.assertEqual((beat["state"], beat["current_job_id"]), ("running", job_id))

    def test_model_answer_with_per_field_confidence_is_repaired_not_discarded(self):
        answer = {
            "schema_version": "1.0", "detected_kind": "book", "title": "The hitch hiker's guide to the galaxy", "subtitle": "a trilogy in five parts",
            "authors": ["ADAMS, DOUGLAS"], "language": "en", "year": "1995", "publisher": "William Heinemann Ltd", "isbn": "0-434-00348-4",
            "journal_name": "", "issn": None, "volume": None, "issue": None, "pages": None, "doi": None, "abstract": None,
            "description": "A comic science-fiction omnibus.", "keywords": ["science fiction", ""], "subjects": ["fiction"],
            "confidence": {"detected_kind": 0.95, "title": 0.95, "subtitle": 0.95, "authors": 0.95, "language": 0.95, "year": 0.95,
                           "publisher": 0.95, "isbn": 0.95, "keywords": 0.8, "subjects": 0.8},
            "warnings": [], "unexpected": "dropped",
        }
        import jsonschema
        fixed = worker.repair_model_output(answer, "book")
        jsonschema.validate(fixed, worker.SCHEMA)
        self.assertEqual(fixed["isbn"], "0434003484")
        self.assertEqual(fixed["year"], 1995)
        self.assertEqual(fixed["keywords"], ["science fiction"])
        self.assertEqual(fixed["confidence"]["kind"], 0.95)
        self.assertNotIn("unexpected", fixed)
        styled = chicago_style.apply(fixed)
        self.assertEqual((styled["title"], styled["subtitle"]), ("The Hitch Hiker's Guide to the Galaxy", "A Trilogy in Five Parts"))
        self.assertEqual(styled["authors"], ["Douglas Adams"])
        self.assertEqual(styled["publisher"], "William Heinemann")

    def test_confident_journal_is_ready_even_when_optional_masthead_fields_are_absent(self):
        item_id, job_id = self.add_job("article.txt", b"A journal article with a clear title and author line.\n", kind="journal")
        answer = model_answer("journal", warnings=["missing_journal_masthead", "no_publication_year_printed", "filename_hint_year_unverified", "truncated_text"])
        with mock.patch.object(worker, "llm_enabled", return_value=True), mock.patch.object(worker, "call_model", return_value=answer):
            self.run_job(job_id)
        self.assertEqual(self.job(job_id)["status"], "succeeded")
        item = self.conn.execute("SELECT metadata_state FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertEqual(item["metadata_state"], "ready")
        self.assertIn("missing_journal_masthead", self.suggestion(item_id)["warnings"])

    def test_the_date_of_the_file_is_not_the_year_of_an_e_book(self):
        import zipfile
        for dates, wanted in (('<dc:date opf:event="modification">2013-01-28</dc:date>', None), ('<dc:date opf:event="modification">2013-01-28</dc:date><dc:date>1996</dc:date>', 1996)):
            place = Path(_TMP) / f"{uuid.uuid4()}.epub"
            with zipfile.ZipFile(place, "w") as book:
                book.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="a.opf"/></rootfiles></container>')
                book.writestr("a.opf", f'<package xmlns="http://www.idpf.org/2007/opf" xmlns:opf="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>Made Up</dc:title>{dates}</metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>')
                book.writestr("a.xhtml", "<html><body><p>Made up words.</p></body></html>")
            with self.subTest(wanted=wanted):
                found = worker.extract_epub(place)
                self.assertEqual((found["year"], "2013" in found["imprint"]), (wanted, False))

    def test_a_doubt_about_the_kind_stops_nothing(self):
        item_id, job_id = self.add_job("article.txt", b"A journal article with a clear title and author line.\n", kind="journal")
        answer = model_answer("journal", warnings=["Kind Conflict"])
        with mock.patch.object(worker, "llm_enabled", return_value=True), mock.patch.object(worker, "call_model", return_value=answer):
            self.run_job(job_id)
        self.assertEqual((self.job(job_id)["status"], self.suggestion(item_id)["warnings"]), ("succeeded", []))

    def answered(self, answers, *, title, pages=17, text="Made up words of 1990. " * 90, printed="", kind="book", scan=None, extra=None):
        item_id, job_id = self.add_job("scan 1.pdf", pdf_pages=1, kind=kind)
        self.conn.execute("UPDATE items SET title=?, extra=? WHERE id=?", (title, json.dumps(extra or {}), item_id))
        if scan is not None:
            self.conn.execute("INSERT INTO ocr_jobs(item_id,status,text,available_at,created_at) VALUES(?,'done',?,?,?)", (item_id, scan, server.now_iso(), server.now_iso()))
        extracted = {"title": None, "authors": [], "page_count": pages, "imprint": printed, "text": text, "language": None, "year": None}
        with mock.patch.object(worker, "OCR", True), mock.patch.object(worker, "llm_enabled", return_value=True), mock.patch.object(worker, "extract_isolated", return_value=extracted), \
                mock.patch.object(worker, "call_model", side_effect=[answers]) as call, mock.patch.object(worker.catalogue, "ask", return_value=None):
            self.run_job(job_id)
        return self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone(), self.job(job_id), call.call_args

    def test_a_short_essay_that_was_added_as_a_book_moves_to_the_articles(self):
        said = model_answer("journal", title="Made-Up Archive", confidence={**model_answer("journal")["confidence"], "kind": 0.7}, warnings=["kind_conflict"])
        for title, pages, wanted in (("Made-Up Archive: 1980–2013", 17, "journal"), ("Made-Up Archive: 1980–2013", 300, "book"), ("Quite Other Matters", 17, "book")):
            item, job, _ = self.answered(said, title=title, pages=pages, printed="imprint", extra={"gaps": "asked"})
            with self.subTest(title=title, pages=pages):
                self.assertEqual((item["kind"], item["metadata_state"], job["status"]), (wanted, "ready", "succeeded"))

    def test_a_chapter_stays_an_article(self):
        item, _, _ = self.answered(model_answer("book", title="Made-Up Archive"), title="Made-Up Archive", kind="journal")
        self.assertEqual((item["kind"], item["metadata_state"]), ("journal", "ready"))

    def test_a_named_entry_that_cannot_be_read_well_stays_as_it_is(self):
        said = model_answer("book", title="Garbage", year=1900, publisher="Garbage", confidence={**model_answer("book")["confidence"], "title": 0.3})
        item, job, _ = self.answered(said, title="A Known Title", printed="known imprint")
        self.assertEqual((item["title"], item["year"], item["metadata_state"], job["status"]), ("A Known Title", None, "ready", "succeeded"))

    def test_pages_are_read_as_pictures_if_the_text_is_no_help(self):
        doubtful, sure = model_answer("book", title="A Known Title", warnings=["text_unreadable_encoding"]), model_answer("book", title="A Known Title", year=1990, publisher="Made Press")
        for said, printed, waits in ((doubtful, "imprint", True), (model_answer("book", title="A Known Title"), "", True), (sure, "", False), (model_answer("book", title="A Known Title"), "imprint", False)):
            item, job, _ = self.answered(said, title="A Known Title", printed=printed)
            with self.subTest(printed=printed, year=said["year"]):
                self.assertEqual((item["metadata_state"] == "queued", self.conn.execute("SELECT 1 FROM ocr_jobs WHERE item_id=?", (item["id"],)).fetchone() is not None), (waits, waits))
                self.conn.execute("DELETE FROM items WHERE id=?", (item["id"],))
        page = "First published 1990 by Made Press. All rights reserved. ISBN 978-0-306-40615-7"
        item, job, call = self.answered(sure, title="A Known Title", scan=page)
        self.assertEqual((item["year"], item["publisher"], job["status"]), (1990, "Made Press", "succeeded"))
        self.assertIn("Made Press", call.args[3]["imprint"])
        self.assertIn("Made up words", call.args[3]["text"])

    def test_changed_item_kind_reconciles_a_finished_job(self):
        item_id, job_id = self.add_job("article.txt", b"enough text for a journal article", kind="journal", status="needs_review")
        payload = model_answer("journal", warnings=["missing_journal_masthead"])
        self.conn.execute(
            "INSERT INTO enrichment_suggestions(item_id,job_id,payload,confidence,source,model,prompt_version,generated_at) VALUES(?,?,?,?,'model','deepseek-flash','metadata-v3',?)",
            (item_id, job_id, json.dumps(payload), json.dumps(payload["confidence"]), server.now_iso()),
        )
        self.conn.execute("UPDATE items SET metadata_state='review' WHERE id=?", (item_id,))
        self.conn.commit()
        self.assertEqual(server.reconcile_enrichment_status(self.conn, item_id), 1)
        self.assertEqual(self.job(job_id)["status"], "succeeded")
        self.assertEqual(self.conn.execute("SELECT metadata_state FROM items WHERE id=?", (item_id,)).fetchone()[0], "ready")

    def test_filename_author_prefix_is_used_when_a_pdf_has_no_metadata(self):
        item_id, job_id = self.add_job("Adams, Douglas - The Hitchhiker's Guide to the Galaxy.pdf", pdf_pages=1)
        self.run_job(job_id)
        payload = self.suggestion(item_id)
        self.assertEqual(payload["title"], "The Hitchhiker's Guide to the Galaxy")
        self.assertEqual(payload["authors"], ["Douglas Adams"])
        self.assertIn("authors_inferred_from_filename", payload["warnings"])

    def test_warning_repair_clips_and_normalises_notes(self):
        fixed = worker.repair_model_output(model_answer("book", warnings=["Kind Conflict", "x" * 400, "kind_conflict"]), "book")
        self.assertEqual(fixed["warnings"][0], "kind_conflict")
        self.assertEqual(len(fixed["warnings"]), 2)
        self.assertLessEqual(len(fixed["warnings"][1]), 300)

    def test_extracted_text_loses_controls_entities_and_breaks_at_a_paragraph(self):
        cleaned = worker.clean_document_text("A&dquo;B\x00 C\u00a0D\n\n\n\nE")
        self.assertEqual(cleaned, "A”B C D\n\nE")
        text = ("First paragraph.\n\n" * 10) + "tail"
        clipped = worker.truncate_document_text(text, 60)
        self.assertTrue(clipped.endswith("First paragraph."))
        self.assertLessEqual(len(clipped), 60)

    def test_crossref_fills_missing_journal_fields_after_a_confident_title_match(self):
        payload = model_answer(
            "journal", title="People's Justice and Injustice", subtitle="Courts and the Redressing of Cultural Revolution Cases",
            authors=["Sue Trevaskes"], warnings=["missing_journal_masthead", "no_publication_year_printed", "filename_hint_year_unverified", "truncated_text"],
        )
        record = {
            "type": "journal-article", "title": ["People's Justice and Injustice"], "DOI": "10.1177/0920203X0201600201",
            "container-title": ["China Information"], "volume": "16", "issue": "2", "page": "1-26", "ISSN": ["0920-203X"],
            "author": [{"given": "Sue", "family": "Trevaskes"}], "published-print": {"date-parts": [[2002, 10]]},
        }
        response = mock.Mock(status_code=200)
        response.json.return_value = {"message": {"items": [record]}}
        with mock.patch.object(scholarly_lookup.catalogue.httpx, "get", return_value=response):
            enriched = scholarly_lookup.enrich_with_crossref(payload, "journal")
        self.assertEqual(enriched["journal_name"], "China Information")
        self.assertEqual(enriched["issn"], "0920-203X")
        self.assertEqual((enriched["volume"], enriched["issue"], enriched["pages"]), ("16", "2", "1-26"))
        self.assertEqual(enriched["doi"], "10.1177/0920203x0201600201")
        self.assertEqual(enriched["year"], 2002)
        self.assertEqual(enriched["warnings"], ["truncated_text"])
        self.assertGreaterEqual(enriched["confidence"]["identifiers"], 0.9)

    def test_prompt_carries_schema_and_chicago_rules(self):
        prompt = worker.system_prompt()
        self.assertIn('"confidence"', prompt)
        self.assertIn("8.160", prompt)
        self.assertIn("10.14", prompt)
        self.assertNotIn("User-message template", prompt)

    def test_orphaned_jobs_are_requeued_or_failed(self):
        stale = "2000-01-01T00:00:00.000Z"
        item_a, requeue = self.add_job("a.pdf", pdf_pages=1, status="running", worker_id="worker-gone", heartbeat=stale, attempts=1)
        item_b, give_up = self.add_job("b.pdf", pdf_pages=1, status="running", worker_id="worker-gone", heartbeat=stale, attempts=3)
        _, alive = self.add_job("c.pdf", pdf_pages=1, status="running", worker_id="worker-other", heartbeat=server.now_iso(), attempts=1)
        _, lost = self.add_job("d.pdf", pdf_pages=1, status="running", worker_id=worker.WORKER_ID, heartbeat=stale, attempts=1)
        _, mine = self.add_job("e.pdf", pdf_pages=1, status="running", worker_id=worker.WORKER_ID, heartbeat=server.now_iso(), attempts=1)
        with worker.Pulse(lost):
            worker.reclaim_orphans(self.conn)
            self.assertEqual(self.job(lost)["status"], "running")
        self.conn.execute("UPDATE enrichment_jobs SET last_heartbeat_at=? WHERE id=?", (stale, lost))
        self.conn.commit()
        worker.reclaim_orphans(self.conn)
        self.assertEqual((self.job(lost)["status"], self.job(mine)["status"]), ("queued", "running"))
        self.assertEqual(self.job(requeue)["status"], "queued")
        self.assertEqual(self.job(give_up)["status"], "failed")
        self.assertEqual(self.job(alive)["status"], "running")
        state = self.conn.execute("SELECT metadata_state FROM items WHERE id=?", (item_a,)).fetchone()[0]
        self.assertEqual(state, "queued")


if __name__ == "__main__":
    unittest.main()
