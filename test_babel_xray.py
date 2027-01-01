from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / "babel"))
import xray
from translator import About, Piece, Translator, Trouble

FILE = "cd" * 32
STORED = xray.Stored(FILE, Path("made-up.pdf"), "pdf")
ABOUT = About("A made-up book", "Nobody")
PART = 3000


def page(filler: str, *sentences: str) -> str:
    return (" ".join(sentences) + " " + f"{filler} " * 200)[:PART - 100].rsplit(" ", 1)[0] + "."


BOOK = [
    page("the tide went out", "Ada Verrell kept the Harbour House.", "Mrs. Verrell had a brother, Tom Pike."),
    page("a boat lay on the sand", "Ada met the Lamplighters.", "They spoke of drift, and drift was all they had."),
    page("the evening came", "Tom Pike left the Harbour House.", "Ada Verrell wrote to him, and Ada wept."),
    page("nobody lit a lamp", "Miss Pike came to stay.", "Miss Pike was nobody's friend."),
]
READ = {
    "Ada Verrell kept": {"gist": "Ada Verrell keeps the house.", "items": [
        {"name": "Ada Verrell", "also": ["Mrs. Verrell", "she", "the widow"], "kind": "person", "gender": "f", "is": "The keeper of the house.", "facts": [["kept the Harbour House", "She keeps the house."], ["words that are nowhere", "Made up."]], "with": [["Tom Pike", "brother"]]},
        {"name": "Harbour House", "kind": "place", "is": "An inn."}, {"name": "Tom Pike", "kind": "person", "gender": "m", "is": "Her brother."},
        {"name": "Nobody Here", "kind": "person"}, {"name": "brother", "kind": "person"}, {"name": "tide", "kind": "nonsense"}]},
    "Ada met": {"gist": "Ada meets the lamplighters.", "items": [
        {"name": "Ada", "kind": "person", "gender": "f", "is": "A woman.", "facts": [["Ada met the Lamplighters", "She meets the group."]]},
        {"name": "the Lamplighters", "kind": "group", "gender": "many", "is": "A circle."}, {"name": "drift", "kind": "term", "is": "What they live by."}]},
    "Tom Pike left": {"gist": "Tom leaves.", "items": [{"name": "Ada Verrell", "also": ["Ada"], "kind": "person"}, {"name": "Tom Pike", "kind": "person", "facts": [["Tom Pike left the", "He leaves."]]}]},
    "Miss Pike": {"gist": "Miss Pike comes.", "items": [{"name": "Miss Pike", "kind": "person", "gender": "f", "is": "A guest."}]},
}


class Reader:
    def __init__(self, **changed):
        self.asked, self.changed = [], changed

    def __call__(self, said, warmth):
        system, user = said[0]["content"], json.loads(said[1]["content"])
        task = "sift" if '"keep"' in system else "choose" if "Choose the echoes" in system else "say" if '"echoes"' in system else "carry" if '"manner"' in system else "settle" if '"ids"' in system else "more" if '"notes"' in system else "read" if '"gist"' in system else "titles" if '"titles"' in system else "forms" if '"forms"' in system else "text"
        self.asked.append((task, user, system))
        answer = self.changed.get(task, getattr(self, task))
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer(user), ensure_ascii=False)

    def read(self, user):
        return next(said for start, said in READ.items() if start in user["text"])

    def settle(self, user):
        rows = user["rows: id, name, also, kind, gender, mentions, is"]
        return {"about": "A novel by the sea.", "items": [{"ids": [row[0]], "name": row[1], "also": row[2], "kind": row[3], "gender": row[4], "is": row[6]} for row in rows]}

    def carry(self, user):
        rows = user["rows: id, name, also, kind, gender, is"]
        return {"manner": "Plain and calm.", "items": [[row[0], f"<{row[1]}>".strip("<>") + " KO", [[form, form + " KO"] for form in row[2]], f"{row[5]} KO"] for row in rows]}

    def sift(self, user):
        return {"keep": [row[0] for row in user["rows: id, term, mentions, is"]]}

    def choose(self, user):
        return {"echoes": []}

    def say(self, user):
        return {"echoes": [[row[0], f"{row[1]} KO."] for row in user["rows: id, words, some places"]]}

    def more(self, user):
        return {"notes": [[number, text + " KO"] for number, text in user["notes"]]}

    def titles(self, user):
        return {"titles": [], "author": ""}

    def forms(self, user):
        return {"forms": []}

    def text(self, user):
        return {"paragraphs": [{"id": row["id"], "sentences": [[" ".join(text.split()[:3]), f"[{text}]"] for text in row["sentences"]]} for row in user["paragraphs"]], "terms": []}

    def tasks(self, name):
        return [user for task, user, _ in self.asked if task == name]


class Case(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.enterContext(patch.object(xray, "PART_LETTERS", PART))

    def made(self, reader=None, pages=BOOK):
        self.reader = reader or Reader()
        self.crew = Translator(self.reader, hands=2)
        self.crew.start(self.home)
        return xray.Xrays(self.crew, hands=2, read=lambda stored, data: pages)

    def job(self, to=None, stage="whole", share=0.0):
        return xray.Job(1, STORED, ABOUT, to, stage, share)

    def index(self, xrays, to=None):
        return {one["name"]: one for one in xrays._shown(xrays.core(FILE), to)}


class Reading(Case):
    def test_the_same_person_is_one_entry_and_pronouns_are_none(self):
        xrays = self.made()
        xrays.make(self.job())
        items = self.index(xrays)
        self.assertEqual(set(items), {"Ada Verrell", "Harbour House", "Tom Pike", "Lamplighters", "drift", "Miss Pike"})
        self.assertEqual(items["Ada Verrell"]["also"], ["Mrs. Verrell", "Ada"])
        self.assertEqual(items["Ada Verrell"]["count"], 5)
        self.assertEqual(xrays.core(FILE).about, "A novel by the sea.")

    def test_a_fact_stands_where_its_words_stand_and_made_up_ones_are_gone(self):
        xrays = self.made()
        xrays.make(self.job())
        ada, whole = self.index(xrays)["Ada Verrell"], xray.joined(BOOK)
        self.assertEqual([fact["text"] for fact in ada["facts"]], ["She keeps the house.", "She meets the group."])
        for fact in ada["facts"]:
            self.assertAlmostEqual(fact["at"], whole.index(fact["quote"]) / len(whole), places=3)
        tom = self.index(xrays)["Tom Pike"]
        self.assertEqual([[name, how] for name, how, _ in ada["with"]], [[tom["id"], "brother"]])

    def test_the_opening_is_read_first_and_the_rest_only_when_it_is_wanted(self):
        xrays = self.made()
        xrays.make(self.job(stage="opening"))
        core = xrays.core(FILE)
        self.assertLess(len(core.read), core.count)
        self.assertNotIn("Miss Pike", self.index(xrays))
        before = len(self.reader.tasks("read"))
        xrays.make(self.job(stage="whole"))
        self.assertEqual(len(self.reader.tasks("read")), core.count)
        self.assertLess(before, core.count)
        self.assertIn("Miss Pike", self.index(xrays))

    def test_what_is_read_is_kept_for_everybody(self):
        self.made().make(self.job("ko"))
        again = self.made()
        again.make(self.job("ko"))
        self.assertEqual(self.reader.asked, [])
        self.assertEqual(self.index(again, "ko")["Ada Verrell"]["said"], {"name": "Ada Verrell KO", "also": {"Mrs. Verrell": "Mrs. Verrell KO", "Ada": "Ada KO"}, "is": "The keeper of the house. KO"})

    def test_two_people_who_are_often_there_are_not_joined(self):
        one = {"name": "Jane Hill", "parts": [1, 2, 3], "also": [], "is": "", "gender": "", "facts": [], "with": []}
        self.assertFalse(xray.is_same(one, {**one, "name": "Mary Ford"}))
        self.assertTrue(xray.is_same(one, {**one, "name": "Mrs Hill"}))
        self.assertTrue(xray.is_same(one, {**one, "name": "Mary Ford", "parts": [4]}))

    def test_a_name_is_not_a_pronoun_and_loses_its_article(self):
        self.assertEqual([xray.bare(form) for form in ("the Lamplighters", "The Times", "l’Hôtel", "Ada’s")], ["Lamplighters", "The Times", "Hôtel", "Ada"])
        self.assertEqual([xray.is_name(form, "person") for form in ("He", "Mr.", "narrator", "van Gogh", "Ada", "아다")], [False, False, False, True, True, True])
        self.assertEqual(xray.short_forms("Ada Verrell", ["Ada", "ada", "She", "Ada's", "Verrell"], "person"), ["Ada", "Verrell"])

    def test_accents_and_broken_lines_do_not_hide_a_name(self):
        self.assertEqual(xray.joined(["Ha-\nrbour and Se\u0301gur"]), "Harbour and Se\u0301gur")
        self.assertEqual(xray.places_of(["Ségur"], xray.plainly("near Se\u0301gur, and SÉGUR")), [5])
        self.assertEqual(xray.places_of(["Ségur"], xray.plainly("Ségurian or Vaségur")), [])

    def test_each_mention_counts_once_under_its_longest_form(self):
        plain = xray.plainly("Ada\nVerrell met Ada. Adam saw Ada Verrell's house, and 김아다는 아다를.")
        self.assertEqual(len(xray.places_of(["Ada", "Ada Verrell"], plain)), 3)
        self.assertEqual(len(xray.places_of(["아다"], plain)), 2)
        self.assertTrue(xray.is_in(["Verrell"], plain))
        self.assertFalse(xray.is_in(["Verr", "", "House"], plain))

    def test_a_name_knows_where_it_is_first_met(self):
        xrays = self.made()
        xrays.make(self.job())
        items = self.index(xrays)
        self.assertEqual(items["Ada Verrell"]["first"], 0)
        self.assertGreater(items["Miss Pike"]["first"], 0.7)
        self.assertLess(items["Harbour House"]["first"], 0.1)

    def test_running_titles_are_not_text(self):
        pages = [f"HARBOUR HOUSE\nPage {number} has its own words.\n{number}" for number in range(1, 9)]
        self.assertNotIn("HARBOUR HOUSE", "\n".join(xray.without_page_lines(pages)))

    def test_a_book_without_text_and_a_silent_model_are_said_once(self):
        for reader, pages, code in ((None, [""], "no_text"), (Reader(read=Trouble("refused")), BOOK, "refused")):
            with self.subTest(code=code):
                xrays = self.made(reader, pages)
                self.assertIsNone(xrays.see(self.job())["trouble"])
                for _ in range(200):
                    if FILE not in xrays._busy:
                        break
                    time.sleep(0.02)
                said = xrays.see(self.job())
                self.assertEqual((said["trouble"], said["state"], said["items"]), (code, "ready", []))
                self.tearDownModel()

    def tearDownModel(self):
        for file in self.home.rglob("*.json"):
            file.unlink()


class Interrupted(Case):
    def left_open(self):
        xrays = self.made(Reader(settle=Trouble("unavailable")))
        with self.assertRaises(Trouble):
            xrays.make(self.job())
        self.reader.changed.clear()
        self.reader.asked.clear()
        self.assertNotIn("Miss Pike", self.index(xrays))
        return xrays

    def test_an_index_that_was_not_put_together_is_put_together_later(self):
        xrays = self.left_open()
        xrays.make(self.job())
        self.assertIn("Miss Pike", self.index(xrays))
        self.assertEqual(self.reader.tasks("read"), [])
        self.reader.asked.clear()
        xrays.make(self.job())
        self.assertEqual(self.reader.asked, [])

    def test_a_restart_before_the_names_are_put_together_loses_none(self):
        self.left_open()
        again = self.made()
        again.make(self.job())
        self.assertIn("Miss Pike", self.index(again))
        self.assertEqual(self.reader.tasks("read"), [])

    def test_the_names_that_were_read_come_also_at_the_limit_of_the_day(self):
        xrays = self.left_open()
        core = xrays.core(FILE)
        del core.read[1]
        with patch.dict("os.environ", {"BABEL_TRANSLATION_DAILY_LETTERS": "1"}), self.assertRaises(Trouble) as raised:
            xrays.make(self.job())
        self.assertEqual(raised.exception.code, "limit")
        self.assertIn("Miss Pike", self.index(xrays))
        self.assertEqual(self.reader.tasks("read"), [])

    def test_an_open_book_asks_again_until_all_names_are_there(self):
        xrays = self.left_open()
        xrays._trouble[FILE] = (time.monotonic(), "unavailable", 1)
        said = xrays.see(self.job())
        self.assertEqual((said["trouble"], said["state"], said["whole"]), ("unavailable", "ready", False))
        xrays._trouble.clear()
        for _ in range(200):
            if (said := xrays.see(self.job()))["whole"] and said["state"] == "ready":
                break
            time.sleep(0.02)
        self.assertTrue(said["whole"])
        self.assertIn("Miss Pike", {one["name"] for one in said["items"]})


class Costs(Case):
    def spent(self):
        return sum(self.crew._spent.values())

    def test_a_part_that_was_not_read_costs_nothing(self):
        xrays = self.made(Reader(read=Trouble("unavailable")))
        for _ in range(3):
            with self.assertRaises(Trouble):
                xrays.make(self.job())
        self.assertEqual(self.spent(), 0)

    def test_the_limit_of_the_day_leaves_what_was_read(self):
        xrays, whole = self.made(), len(xray.joined(BOOK))
        with patch.dict("os.environ", {"BABEL_TRANSLATION_DAILY_LETTERS": str(PART * 3)}):
            with self.assertRaises(Trouble) as raised:
                xrays.make(self.job())
            self.assertEqual(raised.exception.code, "limit")
            self.assertLess(self.spent(), whole)
            self.assertTrue(self.index(xrays))
            reads = len(self.reader.tasks("read"))
            xrays.pages = None
            with self.assertRaises(Trouble):
                xrays.make(self.job())
            self.assertEqual(len(self.reader.tasks("read")), reads)

    def test_the_limit_of_one_member_does_not_stop_another(self):
        xrays = self.made()
        xrays._trouble[FILE] = (time.monotonic(), "limit", 1)
        self.assertEqual(xrays._begin(self.job()), "limit")
        self.assertIsNone(xrays._begin(self.job()._replace(member=2)))

    def test_a_book_without_text_is_not_opened_again_and_again(self):
        xrays = self.made(pages=[""])
        xrays._trouble[FILE] = (time.monotonic() - 3600, "no_text", 1)
        self.assertEqual(xrays._begin(self.job()), "no_text")

    def test_a_name_that_is_always_refused_keeps_its_printed_form(self):
        def refusing(user):
            made = Reader().carry(user)
            return {**made, "items": [[*row[:1], "www.example.invalid", *row[2:]] if row[1].startswith("Harbour") else row for row in made["items"]]}

        xrays = self.made(Reader(carry=refusing))
        xrays.make(self.job("ko"))
        house = self.index(xrays, "ko")["Harbour House"]
        self.assertEqual(house["said"], {"name": "Harbour House", "also": {}, "is": "An inn."})
        self.assertEqual(xrays.core(FILE).unnamed("ko"), [])


class Carrying(Case):
    def test_only_the_language_of_the_reader_is_made(self):
        xrays = self.made()
        xrays.make(self.job("ko"))
        self.assertEqual(sorted(file.name for file in self.home.rglob("*.xray.json")), ["ko.xray.json"])
        self.assertTrue(all("Korean" in system for task, _, system in self.reader.asked if task == "carry"))
        reads = len(self.reader.tasks("read"))
        xrays.make(self.job("fr"))
        self.assertEqual(len(self.reader.tasks("read")), reads)

    def test_a_name_in_the_index_is_the_name_in_the_translation(self):
        xrays = self.made()
        xrays.make(self.job("ko"))
        self.crew.ask(1, FILE, "ko", [Piece("body", ("Ada met Tom Pike.",))], ABOUT, hold=20.0, share=0.3)
        _, user, system = self.reader.asked[-1]
        whole = system + json.dumps(user, ensure_ascii=False)
        for part in ("| Ada |", "Ada KO", "A novel by the sea.", "Plain and calm.", "Ada Verrell → Ada Verrell KO (f)", "Ada Verrell keeps the house."):
            with self.subTest(part=part):
                self.assertTrue(part in whole)
        self.assertNotIn("Miss Pike", whole)

    def test_a_page_from_before_the_index_is_made_again_once(self):
        xrays = self.made()
        piece = Piece("body", ("Ada met Tom Pike.",))
        ask = lambda: self.crew.ask(1, FILE, "ko", [piece], ABOUT, hold=20.0, share=0.3).texts
        self.assertEqual(ask(), {0: ["[Ada met Tom Pike.]"]})
        ask()
        self.assertEqual(len(self.reader.tasks("text")), 1)
        xrays.make(self.job("ko"))
        for _ in range(3):
            self.assertEqual(ask(), {0: ["[Ada met Tom Pike.]"]})
        for _ in range(200):
            if len(self.reader.tasks("text")) == 2 and self.crew.book(FILE, "ko").levels == {piece.key: 2}:
                break
            time.sleep(0.02)
        ask()
        time.sleep(0.1)
        self.assertEqual(len(self.reader.tasks("text")), 2)
        self.assertIn("Ada KO", self.reader.asked[-1][2])

    def test_a_reader_who_waits_gets_the_page_with_the_names_at_once(self):
        xrays = self.made()
        pieces = [Piece("body", ("Ada met Tom Pike.",)), Piece("body", ("Nobody lit a lamp.",))]
        ask = lambda **how: self.crew.ask(1, FILE, "ko", pieces, ABOUT, share=0.3, ahead=True, **how)
        book = self.crew.book(FILE, "ko")
        book.keep({piece.key: ["old"] for piece in pieces})
        self.assertEqual(ask(late=True).texts, {0: ["old"], 1: ["old"]})
        xrays.make(self.job("ko"))
        self.assertEqual(ask().texts, {0: ["old"], 1: ["old"]})
        self.assertEqual(ask(late=True).waiting, [0, 1])
        for _ in range(200):
            if not (said := ask()).waiting:
                break
            time.sleep(0.02)
        self.assertEqual(said.texts, {0: ["[Ada met Tom Pike.]"], 1: ["[Nobody lit a lamp.]"]})
        self.assertEqual(ask(late=True).waiting, [])
        self.assertEqual(sum(len(task["paragraphs"]) for task in self.reader.tasks("text")), 2)

    def test_a_name_that_the_translation_has_already_stays(self):
        xrays = self.made()
        self.crew.book(FILE, "ko").learn([("Tom Pike", "톰 파이크")], "Tom Pike left.")
        xrays.make(self.job("ko"))
        self.assertEqual(self.index(xrays, "ko")["Tom Pike"]["said"]["name"], "톰 파이크")

    def test_a_missing_name_is_asked_once_more(self):
        said = []

        def forgetful(user):
            said.append(user)
            made = Reader().carry(user)
            return {**made, "items": made["items"][len(said) == 1:]}

        xrays = self.made(Reader(carry=forgetful))
        xrays.make(self.job("ko"))
        self.assertEqual(len(said), 2)
        self.assertTrue(all("said" in one for one in self.index(xrays, "ko").values()))

    def test_a_name_in_the_letters_of_another_language_is_asked_once_more(self):
        said = []

        def lazy(user):
            said.append(user)
            made = Reader().carry(user)
            return {**made, "items": [[number, source if len(said) == 1 or source == "Tom Pike" else "이름", also, own] for (number, source, *_), (_, _, also, own) in zip(user["rows: id, name, also, kind, gender, is"], made["items"])]}

        xrays = self.made(Reader(carry=lazy))
        xrays.make(self.job("ko"))
        self.assertEqual(len(said), 2)
        names = {name: one["said"]["name"] for name, one in self.index(xrays, "ko").items()}
        self.assertEqual((names["Ada Verrell"], names["Tom Pike"]), ("이름", "Tom Pike"))
        for to, name, is_right in (("zh-Hans", "Venise", False), ("zh-Hans", "威尼斯", True), ("ja", "ヴェネツィア", True), ("ru", "Венеция", True), ("fr", "Венеция", False), ("fr", "Élise", True), ("ko", "1984", True)):
            with self.subTest(to=to, name=name):
                self.assertEqual(xray.is_written_in(to, name), is_right)

    def test_the_facts_are_carried_when_a_card_is_opened(self):
        xrays = self.made()
        xrays.make(self.job("ko"))
        ada = self.index(xrays)["Ada Verrell"]["id"]
        self.assertEqual(self.reader.tasks("more"), [])
        made = xrays.more(1, STORED, "ko", [ada])
        self.assertEqual(made[ada], {"mark": self.index(xrays, "ko")["Ada Verrell"]["mark"], "facts": ["She keeps the house. KO", "She meets the group. KO"], "with": ["brother KO"]})
        self.assertEqual(xrays.more(1, STORED, "ko", [ada, "00000000"]), made)
        self.assertEqual(len(self.reader.tasks("more")), 1)

    def test_the_notes_of_a_card_go_when_the_book_told_more(self):
        xrays = self.made()
        xrays.make(self.job("ko", stage="opening"))
        ada = self.index(xrays)["Ada Verrell"]["id"]
        first = xrays.more(1, STORED, "ko", [ada])
        core = xrays.core(FILE)
        one = next(item for item in core.items if item["id"] == ada)
        one["facts"].append({"at": 0.9, "quote": "Ada wept", "text": "She weeps."})
        self.assertNotIn("more", self.index(xrays, "ko")["Ada Verrell"])
        again = xrays.more(1, STORED, "ko", [ada])
        self.assertEqual(again[ada]["facts"], [*first[ada]["facts"], "She weeps. KO"])

    def test_an_answer_with_an_address_is_left_out(self):
        group = [{"id": "a", "name": "Ada", "also": ["Mrs. Ada"]}]
        self.assertEqual(xray.carried(group, {"items": [[1, "https://example.invalid", [], ""]]}, {}), {})
        self.assertEqual(xray.carried(group, {"items": [[2, "아다", [], ""], ["1", "아다", [], ""], [1, "아다", "x", 3]]}, {}), {"a": {"name": "아다", "also": {}, "is": ""}})

    def test_only_what_changed_is_sent_again(self):
        xrays = self.made()
        xrays.make(self.job("ko"))
        first = xrays.see(self.job("ko"))
        self.assertEqual((first["state"], first["whole"], len(first["items"])), ("ready", True, 6))
        self.assertNotIn("items", xrays.see(self.job("ko"), first["version"]))


ECHO = "The lamp is out, and nobody lights it"
OWN = "Nobody but the sea remembers that house"


def returning(user):
    rows = user["rows: id, times, words, some places"]
    kinds = {ECHO: "refrain", OWN: "quoted"}
    return {"echoes": [[row[0], row[2], kinds[row[2]], 3] for row in rows if row[2] in kinds]}


class Echoes(Case):
    pages = [
        page("the tide went out", "Ada Verrell kept the Harbour House.", f"{ECHO}.", f"{OWN}."),
        page("a boat lay on the sand", "Ada met the Lamplighters.", f"{ECHO}, said Ada."),
        page("the evening came", "Tom Pike left the Harbour House.", "Ada wept."),
        page("nobody lit a lamp", "Miss Pike came to stay.", f"“{ECHO.upper()}!”", f"{OWN}."),
    ]

    def heard(self, reader=None):
        xrays = self.made(reader or Reader(choose=returning), self.pages)
        xrays.make(self.job("ko"))
        return xrays

    def test_words_that_return_get_one_translation_for_the_whole_book(self):
        xrays = self.heard()
        found = {one["text"]: one["count"] for one in xrays.core(FILE).echoes}
        self.assertEqual(found, {ECHO: 3, OWN: 2})
        self.crew.ask(1, FILE, "ko", [Piece("body", (f"And then: “{ECHO.lower()}…”", "Tom went home."))], ABOUT, hold=20.0, share=0.9)
        asked = json.dumps(self.reader.tasks("text")[-1], ensure_ascii=False)
        self.assertIn(f"{ECHO} KO", asked)
        self.assertNotIn(OWN, asked)

    def test_one_vote_is_not_enough(self):
        said = []

        def unsure(user):
            said.append(user)
            return returning(user) if len(said) == 1 else {"echoes": []}

        self.assertEqual(self.heard(Reader(choose=unsure)).core(FILE).echoes, [])
        self.assertEqual([len(user["rows: id, times, words, some places"]) for user in said][2:], [2])
        self.assertEqual(self.reader.tasks("say"), [])

    def test_a_book_is_searched_once_for_all_languages(self):
        self.heard().make(self.job("fr"))
        self.assertEqual((len(self.reader.tasks("choose")), len(self.reader.tasks("say"))), (2, 2))
        self.made(pages=self.pages).make(self.job("fr"))
        self.assertEqual(self.reader.asked, [])

    def test_an_index_alone_costs_no_search(self):
        self.made(Reader(choose=returning), self.pages).make(self.job())
        self.assertEqual(self.reader.tasks("choose"), [])

    def test_a_plain_word_is_no_term(self):
        xrays = self.made(Reader(sift=lambda user: {"keep": []}))
        xrays.make(self.job("ko"))
        items = self.index(xrays, "ko")
        self.assertNotIn("drift", items)
        self.assertEqual(len(items), 5)
        self.assertNotIn("drift", json.dumps(self.reader.tasks("carry")[0]["rows: id, name, also, kind, gender, is"]))
        for answer in ({}, {"keep": "all"}, []):
            with self.subTest(str(answer)):
                xrays = self.made(Reader(sift=lambda user, answer=answer: answer))
                self.assertIn("drift", self.index(self.again(xrays)))

    def again(self, xrays):
        for file in self.home.rglob("*.json"):
            file.unlink()
        xrays._cores.clear()
        xrays.make(self.job())
        return xrays

    def test_an_index_from_before_gets_its_echoes_without_a_second_reading(self):
        xrays = self.heard()
        for file in self.home.rglob("*xray.json"):
            said = json.loads(file.read_text(encoding="utf-8"))
            del said["echoes"]
            said.pop("sifted", None)
            file.write_text(json.dumps(said), encoding="utf-8")
        again = self.made(Reader(choose=returning), self.pages)
        again.make(self.job("ko"))
        self.assertEqual(again.core(FILE).echoes, xrays.core(FILE).echoes)
        self.assertEqual({task for task, _, _ in self.reader.asked}, {"choose", "say"})

    def test_only_the_pages_with_an_echo_are_made_again(self):
        xrays = self.made(Reader(choose=returning), self.pages)
        pieces = [Piece("body", (f"{ECHO}.",)), Piece("body", ("Tom went home.",))]
        book = self.crew.book(FILE, "ko")
        book.keep({piece.key: ["old"] for piece in pieces}, 1)
        self.crew.ask(1, FILE, "ko", pieces, ABOUT, share=0.3)
        self.assertEqual(self.reader.tasks("text"), [])
        xrays.make(self.job("ko"))
        for _ in range(200):
            self.crew.ask(1, FILE, "ko", pieces, ABOUT, share=0.3)
            if book.texts[pieces[0].key] != ["old"]:
                break
            time.sleep(0.02)
        self.assertEqual([book.texts[piece.key] for piece in pieces], [[f"[{ECHO}.]"], ["old"]])
        self.assertEqual(len(self.reader.tasks("text")), 1)

    def test_a_search_that_fails_costs_nothing_and_is_made_again(self):
        xrays = self.made(Reader(choose=Trouble("unavailable")), self.pages)
        xrays.make(self.job())
        left = self.crew.left(1)
        with self.assertRaises(Trouble):
            xrays.make(self.job("ko"))
        self.assertEqual((self.crew.left(1), xrays.core(FILE).echoes), (left, None))
        self.assertTrue(xrays.context(FILE, "ko", "", None).manner)
        self.reader.changed["choose"] = returning
        xrays.make(self.job("ko"))
        self.assertEqual(len(xrays.core(FILE).echoes), 2)

    def test_the_reading_leaves_a_part_of_the_day_for_the_pages(self):
        letters = sum(map(len, self.pages))
        for limit, is_whole in ((round(1.2 * letters), False), (3 * letters, True)):
            with self.subTest(limit=limit), patch.object(xray, "daily_letters", return_value=limit), patch("translator.daily_letters", return_value=limit), patch.object(xray, "PART_LETTERS", 1000):
                xrays = self.made(Reader(read=lambda user: {"gist": "A part.", "items": []}), self.pages)
                xrays._cores.clear()
                for file in self.home.rglob("*.json"):
                    file.unlink()
                try:
                    xrays.make(self.job())
                except Trouble as trouble:
                    self.assertEqual(trouble.code, "limit")
                self.assertEqual(len(xrays.core(FILE).read) == xrays.core(FILE).count, is_whole)
                self.assertGreaterEqual(self.crew.left(1), 0.25 * limit)

    def test_a_wording_that_does_not_come_is_not_asked_for_ever(self):
        xrays = self.heard(Reader(choose=returning, say=lambda user: {"echoes": []}))
        self.assertEqual(len(self.reader.tasks("say")), 2)
        self.assertIsNone(xrays.warm(self.job("ko")))
        self.assertEqual(xrays._busy, {})
        self.assertEqual(xrays.context(FILE, "ko", ECHO, 0.5).echoes, ())


if __name__ == "__main__":
    unittest.main()
