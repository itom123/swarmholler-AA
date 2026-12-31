from __future__ import annotations

import hashlib
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / "tools"))
import reader_upstream as upstream

HOUR = 3600
DAY = 24 * HOUR
OLD, NEW, NEWER = "a" * 40, "b" * 40, "c" * 40
OURS = {
    "parts.js": "export const PARTS = ['stage', 'bar']\nexport const CONTROLS = list(`\n  #close\n  [data-act=\"copy\"]\n  [data-ours]\n`)\n",
    "skin.css": "#bar { color: #abc; margin: .5em }\n@media (min-width: 10px) { .cap:not([data-held]) { top: 0 } }\n",
    "books.js": "import { open as show, shut } from '../js/book.js'\nexport const go = (app) => app.shelf.stand(show, shut)\n",
}
ENGINE = {
    "index.html": '<body><canvas id="stage"></canvas><header id="bar" class="cap"><button id="close"></button></header><script type="module" src="js/main.js"></script></body>',
    "css/app.css": ".cap { top: 1px }",
    "js/main.js": "import * as THREE from 'three'\nconst top = [1]\nexport const first = top[0]\n// the shelf stands here, below its parent\nexport const shelf = { stand() {} }\n",
    "js/book.js": "export const open = 1\nexport const shut = 2\nconst copy = `<button data-act=\"copy\" title=\"${1 > 0 ? 'a' : 'b'}\"></button>`\n",
    "js/store.js": "export const kept = 1\n",
    "vendor/three/three.module.min.js": "export const three=1",
    "vendor/pdfjs/pdf.min.mjs": "export const pdf=1",
}


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(text.encode())
    return folder


def blob(text: str) -> str:
    data = text.encode()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class ChoiceTests(unittest.TestCase):
    def test_a_version_comes_in_once_folio_has_rested_for_a_day(self):
        memory = {}
        self.assertIsNone(upstream.choose(memory, OLD, OLD, 0))
        self.assertIsNone(upstream.choose(memory, OLD, NEW, HOUR))
        self.assertIsNone(upstream.choose(memory, OLD, NEW, HOUR + DAY - 1))
        self.assertEqual(upstream.choose(memory, OLD, NEW, HOUR + DAY), NEW)

    def test_a_newer_commit_starts_the_wait_again_but_not_for_ever(self):
        memory = {}
        commits = [f"{n:040x}" for n in range(1, 30)]
        times = {commit: n * 8 * HOUR for n, commit in enumerate(commits)}
        taken = [(now, upstream.choose(memory, OLD, commit, now)) for commit, now in times.items()]
        first = next((now, commit) for now, commit in taken if commit)
        self.assertEqual(first[0], 7 * DAY)
        self.assertEqual(first[0] - times[first[1]], DAY)

    def test_a_refused_version_is_left_out_and_the_next_one_is_tried(self):
        memory = {}
        upstream.choose(memory, OLD, NEW, 0)
        self.assertTrue(upstream.refuse(memory, NEW, "why"))
        self.assertIsNone(upstream.choose(memory, OLD, NEW, 30 * DAY))
        upstream.choose(memory, OLD, NEWER, 30 * DAY)
        self.assertEqual(upstream.choose(memory, OLD, NEWER, 31 * DAY), NEWER)
        self.assertFalse(upstream.refuse(memory, NEWER, "why"))

    def test_the_owner_hears_once_that_nothing_came_for_a_month(self):
        memory = {}
        upstream.choose(memory, OLD, NEW, 0)
        upstream.refuse(memory, NEW, "why")
        self.assertFalse(upstream.stuck(memory, 29 * DAY))
        self.assertEqual([upstream.stuck(memory, day * DAY) for day in (30, 31, 60)], [True, False, False])
        upstream.choose(memory, OLD, OLD, 61 * DAY)
        self.assertFalse(upstream.stuck(memory, 120 * DAY))

    def test_only_the_two_values_of_the_pin_change(self):
        source = f'A = 1\nCOMMIT = "{OLD}"\nCONTENT = "{"0" * 64}"\nOTHER = "{OLD}"\n'
        new = upstream.Pin(NEW, "1" * 64)
        after = upstream.repin(source, new)
        self.assertEqual(upstream.pin_of(after), new)
        self.assertEqual(after, f'A = 1\nCOMMIT = "{NEW}"\nCONTENT = "{"1" * 64}"\nOTHER = "{OLD}"\n')
        self.assertRegex(upstream.pin_of((ROOT / upstream.PIN_FILE).read_text(encoding="utf-8")).commit, r"^[0-9a-f]{40}$")


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ours = write(self.home / "ours", OURS)
        self.old = write(self.home / "old", ENGINE)
        self.asked = []

    def compare(self, changes, licence="", known=None):
        new = write(self.home / f"new-{len(list(self.home.iterdir()))}", {name: text for name, text in {**ENGINE, **changes}.items() if text is not None})

        def look_up(digest):
            self.asked.append(digest)
            return known

        return upstream.compare(self.old, new, self.ours, licence, look_up)

    def test_an_ordinary_version_passes(self):
        findings = self.compare({"js/main.js": ENGINE["js/main.js"] + "export const page = (parent) => parent.add(top[0])\n"})
        self.assertEqual(findings, upstream.Findings([], [], []))
        self.assertEqual(self.asked, [])

    def test_code_that_wants_more_than_a_reader_needs_is_refused(self):
        for code, reason in {
            "window.parent.postMessage(1)": "reaches the page around it",
            "top.location = 1": "reaches the page around it",
            "self?.top": "reaches the page around it",
            "document.defaultView": "reaches the page around it",
            "window['par' + 'ent']": "hides what it uses",
            "top['document']": "hides what it uses",
            "document.cookie": "reads the sign-in or the library",
            "fetch('/api/v2/client-state')": "reads the sign-in or the library",
            "fetch(`../../api/v2/items`)": "reads the sign-in or the library",
            "new WebSocket(a)": "opens other connections",
            "navigator.sendBeacon(a)": "opens other connections",
            "eval(a)": "runs text as code",
            "new Function(a)": "runs text as code",
            "a.constructor.constructor(b)()": "runs text as code",
            "setTimeout('a()', 1)": "runs text as code",
            "window.open(a)": "leaves the page",
            "location.href = a": "leaves the page",
            "document.createElement('script')": "adds scripts or frames",
            "a.innerHTML = '<iframe srcdoc=x>'": "adds scripts or frames",
        }.items():
            with self.subTest(code=code):
                refused = self.compare({"js/new.js": code + "\n"}).refused
                self.assertTrue(refused and refused[0].startswith(reason) and "js/new.js" in refused[0], refused)

    def test_harmless_code_is_not_refused(self):
        for code in (
            "if (tag === 'opener') a()", "layout(location = 0) out vec4 b;", "const u = new URL(a, location.href)", "location.reload()", "if (location === a) b()",
            "fetch('https://made-up.example/api/v4/x')", "mesh.parent.remove(mesh)", "const { top } = box; top[1]", "class A { constructor() {} }", "a.frames[0]", "setTimeout(() => a(), 1)",
        ):
            with self.subTest(code=code):
                self.assertEqual(self.compare({"js/new.js": code + "\n"}).refused, [])

    def test_code_that_nobody_can_read_is_refused(self):
        self.assertIn("nobody can read", self.compare({"js/packed.js": "a=1;" * 3000}).refused[0])
        self.assertIn("nobody can read", self.compare({"js/fast.wasm": "\0asm"}).refused[0])

    def test_a_bundled_library_must_be_an_official_release(self):
        changed = {"vendor/three/three.module.min.js": "export const three=2"}
        self.assertIn("vendor/three/three.module.min.js", self.compare(changed).refused[0])
        self.assertEqual(self.asked, [hashlib.sha256(b"export const three=2").hexdigest()])
        self.assertEqual(self.compare(changed, known={"type": "npm", "name": "three", "version": "0.171.0"}).refused, [])
        self.assertTrue(self.compare(changed, known={"type": "npm", "name": "three-made-up"}).refused)

    def test_other_licence_terms_wait_and_an_open_licence_is_told(self):
        self.assertIn("read them in its folder", self.compare({"LICENSE": "Ask me first."}).refused[0])
        self.assertIn("AGPL-3.0", self.compare({"LICENSE": "GNU"}, licence="AGPL-3.0").refused[0])
        self.assertEqual(self.compare({"LICENSE": "GNU"}, licence="GPL-3.0"), upstream.Findings([], [], [], "GPL-3.0"))
        self.assertEqual(self.compare({"LICENCE.md": "MIT"}, licence="MIT"), upstream.Findings([], [], [], "MIT"))
        write(self.old, {"LICENSE": "MIT"})
        self.assertEqual(self.compare({"LICENSE": "MIT"}, licence="MIT").licence, "")

    def test_new_controls_are_named(self):
        page = ENGINE["index.html"].replace("</header>", '<button id="share"></button><button data-act="copy"></button></header>')
        findings = self.compare({"index.html": page, "js/more.js": "`<input data-speed=\"${1}\"><button data-act=\"print\"></button>`"})
        self.assertEqual(findings.added, ["#share", '[data-act="print"]', "[data-speed]"])

    def test_names_that_our_files_need_are_missed(self):
        self.assertEqual(upstream.missing(self.old, self.ours), [])
        findings = self.compare({
            "index.html": ENGINE["index.html"].replace('id="close"', 'id="leave"'), "css/app.css": ".top { top: 1px }",
            "js/main.js": "export const shelf = { put() {} }\n", "js/book.js": ENGINE["js/book.js"].replace("open", "unfold"),
        })
        self.assertEqual(findings.lost, ["close", "stand", "open in js/book.js"])

    def test_names_in_a_block_for_some_screens_are_looked_for_too(self):
        write(self.ours, {"skin.css": "@media (min-width: 10.5px) {\n  .cap { top: 0.5em }\n  #shelf-map { top: 0 }\n}\n@keyframes come {\n  from { opacity: 0.5 }\n}\n"})
        self.assertEqual(upstream.missing(self.old, self.ours), ["shelf-map"])

    def test_names_of_our_glass_are_not_looked_for_in_the_engine(self):
        parts = OURS["parts.js"].replace("'bar'", "'bar', 'lamp', 'library'")
        write(self.ours, {"parts.js": parts, "skin.css": "#bar:not([data-glass-ready]) > .halo { top: 0 }\n#library .behind, .seat[data-leaving] { top: 0 }\nbody[data-lit][data-tone='dark'] #bar[data-growing] { top: 0 }\n"})
        self.assertEqual(upstream.missing(self.old, self.ours), [])

    def test_names_are_found_however_our_files_take_them(self):
        write(self.ours, {"more.js": "\n".join((
            "import * as engine from '../js/store.js?engine'", "engine.kept(engine.put)", "import('../js/late.js')", "const { first, width: w } = app",
            "document.getElementById('bar')", "document.querySelector('#desk [data-room=\"now\"] [data-forms]')", "lighting.lamps.forEach((light) => light.glow)",
        ))})
        self.assertEqual(upstream.missing(self.old, self.ours), ["data-room", "desk", "forEach", "glow", "lamps", "now", "width", "put in js/store.js", "js/late.js"])

    def test_what_the_server_takes_to_look_at_a_book_is_missed(self):
        write(self.home, {"press/story.js": "import { readEpub } from '/js/type/epub.js'\nfetch('/assets/type/list.txt')\nfetch(`/book/${1}`)\n"})
        self.assertEqual(self.compare({}).lost, ["js/type/epub.js", "assets/type/list.txt"])
        there = {"js/type/epub.js": "export const readEpub = 1\n", "assets/type/list.txt": "a"}
        self.assertEqual(self.compare(there).lost, [])
        self.assertEqual(self.compare({**there, "js/type/epub.js": "export const openEpub = 1\n"}).lost, ["readEpub in js/type/epub.js"])

    def test_the_files_must_equal_the_commit(self):
        tree = [{"path": name, "sha": blob(text), "type": "blob"} for name, text in ENGINE.items()] + [{"path": "js", "sha": "0", "type": "tree"}, {"path": "sw.js", "sha": "0", "type": "blob"}]
        self.assertEqual(upstream.altered(self.old, tree), [])
        write(self.old, {"js/main.js": "changed", "js/extra.js": "more"})
        self.assertEqual(upstream.altered(self.old, tree + [{"path": "js/lost.js", "sha": "0", "type": "blob"}]), ["js/extra.js", "js/lost.js", "js/main.js"])

    def test_a_version_is_unpacked_without_what_the_reader_does_not_need(self):
        def fetch(target, commit):
            with zipfile.ZipFile(target, "w") as out:
                for name, text in {**ENGINE, "sw.js": "no"}.items():
                    out.writestr(f"folio-{commit}/{name}", text)

        with mock.patch.object(upstream.engine, "fetch", fetch):
            _, folder = upstream.bring(self.home, NEW)
        self.assertEqual({path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}, set(ENGINE))

    def test_the_pull_request_says_what_came_and_what_stays_hidden(self):
        text = upstream.describe(upstream.Pin(OLD, ""), upstream.Pin(NEW, ""), ["Faster `pages` #12\nby @someone", "Pens"], upstream.Findings([], ["stand"], ["#share"], "MIT"))
        for part in ("- `Faster 'pages' #12 by @someone`", "- `Pens`", "stay hidden", "`#share`", "`stand`", "licence:** MIT", f"{OLD[:12]}...{NEW[:12]}"):
            self.assertIn(part, text)


class ContractTests(unittest.TestCase):
    def test_our_own_files_can_be_read_for_their_names(self):
        ours = ROOT / "babel" / "reader"
        places, controls = upstream.allowed(ours)
        self.assertIn("panel", places)
        self.assertIn("#rb-close", [control.strip() for control in controls])
        self.assertIn("[data-k]", [control.strip() for control in controls])
        self.assertLessEqual({"rb-close", "setTable", "openBookById", "this-book", "data-pane", "leaves"}, upstream.needed(ours))
        self.assertFalse({"data-forms", "data-held", "data-ours", "pulse", "fff", "55"} & upstream.needed(ours))

    def test_the_dictionaries_and_the_change_of_covers_are_switched_off(self):
        ours = ROOT / "babel" / "reader"
        start = upstream.read(ours / "boot.js")
        self.assertIn("app.lexicon.knows = () => false\n", start)
        self.assertIn("app.plainCovers = async () => {}\n", start)
        self.assertLessEqual({"lexicon", "knows", "plainCovers"}, upstream.needed(ours))

    def test_each_file_of_the_engine_that_we_name_is_watched(self):
        watched = {}
        for path in (*(ROOT / "babel" / "reader").glob("*.js"), *(ROOT / "babel" / "press").glob("*.js")):
            source = upstream.read(path)
            files = dict(upstream.taken(source))
            self.assertEqual(set(re.findall(r"""['"`](?:\.\.)?/((?:js|vendor|assets)/[^'"`?]+)""", source)), set(files), path.name)
            for name, taken in files.items():
                watched[name] = sorted({*watched.get(name, ()), *taken})
        self.assertIn("js/main.js", watched)
        self.assertIn("assets/type/scenes.txt", watched)
        self.assertEqual(watched["js/type/epub.js"], ["readEpub"])
        self.assertIn("getDocument", watched["vendor/pdfjs/pdf.min.mjs"])


if __name__ == "__main__":
    unittest.main()
