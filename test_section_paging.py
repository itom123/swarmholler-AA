from __future__ import annotations

import re
import unittest
from pathlib import Path

import zlib_live

FRONTEND = Path(__file__).resolve().parent / "babel" / "frontend" / "src"


def read(name: str) -> str:
    return (FRONTEND / name).read_text(encoding="utf-8")


class SectionPagingTests(unittest.TestCase):
    def test_every_section_shows_the_same_number_of_records(self):
        size = int(re.search(r"SECTION_PAGE_SIZE = (\d+)", read("library/paging.ts")).group(1))
        self.assertEqual(size, 25)
        self.assertEqual(zlib_live.SEARCH_PAGE_SIZE, size)
        self.assertIn("const PAGE_SIZE = SECTION_PAGE_SIZE", read("library/live-adapter.ts"))
        self.assertIn("const PAGE = SECTION_PAGE_SIZE", read("library/demo-service.ts"))
        self.assertIn("const LIVE_PAGE_SIZE = SECTION_PAGE_SIZE", read("ui/LiveZ.tsx"))

    def test_rail_targets_exist_on_the_page(self):
        targets = set(re.findall(r"'(sec-[a-z]+)'", read("library/section-spy.ts")))
        self.assertEqual(targets, {"sec-library", "sec-zlib", "sec-index"})
        markup = read("ui/UploadedResults.tsx") + read("ui/LiveZ.tsx") + read("ui/Results.tsx")
        for target in targets:
            self.assertIn('id="%s"' % target, markup)


if __name__ == "__main__":
    unittest.main()
