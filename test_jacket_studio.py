from __future__ import annotations

import json
import sys
import threading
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


def colouring(*ways):
    return json.dumps({"ways": [{"colours": dict(zip(("#0f3b36", "#ffd23f"), way))} for way in ways]})


PLAIN = colouring(("#0f3b36", "#ffd23f"))


class DesignTests(unittest.TestCase):
    def work(self, designers, verdicts, strangers=None, colours=None, choices=None):
        colours, choices = iter(colours or [PLAIN] * 2), iter(choices or [{1: "print"}] * 2)
        room, self.seen, self.folders, self.judged = studio.Studio("made-up"), [], [], []
        guard, sizes, verdicts, strangers = threading.Lock(), iter(range(201, 299)), iter(verdicts), iter(strangers or [])

        def ask(folder, text, brief=studio.BRIEF):
            with guard:
                self.seen.append((brief.stem, text))
                count = len(self.judged[-1]) if self.judged else 0
                if brief is studio.READER:
                    told = next(strangers, {"title": TITLE, "author": AUTHORS[0]})
                    return json.dumps({"jackets": [{"number": number, "first": "a wall", **told} for number in range(1, count + 1)]})
                if brief is studio.COLOURS:
                    return next(colours)
                if brief is studio.JURY:
                    said = next(choices if "Judge only the colour" in text else verdicts)
                    if isinstance(said, str):
                        return said
                    return "I say: " + json.dumps({"jackets": [{"number": number, "verdict": said.get(number, "reject"), "sees": f"number {number}", "fix": f"mend {number}"} for number in range(1, count + 1)], "order": list(said), "missing": "It has no idea."})
                answer = designers(text) if callable(designers) else designers
                return answer if isinstance(answer, str) else "".join(version(next(sizes)) for _ in range(answer))

        make = studio.tempfile.mkdtemp
        with mock.patch.object(room, "ask", ask), mock.patch.object(studio, "sheet", side_effect=lambda jackets: self.judged.append(jackets) or b""), mock.patch.object(studio, "finished", side_effect=lambda one: {"of": one}), \
                mock.patch.object(studio, "ink_of", return_value="'SALT': left 90"), mock.patch.object(studio, "title_leads", side_effect=lambda one, _: '"299"' not in one), \
                mock.patch.object(studio.tempfile, "mkdtemp", side_effect=lambda **more: self.folders.append(make(**more)) or self.folders[-1]), mock.patch("builtins.print"):
            try:
                return room.design(ORDER)["drawing"]
            finally:
                self.assertFalse(Path(self.folders[0]).exists())

    def requests(self, who):
        return [text for stem, text in self.seen if stem == who]

    def test_three_designers_start_from_different_places_and_two_jackets_are_worked_on(self):
        made = self.work(2, [{2: "develop", 5: "develop", 1: "develop"}, {4: "print"}])
        self.assertEqual(made, self.judged[1][3])
        self.assertEqual([len(jackets) for jackets in self.judged], [6, 6, 1, 1, 1])
        first, later = self.requests("jacket-brief")[:3], self.requests("jacket-brief")[3:]
        self.assertTrue(all(any(start in text for text in first) for start in studio.STARTS))
        self.assertEqual(self.judged[1][:2], [self.judged[0][1], self.judged[0][4]])
        self.assertEqual({number for number in (2, 5) if any(f"mend {number}" in text and self.judged[0][number - 1] in text for text in later)}, {2, 5})
        self.assertTrue(all("a wall" in text and "'SALT': left 90" in text for text in later))

    def test_the_stranger_does_not_know_the_book_and_the_director_does_not_see_the_drawings(self):
        self.work(2, [{1: "develop"}, {1: "print"}])
        self.assertTrue(all("Salt" not in text and "Varga" not in text for text in self.requests("jacket-reader")))
        verdicts = self.requests("jacket-jury")
        self.assertFalse(any("<svg" in text for text in verdicts))
        self.assertEqual(["a wall" in text for text in verdicts], [True, True, False, False])

    def test_a_good_jacket_gets_one_more_round_and_an_earlier_version_can_win(self):
        made = self.work(2, [{1: "develop"}, {3: "develop"}, {1: "print"}])
        self.assertEqual(made, self.judged[1][2])
        self.assertEqual(len(self.judged[2]), 3)

    def test_a_colourist_changes_only_the_colours_of_the_approved_form(self):
        first, second = colouring(("#DAC9A6", "#563F2E"), ("#fcfaf2", "#cb1b45")), colouring(("#69b0ac", "#1c1c1c"), ("#dac9a6", "#eeeeee"))
        made = self.work(2, [{1: "develop"}, {1: "print"}], colours=[first, second], choices=[{2: "develop"}, {2: "print"}])
        form = self.judged[1][0]
        self.assertEqual(made, form.replace("#0f3b36", "#69b0ac").replace("#ffd23f", "#1c1c1c"))
        self.assertEqual([len(jackets) for jackets in self.judged[3:]], [2, 2])
        self.assertEqual(self.judged[4][0], self.judged[3][1])
        asked = self.requests("jacket-colour")
        self.assertIn("#0f3b36, #ffd23f", asked[0])
        self.assertTrue("mend 2" in asked[1] and "#fcfaf2, #cb1b45" in asked[1] and "mend 2" not in asked[0])

    def test_the_first_colours_stay_if_the_second_turn_is_not_better(self):
        made = self.work(2, [{1: "develop"}, {1: "print"}], colours=[colouring(("#dac9a6", "#563f2e")), "No idea."], choices=[{1: "develop"}])
        self.assertIn("#dac9a6", made)

    def test_colours_that_the_director_rejects_are_not_printed(self):
        with self.assertRaisesRegex(studio.Unusable, "all colours"):
            self.work(2, [{1: "develop"}, {1: "print"}], choices=[{}, {}])

    def test_an_approved_jacket_is_not_lost_in_a_later_round(self):
        made = self.work(2, [{5: "print", 1: "develop"}, {2: "develop"}, {1: "develop"}])
        self.assertEqual(made, self.judged[0][4])
        self.assertEqual(len(self.requests("jacket-brief")), 6)

    def test_nothing_is_printed_if_the_director_rejects_everything(self):
        with self.assertRaisesRegex(studio.Unusable, "sent back all"):
            self.work(2, [{}, {}])
        self.assertEqual(len(self.judged), 2)
        self.assertNotIn("It has no idea.", "".join(self.requests("jacket-brief")[:3]))
        self.assertTrue(all("It has no idea." in text for text in self.requests("jacket-brief")[3:]))

    def test_a_jacket_that_a_stranger_cannot_read_is_never_printed(self):
        wrong = {"title": "Something Else", "author": AUTHORS[0]}
        with self.assertRaises(studio.Unusable):
            self.work(2, [{1: "print"}] * 6, [wrong] * 6)

    def test_a_jacket_that_the_author_rules_is_not_even_shown(self):
        self.work(lambda text: version(299) + version(201), [{1: "develop"}, {1: "print"}])
        self.assertFalse(any('"299"' in one for jackets in self.judged for one in jackets))

    def test_one_designer_can_fail_but_not_all(self):
        self.work(lambda text: "Sorry." if studio.STARTS[0] in text else version(201), [{1: "develop"}, {1: "print"}])
        self.assertEqual(len(self.judged[0]), 2)
        with self.assertRaises(studio.Unusable):
            self.work("Sorry.", [])

    def test_a_director_who_did_not_see_the_pictures_never_counts(self):
        for answer in ("All are fine.", '{"jackets": []}', '{"jackets": [{"number": 1, "verdict": "print"}]}', json.dumps({"jackets": [{"number": number, "verdict": "good"} for number in range(1, 7)]})):
            with self.subTest(answer=answer), self.assertRaises(studio.Unusable):
                self.work(2, [answer])


class ColourTests(unittest.TestCase):
    def test_a_colouring_needs_a_new_colour_for_each_task_and_enough_contrast(self):
        form = drawing('<text fill="#FFD23F">Salt</text><text fill="#0f3b36">Harbour</text><text stroke="#ffffff">1981 Ines Varga</text>')
        self.assertEqual(studio.colours_of(form), ["#0f3b36", "#ffd23f", "#ffffff"])
        good = {"#0F3B36": "#DAC9A6", "#ffd23f": "#563f2e", "#ffffff": "#006284"}
        made = studio.coloured(form, {"colours": good})
        self.assertEqual(studio.colours_of(made), ["#dac9a6", "#563f2e", "#006284"])
        self.assertIn('<text fill="#dac9a6">Harbour', made)
        for change in ({"#ffffff": "#563f2e"}, {"#ffffff": "#c0a880"}, {"#ffffff": "red"}, {"#ffffff": 'url("x")'}):
            with self.subTest(change=change):
                self.assertIsNone(studio.coloured(form, {"colours": {**good, **change}}))
        for way in ({"colours": {"#0f3b36": "#dac9a6"}}, {"colours": []}, {}, None):
            with self.subTest(way=way):
                self.assertIsNone(studio.coloured(form, way))


class ReadingTests(unittest.TestCase):
    def test_a_stranger_reads_the_title_and_the_author(self):
        for title, author, expected in (("SALT HARBOUR 1981", "Ines Varga", True), ("Salt Harbour, 1981. At first I saw SALT", "INES VARGA (in pink)", True), ("Salt", "Ines Varga", False), ("1981", "Ines Varga", False), ("Salt Harbour 1981", "", False), (None, None, False)):
            with self.subTest(title=title, author=author):
                self.assertEqual(studio.is_read({"title": title, "author": author}, TITLE, AUTHORS), expected)
        self.assertTrue(studio.is_read({"title": "Salt Harbour", "author": "Ines Varga"}, TITLE, AUTHORS))
        self.assertFalse(studio.is_read({"title": "Salt Harbour", "author": "Ines Varga"}, "1984", AUTHORS))
        self.assertTrue(studio.is_read({"title": "The Harbour"}, "The Harbour: Salt and Silence", ["Ines Varga", "Oskar Lindahl"]))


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

    def test_the_largest_letters_belong_to_the_title(self):
        small, large = ('<text x="90" y="{y}" font-family="Arial" font-size="{size}">{text}</text>'.format(y=y, size=size, text="{text}") for y, size in ((200, 90), (1300, 900)))
        author_rules = drawing(small.format(text=TITLE) + small.format(text="Ines Var") + large.format(text="g") + small.format(text="a"))
        title_rules = drawing(large.format(text="S") + small.format(text="alt Harbour 1981") + small.format(text="Ines Varga"))
        same = drawing(small.format(text=TITLE) + small.format(text="Ines Varga"))
        self.assertEqual([studio.title_leads(one, TITLE) for one in (author_rules, title_rules, same)], [False, True, True])

    def test_the_edges_of_the_ink_are_measured_and_a_cut_is_named(self):
        said = studio.ink_of(studio.cleaned(drawing('<text x="100" y="700" font-size="300" font-family="Arial">SH</text><text x="700" y="1200" font-size="300" font-family="Arial">Salt Harbour 1981 Ines Varga</text>'), TITLE, AUTHORS)).splitlines()
        left, right, top, bottom = (int(part.split()[-1]) for part in said[0].split(": ")[1].split(", "))
        self.assertTrue(100 <= left <= 130 and 450 <= right <= 520 and 470 <= top <= 500 and 696 <= bottom <= 710, said[0])
        self.assertNotIn("RUNS OFF", said[0])
        self.assertIn("RUNS OFF", said[1])


if __name__ == "__main__":
    unittest.main()
