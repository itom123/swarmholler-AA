from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import proquest_live
from proquest_live import Config, ProQuestError, ProQuestLive, normalize_query, validate_doc_id


class FakeRunner:
    def __init__(self):
        self.calls = []
        self.fail = None
        self.rows = [
            {
                "source": "proquest",
                "doc_id": "6234902",
                "title": "A Synthetic Book",
                "authors": ["Ada Example", "Ben Fixture"],
                "author": "Ada Example, Ben Fixture",
                "publisher": "Example Press",
                "year": 2024,
                "language": "English",
                "isbns": ["9780000000001"],
                "abstract": "Synthetic abstract",
                "format": "pdf",
                "detail_url": "https://ebookcentral.proquest.com/lib/test/detail.action?docID=6234902",
                "reader_url": "https://ebookcentral.proquest.com/lib/test/reader.action?docID=6234902",
            }
        ]

    def __call__(self, command, args, timeout):
        self.calls.append((command, list(args), timeout))
        if self.fail:
            return self.fail(command, args)
        if command == "status":
            return 0, json.dumps({"ok": True, "signed_in": True, "library": "test", "verified": "--verify" in args}), ""
        if command == "search":
            return 0, json.dumps({"ok": True, "rows": self.rows, "has_more": True}), ""
        if command == "detail":
            return 0, json.dumps({"ok": True, "row": self.rows[0]}), ""
        if command == "download":
            output = Path(args[args.index("--out") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"%PDF-1.4\nsynthetic\n%%EOF\n")
            return 0, json.dumps({"ok": True, "pages": 3, "bytes": output.stat().st_size}), ""
        return 1, "", "unexpected command"


class ProQuestLiveTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runner = FakeRunner()
        self.config = Config(
            self.root,
            flags_path=self.root / "proquest_live.json",
            cache_path=self.root / "proquest_live.db",
            stage_path=self.root / "stage",
            data_dir=self.root / "data",
            binary=["proquest_cli.py"],
        )
        self.live = ProQuestLive(self.config, runner=self.runner)

    def tearDown(self):
        self.temp.cleanup()

    def test_defaults_are_enabled_and_status_reports_ready(self):
        self.assertTrue(self.config.flags["search_enabled"])
        status = self.live.status()
        self.assertEqual(status["available"], "ready")
        self.assertTrue(status["signed_in"])

    def test_disabled_source_rejects_search(self):
        self.config.save_flags({"search_enabled": False, "downloads_enabled": False})
        with self.assertRaises(ProQuestError) as caught:
            self.live.search("synthetic")
        self.assertEqual(caught.exception.code, "disabled")

    def test_search_normalizes_ris_row_and_uses_cache(self):
        first = self.live.search("synthetic", client="client-a")
        self.assertEqual(first["state"], "fresh")
        self.assertEqual(first["rows"][0]["doc_id"], "6234902")
        self.assertEqual(first["rows"][0]["authors"], ["Ada Example", "Ben Fixture"])
        self.assertEqual(first["rows"][0]["year"], 2024)
        self.assertTrue(first["has_more"])
        self.assertTrue(first["next_page"] == 2)
        calls_after_first = len(self.runner.calls)
        second = self.live.search("synthetic", client="client-a")
        self.assertEqual(second["state"], "cached")
        self.assertEqual(len(self.runner.calls), calls_after_first)
        third = self.live.search("synthetic", client="client-a", refresh=True)
        self.assertEqual(third["state"], "fresh")
        self.assertEqual(len(self.runner.calls), calls_after_first + 1)

    def test_stale_cache_survives_signed_out_error(self):
        self.live.search("synthetic", client="client-a")
        self.runner.fail = lambda command, args: (3, json.dumps({"ok": False, "error": {"code": "signed_out", "message": "Sign in again."}}), "")
        stale = self.live.search("synthetic", client="client-b", refresh=True)
        self.assertEqual(stale["state"], "stale")
        self.assertEqual(stale["notice"], "signed_out")
        self.assertEqual(len(stale["rows"]), 1)
        with self.assertRaises(ProQuestError) as caught:
            self.live.search("other-query", client="client-b")
        self.assertEqual(caught.exception.code, "signed_out")

    def test_book_and_detail_use_cache(self):
        self.live.search("synthetic")
        book = self.live.book("6234902")
        self.assertEqual(book["title"], "A Synthetic Book")
        detail = self.live.detail("6234902")
        self.assertEqual(detail["author"], "Ada Example, Ben Fixture")
        self.assertIsNone(self.live.book("999999"))

    def test_download_requires_confirmation_and_writes_pdf(self):
        self.live.search("synthetic")
        with self.assertRaises(ProQuestError) as caught:
            self.live.check_download_admission("6234902", confirm=False)
        self.assertEqual(caught.exception.code, "confirm_required")
        row = self.live.check_download_admission("6234902", confirm=True)
        self.assertEqual(row["doc_id"], "6234902")
        result = self.live.download("6234902", self.root / "stage-job")
        self.assertEqual(result["extension"], "pdf")
        self.assertEqual(result["pages"], 3)
        self.assertTrue(Path(result["path"]).is_file())
        self.assertTrue(Path(result["path"]).read_bytes().startswith(b"%PDF-"))
        self.assertEqual(result["sha256"], __import__("hashlib").sha256(Path(result["path"]).read_bytes()).hexdigest())

    def test_admin_check_records_event(self):
        status = self.live.admin_check()
        self.assertEqual(status["health"]["error"], None)
        self.assertTrue(any(event["op"] == "check" for event in status["events"]))

    def test_validation(self):
        with self.assertRaises(ValueError):
            normalize_query("   ")
        with self.assertRaises(ProQuestError) as caught:
            validate_doc_id("../6234902")
        self.assertEqual(caught.exception.code, "invalid_id")


if __name__ == "__main__":
    unittest.main()
