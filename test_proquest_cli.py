from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import proquest_cli
from test_proquest_client import SignedInTestCase


SUMMON = "https://institution.summon.serialssolutions.com/#!/search?pn=1&ho=t&include.ft.matches=f&l=en&q=test"


class ProQuestCliLoginTests(unittest.TestCase):
    def test_library_with_summon_entry_url_keeps_proquest_as_verified_base(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(library="example-library", entry_url=SUMMON, start_url="")
            library, base, start = proquest_cli.base_for_login(args, Path(folder))
        self.assertEqual(library, "example-library")
        self.assertEqual(base, "https://ebookcentral.proquest.com/lib/example-library/")
        self.assertEqual(start, SUMMON)

    def test_reader_url_without_library_still_derives_base(self):
        with tempfile.TemporaryDirectory() as folder:
            reader = "https://ebookcentral.proquest.com/lib/example-library/reader.action?docID=123456"
            args = argparse.Namespace(library="", entry_url="", start_url=reader)
            library, base, start = proquest_cli.base_for_login(args, Path(folder))
        self.assertEqual(library, "example-library")
        self.assertEqual(base, "https://ebookcentral.proquest.com/lib/example-library/")
        self.assertEqual(start, reader)

    def test_entry_url_without_library_is_usage_error(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(library="", entry_url=SUMMON, start_url="")
            with self.assertRaises(proquest_cli.CliError) as caught:
                proquest_cli.base_for_login(args, Path(folder))
        self.assertEqual(caught.exception.code, "usage")

    def test_replacement_character_in_possessive_apostrophe_is_repaired(self):
        self.assertEqual(proquest_cli.clean_text("Angela Carter\ufffds Fiction"), "Angela Carter's Fiction")
        self.assertEqual(proquest_cli.clean_text("Bad\ufffdTitle\ufffd"), "Bad'Title")

    def test_the_scrape_command_accepts_its_page_and_image_settings(self):
        args = proquest_cli.build_parser().parse_args(["--data-dir", "/tmp/pq", "scrape", "--id", "2002", "--out", "book.pdf", "--zoom-steps", "3", "--dpi", "200", "--json"])
        self.assertEqual((args.command, args.id, args.zoom_steps, args.dpi), ("scrape", "2002", 3, 200.0))


class ProQuestCliCallTests(SignedInTestCase):
    def call(self, *args):
        said, told = io.StringIO(), io.StringIO()
        with redirect_stdout(said), redirect_stderr(told):
            code = proquest_cli.main(["--data-dir", str(self.data), *args])
        return code, json.loads(said.getvalue()), told.getvalue()

    def test_each_command_answers_in_json(self):
        self.assertEqual(self.call("status", "--verify", "--json")[1]["signed_in"], True)
        self.assertEqual([row["doc_id"] for row in self.call("search", "--query=-x", "--downloadable")[1]["rows"]], ["2001", "2003"])
        self.assertEqual(self.call("detail", "--id", "2002")[1]["row"]["access"], "read")
        code, said, told = self.call("download", "--id", "2001", "--out", str(self.root / "book.pdf"))
        self.assertEqual((code, said["size"]), (0, len(self.site.books["2001"]["file"])))
        self.assertRegex(told.splitlines()[-1], r"^PROGRESS \d+/\d+ bytes$")

    def test_each_fault_has_its_exit_code(self):
        self.assertEqual(self.call("download", "--id", "2002", "--out", str(self.root / "book.pdf"))[0], 8)
        self.assertEqual(self.call("detail", "--id", "x")[0], 2)
        self.site.session = "two"
        self.assertEqual(self.call("search", "--query", "synthetic")[0], 3)
        self.assertEqual(self.call("status", "--verify")[1]["signed_in"], False)


if __name__ == "__main__":
    unittest.main()
