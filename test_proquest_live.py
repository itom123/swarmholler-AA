from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import proquest_cli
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

    def real(self):
        return ProQuestLive(Config(self.root, flags_path=self.config.flags_path, cache_path=self.config.cache_path, stage_path=self.config.stage_path, data_dir=self.config.data_dir))

    def test_the_real_command_line_tells_who_is_signed_in(self):
        self.assertEqual(self.real().status()["available"], "signed_out")
        proquest_cli.atomic_json(proquest_cli.state_path(self.config.data_dir), {"library": "bibliothèque-图书馆", "base_url": "https://ebookcentral.proquest.com/lib/example/"})
        status = self.real().status()
        self.assertEqual((status["available"], status["library"]), ("ready", "bibliothèque-图书馆"))

    def test_the_command_line_accepts_each_call_of_the_adapter(self):
        self.live.search("-- help")
        self.live.search("-x", page=2)
        self.live.detail("6234902")
        self.live.download("6234902", self.root / "stage")
        self.live.status()
        self.live.admin_check()
        seen = []
        for command, args, _ in self.runner.calls:
            line = self.real()._command_line(command, args)
            self.assertEqual(Path(line[1]), Path(proquest_cli.__file__).resolve())
            seen.append(proquest_cli.build_parser().parse_args(line[2:]))
        self.assertEqual([call.command for call in seen], ["search", "search", "detail", "download", "status", "status"])
        self.assertEqual([call.query for call in seen[:2]], ["-- help", "-x"])
        self.assertEqual({call.data_dir for call in seen}, {str(self.config.data_dir)})

    def test_a_page_counts_as_the_site_shows_it_and_a_subtitle_follows_its_colon(self):
        self.runner.rows[0]["title"] = "A Synthetic Book : Notes ; Letters"
        page = self.live.search("synthetic")
        self.assertEqual((page["page_size"], page["rows"][0]["title"]), (10, "A Synthetic Book: Notes; Letters"))

    def test_the_login_is_read_where_the_login_command_saves_it(self):
        kept = {name: value for name, value in os.environ.items() if not name.startswith("SWARMHOLLER_PROQUEST_")}
        with patch.dict(os.environ, kept, clear=True):
            self.assertEqual(Config(self.root).data_dir, proquest_cli.data_dir(None))

    def test_a_running_search_holds_up_neither_the_status_nor_a_download(self):
        entered, leave, answer = threading.Event(), threading.Event(), self.runner.__call__
        self.live.search("known")
        def slow(command, args, timeout):
            if command == "search" and "--query=slow" in args:
                entered.set()
                leave.wait(10)
            return answer(command, args, timeout)
        self.live.runner = slow
        search = threading.Thread(target=self.live.search, args=("slow",))
        search.start()
        try:
            self.assertTrue(entered.wait(10))
            self.assertEqual(self.live.status()["available"], "ready")
            self.assertEqual(self.live.download("6234902", self.root / "stage")["pages"], 3)
            with patch.object(proquest_live, "CLI_WAIT_SECONDS", 0.05):
                with self.assertRaises(ProQuestError) as caught:
                    self.live.search("other")
                self.assertEqual(caught.exception.code, "busy")
                self.assertEqual(self.live.search("known", refresh=True)["state"], "stale")
        finally:
            leave.set()
            search.join(10)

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
