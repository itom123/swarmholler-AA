from __future__ import annotations

import argparse
import tempfile
import unittest
from pathlib import Path

import proquest_cli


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


if __name__ == "__main__":
    unittest.main()
