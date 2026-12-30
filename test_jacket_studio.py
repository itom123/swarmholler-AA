from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [path for path in (str(ROOT / "babel"), str(ROOT)) if path not in sys.path]

import closed_browser
import jacket_studio as studio

TITLE, AUTHORS = "Salt Harbour 1981", ["Ines Varga"]
ORDER = {"title": TITLE, "authors": AUTHORS, "kind": "book"}


def drawing(inside='<text x="90" y="400" font-size="200" fill="#ffd23f">SALT HARBOUR 1981</text><text x="90" y="1400">Ines Varga</text>', ground='<rect width="1000" height="1500" fill="#0f3b36"/>', more=""):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1500"{more}>{ground}{inside}</svg>'


class FilterTests(unittest.TestCase):
    def test_type_on_a_plain_ground_passes_and_keeps_its_place(self):
        kept = studio.cleaned(drawing('<g transform="rotate(90 5 5)"><text x="1" y="2" letter-spacing="-9">SALT <tspan fill="#fff">HARBOUR</tspan></text></g><text>1981 Ines Varga</text>', more=' onload="alert(1)"'), TITLE, AUTHORS)
        self.assertIn('transform="rotate(90 5 5)"', kept)
        self.assertIn('letter-spacing="-9"', kept)
        self.assertNotIn("onload", kept)
        self.assertEqual(studio.cleaned(kept, TITLE, AUTHORS), kept)

    def test_letters_can_be_shared_or_repeated_but_not_invented_or_lost(self):
        studio.cleaned(drawing("<text>S A L T HRBOU 198 Ines Varga S S S</text>"), TITLE, AUTHORS)
        for words in ("Salt Harbour 1981 Ines Varga Penguin", "Salt Harbour", ""):
            with self.subTest(words=words), self.assertRaises(studio.Unusable):
                studio.cleaned(drawing(f"<text>{words}</text>"), TITLE, AUTHORS)

    def test_nothing_else_can_be_drawn_or_loaded(self):
        text = "<text>Salt Harbour 1981 Ines Varga</text>"
        for inside in ("<script>1</script>", '<image href="https://made-up.example/a.png"/>', "<style>text{}</style>", '<path d="M0 0"/>', '<a href="x"/>', "<foreignObject/>", '<rect width="5" height="5" fill="#000000"/>', '<use href="#a"/>', '<text fill="url(https://made-up.example/a)">S</text>', '<text font-family="a;b:c">S</text>'):
            with self.subTest(inside=inside), self.assertRaises(studio.Unusable):
                studio.cleaned(drawing(text + inside), TITLE, AUTHORS)
        for one in (drawing(text, ground=""), drawing(text, ground='<rect fill="red"/>'), '<!DOCTYPE svg [<!ENTITY a "S">]>' + drawing(text), drawing(text) + "x", drawing(text + "<g/>" * 500), drawing(text + " " * 70_000)):
            with self.subTest(one=one[:60]), self.assertRaises(studio.Unusable):
                studio.cleaned(one, TITLE, AUTHORS)


def version(size):
    return drawing().replace('"200"', f'"{size}"')


class DesignTests(unittest.TestCase):
    def work(self, *answers):
        room, self.seen, self.folders = studio.Studio("made-up"), [], []

        def ask(folder, text, brief=studio.BRIEF):
            self.seen.append((sorted(path.name for path in folder.iterdir()), brief is studio.JURY, text))
            return answers[len(self.seen) - 1]

        make = studio.tempfile.mkdtemp
        with mock.patch.object(room, "ask", ask), mock.patch.object(studio, "sheet", side_effect=lambda drafts: b"%d" % len(drafts)), mock.patch.object(studio, "finished", side_effect=lambda one: {"of": one}), \
                mock.patch.object(studio, "ink_of", return_value="'SALT': left 90"), mock.patch.object(studio.tempfile, "mkdtemp", side_effect=lambda **more: self.folders.append(make(**more)) or self.folders[-1]), mock.patch("builtins.print"):
            try:
                return room.design(ORDER)
            finally:
                self.assertFalse(Path(self.folders[0]).exists())

    def test_a_jury_that_sees_only_pictures_chooses_after_each_round(self):
        made = self.work(f"One: {version(201)} Two: {version(202)} Bad: <svg><script/></svg>", 'My choice: {"pick": 2, "sees": "a wall", "fix": ["more air"]}', version(203) + version(204), '{"pick": 3, "fix": []}', version(205), '{"pick": 2}')
        self.assertIn('"205"', made["drawing"])
        self.assertEqual(made["of"], made["drawing"])
        self.assertEqual([is_jury for _, is_jury, _ in self.seen], [False, True] * 3)
        self.assertEqual(self.seen[-1][0], ["drafts.png", "last.png", "second.png"])
        for _, is_jury, text in self.seen:
            self.assertEqual("<svg" in text, not is_jury and text != self.seen[0][2])
        self.assertIn('"202"', self.seen[2][2])
        self.assertTrue(all(part in self.seen[2][2] for part in ("a wall", "more air", "'SALT': left 90")))
        self.assertIn('"204"', self.seen[4][2])

    def test_a_weaker_correction_does_not_replace_a_better_draft(self):
        self.assertIn('"201"', self.work(version(201), '{"pick": 1}', version(202), '{"pick": 1}', version(203), '{"pick": 1}')["drawing"])

    def test_a_missing_correction_keeps_the_jacket(self):
        self.assertIn('"201"', self.work(version(201) + version(202), '{"pick": 1}', "I would leave it.", version(203), '{"pick": 1}')["drawing"])

    def test_no_drawing_is_a_failure(self):
        with self.assertRaises(studio.Unusable):
            self.work("Sorry.")

    def test_a_jury_that_did_not_see_the_pictures_never_counts_as_a_verdict(self):
        for answer in ("Both are fine.", '{"pick": null, "sees": "I could not open drafts.png"}', '{"pick": 3}', '{"pick": true}', "[]"):
            with self.subTest(answer=answer), self.assertRaises(studio.Unusable):
                self.work(version(201) + version(202), answer)


class AskTests(unittest.TestCase):
    def ask(self, script):
        launch = studio.subprocess.Popen
        self.started = []

        def popen(command, **more):
            self.started.append((command, more))
            return launch([sys.executable, "-c", script], **more)

        with mock.patch.object(studio.subprocess, "Popen", popen), mock.patch.dict("os.environ", {"BABEL_LLM_API_KEY": "secret", "ANTHROPIC_API_KEY": "secret"}):
            return studio.Studio("made-up").ask(ROOT, "Zürich 地図")

    def test_the_designer_can_only_read_and_gets_no_secret(self):
        said = self.ask("import sys,json; print(json.dumps({'result': sys.stdin.buffer.read().decode('utf-8')}))")
        self.assertEqual(said, "Zürich 地図")
        command, more = self.started[0]
        self.assertEqual(command[command.index("--tools") + 1], "Read")
        self.assertIn("--strict-mcp-config", command)
        self.assertNotIn("secret", json.dumps(more["env"]))

    def test_a_picture_that_cannot_be_opened_stops_the_work(self):
        with self.assertRaisesRegex(studio.Away, "cannot see"):
            self.ask("import json; print(json.dumps({'result': 'Nice.', 'permission_denials': [{'tool_name': 'Read'}]}))")

    def test_a_missing_login_or_a_limit_is_not_a_failure_of_the_book(self):
        for text, kind in (("Not logged in · Please run /login", studio.Away), ("Claude usage limit reached", studio.Away), ("something else", studio.Unusable)):
            with self.subTest(text=text), self.assertRaises(kind):
                self.ask(f"import json; print(json.dumps({{'is_error': True, 'result': {text!r}}}))")


@unittest.skipUnless(closed_browser.program(), "no browser")
class PictureTests(unittest.TestCase):
    def test_the_finished_jacket_is_a_picture_in_the_colour_of_its_ground(self):
        made = studio.finished(studio.cleaned(drawing(), TITLE, AUTHORS))
        self.assertEqual((made["width"], made["height"], made["tint"]), (1067, 1600, "0f3b36"))
        self.assertEqual([width for width, _ in made["pictures"]], [160, 320, 640, 1200])

    def test_the_edges_of_the_ink_are_measured_and_a_cut_is_named(self):
        said = studio.ink_of(studio.cleaned(drawing('<text x="100" y="700" font-size="300" font-family="Arial">SH</text><text x="700" y="1200" font-size="300" font-family="Arial">Salt Harbour 1981 Ines Varga</text>'), TITLE, AUTHORS)).splitlines()
        left, right, top, bottom = (int(part.split()[-1]) for part in said[0].split(": ")[1].split(", "))
        self.assertTrue(100 <= left <= 130 and 450 <= right <= 520 and 470 <= top <= 500 and 696 <= bottom <= 710, said[0])
        self.assertNotIn("RUNS OFF", said[0])
        self.assertIn("RUNS OFF", said[1])


if __name__ == "__main__":
    unittest.main()
