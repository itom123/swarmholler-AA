from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / "babel"))
import echoes


def filled(*lines: str, words: int = 1500) -> str:
    letters = "abcdefghijklmnop"
    plain = [letters[at % 16] + letters[at // 16 % 16] + letters[at // 256 % 16] + "u" for at in range(words)]
    step = max(1, words // (len(lines) + 1))
    parts = []
    for number, line in enumerate((*lines, "")):
        parts.append(" ".join(plain[number * step:(number + 1) * step]) + ". " + line)
    return " ".join(parts)


def texts(text: str, names=()) -> list[str]:
    return [one.text for one in echoes.found_in(text, names)]


class Finding(unittest.TestCase):
    def test_the_whole_repeated_wording_is_found_and_not_its_parts(self):
        line = "the winter garden keeps its own counsel"
        self.assertEqual(texts(filled(f"He said {line} today.", f"Later {line} again.")), [line])

    def test_a_line_break_a_capital_and_an_apostrophe_make_no_difference(self):
        found = echoes.found_in(filled("“Barrow’s boat is\nwillin’!”", "Barrow's boat is willin."))
        self.assertEqual([one.words for one in found], [("barrow's", "boat", "is", "willin")])

    def test_it_ends_where_a_sentence_ends_but_not_after_a_title(self):
        self.assertEqual(texts(filled("Never desert Mr. Barrow now. Harbour lights burn", "Never desert Mr. Barrow now. Harbour lights burn")), ["Never desert Mr. Barrow now", "Harbour lights burn"])

    def test_names_alone_are_no_echo(self):
        lines = ["Sir Walter Barrow of Tarn", "Sir Walter Barrow of Tarn"]
        self.assertEqual(len(texts(filled(*lines))), 1)
        self.assertEqual(texts(filled(*lines), ["Sir Walter Barrow", "Tarn of"]), [])

    def test_chinese_is_read_sign_by_sign(self):
        text = "".join(chr(0x4E00 + at) for at in range(2400))
        line = "燈滅了沒有人點"
        self.assertEqual(texts(f"{text[:300]}。{line}。{text[300:2000]}。他說{line}了。{text[2000:]}"), [line])

    def test_words_that_return_at_once_are_on_one_page_and_need_nothing(self):
        line = "the winter garden keeps its own counsel."
        self.assertEqual(texts(filled(f"{line} {line} {line}")), [])

    def test_a_refrain_of_plain_words_is_found_as_a_sentence(self):
        text = filled(*["So it is."] * 12) + " so it" * 30 + " it is" * 30
        self.assertIn("So it is", texts(text))

    def test_the_number_of_rows_has_a_limit(self):
        lines = [f"copper{at} lantern{at} harbour{at}." for at in range(300)]
        self.assertEqual(len(echoes.found_in(" ".join(lines * 2))), echoes.FEWEST_ROWS)


class Choosing(unittest.TestCase):
    def setUp(self):
        self.text = filled("then came the winter garden keeps its own counsel.", "then came the winter garden keeps its own counsel.")
        self.rows = echoes.found_in(self.text)

    def agreed(self, *answers, named=()):
        return echoes.agreed(self.text, self.rows, [echoes.chosen(self.rows, answer) for answer in answers], named)

    def test_both_votes_count_and_the_shorter_wording_stays(self):
        [one] = self.agreed([[1, "the winter garden keeps its own counsel.", "refrain", 3]], [[1, "winter garden keeps its own counsel", "saying", 2]])
        self.assertEqual((one["text"], one["count"], one["loss"], len(one["places"])), ("winter garden keeps its own counsel", 2, 5, 2))
        self.assertEqual(self.agreed([[1, "the winter garden", "refrain", 3]], []), [])

    def test_a_third_vote_decides_what_two_leave_open(self):
        vote = lambda loss: echoes.chosen(self.rows, [[1, self.rows[0].text, "refrain", loss]] if loss else [])
        for two, is_open in (((3, 2), False), ((3, 0), True), ((2, 2), True), ((1, 0), False), ((0, 0), False)):
            with self.subTest(two=two):
                self.assertEqual(bool(echoes.in_doubt(self.rows, [vote(one) for one in two])), is_open)
        for three, is_echo in (((3, 0, 2), True), ((2, 2, 2), False), ((3, 1, 1), False)):
            with self.subTest(three=three):
                self.assertEqual(bool(echoes.agreed(self.text, self.rows, [vote(one) for one in three])), is_echo)

    def test_words_that_are_not_in_the_row_do_not_count(self):
        [one] = self.agreed(*[[[1, "somebody else's words", "refrain", 3]]] * 2)
        self.assertEqual(one["text"], self.rows[0].text)

    def test_an_answer_of_another_form_is_left_out(self):
        for answer in (None, "text", [1], [[1, "the winter garden"]], [[9, "the winter garden", "refrain", 3]], [["1", "x", "refrain", 3]], [[1, "the winter garden", "nonsense", 3]], [[1, "the winter garden", "refrain", 9]], [[1, 2, "refrain", 3]]):
            with self.subTest(str(answer)):
                self.assertEqual(self.agreed(answer, answer), [])

    def test_a_name_of_the_index_is_not_fixed_twice(self):
        self.assertEqual(self.agreed(*[[[1, "the winter garden", "title", 3]]] * 2, named=["The Winter Garden"]), [])


class Hearing(unittest.TestCase):
    rows = [{"id": "a", "text": "ride on"}, {"id": "b", "text": "Ride on over all obstacles"}, {"id": "c", "text": "so it goes"}]

    def test_the_longest_wording_on_a_page_counts(self):
        heard = lambda text: [one["id"] for one in echoes.heard(self.rows, text)]
        self.assertEqual(heard("“Ride on\nover all obstacles!”"), ["b"])
        self.assertEqual(heard("Ride on, he said. Also it goes."), ["a"])

    def test_a_wording_comes_without_marks_and_not_too_long(self):
        said = echoes.said_as(self.rows, [[1, " «weiter reiten.» "], [2, "x" * 500], [3, ""], [4, "nobody"], "nonsense"])
        self.assertEqual(said, {"a": "weiter reiten"})


if __name__ == "__main__":
    unittest.main()
