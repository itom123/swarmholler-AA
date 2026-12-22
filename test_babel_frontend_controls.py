from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "babel" / "frontend" / "src"


class ResultCardControlsTests(unittest.TestCase):
    def test_local_results_keep_download_without_open_button_or_hint(self):
        source = (FRONTEND / "ui" / "UploadedResults.tsx").read_text(encoding="utf-8")
        self.assertNotIn("No Source Z download needed", source)
        self.assertNotIn("mylib-row__hint", source)
        self.assertIsNone(re.search(r"<GlassButton[^>]*>\s*Open\s*</GlassButton>", source))
        self.assertIn(">Download</a>", source)
        self.assertIn("rec--no-side", source)

    def test_local_result_hint_and_details_link_styles_are_gone(self):
        css = (FRONTEND / "live-z.css").read_text(encoding="utf-8")
        self.assertNotIn("mylib-row__hint", css)
        self.assertNotIn("sz-details-link", css)
        self.assertIn(".rec.rec--mylib.rec--no-side", css)

    def test_live_results_keep_card_title_details_without_secondary_link(self):
        source = (FRONTEND / "ui" / "LiveZ.tsx").read_text(encoding="utf-8")
        copy = (FRONTEND / "library" / "live-copy.ts").read_text(encoding="utf-8")
        self.assertNotIn("sz-details-link", source)
        self.assertNotIn("LZ.details", source)
        self.assertNotIn("details:", copy)
        self.assertIn("lookup.openRow(row)", source)


class AccountActionControlsTests(unittest.TestCase):
    def test_account_actions_use_native_buttons_instead_of_glass_layer(self):
        source = (FRONTEND / "views" / "admin" / "LiveAdmin.tsx").read_text(encoding="utf-8")
        css = (FRONTEND / "views" / "admin" / "admin.css").read_text(encoding="utf-8")
        actions = re.search(r'<div className="librarian-table-actions live-accounts-actions">(.*?)</div>', source, re.S)
        self.assertIsNotNone(actions)
        self.assertNotIn("<GlassButton", actions.group(1))
        self.assertEqual(actions.group(1).count('className="live-account-action'), 4)
        toolbar = source[source.index('className="live-accounts-toolbar"'):source.index('{poolAccounts.length === 0')]
        self.assertNotIn("<GlassButton", toolbar)
        self.assertEqual(toolbar.count('className="live-account-action"'), 2)
        self.assertIn(".live-account-action:hover:not(:disabled)", css)
        self.assertIn(".live-account-action:focus-visible", css)
        self.assertIn("flex-wrap: nowrap;", css)


if __name__ == "__main__":
    unittest.main()
