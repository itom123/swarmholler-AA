import json
import threading
import unittest
from unittest.mock import patch

import scry_lines
from scry_lines import Line, Unfit, closest_part, editions, quotes, wanted_editions
from scry_lookup import ScryError

TEXT = "The lantern of the harbour is not a thing that waits; it is what we already carry, the lantern we trim together every evening."
AROUND = f"She wrote it above the door:\n\u201c{TEXT[:59]}\n{TEXT[60:]}\u201d Nobody answered her."
KNOWN = {"lantern": 900, "harbour": 1200, "trim": 2500, "evening": 9000, "waits": 400, "carry": 3000}


def passage(number, title, author="", text=AROUND, language="en"):
    return [number * 32, title, author, language, 5, text]


def card(number, title="", author="", year=2011, form="epub", language="en"):
    return [title, author, year, language, form, "md5:" + number * 32, "book_nonfiction", "files", [], "2026-02-08", 1, 0, 10, [], [], [], 0]


class Answers:
    def __init__(self, **rows):
        self.rows, self.asked, self.lock = rows, [], threading.Lock()

    def __call__(self, sql, seconds, **bounds):
        name = next(name for name, sign in (("papers", "FROM academic.papers"), ("journals", "FROM academic.catalog"), ("passages", "FROM books.passages"), ("catalog", "FROM books.catalog")) if sign in sql)
        with self.lock:
            self.asked.append((name, sql, bounds))
        answer = self.rows.get(name, [])
        if isinstance(answer, ScryError):
            raise answer
        return json.dumps({"rows": answer, "spend_nanodollars": 1_000})

    def sql(self, name):
        return next(sql for asked, sql, _ in self.asked if asked == name)


def index(**rows):
    answers = Answers(**rows)
    return answers, patch("scry_lookup.scry_sql", side_effect=answers)


class TheLine(unittest.TestCase):
    def test_rare_words_lead_and_usual_words_stay_out(self):
        line = Line(TEXT, lambda word: KNOWN.get(word, 50_000))
        self.assertEqual(line.words[:3], ["waits", "lantern", "harbour"])
        self.assertNotIn("already", line.words)
        self.assertTrue(line.is_rare)

    def test_usual_words_help_when_few_are_rare(self):
        line = Line("What the lantern gave to everyone was something already known", lambda word: 9_000)
        self.assertEqual(line.words[0], "lantern")
        self.assertIn("something", line.words)
        self.assertFalse(line.is_rare)

    def test_the_words_come_from_one_sentence(self):
        line = Line("Nobody ever asked about it again. The cartographer annotated seventeen forgotten estuaries.", None)
        self.assertEqual(set(line.words), {"cartographer", "annotated", "seventeen", "forgotten", "estuaries"})

    def test_no_phrase_runs_over_a_sign(self):
        for phrase in Line(TEXT).phrases:
            self.assertIn(phrase, TEXT.lower())
            self.assertNotRegex(phrase, r"[;,.]")

    def test_a_short_line_is_refused(self):
        for text in ("The lantern", "what have they made with that thing", "", "x" * 2000, "灯笼"):
            with self.subTest(text=text), self.assertRaises(Unfit):
                Line(text)

    def test_signs_without_spaces_are_sought_in_one_piece(self):
        line = Line("港口的灯笼并不是等待我们的东西；它就是我们每天晚上一起修剪的灯笼")
        self.assertTrue(line.wide)
        self.assertIn("LIKE '%它就是我们每天晚上一起修%'", line.sought(True))

    def test_a_quotation_mark_cannot_end_the_question(self):
        self.assertEqual(scry_lines.literal("a'b\\"), "'a\\'b\\\\'")


class TheProof(unittest.TestCase):
    def test_words_around_and_inside(self):
        proof = Line(TEXT).proof(AROUND)
        self.assertEqual(proof["hit"], TEXT[:-1])
        self.assertTrue(proof["before"].endswith("above the door: \u201c"))
        self.assertTrue(proof["after"].startswith(".\u201d Nobody"))
        self.assertEqual(proof["share"], 1.0)

    def test_a_word_that_the_line_end_broke(self):
        proof = Line(TEXT).proof(AROUND.replace("already", "al-\n\nready"))
        self.assertIn("what we already carry", proof["hit"])

    def test_a_part_of_the_line_is_a_proof_and_loose_words_are_none(self):
        line = Line(TEXT)
        self.assertLess(line.proof("He said that it is what we already carry, and left.")["share"], 0.5)
        self.assertIsNone(line.proof("The harbour had a lantern, and every evening somebody waits to carry it."))


class WhoHasTheLine(unittest.TestCase):
    def test_books_and_papers_with_the_proof(self):
        answers, asked = index(
            passages=[passage("a", "Glass Towns", "Ines Varga"), passage("b", "Glass Towns (New Edition)", "Ines Varga"), passage("c", "Salt", "Oskar Lindahl", "The harbour waits for its lantern to carry on.")],
            catalog=[card("a", "Glass Towns", "Ines Varga"), card("b", "Glass Towns", "Ines Varga", form="pdf")],
            papers=[["10.1234/a%2fb", "", "", "", 9, AROUND]],
            journals=[["10.1234/a%2fb", "10.1234/a/b", "Light at the Quay", "Leila Haddad; Marek Dvorsky", 1998, "Quay Studies", 12]],
        )
        with asked:
            found, spent = quotes(TEXT, "The Harbour Book", "Aiko Tanabe", lambda word: KNOWN.get(word, 50_000))
        self.assertEqual([(row["title"], row["family"]) for row in found], [("Glass Towns", "files"), ("Light at the Quay", "journals")])
        self.assertEqual((found[0]["md5"], found[0]["copies"], found[0]["year"]), ("a" * 32, 2, 2011))
        self.assertEqual((found[1]["doi"], found[1]["journal"]), ("10.1234/a/b", "Quay Studies"))
        self.assertEqual(spent, 4_000)
        self.assertIn("hasAllTokens(lower(text),['waits','lantern','harbour'", answers.sql("passages"))
        self.assertTrue(all(bounds["budget_nanodollars"] <= 15_000_000 for _, _, bounds in answers.asked))

    def test_a_question_for_books_leaves_the_papers_alone(self):
        answers, asked = index(passages=[passage("a", "Glass Towns", "Ines Varga")], papers=[["10.1234/a%2fb", "", "", "", 9, AROUND]])
        with asked:
            found, _ = quotes(TEXT, count=lambda word: KNOWN.get(word, 50_000), has_papers=False)
        self.assertEqual([row["title"] for row in found], ["Glass Towns"])
        self.assertFalse([sql for sql, *_ in answers.asked if "academic" in sql])

    def test_the_open_book_does_not_quote_itself(self):
        _, asked = index(
            passages=[passage("a", "The Harbour Book (transl. R. Ellery)", "Tanabe, Aiko"), passage("b", "Collected Works", "Aiko Tanabe"), passage("c", "9780000000000.pdf"), passage("d", "", ""), passage("e", "Reading The Harbour Book", "Tobias Achterberg")],
        )
        with asked:
            found, _ = quotes(TEXT, "The Harbour Book", "Aiko Tanabe")
        self.assertEqual([row["title"] for row in found], ["Reading The Harbour Book"])

    def test_one_wrong_word_is_forgiven_if_nobody_has_the_line(self):
        answers, asked = index()
        with asked:
            quotes(TEXT, count=lambda word: KNOWN.get(word, 50_000))
        strict, loose = [sql for name, sql, _ in answers.asked if name == "passages"]
        self.assertEqual((strict.count("hasAllTokens"), loose.count("hasAllTokens")), (1, 5))
        answers, asked = index(passages=[passage("a", "Glass Towns")])
        with asked:
            quotes(TEXT, count=lambda word: KNOWN.get(word, 50_000))
        self.assertEqual(sum(name == "passages" for name, _, _ in answers.asked), 1)

    def test_one_side_that_is_silent_leaves_the_other(self):
        _, asked = index(passages=[passage("a", "Glass Towns")], papers=ScryError("query_exposure_exhausted", 7_000))
        with asked:
            found, spent = quotes(TEXT)
        self.assertEqual(([row["title"] for row in found], spent), (["Glass Towns"], 9_000))

    def test_a_refusal_tells_its_price(self):
        _, asked = index(passages=ScryError("query_exposure_exhausted", 5_000), papers=ScryError("query_exposure_exhausted", 7_000))
        with asked, self.assertRaises(ScryError) as refused:
            quotes(TEXT)
        self.assertEqual((refused.exception.status, refused.exception.spent), (400, 12_000))


class Editions(unittest.TestCase):
    WANTED = {"language": "fr", "titles": ["La Lanterne du port"], "authors": ["Aiko Tanabe"], "said": "La lanterne du port n'est pas une chose qui attend ; c'est celle que nous portons déjà."}
    FRENCH = "Il pleuvait. La lanterne du port n'est pas chose qui attend, c'est celle que nous portons déjà. Personne ne répondit."

    def test_the_closest_sentence_is_the_proof(self):
        part = closest_part(self.WANTED["said"], self.FRENCH)
        self.assertEqual(part["hit"], "La lanterne du port n'est pas chose qui attend, c'est celle que nous portons déjà.")
        self.assertGreater(part["like"], 0.8)

    def test_an_edition_with_the_passage(self):
        answers, asked = index(
            catalog=[card("a", "La Lanterne du port", "Aiko Tanabe", 1999, language="fr"), card("b", "La Lanterne du port", "Aiko Tanabe", 2004, language="fr")],
            passages=[["a" * 32, self.FRENCH, 6], ["b" * 32, "Le port dormait sous la pluie, et la lanterne brûlait encore.", 2]],
        )
        with asked:
            found, spent = editions([self.WANTED])
        self.assertEqual([(row["md5"], row["language"]) for row in found], [("a" * 32, "fr")])
        self.assertEqual(spent, 2_000)
        self.assertIn("multiSearchAnyCaseInsensitiveUTF8(author,['tanabe'])", answers.sql("catalog"))

    def test_two_places_that_look_alike_are_no_proof(self):
        loose = "Une lanterne attend dans la brume du matin, et personne dans cette ville endormie."
        _, asked = index(catalog=[card("a", "La Lanterne du port", "Aiko Tanabe")], passages=[["a" * 32, loose, 3], ["a" * 32, loose.replace("attend", "brûle"), 3]])
        with asked:
            self.assertEqual(editions([self.WANTED])[0], [])

    def test_the_same_translation_is_shown_once(self):
        other = "Le fanal des quais, voilà ce que nous portons déjà : la lanterne du port n'attend rien."
        _, asked = index(catalog=[card(one, "La Lanterne du port", "Aiko Tanabe", 1990 + n) for n, one in enumerate("abc")], passages=[["a" * 32, self.FRENCH, 6], ["b" * 32, self.FRENCH, 6], ["c" * 32, other, 4]])
        with asked:
            found, _ = editions([self.WANTED])
        self.assertEqual({row["md5"] for row in found} - {"b" * 32}, {"a" * 32, "c" * 32})

    def test_what_a_member_can_ask_for(self):
        self.assertEqual(wanted_editions([self.WANTED, {"language": "fr"}, "x"]), [self.WANTED])
        for said in (None, {}, [], [{"language": "fr", "titles": "La", "authors": ["A"], "said": "x"}]):
            self.assertEqual(wanted_editions(said), [])


if __name__ == "__main__":
    unittest.main()
