import unittest

from police.leak import leaks


class LeakTests(unittest.TestCase):
    def test_a_line_of_a_book_is_found_and_never_repeated(self):
        line = "violet lanterns cross the quiet estuary"
        found = leaks(f"test('{line}', () => {{}})", ["text: " + line + " before the bells"])
        self.assertEqual(found, ["book text"])
        self.assertNotIn("violet", repr(found))

    def test_a_chinese_line_is_found_over_a_line_break(self):
        self.assertEqual(leaks("春風又綠江\n南岸明月何時照我還", ["text: 春風又綠江南岸明月何時照我還"]), ["book text"])

    def test_usual_words_of_a_book_are_no_leak(self):
        self.assertEqual(leaks("the page starts with the first line", ["text: the", "text: with the first word of a book", "text: 的一是不了人我"]), [])

    def test_names_of_a_book_are_found(self):
        self.assertEqual(leaks("A Made Up Atlas by Ada Quill, sample-book.pdf", ["title: A Made Up Atlas", "author: Ada Quill", "filename: sample-book.pdf"]), ["book title", "book author", "book file name"])
        self.assertEqual(leaks("Quiet Estuary", ["title: Quiet Estuary"]), ["book title"])
        self.assertEqual(leaks("燈塔守望者", ["title: 燈塔守望者"]), ["book title"])

    def test_a_title_of_usual_words_is_no_leak(self):
        self.assertEqual(leaks("the reader opens a page, ab-cd.txt", ["title: The Reader", "title: Page", "title: 書", "filename: ab-cd.txt"]), [])


if __name__ == "__main__":
    unittest.main()
