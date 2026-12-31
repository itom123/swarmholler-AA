import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from police import darkroom, stand

SHA = "ab" * 32


class DarkroomTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.home = Path(place.name).resolve()
        self.data = self.home / "data"
        (self.data / "vault" / "uploads").mkdir(parents=True)
        (self.home / "room").mkdir()
        (self.home / "book.pdf").write_bytes(b"%PDF-made-up")
        settings = {"BABEL_DATA_DIR": str(self.data), "BABEL_PAGE": str(self.home / "none.html"), "NOTION_API_TOKEN": "a made-up secret"}
        for patch in (mock.patch.dict(os.environ, settings), mock.patch.object(darkroom, "reading_room", lambda: self.home / "room")):
            patch.start()
            self.addCleanup(patch.stop)

    def page(self, **more):
        return {"path": str(self.home / "book.pdf"), "sha256": SHA, "page": 3, "to": "fr", **more}

    def with_stand(self, code):
        script = self.home / "stand.py"
        script.write_text("import json,os,sys,time\njob=json.load(sys.stdin)\n" + code, encoding="utf-8")
        patch = mock.patch.object(darkroom, "STAND", script)
        patch.start()
        self.addCleanup(patch.stop)

    def shelve(self, key, body=b"%PDF-made-up"):
        with closing(sqlite3.connect(self.data / "user-library.sqlite3")) as library:
            library.execute("CREATE TABLE IF NOT EXISTS item_files(item_id,storage_key,extension,sha256)")
            library.execute("INSERT INTO item_files VALUES('one',?,'pdf',?)", (key, SHA))
            library.commit()
        root, name = (self.home / "room", key.removeprefix("reading-room/")) if key.startswith("reading-room/") else (self.data / "vault", key)
        if ".." not in name:
            (root / name).write_bytes(body)

    def test_a_book_is_found_by_its_entry_in_both_places(self):
        for key, root in (("uploads/one.pdf", self.data / "vault"), ("reading-room/one.pdf", self.home / "room")):
            with self.subTest(key):
                (self.data / "user-library.sqlite3").unlink(missing_ok=True)
                self.shelve(key)
                self.assertEqual(Path(darkroom.book_of({"item": "one", "sha256": SHA})["file"]), root / key.removeprefix("reading-room/"))

    def test_a_book_outside_the_library_is_refused(self):
        self.shelve("uploads/../../../secret.pdf")
        with self.assertRaises(darkroom.Unseen):
            darkroom.book_of({"item": "one", "sha256": SHA})

    def test_the_stand_gets_no_secret_and_its_own_temporary_folder(self):
        self.with_stand("print(json.dumps([{'numbers': None, 'errors': [], 'seconds': 0, 'names': sorted(os.environ), 'tmp': os.environ['TMP'] == job['home'] == os.getcwd()}]))")
        made = darkroom.develop_many(self.home, [self.page()], self.home / "out")[0]
        self.assertNotIn("NOTION_API_TOKEN", made["names"])
        self.assertTrue(made["tmp"])

    def test_a_page_that_cannot_be_opened_does_not_stop_the_others(self):
        self.with_stand("print(json.dumps([{'numbers': {'page': page['page']}, 'errors': [], 'seconds': 0} for page in job['pages']]))")
        pages = [self.page(page=1), self.page(path=str(self.home / "gone.pdf")), self.page(page=2)]
        first, gone, last = darkroom.develop_many(self.home, pages, self.home / "out")
        self.assertEqual((first["numbers"], last["numbers"]), ({"page": 1}, {"page": 2}))
        self.assertIsNone(gone["numbers"])
        self.assertIn("Unseen", gone["errors"][0])

    def test_kept_translations_are_used_only_when_they_are_wanted(self):
        kept = self.data / "translations" / SHA[:2] / SHA
        kept.mkdir(parents=True)
        out = self.home / "0.jpg"
        self.assertEqual(darkroom.asked(self.page(), out, "kept")["kept"], str(kept))
        self.assertIsNone(darkroom.asked(self.page(), out, "made")["kept"])

    def test_a_stand_that_hangs_or_fails_is_reported(self):
        self.with_stand("sys.exit('no room')")
        with self.assertRaisesRegex(darkroom.Unseen, "no room"):
            darkroom.develop(self.home, self.page(), self.home / "a.jpg")
        self.with_stand("time.sleep(60)")
        with mock.patch.object(darkroom, "START_SECONDS", 1), mock.patch.object(darkroom, "PAGE_SECONDS", 0), self.assertRaisesRegex(darkroom.Unseen, "in time"):
            darkroom.develop(self.home, self.page(), self.home / "a.jpg")

    def test_the_picture_is_put_where_it_is_wanted(self):
        self.with_stand("open(job['pages'][0]['out'], 'wb').write(b'a picture')\nprint(json.dumps([{'numbers': {}, 'errors': [], 'seconds': 0}]))")
        darkroom.develop(self.home, self.page(), self.home / "deep" / "a.jpg")
        self.assertEqual((self.home / "deep" / "a.jpg").read_bytes(), b"a picture")


class StandTests(unittest.TestCase):
    TEXT = "The harbour was quiet, and the boats lay side by side in the evening light."

    def test_made_up_words_have_the_length_of_a_translation(self):
        letters = sum(letter.isalnum() for letter in self.TEXT)
        for to, least, most in (("zh-Hans", 0.35, 0.5), ("ja", 0.35, 0.5), ("fr", 1.0, 1.6), ("ru", 1.0, 1.6), ("ar", 1.0, 1.6)):
            with self.subTest(to):
                said = stand.pretend(self.TEXT, to)
                self.assertTrue(least <= sum(letter.isalnum() for letter in said) / letters <= most, said)
                self.assertNotEqual(said, self.TEXT)

    def test_made_up_words_are_always_the_same(self):
        self.assertEqual(stand.pretend(self.TEXT, "ko"), stand.pretend(self.TEXT, "ko"))
        self.assertGreater(len(stand.pretend("港口很安静，船并排停着。", "en")), 20)

    def test_the_answer_fits_the_question_of_the_translator(self):
        asked = [{"content": ""}, {"content": json.dumps({"paragraphs": [{"id": 4, "sentences": [self.TEXT, "Short."]}]})}]
        said = json.loads(stand.answer_for("de", asked))
        self.assertEqual([len(said["paragraphs"]), said["paragraphs"][0]["id"], len(said["paragraphs"][0]["sentences"])], [1, 4, 2])
        self.assertTrue(self.TEXT.startswith(said["paragraphs"][0]["sentences"][0][0]))

    def test_the_real_translator_takes_the_made_up_words(self):
        with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parent / "babel"), *sys.path]):
            import translator
        with tempfile.TemporaryDirectory() as place:
            made = stand.translator_of(translator)
            made.start(Path(place))
            pieces = [translator.Piece("body", (self.TEXT, "It was late.")), translator.Piece("head", ("The Harbour",))]
            for to in ("zh-Hans", "ko", "fr", "ru", "ar"):
                with self.subTest(to):
                    answer = made.ask(1, SHA, to, pieces, hold=5)
                    self.assertEqual((sorted(answer.texts), answer.waiting, answer.trouble), ([0, 1], [], None))


if __name__ == "__main__":
    unittest.main()
