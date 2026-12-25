from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
if str(ROOT / "babel") not in sys.path:
    sys.path.insert(0, str(ROOT / "babel"))

import reading_room
import series_ocr
import server


class SeriesOcrUnitTests(unittest.TestCase):
    def test_group_folder_ignores_volume_directories(self):
        self.assertEqual(
            series_ocr.group_folder("Academic Library/The Reading Room/Example - Inquiry/VOL 12/Annex.pdf"),
            "Academic Library/The Reading Room/Example - Inquiry",
        )

    def test_shared_running_header_becomes_the_series_title(self):
        evidence = {
            "a": {"headers": {"the example inquiry report"}, "display": {"the example inquiry report": "The Example Inquiry Report"}},
            "b": {"headers": {"the example inquiry report"}, "display": {"the example inquiry report": "The Example Inquiry Report"}},
        }
        self.assertEqual(series_ocr.choose_series_title(evidence), "The Example Inquiry Report")

    def test_part_titles_keep_subtitles_acronyms_and_leading_capitals(self):
        self.assertEqual(series_ocr.clean_part_title("Annex 1- Subject 1583 to 1960"), "Annex 1: Subject 1583 to 1960")
        self.assertEqual(series_ocr.clean_part_title("15.2 Conclusions- Civilian personnel"), "15.2 Conclusions: Civilian Personnel")
        self.assertEqual(series_ocr.clean_part_title("16.1 the Welfare of Service Personnel"), "16.1 The Welfare of Service Personnel")
        self.assertEqual(series_ocr.clean_part_title("4.2 EXAMPLE WMD ASSESSMENTS"), "4.2 Example WMD Assessments")
        self.assertEqual(series_ocr.clean_part_title("0-Intro - EXAMPLE’S WEAPONS"), "Introduction: Example’s Weapons")

    def test_publication_year_needs_a_strong_imprint_not_a_body_date(self):
        text = "The policy was published in 2003 and covers 1583 to 1960.\nCrown copyright 2016\nPrinted on 6 July 2016"
        self.assertEqual(series_ocr.group_publication_year([text]), 2016)
        self.assertIsNone(series_ocr.group_publication_year(["The policy was published in 2003."]))


class SeriesOcrIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="babel-series-test-"))
        self.room = self.tmp / "room"
        self.room.mkdir()
        self.old_env = {key: os.environ.get(key) for key in ("BABEL_DATA_DIR", "BABEL_READING_ROOM_ROOT")}
        self.old_globals = (server.DATA_DIR, server.DB_PATH, server.VAULT, server.UPLOADS, server.READING_ROOM_ROOT)
        os.environ["BABEL_DATA_DIR"] = str(self.tmp / "data")
        os.environ["BABEL_READING_ROOM_ROOT"] = str(self.room)
        server.DATA_DIR = Path(os.environ["BABEL_DATA_DIR"]).resolve()
        server.DB_PATH = server.DATA_DIR / "user-library.sqlite3"
        server.VAULT = server.DATA_DIR / "vault"
        server.UPLOADS = server.VAULT / "uploads"
        server.READING_ROOM_ROOT = self.room.resolve()
        server.init_db()
        self.conn = server.db()
        self.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'series_admin','series@example.invalid','Series','fake','admin','active')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        server.DATA_DIR, server.DB_PATH, server.VAULT, server.UPLOADS, server.READING_ROOM_ROOT = self.old_globals
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_item(self, asset_id: str, rel: str):
        path = self.room / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"made-up pdf")
        row = {
            "asset_id": asset_id, "relative_path": rel, "top_level": "Academic Library", "collection": "",
            "role": "collection_file", "extension": "pdf", "bytes": "11", "sha256": hashlib.sha256(asset_id.encode()).hexdigest(),
            "suggested_index_action": "index_primary", "duplicate_group": "", "duplicate_of": "",
            "original_filename": path.name, "source_container": "snapshot.zip", "source_member": "",
            "mtime_utc": "2026-12-22T00:00:00Z", "media_duration_s": "", "media_created_utc": "", "notes": "",
        }
        record = reading_room.build_item_record(row, asset_id, reading_room.deterministic_uuid("reading-room-item", asset_id), reading_room.deterministic_uuid("reading-room-file", asset_id))
        reading_room.insert_item(self.conn, record, 1, server.now_iso(), "reading-room/" + rel)
        self.conn.commit()
        return record["item_id"]

    def test_refresh_reads_ocr_headers_to_name_the_shared_work(self):
        base = "Academic Library/The Reading Room/Example - Inquiry"
        annex = self.add_item("S1", base + "/VOL 12/VOL 12 - Annex 1- Subject 1583 to 1960.pdf")
        post = self.add_item("S2", base + "/VOL 11/VOL 11 - 14.2 Conclusions- Military equipment (post-conflict).pdf")
        summary = self.add_item("S3", base + "/The Example Inquiry Report - The Executive Summary.pdf")

        def evidence(path, page_limit=8):
            return {
                "headers": {"the example inquiry report"},
                "display": {"the example inquiry report": "The Example Inquiry Report"},
                "text": "The Example Inquiry Report",
                "pages": 8,
            }

        def front_text(path, pages=3):
            return "Ordered by the House of Commons to be printed on 6 July 2016\nCrown copyright 2016"

        with patch.object(series_ocr, "pdf_evidence", side_effect=evidence), patch.object(series_ocr, "pdf_front_text", side_effect=front_text):
            first = reading_room.refresh_derived_metadata(self.conn)
            self.conn.commit()
            second = reading_room.refresh_derived_metadata(self.conn)
        self.assertEqual((first["series_groups_detected"], first["series_updated"]), (1, 3))
        self.assertEqual(second["series_updated"], 0)
        annex_row = self.conn.execute("SELECT * FROM items WHERE id=?", (annex,)).fetchone()
        self.assertEqual(annex_row["title"], "The Example Inquiry Report, Volume 12: Annex 1: Subject 1583 to 1960")
        self.assertEqual(annex_row["year"], 2016)
        self.assertEqual(json.loads(annex_row["authors"]), [])
        self.assertEqual(json.loads(annex_row["extra"])["series"]["volume"], "12")
        post_row = self.conn.execute("SELECT * FROM items WHERE id=?", (post,)).fetchone()
        self.assertEqual(post_row["title"], "The Example Inquiry Report, Volume 11: 14.2 Conclusions: Military Equipment (Post-Conflict)")
        self.assertEqual(json.loads(post_row["authors"]), [])
        summary_row = self.conn.execute("SELECT * FROM items WHERE id=?", (summary,)).fetchone()
        self.assertEqual(summary_row["title"], "The Example Inquiry Report: The Executive Summary")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH '\"Example Inquiry\"'").fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
