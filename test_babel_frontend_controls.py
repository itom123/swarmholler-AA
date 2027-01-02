from __future__ import annotations

import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import site_icons

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "babel" / "frontend" / "src"


class FaviconTests(unittest.TestCase):
    def test_both_pages_name_icons_that_safari_can_load(self):
        for page in ("babel/frontend/index.html", "live-ui/index.html"):
            head = (ROOT / page).read_text(encoding="utf-8").split("</head>")[0]
            links = re.findall(r'<link rel="(?:apple-touch-)?icon"[^>]*href="([^"]+)"', head)
            self.assertEqual(len(links), 3, page)
            for link in links:
                self.assertIsNotNone(site_icons.find(link.split("?")[0]), link)

    def test_icon_files_are_real_images(self):
        self.assertTrue(site_icons.find("/favicon.ico").body.startswith(b"\x00\x00\x01\x00"))
        self.assertTrue(site_icons.find("/apple-touch-icon.png").body.startswith(b"\x89PNG"))
        self.assertIsNone(site_icons.find("/"))

    def test_the_guide_to_the_deep_index_has_all_its_pictures(self):
        steps = re.search(r"const STEPS = \[([^\]]+)\]", (FRONTEND / "ui" / "DeepGuide.tsx").read_text(encoding="utf-8"))[1]
        named = {f"deep-index-{step}-{shape}-{theme}.webp" for step in re.findall(r"'([a-z]+)'", steps) for shape in ("wide", "narrow") for theme in ("light", "dark")}
        self.assertEqual({path.name for path in (ROOT / "babel" / "guide").iterdir()}, named)
        for name in named:
            picture = site_icons.find(f"/guide/{name}")
            self.assertEqual((picture.mime, picture.body[8:12]), ("image/webp", b"WEBP"), name)
        for address in ("/guide/", "/guide/none.webp", "/guide/../server.py", "/guide/%2e%2e/server.py"):
            self.assertIsNone(site_icons.find(address), address)

    def test_the_book_favicon_keeps_its_colours(self):
        icon = ET.parse(FRONTEND / "favicon.svg").getroot()
        self.assertEqual(icon.get("viewBox"), "0 0 64 64")
        fills = {path.get("fill") for path in icon.findall("{*}path")}
        self.assertTrue({"#CB1B45", "#46B77C"} <= fills)


class ResultCardControlsTests(unittest.TestCase):
    def test_local_results_keep_download_without_open_button_or_hint(self):
        source = (FRONTEND / "ui" / "UploadedResults.tsx").read_text(encoding="utf-8")
        self.assertNotIn("No Source Z download needed", source)
        self.assertNotIn("mylib-row__hint", source)
        self.assertIsNone(re.search(r"<GlassButton[^>]*>\s*Open\s*</GlassButton>", source))
        self.assertIn(">Download</a>", source)

    def test_local_result_hint_and_details_link_styles_are_gone(self):
        css = (FRONTEND / "results.css").read_text(encoding="utf-8")
        self.assertNotIn("mylib-row__hint", css)
        self.assertNotIn("sz-details-link", css)

    def test_live_results_keep_card_title_details_without_secondary_link(self):
        source = (FRONTEND / "ui" / "LiveZ.tsx").read_text(encoding="utf-8")
        copy = (FRONTEND / "library" / "live-copy.ts").read_text(encoding="utf-8")
        self.assertNotIn("sz-details-link", source)
        self.assertNotIn("LZ.details", source)
        self.assertNotIn("details:", copy)
        self.assertIn("lookup.openRow(row)", source)


class BalanceTests(unittest.TestCase):
    def sheets(self):
        return {path.relative_to(FRONTEND).as_posix(): path.read_text(encoding="utf-8") for path in FRONTEND.rglob("*.css") if "components" not in path.parts}

    def test_the_main_action_is_one_piece_of_glass(self):
        for path in FRONTEND.rglob("*.tsx"):
            if "components" not in path.parts:
                self.assertNotIn("GlassActionButton", path.read_text(encoding="utf-8"), path.name)

    def test_icon_and_word_take_their_distance_from_the_tokens(self):
        sheets = self.sheets()
        for name in ("--icon-gap", "--icon-gap-lg", "--icon-gap-under"):
            self.assertRegex(sheets["app.css"], name + r": \d+px;")
        holders = {"rail.css": (".section-chip.section-chip", ".lens-tabs--orbs .lens-tab"), "ui/parts.css": (".lens-tab",), "app/shell.css": (".lens-tabs--places .lens-tab",), "results.css": (".lane-head",)}
        for sheet, selectors in holders.items():
            for selector in selectors:
                for body in re.findall(r"(?:^|\n)\s*" + re.escape(selector) + r" \{([^}]*)\}", sheets[sheet]):
                    for gap in re.findall(r"\bgap: ([^;]+);", body):
                        self.assertRegex(gap, r"^var\(--icon-gap", f"{sheet} {selector}")

    def test_the_jump_bar_of_a_phone_needs_results_and_a_held_header(self):
        rail = (FRONTEND / "ui" / "SectionRail.tsx").read_text(encoding="utf-8")
        self.assertIn("data-shown={vertical || (isHeaderHeld && !!readyKey)}", rail)
        self.assertIn("isHeaderHeld={stuck}", (FRONTEND / "ui" / "SearchScreen.tsx").read_text(encoding="utf-8"))
        phone = self.sheets()["rail.css"].split("@media (max-width: 1023px) {", 1)[1].split("\n}\n", 1)[0]
        self.assertRegex(phone, r"\.rail \{[^}]*position: fixed;[^}]*visibility: hidden;")

    def test_the_held_header_and_the_page_share_one_ground_without_fixed_attachment(self):
        sheets = self.sheets()
        rules = re.findall(r"([^{}]+)\{([^{}]*)\}", sheets["app.css"])
        fixed = [selector.strip() for selector, body in rules if "background-attachment: fixed" in body]
        self.assertEqual(fixed, ["body"])
        ground = dict((selector.strip(), body) for selector, body in rules)
        self.assertIn("background-size: 100% 100lvh;", ground["body::before,\n.bar,\n.rail"])
        self.assertRegex(ground["body::before"], r"position: fixed;[^}]*height: 100lvh;")
        self.assertIn("isolation: isolate;", ground["body"])
        phone = sheets["rail.css"].split("@media (max-width: 1023px) {", 1)[1].split("\n}\n", 1)[0]
        self.assertRegex(phone, r"\.rail \{[^}]*background-position: 0 calc\(-1 \* var\(--bar-h, 0px\)\);")
        self.assertRegex(sheets["ui/reader.css"], r":root\[data-reading\] body::before \{\s*display: none;")

    def test_the_plus_is_centred_in_the_ring_and_not_in_the_larger_orb(self):
        ring = re.search(r"\n\.section-chip__orb \{([^}]*)\}", self.sheets()["rail.css"])[1]
        self.assertIn("grid-template: 100% / 100%;", ring)
        self.assertIn("place-items: center;", ring)

    def test_every_source_draws_its_orb_itself(self):
        orb = (FRONTEND / "ui" / "SourceOrb.tsx").read_text(encoding="utf-8")
        self.assertNotIn("var(", orb)
        self.assertNotIn("currentColor", orb)
        for use in ("SectionRail", "SectionFilter", "SectionHead"):
            self.assertIn("<SourceOrb ", (FRONTEND / "ui" / f"{use}.tsx").read_text(encoding="utf-8"))

    def test_copies_shows_its_deep_stage_in_white_only(self):
        orb = (FRONTEND / "ui" / "SourceOrb.tsx").read_text(encoding="utf-8")
        rail = self.sheets()["rail.css"]
        light = "".join(re.findall(r"--white-[a-z]+:[^;]+;", rail))
        self.assertEqual(len(re.findall(r"--white-[a-z]+:", light)), 6)
        cards = [rule for rule in re.findall(r"\.rec--proquest \{([^}]*)\}", self.sheets()["results.css"]) if re.search(r"color|background|border|shadow", rule)]
        self.assertEqual(len(cards), 2)
        for part in (orb.split("function WhiteOrb", 1)[1], light, *cards):
            greys = re.findall(r"#([0-9a-f]{3,6})\b", part) + re.findall(r"rgba\((\d+, \d+, \d+),", part)
            self.assertTrue(greys)
            for grey in greys:
                parts = grey.split(", ") if "," in grey else re.findall("." * (len(grey) // 3), grey)
                self.assertEqual(len(set(parts)), 1, grey)

    def test_copies_tells_its_stage_and_deepens_also_when_it_is_the_only_source(self):
        bar = (FRONTEND / "ui" / "SectionFilter.tsx").read_text(encoding="utf-8")
        self.assertIn("data-copies-deep={gleams || undefined}", bar)
        self.assertIn("(copiesDeepen && id === 'sec-copies')", bar)
        self.assertIn('role="status">{isCopiesPressed && T.copiesStage[copiesStage]}', bar)
        copy = (FRONTEND / "library" / "copy.ts").read_text(encoding="utf-8")
        self.assertRegex(copy, r"copiesStage: \{ off: '[^']+', on: '[^']+', deep: '[^']+' \}")
        screen = (FRONTEND / "ui" / "SearchScreen.tsx").read_text(encoding="utf-8")
        self.assertIn("data-copies-stage={copiesDeep ? 'deep' : 'on'}", screen)
        self.assertIn("copiesDeepen={proquestReady}", screen)

    def test_each_proquest_result_has_the_signpost_and_no_other_result_has_it(self):
        lane = (FRONTEND / "ui" / "ProQuest.tsx").read_text(encoding="utf-8")
        card = lane.split("function ProQuestCard", 1)[1]
        self.assertIn('className="signpost" role="img" aria-label={PQ.sign}', card)
        self.assertLess(card.index('className="rec__n">{n}</span>'), card.index('className="signpost"'))
        self.assertLess(card.index('className="signpost"'), card.index('className="rec__body"'))
        self.assertRegex(self.sheets()["rail.css"], r"\n\.signpost \{[^}]*grid-area: sign;")
        self.assertIn("'sec-copies': { label: 'Copies', name: 'Many Copies', icon: CopiesIcon, tone: 'copies', deep: PROQUEST_ORB }", (FRONTEND / "ui" / "section-look.tsx").read_text(encoding="utf-8"))
        for other in ("ManyCopies", "Results", "LiveZ"):
            self.assertNotIn("signpost", (FRONTEND / "ui" / f"{other}.tsx").read_text(encoding="utf-8").lower())

    def test_proquest_capture_label_is_short_and_shares_download_width(self):
        for root in (FRONTEND, ROOT / "live-ui" / "src"):
            copy = (root / "library" / "live-copy.ts").read_text(encoding="utf-8")
            self.assertIn("capture: 'Capture',", copy)
            self.assertIn("capturing: 'Capturing',", copy)
            self.assertNotIn("Capture PDF", copy)
            styles = (root / "results.css").read_text(encoding="utf-8")
            self.assertNotIn("min-width: 196px", styles)
            self.assertIn(".rec--proquest .found:not(:has(> .found__why)) > :is(a, button)[data-main]", styles)
        lane = (FRONTEND / "ui" / "ProQuest.tsx").read_text(encoding="utf-8")
        self.assertIn("const CAPTURE = { download: PQ.capture, coming: PQ.capturing }", lane)


class SpellingSuggestionTests(unittest.TestCase):
    def test_suggestion_sits_beside_the_status_in_the_search_bar(self):
        source = (FRONTEND / "ui" / "SearchArea.tsx").read_text(encoding="utf-8")
        row = source[source.index('className="bar__status"'):source.index('className="bar__end"')]
        self.assertLess(row.index("{status}"), row.index("<DidYouMean"))
        self.assertIn("lib.lit && lib.suggestion", row)
        screen = (FRONTEND / "ui" / "SearchScreen.tsx").read_text(encoding="utf-8")
        self.assertRegex(screen, r"<SearchBar [^\n]*onSuggest=\{onSuggest\}")

    def test_suggestion_is_not_repeated_below_other_results(self):
        source = (FRONTEND / "ui" / "Results.tsx").read_text(encoding="utf-8")
        self.assertNotIn("didyou", source)
        self.assertNotIn("suggestion", source)


SEE_THROUGH_SURFACES = {
    "app.css": [".job", ".callout--warn", ".callout--crit"],
    "results.css": [".rec"],
    "app/shell.css": [".notice--info", ".notice--good"],
    "views/admin/admin.css": [".librarian-table tr[data-selected] td"],
    "views/member/member.css": [
        ".mb-drop",
        ".mb-drop:hover, .mb-drop:focus-within, .mb-drop[data-active='true']",
        ".mb-item[data-selected]",
    ],
    "views/studio/studio.css": [".db-object:hover", ".db-object[aria-current]", ".db-grid tr[data-row]:hover td"],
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
        source = (FRONTEND / "views" / "admin" / "sources.tsx").read_text(encoding="utf-8")
        for plain in ("<button", "<input", "<select", "<textarea"):
            self.assertNotIn(plain, source)
        for action in ("SZ.probe,", "SZ.resetOne,", "SZ.signInAgain,", "SZ.remove,"):
            self.assertIn("label: " + action, source)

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

    def test_an_author_field_leaves_room_for_its_remove_button(self):
        source = (FRONTEND / "views" / "member" / "index.tsx").read_text(encoding="utf-8")
        row = source[source.index('className="mb-author"'):]
        row = row[:row.index("</div>")]
        field = re.search(r'className="([^"]*)"', own_attributes(next(opening_tags(row, "GlassField")))).group(1).split()
        self.assertLessEqual({"min-w-0", "!shrink"}, set(field))
        button = re.search(r'className="([^"]*)"', own_attributes(next(opening_tags(row, "GlassButton")))).group(1).split()
        self.assertIn("w-12", button)
        self.assertFalse({"shrink", "!shrink"} & set(button))

    def test_the_sources_are_chosen_in_one_glass_bar(self):
        area = (FRONTEND / "ui" / "SearchArea.tsx").read_text(encoding="utf-8")
        self.assertNotIn("GlassStrip", area)
        self.assertNotIn("sourceLabel", area)
        bar = (FRONTEND / "ui" / "SectionFilter.tsx").read_text(encoding="utf-8")
        self.assertIn("<GlassButtonGroupItem key={id} aria-pressed={shown} aria-busy=", bar)
        lane = (FRONTEND / "ui" / "ManyCopies.tsx").read_text(encoding="utf-8")
        self.assertNotRegex(lane, r"<(?:button|select|input)\b")

    def test_a_filter_bar_never_scrolls(self):
        finder = (FRONTEND / "finder.css").read_text(encoding="utf-8")
        rules = re.findall(r"^\s*[^{}\n]*\.finder__tabs[^{}\n]*\{([^}]*)\}", finder, re.M)
        self.assertGreaterEqual(len(rules), 2)
        for rule in rules:
            self.assertNotIn("overflow", rule)
        admin = (FRONTEND / "views" / "admin" / "admin.css").read_text(encoding="utf-8")
        self.assertRegex(admin, r"\.librarian-tabs \{[^}]*overflow: auto hidden;")

    def test_see_through_fills_behind_glass_are_layers_not_background_colours(self):
        for path, selectors in SEE_THROUGH_SURFACES.items():
            css = (FRONTEND / path).read_text(encoding="utf-8")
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


def own_sources(root, *suffixes):
    return [path for path in root.rglob("*") if path.suffix in suffixes and "components" not in path.parts]


class DesignRuleTests(unittest.TestCase):
    ROOTS = (FRONTEND, ROOT / "live-ui" / "src")

    def test_the_owner_rule_is_written_down(self):
        rule = "AVOID UNNECESSARY SECONDARY LABELS AND DESCRIPTIONS. LET THE LAYOUT DO THE EXPLAINING."
        self.assertIn(rule, (ROOT / "AGENTS.md").read_text(encoding="utf-8"))

    def test_more_actions_are_three_dots(self):
        for root in self.ROOTS:
            for path in own_sources(root, ".ts", ".tsx"):
                with self.subTest(path=path.relative_to(ROOT)):
                    self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?i)more actions")

    def test_every_strip_of_tabs_lies_on_glass(self):
        for root in self.ROOTS:
            users = [path.name for path in own_sources(root, ".tsx") if "<GlassTabs" in path.read_text(encoding="utf-8")]
            self.assertEqual(users, ["GlassStrip.tsx"])
            strip = (root / "ui" / "GlassStrip.tsx").read_text(encoding="utf-8")
            self.assertRegex(strip, r'data-glass-host="">\s*<GlassLayer swell=\{false\} />\s*<GlassTabs')

    def test_the_repositories_pages_have_no_plain_button(self):
        for path in (FRONTEND / "views" / "admin" / "repositories").glob("*.tsx"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"<(?:button|select|input)\b", path.name)

    def test_controls_carry_no_descriptions(self):
        for root in self.ROOTS:
            for path in own_sources(root, ".tsx"):
                with self.subTest(path=path.relative_to(ROOT)):
                    self.assertNotRegex(path.read_text(encoding="utf-8"), r"\s(?:description|lead|kicker|eyebrow)=")

    def test_every_glass_field_uses_the_same_shadow(self):
        for root in self.ROOTS:
            users = [path.name for path in own_sources(root, ".tsx") if re.search(r"import \{[^}]*\bGlassInput\b", path.read_text(encoding="utf-8"))]
            self.assertEqual(users, ["GlassField.tsx"])
            self.assertIn("optics={CONTROL_SHADOW}", (root / "ui" / "GlassField.tsx").read_text(encoding="utf-8"))

    def test_the_first_tab_is_called_profile(self):
        self.assertIn("profile: 'Profile'", (FRONTEND / "app" / "copy.ts").read_text(encoding="utf-8"))
        for path in own_sources(FRONTEND, ".ts", ".tsx"):
            self.assertNotIn("Profile home", path.read_text(encoding="utf-8"), path.name)

    def test_one_clear_button_in_a_search_field(self):
        css = (FRONTEND / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"input\[type='search'\]::-webkit-search-cancel-button \{\s*appearance: none;")

    def test_a_focus_ring_keeps_the_shape_of_its_control(self):
        for root in self.ROOTS:
            for path in own_sources(root, ".css"):
                css = re.sub(r"@layer base \{.*?\n\}", "", path.read_text(encoding="utf-8"), flags=re.S)
                for rule in re.findall(r"focus-visible[^{}]*\{([^}]*)\}", css):
                    self.assertNotIn("border-radius", rule, path.name)

    def test_no_effect_overwrites_what_the_reader_types(self):
        for name in ("views/admin/index.tsx", "views/member/index.tsx", "ui/LiveControls.tsx"):
            source = (FRONTEND / name).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"useEffect\(\(\) => (?:set|replace)", name)
        for name in ("views/admin/settings.tsx", "views/admin/sources.tsx", "ui/LiveControls.tsx"):
            self.assertNotIn("<NumberRow", (FRONTEND / name).read_text(encoding="utf-8"), name)
        self.assertIn("const shown = typed ?? (money ? saved.toFixed(2) : String(saved))", (FRONTEND / "ui" / "parts.tsx").read_text(encoding="utf-8"))

    def test_glass_starts_before_the_kit_needs_it(self):
        for root in self.ROOTS:
            kit = root / "components" / "liquid-glass"
            engine = (kit / "engine.ts").read_text(encoding="utf-8")
            for name in ("VERTEX", "FRAGMENT", "MIX"):
                self.assertRegex(engine, rf"(?m)^const {name} = `")
            for path in kit.glob("*.ts*"):
                for source in re.findall(r"from '([^']*/engine)'", path.read_text(encoding="utf-8")):
                    self.assertEqual(source, "./engine", path.name)
            self.assertIn("source === './engine'", (root.parent / "vite.config.ts").read_text(encoding="utf-8"))
            self.assertIn("<GlassStart>", (root / "main.tsx").read_text(encoding="utf-8"))

    def test_the_kit_starts_with_the_canvas_and_the_program_that_we_make_ahead(self):
        for root in self.ROOTS:
            engine = (root / "components" / "liquid-glass" / "engine.ts").read_text(encoding="utf-8")
            start = (root / "ui" / "glass-start.ts").read_text(encoding="utf-8")
            begin = engine[engine.index("function createEngine()"):]
            begin = begin[:begin.index("  gl.useProgram(program)\n")]
            options = re.search(r"CONTEXT: WebGLContextAttributes = (\{[^}]*\})", start).group(1)
            self.assertIn(f"  const glCanvas = document.createElement('canvas')\n  const gl = glCanvas.getContext('webgl2', {options})\n", begin)
            self.assertEqual(begin.count("document.createElement("), 1)
            steps = re.findall(r"compile\(gl\.\w+, (\w+)\)|gl\.(\w+Program|attachShader)\(([^)]*)\)", begin)
            self.assertEqual([" ".join(filter(None, step)) for step in steps], ["VERTEX", "FRAGMENT", "createProgram", "attachShader program, vs", "attachShader program, fs", "linkProgram program"])
            self.assertIn("if (engine === undefined) engine = createEngine()", engine)

    def test_the_reader_stands_in_for_each_part_that_its_borrowed_controls_import(self):
        config = (FRONTEND.parent / "vite.config.ts").read_text(encoding="utf-8")
        stands_in = re.search(r"const STANDS_IN = /(.*)/\n", config).group(1).replace("\\/", "/")
        adopted = (FRONTEND / "reader-glass" / "adopt.tsx").read_text(encoding="utf-8")
        given = set(re.findall(r"\w+ as (\w+)", adopted[adopted.index("export { "):]))
        wanted = set()
        for name in ("Switch", "Checkbox", "RangeSlider"):
            source = (FRONTEND / "components" / "liquid-glass" / "controls" / f"{name}.tsx").read_text(encoding="utf-8")
            for names, module in re.findall(r"(?m)^import \{ ([^}]*) \} from '((?:@ui-sdk/react|\.\.)/[^']+)'", source):
                self.assertRegex(module, stands_in, name)
                wanted |= {part.split(" as ")[0] for part in names.split(", ")}
        self.assertEqual(wanted, given)

    def test_the_kit_has_only_the_shader_programs_that_we_know(self):
        for root in self.ROOTS:
            engine = (root / "components" / "liquid-glass" / "engine.ts").read_text(encoding="utf-8")
            self.assertEqual(engine.count("gl.createProgram()"), 3)
            self.assertIn("const wanted = face || r?.tab || m.frame ? facedOf() : plain", engine)

    def test_no_page_asks_for_the_slow_shader_program(self):
        for root in self.ROOTS:
            start = (root / "ui" / "glass-start.ts").read_text(encoding="utf-8")
            self.assertIn("view.lens = (refresh) => frameToLine(lens(refresh))", start)
            given = {
                path.name: re.findall(r"\bsurface=\S+", path.read_text(encoding="utf-8"))
                for path in own_sources(root, ".tsx")
            }
            self.assertEqual({name: found for name, found in given.items() if found}, {"GlassStart.tsx": ['surface="liquid">']})
            for path in own_sources(root, ".ts", ".tsx"):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"GlassTabBar|\.prepare\(", path.name)

    def test_the_rim_line_knows_a_dark_frame(self):
        for root in self.ROOTS:
            surface = (root / "components" / "liquid-glass" / "glass-surface.tsx").read_text(encoding="utf-8")
            caps = dict(re.findall(r"(?m)^  (light|dark): \{.*hairlineCap: ([\d.]+) \},$", surface))
            self.assertEqual(float(caps["dark"]), 0)
            self.assertGreater(float(caps["light"]), 0)


class SharedPageTests(unittest.TestCase):
    def test_both_pages_share_the_same_files(self):
        from tools import shared_ui

        self.assertEqual(shared_ui.different(), [], "Run: python tools/shared_ui.py")

    def test_only_the_member_page_has_a_vault(self):
        direct = (ROOT / "live-ui" / "src" / "App.tsx").read_text(encoding="utf-8")
        member = (FRONTEND / "App.tsx").read_text(encoding="utf-8")
        self.assertIn("<SearchScreen adapter={adapter} liveApi={liveApi} />", direct)
        self.assertRegex(member, r"<SearchScreen [^\n]*vault=\{vault\}")

    def test_only_the_library_page_knows_the_repositories(self):
        admin = (FRONTEND / "views" / "admin" / "index.tsx").read_text(encoding="utf-8")
        self.assertIn("path: '/admin/repositories', feature: 'repositories'", admin)
        self.assertIn("!('feature' in item) || beta?.includes(item.feature)", admin)
        direct = ROOT / "live-ui" / "src"
        for path in own_sources(direct, ".ts", ".tsx"):
            self.assertNotIn("api/v2/repositories", path.read_text(encoding="utf-8"), path.name)
        self.assertFalse((direct / "library" / "repositories.ts").exists())
        for lane in ("repositories=", "notes="):
            self.assertNotIn(lane, (direct / "App.tsx").read_text(encoding="utf-8"))
        library = (FRONTEND / "App.tsx").read_text(encoding="utf-8")
        self.assertIn("useRepositorySearch(seesRepositories)", library)
        self.assertIn("!!s.beta?.includes('repositories')", library)

    def test_the_direct_page_keeps_its_button_and_its_question(self):
        live = (FRONTEND / "ui" / "LiveZ.tsx").read_text(encoding="utf-8")
        screen = (FRONTEND / "ui" / "SearchScreen.tsx").read_text(encoding="utf-8")
        self.assertIn("const desk = vault && ", live)
        self.assertIn(": <LiveAction row={row} lookup={lookup} gate={gate} />", live)
        self.assertIn(": <LiveAnswers lookup={lookup} row={row} />", live)
        self.assertIn(": lookup.confirmFetch}", live)
        for name in ("LiveAction", "LiveAnswers"):
            body = live[live.index("function %s(" % name):]
            body = body[:body.index("\n}\n")]
            self.assertIn("if (local) void lookup.openLocal(row); else lookup.askFetch(row)", body)
            self.assertIn("{local ? LZ.open : LZ.download}", body)
        plain = screen[screen.index("if (!vault) {"):]
        plain = plain[:plain.index("return")]
        self.assertIn("toast(already ? T.note.already : T.toast.queued, { description: title, action: show })", plain)

    def test_one_notice_follows_a_download_to_its_end(self):
        screen = (FRONTEND / "ui" / "SearchScreen.tsx").read_text(encoding="utf-8")
        self.assertIn("const notice = { id: job_id, description: title, ", screen)
        self.assertIn("const notice = { description: job.title, ...(known && { id: job.id }) }", screen)
        self.assertIn("toast.error(T.toast.failed, { ...notice, action: undefined })", screen)

    def test_page_logic(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        for tests in ("test_page_logic.mjs", "test_upload_pieces.mjs", "test_found_books.mjs", "test_reader_glass.mjs"):
            with self.subTest(tests):
                done = subprocess.run([node, "--no-warnings", "--test", tests], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
                if "ERR_UNKNOWN_FILE_EXTENSION" in done.stdout + done.stderr:
                    self.skipTest("Node.js cannot run TypeScript")
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
