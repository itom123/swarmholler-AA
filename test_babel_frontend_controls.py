from __future__ import annotations

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "babel" / "frontend" / "src"


class FaviconTests(unittest.TestCase):
    def test_single_file_build_inlines_the_book_favicon(self):
        page = (FRONTEND.parent / "index.html").read_text(encoding="utf-8")
        head, body = page.split("</head>")
        self.assertIn('rel="icon" type="image/svg+xml" href="/src/favicon.svg?inline"', head)
        self.assertNotIn("favicon.svg", body)
        icon = ET.parse(FRONTEND / "favicon.svg").getroot()
        self.assertEqual(icon.get("viewBox"), "0 0 64 64")
        fills = {path.get("fill") for path in icon.findall("{*}path")}
        self.assertTrue({"#CB1B45", "#000000"} <= fills)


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


class SpellingSuggestionTests(unittest.TestCase):
    def test_suggestion_sits_beside_the_status_in_the_search_bar(self):
        source = (FRONTEND / "ui" / "SearchArea.tsx").read_text(encoding="utf-8")
        row = source[source.index('className="bar__status"'):source.index('className="bar__end"')]
        self.assertLess(row.index("{status}"), row.index("<DidYouMean"))
        self.assertIn("lib.lit && lib.suggestion", row)
        app = (FRONTEND / "App.tsx").read_text(encoding="utf-8")
        self.assertRegex(app, r"<SearchBar [^\n]*onSuggest=\{onSuggest\}")

    def test_suggestion_is_not_repeated_below_other_results(self):
        source = (FRONTEND / "ui" / "Results.tsx").read_text(encoding="utf-8")
        self.assertNotIn("didyou", source)
        self.assertIn("onSuggest && !compact ? lib.suggestion : null", source)


SEE_THROUGH_SURFACES = {
    "babel/frontend/src/app.css": [".job", ".rec", ".callout--warn", ".callout--crit"],
    "babel/frontend/src/app/shell.css": [".notice--info", ".notice--good"],
    "babel/frontend/src/views/admin/admin.css": [
        ".librarian-request-card",
        ".librarian-table tbody tr:hover td",
        ".librarian-row-private td",
        ".librarian-table tbody tr[data-selected] td",
    ],
    "babel/frontend/src/views/member/member.css": [
        ".mb-drop",
        ".mb-drop:hover, .mb-drop:focus-within, .mb-drop[data-active='true']",
        ".mb-suggestion-list",
        ".mb-worker",
        ".mb-file-pill",
        ".mb-item-card[data-selected]",
    ],
    "babel/frontend/src/views/studio/studio.css": [".db-filter"],
    "live-ui/src/app.css": [
        ".job",
        ".rec",
        ".live-entry",
        ".callout--warn",
        ".callout--crit",
        ".live-privacy",
        ".live-state",
        ".live-state--empty",
        ".live-confirm",
    ],
}


def opening_tags(source, name):
    for match in re.finditer(rf"<{name}\b", source):
        index, depth = match.end(), 0
        while depth or source[index] != ">":
            depth += {"{": 1, "}": -1}.get(source[index], 0)
            index += 1
        yield source[match.start():index]


def own_attributes(tag):
    depth, kept = 0, []
    for char in tag:
        depth -= char == "}"
        if not depth:
            kept.append(char)
        depth += char == "{"
    return "".join(kept)


class LiquidGlassControlsTests(unittest.TestCase):
    def test_account_actions_are_liquid_glass(self):
        source = (FRONTEND / "views" / "admin" / "LiveAdmin.tsx").read_text(encoding="utf-8")
        css = (FRONTEND / "views" / "admin" / "admin.css").read_text(encoding="utf-8")
        actions = re.search(r'<div className="librarian-table-actions live-accounts-actions">(.*?)</div>', source, re.S)
        self.assertIsNotNone(actions)
        self.assertEqual(actions.group(1).count("<GlassButton"), 4)
        self.assertNotIn("<button", actions.group(1))
        toolbar = source[source.index('className="live-accounts-toolbar"'):source.index('{poolAccounts.length === 0')]
        self.assertEqual(toolbar.count("<GlassButton"), 2)
        self.assertNotIn("<button", toolbar)
        self.assertIn("flex-wrap: nowrap;", css)

    def test_menu_triggers_do_not_wrap_a_glass_button(self):
        for root in (FRONTEND, ROOT / "live-ui" / "src"):
            for path in root.rglob("*.tsx"):
                if "liquid-glass" in path.parts:
                    continue
                with self.subTest(path=path.name):
                    source = path.read_text(encoding="utf-8")
                    self.assertIsNone(re.search(r"<Glass\w*Trigger asChild[^>]*>\s*<GlassButton\b", source))

    def test_focused_page_container_draws_no_outline(self):
        css = (FRONTEND / "app" / "shell.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.route-page:focus \{\s*outline: none;\s*\}")

    def test_see_through_fills_behind_glass_are_layers_not_background_colours(self):
        for path, selectors in SEE_THROUGH_SURFACES.items():
            css = (ROOT / path).read_text(encoding="utf-8")
            for selector in selectors:
                with self.subTest(path=path, selector=selector):
                    rules = re.findall(rf"^{re.escape(selector)} \{{([^}}]*)\}}", css, re.M)
                    fills = [fill for rule in rules for fill in re.findall(r"background(?:-color)?:\s*([^;}]+)", rule)]
                    self.assertTrue(fills)
                    for fill in fills:
                        self.assertTrue(fill.startswith("linear-gradient("), fill)

    def test_tinted_glass_buttons_have_a_colour_to_tint(self):
        styles = "".join(path.read_text(encoding="utf-8") for path in FRONTEND.rglob("*.css"))
        for path in FRONTEND.rglob("*.tsx"):
            if "liquid-glass" in path.parts:
                continue
            for tag in opening_tags(path.read_text(encoding="utf-8"), "GlassButton"):
                attributes = own_attributes(tag)
                if 'material="tinted"' not in attributes:
                    continue
                with self.subTest(path=path.name, tag=tag):
                    self.assertIn("className=", attributes)
                    literal = re.search(r'className="([^"]*)"', attributes)
                    if literal:
                        self.assertTrue(
                            any(
                                name.startswith("bg-") or re.search(rf"\.{re.escape(name)}\b[^{{}}]*\{{[^}}]*background", styles)
                                for name in literal.group(1).split()
                            )
                        )


if __name__ == "__main__":
    unittest.main()
