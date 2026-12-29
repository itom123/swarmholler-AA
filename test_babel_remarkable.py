from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-remarkable-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"
os.environ["LOCALAPPDATA"] = str(Path(_TMP) / "local")

import book_text  # noqa: E402
import cut_lane  # noqa: E402
import published  # noqa: E402
import remarkable  # noqa: E402
import server  # noqa: E402

server.init_db()

IMPRINT = "First published 2001 by Made University Press. All rights reserved. ISBN 978-0-306-40615-7. Printed in Madeland."
STORY = " ".join(f"The {word} walks over hill number {'x' * (number % 7)}{word} and tells of {word}ness again." for number, word in enumerate(
    "amber birch cedar delta ember fjord grove heath inlet jetty knoll larch marsh north ocean prairie quarry ridge slope tundra upland valley willow yonder zenith".split() * 4))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def epub(path: Path, *pages: str, about: str = "<package><dc:publisher>Made Press</dc:publisher></package>") -> Path:
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", "<container/>")
        book.writestr("book.opf", about)
        for number, page in enumerate(pages):
            book.writestr(f"{number}.xhtml", f"<html><head><title>x</title></head><body><p>{page}</p></body></html>")
    return path


class Sorting(unittest.TestCase):
    def judge(self, name: str, *front: str, about: str = "", is_pdf: bool = True, pages: int = 12, authors=frozenset(), size: int = 0) -> str:
        return published.judge(name, {"front": [*front, "word " * 500], "about": about, "is_pdf": is_pdf, "pages": pages, "letters": size}, set(authors))

    def test_published_work_goes_in(self):
        self.assertEqual(self.judge("abc.pdf", IMPRINT), published.PUBLISHED)
        self.assertEqual(self.judge("abc.pdf", "Journal of Made Studies, Vol. 12, No. 3 https://doi.org/10.1234/made.5"), published.PUBLISHED)
        self.assertEqual(self.judge("abc", "x", is_pdf=False, size=400_000), published.PUBLISHED)
        self.assertEqual(self.judge("Writer, Ann - An Essay.pdf", "An essay."), published.UNSURE)
        self.assertEqual(self.judge("Writer, Ann - An Essay.pdf", "An essay.", authors={("ann", "writer")}), published.PUBLISHED)

    def test_private_papers_stay_out(self):
        for name, text in (
            ("210101 To Mum.pdf", "Dear Mum, kind regards, best wishes, Ann"),
            ("Flat.pdf", "Tenancy agreement. Date of birth: 1 May. Sort code 00-00-00. Account number 1."),
            ("My Diary.pdf", "Monday. I walked."),
            ("Final.pdf", "A thesis submitted in partial fulfilment of the requirements for the degree of Doctor of Philosophy. Made University Press."),
            ("Handbook.pdf", "Module handbook. Learning outcomes. Routledge."),
            ("Scan0001.pdf", "Some words without any sign of a publisher."),
        ):
            with self.subTest(name):
                self.assertNotEqual(self.judge(name, text), published.PUBLISHED)

    def test_a_file_without_words_is_a_scan(self):
        self.assertEqual(published.judge("a.pdf", {"front": ["", " "], "about": "", "is_pdf": True, "pages": 2, "letters": 0}, set()), published.SCAN)


class Texts(unittest.TestCase):
    def test_the_same_text_is_found_in_another_file(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        one, two, other = epub(folder / "a.epub", IMPRINT, STORY), epub(folder / "b.epub", "Another front", STORY, "An index"), epub(folder / "c.epub", IMPRINT, STORY[::-1])
        seen = book_text.read(one)
        self.assertGreater(book_text.share(two, seen["passages"])["share"], 0.8)
        self.assertLess(book_text.share(other, seen["passages"])["share"], remarkable.SAME_TEXT)

    def test_the_reader_runs_alone(self):
        path = epub(Path(_TMP) / "alone.epub", IMPRINT)
        done = subprocess.run([sys.executable, "-I", "-B", str(remarkable.READER), "", "read", str(path)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertIn("Made University Press", json.loads(done.stdout)["front"][0])


class Reader:
    child = None

    def ask(self, task, path, wanted=None):
        return book_text.read(path) if task == "read" else book_text.share(path, wanted)

    def interrupt(self):
        pass


class Intake(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, LOCALAPPDATA=str(Path(_TMP) / 'local')))
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("remarkable_documents", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("DELETE FROM audit_log")
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash,role) VALUES(1,'a@example.org','a','A','x','admin')")
        self.conn.execute("INSERT INTO audit_log(action,target_id,created_at) VALUES('user.bootstrap_admin','1',?)", (server.now_iso(),))
        self.conn.commit()
        self.root = Path(tempfile.mkdtemp(dir=_TMP))
        self.lane = remarkable.Lane(Reader())
        self.document("old", "An Old Book")
        remarkable.look(self.conn, self.roots())
        for target in (mock.patch.object(remarkable, "STILL_SECONDS", -5), mock.patch.object(remarkable, "whole_length", return_value=None)):
            target.start()
            self.addCleanup(target.stop)

    also = None

    def roots(self) -> list[Path]:
        return [self.root, *([self.also] if self.also else [])]

    def document(self, name: str, title: str, *pages: str, parent: str = "", root: Path | None = None, **more) -> None:
        epub((root or self.root) / f"{name}.epub", *(pages or (IMPRINT, STORY)))
        self.describe(name, title, parent, root=root, **more)

    def describe(self, name: str, title: str, parent: str = "", kind: str = "DocumentType", root: Path | None = None, **more) -> None:
        ((root or self.root) / f"{name}.metadata").write_text(json.dumps({"visibleName": title, "parent": parent, "type": kind, **more}), encoding="utf-8")

    def work(self, ready: dict | None = None) -> None:
        remarkable.look(self.conn, self.roots())
        for _ in range(12):
            if ready:
                self.conn.execute(
                    "UPDATE items SET metadata_state='ready', title=?, authors=?, isbn=? WHERE metadata_state='queued'", (ready["title"], json.dumps(ready["authors"]), ready.get("isbn")))
                self.conn.commit()
            if not self.lane.step(self.conn, self.roots()):
                break

    def status(self, name: str) -> str:
        return self.conn.execute("SELECT status FROM remarkable_documents WHERE id=?", (name,)).fetchone()[0]

    def items(self) -> list:
        return self.conn.execute("SELECT * FROM items ORDER BY created_at, id").fetchall()

    def held(self, title: str, authors: list[str], *pages: str) -> str:
        item_id, now = str(uuid.uuid4()), server.now_iso()
        place = server.UPLOADS / item_id / "original.epub"
        place.parent.mkdir(parents=True)
        epub(place, *pages)
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,metadata_state,created_at,updated_at) VALUES(?,1,'book',?,?,'ready',?,?)", (item_id, title, json.dumps(authors), now, now))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'a.epub','epub','application/epub+zip',?,?,?)",
            (str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.epub", place.stat().st_size, cut_lane.digest(place), now))
        self.conn.commit()
        return item_id

    BOOK = {"title": "The Made Book", "authors": ["Ann Writer"]}

    def test_only_new_documents_are_taken(self):
        self.document("new", "The Made Book.epub")
        self.work(self.BOOK)
        self.assertEqual((self.status("old"), self.status("new")), ("known", "taken"))
        item = self.items()[0]
        self.assertEqual((len(self.items()), item["title"], item["visibility"], item["owner_id"]), (1, "The Made Book", "private", 1))
        self.assertEqual(json.loads(item["extra"])["remarkable_id"], "new")
        self.assertTrue((self.root / "new.epub").is_file())

    def second(self) -> Path:
        self.also = Path(tempfile.mkdtemp(dir=_TMP))
        return self.also

    def test_a_document_in_both_folders_is_one_book_and_the_first_folder_decides(self):
        self.document("new", "The Name On The Tablet", root=self.second())
        self.document("new", "The Name In Windows")
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 1))
        self.assertEqual(json.loads(self.items()[0]["extra"])["original_filename"], "The Name In Windows")

    def test_a_book_that_came_straight_from_the_tablet_is_not_added_again_by_the_app(self):
        self.document("new", "The Made Book", root=self.second())
        self.work(self.BOOK)
        before = [dict(item) for item in self.items()]
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        shutil.rmtree(self.also)
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), [dict(item) for item in self.items()]), ("taken", before))

    def test_a_book_that_the_library_sent_comes_back_as_the_same_entry(self):
        sent = self.held("The Made Book", ["Ann Writer"], IMPRINT, STORY)
        self.describe("new", "The Made Book", root=self.second())
        shutil.copy(server.UPLOADS / sent / "original.epub", self.also / "new.epub")
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), [item["id"] for item in self.items()]), ("double", [sent]))

    def test_files_that_cannot_be_read_do_not_stop_the_others(self):
        self.document("deep", "Deep", root=self.second())
        (self.also / "deep.epub").rename(self.also / "deep.pdf")
        (self.also / "deep.content").write_text("[" * 200_000, encoding="utf-8")
        (self.also / "deeper.metadata").write_text("[" * 200_000, encoding="utf-8")
        self.document("half", "A letter \ud800", "Only words", root=self.also)
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        with mock.patch.object(remarkable, "NOTICE_SECONDS", 0):
            self.lane.tells_at = 0
            self.lane.tell()
        self.assertEqual((self.status("new"), self.status("half"), self.lane.left_out), ("taken", "left_out", []))

    def test_a_book_that_came_only_over_wifi_says_so(self):
        for name, wifi in (("one", True), ("two", False)):
            self.document(name, name, IMPRINT, STORY[::-1] if wifi else STORY, root=self.also or self.second())
            if wifi:
                (self.also / f"{name}.over-wifi").touch()
        self.work()
        self.assertEqual({json.loads(item["extra"])["original_filename"]: json.loads(item["extra"]).get("route") for item in self.items()}, {"one": "wifi", "two": None})

    def test_an_old_document_of_the_first_folder_stays_known(self):
        self.document("old", "An Old Book", root=self.second())
        self.work(self.BOOK)
        self.assertEqual((self.status("old"), self.items()), ("known", []))

    def test_the_second_folder_alone_or_missing_changes_nothing(self):
        with mock.patch.dict(os.environ, {"BABEL_REMARKABLE": "", "BABEL_REMARKABLE_ALSO": str(self.root)}):
            self.assertEqual((remarkable.folders(), remarkable.is_on()), ([], False))
        self.also = self.root / "not there"
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        self.assertEqual(self.status("new"), "taken")

    def rendering(self, name: str, title: str, data: bytes = b"%PDF-1.7 made by the tablet\n%%EOF") -> None:
        (self.root / f"{name}.pdf").write_bytes(data)
        (self.root / f"{name}.content").write_text(json.dumps({"fileType": "epub"}), encoding="utf-8")
        self.describe(name, title)

    def test_the_pdf_that_the_tablet_makes_from_an_epub_is_never_a_book(self):
        self.rendering("new", "The Made Book")
        self.work(self.BOOK)
        self.assertEqual((len(self.items()), self.conn.execute("SELECT count(*) FROM remarkable_documents WHERE id='new'").fetchone()[0]), (0, 0))
        epub(self.root / "new.epub", IMPRINT, STORY)
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 1))
        self.assertEqual([row["extension"] for row in self.conn.execute("SELECT extension FROM item_files")], ["epub"])
        self.rendering("new", "The Made Book", b"%PDF-1.7 another text size\n%%EOF")
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 1))

    def test_a_pdf_waits_until_its_kind_is_known(self):
        place = self.root / "paper.pdf"
        place.write_bytes(b"%PDF-1.7\n%%EOF")
        self.assertIsNone(remarkable.file_of(self.root, "paper"))
        for said, found in (("{", None), ("[]", None), ("{}", None), ('{"fileType": "epub"}', None), ('{"fileType": "notebook"}', None), ('{"fileType": "pdf"}', place)):
            with self.subTest(said):
                (self.root / "paper.content").write_text(said, encoding="utf-8")
                self.assertEqual(remarkable.file_of(self.root, "paper"), found)

    def test_a_book_waits_for_its_details_before_the_check_and_the_cut(self):
        self.document("new", "The Made Book")
        self.work()
        self.assertEqual(self.status("new"), "added")

    def test_a_text_that_the_library_has_is_not_kept_twice(self):
        kept = self.held("Made Book, The: A Story", ["Ann Writer"], "Another scan", STORY)
        self.document("new", "whatever")
        before = set(server.UPLOADS.iterdir())
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), [item["id"] for item in self.items()]), ("double", [kept]))
        self.assertEqual(set(server.UPLOADS.iterdir()), before)

    def test_a_chapter_of_a_book_in_the_library_is_not_added(self):
        kept = self.held("Collected Works", ["Ann Writer"], IMPRINT, STORY[::-1], STORY)
        self.document("new", "One chapter", IMPRINT, STORY)
        self.work({"title": "On Walking", "authors": ["Ann Writer"]})
        self.assertEqual((self.status("new"), [item["id"] for item in self.items()]), ("double", [kept]))

    def test_another_volume_and_another_translation_are_kept(self):
        self.held("The Made Book", ["Ann Writer"], IMPRINT, STORY[::-1])
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 2))

    def test_a_revised_edition_is_not_a_double(self):
        ours = {"title": "Made Works", "subtitle": None, "authors": '["Ann Writer"]', "year": 2020, "publisher": "New House"}
        theirs, seen = {**ours, "year": 1950, "publisher": "Old Press"}, {"passages": ["x"] * 60, "letters": 500_000, "pages": 300}
        for row, share, is_double in ((theirs, 0.7, False), (theirs, 0.95, True), (ours, 0.4, True), (ours, 0.1, False), ({**theirs, "title": "All Papers"}, 0.7, False)):
            self.assertEqual(remarkable.is_twin(ours, row, seen, {"share": share, "letters": 900_000, "pages": 300}), is_double)
        self.assertTrue(remarkable.is_twin(ours, {**theirs, "title": "All Papers"}, {**seen, "letters": 40_000}, {"share": 0.6, "letters": 900_000, "pages": 300}))

    def test_books_without_words_are_compared_by_name_and_length(self):
        ours = {"title": "Made Works, Volume II", "subtitle": None, "authors": '["Ann Writer"]', "year": 1950, "publisher": "Old Press"}
        seen = {"passages": [], "letters": 0, "pages": 100}
        for row, pages, is_double in ((ours, 202, True), (ours, 108, False), ({**ours, "title": "Made Works, Volume III"}, 100, False), ({**ours, "authors": "[]"}, 100, False), ({**ours, "year": 1999}, 100, True), ({**ours, "year": 1999, "publisher": "New House"}, 100, False)):
            self.assertEqual(remarkable.is_twin(ours, row, seen, {"share": 0, "letters": 0, "pages": pages}), is_double)

    def scans(self, new: tuple[str, int], *held: tuple[str, str, int]) -> str:
        texts, sizes, ids = {}, {}, []
        for title, text, pages in held:
            item_id = self.held(title, ["Ann Writer"], text)
            self.conn.execute("UPDATE item_files SET extension='pdf' WHERE item_id=?", (item_id,))
            texts[item_id], sizes[item_id] = text, pages
            ids.append(item_id)
        self.conn.commit()
        self.document("new", "The Made Book", *new[0].split("\f"))
        self.conn.execute("DELETE FROM remarkable_documents WHERE id='new'")

        def size_of(path) -> int:
            return next((pages for item_id, pages in sizes.items() if item_id in str(path)), new[1])

        def ask(task, path, wanted=None):
            blank = {"pages": size_of(path), "letters": 0, "share": 0.0}
            return {**blank, "front": [""], "about": "", "is_pdf": True, "passages": []} if task == "read" else blank

        engine = mock.Mock(read=lambda path: next((text for item_id, text in texts.items() if item_id in str(path)), new[0]))
        with mock.patch.object(self.lane.reader, "ask", side_effect=ask), mock.patch.object(remarkable, "UNREAD_SECONDS", 0), mock.patch.dict(os.environ, {"BABEL_REMARKABLE": str(self.root)}):
            for _ in range(4):
                self.work(self.BOOK)
                while remarkable.Scans().step(self.conn, engine):
                    pass
        self.assertEqual({item["id"] for item in self.items()} >= set(ids), True)
        return self.status("new")

    def test_two_scans_of_a_book_are_compared_by_their_words(self):
        self.assertEqual(self.scans((f"{IMPRINT}\f{STORY}", 200), ("Made Book, The", f"Another cover. {IMPRINT} {STORY}", 203)), "double")
        self.assertEqual((len(self.items()), self.lane.left_out), (1, []))

    def test_scans_with_the_same_name_and_other_words_are_kept(self):
        self.assertEqual(self.scans((f"{IMPRINT}\f{STORY}", 200), ("The Made Book", STORY[::-1], 200)), "taken")
        self.assertEqual((len(self.items()), self.lane.left_out), (2, []))

    def test_volumes_with_the_same_front_pages_are_not_one_book(self):
        rows = [{"title": title, "subtitle": None, "authors": '["Ann Writer"]', "year": 1970, "publisher": "Old Press", "extension": "pdf"} for title in ("Songs, Volume 1", "Songs, Volume 2", "Songs")]
        seen = {"pages": 100, "letters": 0, "passages": []}
        self.assertFalse(remarkable.is_worth_reading(rows[0], rows[1], seen, seen))
        self.assertTrue(remarkable.is_worth_reading(rows[0], rows[2], seen, seen))
        self.assertEqual(remarkable.is_twin_scan(rows[0], rows[2], seen, seen, 0.57), (False, False))
        self.assertEqual(remarkable.is_twin_scan(rows[0], rows[2], seen, seen, 0.92), (True, True))

    def test_a_whole_scan_is_kept_when_the_library_has_only_a_part(self):
        self.assertEqual(self.scans((f"{IMPRINT}\f{STORY}", 200), ("The Made Book", f"{IMPRINT} {STORY}", 30)), "taken")

    def test_scans_that_nobody_can_read_are_compared_by_name(self):
        self.assertEqual(self.scans((f"{IMPRINT}\f{STORY}", 200), ("The Made Book", "", 200)), "left_out")
        self.assertEqual(self.lane.left_out, ["The Made Book"])

    def test_a_scan_waits_for_the_graphics_card(self):
        item_id = self.held("The Made Book", ["Ann Writer"], STORY)
        row = self.conn.execute("SELECT i.id, f.sha256 FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.id=?", (item_id,)).fetchone()
        with self.assertRaises(remarkable.Unread):
            remarkable.front_text(self.conn, row)
        busy = mock.Mock(read=mock.Mock(side_effect=remarkable.ocr_engine.Unavailable("in use")))
        self.assertTrue(remarkable.Scans().read_front(self.conn, busy))
        self.assertEqual(tuple(self.conn.execute("SELECT status, attempts FROM front_texts").fetchone()), ("queued", 0))
        self.conn.execute("UPDATE front_texts SET available_at='2000'")
        self.assertTrue(remarkable.Scans().read_front(self.conn, mock.Mock(read=lambda path: "Some words")))
        self.assertEqual(remarkable.front_text(self.conn, row), "somewords")

    def test_the_same_file_again_makes_no_second_entry(self):
        self.document("one", "The Made Book")
        self.work(self.BOOK)
        shutil.copyfile(self.root / "one.epub", self.root / "two.epub")
        self.describe("two", "The Made Book (1)")
        self.work(self.BOOK)
        self.assertEqual((self.status("two"), len(self.items())), ("double", 1))

    def test_a_private_paper_is_left_out_with_a_notice(self):
        self.document("mine", "210101 To Mum", "Dear Mum, kind regards")
        self.work()
        self.assertEqual((self.status("mine"), self.items()), ("left_out", []))
        self.lane.tells_at = 0
        self.lane.tell()
        notices = list((Path(_TMP) / "local" / "SwarmhollerAutoSync" / "notices").glob("*.json"))
        self.assertIn("210101 To Mum", json.loads(notices[0].read_text(encoding="utf-8"))["text"])
        self.assertEqual(self.lane.left_out, [])

    def test_a_file_that_cannot_be_read_is_named_too(self):
        self.document("bad", "A Broken Book")
        remarkable.look(self.conn, self.roots())
        with mock.patch.object(self.lane.reader, "ask", side_effect=ValueError("broken")), contextlib.redirect_stderr(io.StringIO()):
            for _ in range(remarkable.MAX_ATTEMPTS):
                self.conn.execute("UPDATE remarkable_documents SET available_at='2000'")
                self.conn.commit()
                self.lane.step(self.conn, self.roots())
        self.assertEqual((self.status("bad"), self.lane.left_out), ("left_out", ["A Broken Book"]))

    def test_the_owner_can_choose_with_a_folder(self):
        self.document("mine", "An Unclear Essay", "Only words")
        self.work()
        self.assertEqual(self.status("mine"), "left_out")
        self.describe("folder", remarkable.CHOSEN, kind="CollectionType")
        self.describe("inner", "Essays", "folder", kind="CollectionType")
        self.describe("mine", "An Unclear Essay", "inner")
        self.describe("old", "An Old Book", "folder")
        self.work({"title": "An Unclear Essay", "authors": []})
        self.assertEqual((self.status("mine"), self.status("old")), ("taken", "taken"))

    def test_trash_notebooks_and_folders_are_not_looked_at(self):
        self.document("bin", "Thrown Away", parent="trash")
        self.document("dead", "Deleted", deleted=True)
        self.describe("notes", "A Notebook")
        self.work()
        self.assertEqual([row["id"] for row in self.conn.execute("SELECT id FROM remarkable_documents")], ["old"])

    def test_a_file_that_still_arrives_is_not_read(self):
        self.document("new", "The Made Book")
        with mock.patch.object(remarkable, "STILL_SECONDS", 60):
            remarkable.look(self.conn, self.roots())
            self.lane.step(self.conn, self.roots())
        self.assertEqual((self.status("new"), self.items()), ("waiting", []))
        (self.root / "new.epub").unlink()
        self.conn.execute("UPDATE remarkable_documents SET available_at='2000'")
        self.lane.step(self.conn, self.roots())
        self.assertEqual(self.status("new"), "gone")
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        self.assertEqual(self.status("new"), "taken")

    def test_a_file_that_was_cut_off_waits_for_the_next_sync(self):
        self.document("new", "The Made Book")
        place = self.root / "new.epub"
        whole = place.read_bytes()
        place.write_bytes(whole[:len(whole) // 2])
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), self.items()), ("waiting", []))
        self.conn.execute("UPDATE remarkable_documents SET available_at='2000'")
        with mock.patch.object(remarkable, "UNFINISHED_SECONDS", 0):
            self.lane.step(self.conn, self.roots())
        self.assertEqual((self.status("new"), self.lane.left_out), ("left_out", ["The Made Book"]))
        self.conn.execute("UPDATE remarkable_documents SET finished_at='2000-01-01T00:00:00.000Z' WHERE id='new'")
        place.write_bytes(whole)
        self.conn.execute("UPDATE remarkable_documents SET available_at='2000'")
        self.work(self.BOOK)
        self.assertEqual(self.status("new"), "taken")
        for text, is_whole in ((b"%PDF-1.7 words\n%%EOF\n", True), (b"%PDF-1.7 words", False)):
            (self.root / "a.pdf").write_bytes(text)
            self.assertEqual(remarkable.is_whole(self.root / "a.pdf"), is_whole)

    def test_a_new_file_of_a_document_that_was_left_out_is_read(self):
        self.document("new", "An Unclear Essay", "Only words")
        self.work()
        self.assertEqual((self.status("new"), remarkable.look(self.conn, self.roots())), ("left_out", 0))
        self.conn.execute("UPDATE remarkable_documents SET finished_at='2000-01-01T00:00:00.000Z' WHERE id='new'")
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        self.assertEqual(self.status("new"), "taken")

    def test_the_library_keeps_a_book_that_is_removed_from_the_tablet(self):
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        self.document("soon", "Another Book", IMPRINT, STORY[::-1])
        remarkable.look(self.conn, self.roots())
        self.lane.step(self.conn, self.roots())
        self.assertEqual(self.status("soon"), "added")
        before = [(item["id"], item["deleted_at"]) for item in self.items()]
        self.describe("new", "The Made Book", "trash")
        for path in [*self.root.glob("soon.*"), self.root / "new.epub"]:
            path.unlink()
        self.work({"title": "Another Book", "authors": ["Bo Other"]})
        (self.root / "new.metadata").unlink()
        self.work()
        self.assertEqual([(item["id"], item["deleted_at"]) for item in self.items()], before)
        self.assertEqual((self.status("new"), self.status("soon")), ("taken", "taken"))
        for item_id, _ in before:
            self.assertTrue(list((server.UPLOADS / item_id).iterdir()))

    def test_two_copies_that_arrive_together_make_one_entry(self):
        self.document("one", "The Made Book", IMPRINT, STORY)
        self.document("two", "The Made Book (1)", f"Another cover. {IMPRINT}", STORY)
        self.work(self.BOOK)
        self.assertEqual((sorted((self.status("one"), self.status("two"))), len(self.items())), (["double", "taken"], 1))

    def test_a_book_that_was_removed_from_the_tablet_and_loaded_again_is_a_double(self):
        self.document("one", "The Made Book")
        self.work(self.BOOK)
        kept = self.items()[0]["id"]
        for path in self.root.glob("one.*"):
            path.unlink()
        self.document("two", "xyz123", f"Another cover. {IMPRINT}", STORY)
        self.document("three", "made book FINAL", "No imprint", STORY)
        self.work(self.BOOK)
        self.assertEqual((self.status("two"), self.status("three"), [item["id"] for item in self.items()]), ("double", "double", [kept]))
        self.assertEqual(self.lane.left_out, [])

    def test_a_twin_by_name_only_is_named_and_the_owner_can_add_it(self):
        self.document("new", "Volume Without Number")
        with mock.patch.object(remarkable, "already_there", side_effect=lambda conn, reader, item, seen, beat: (item, False)):
            self.work(self.BOOK)
            self.assertEqual((self.status("new"), self.items(), self.lane.left_out), ("left_out", [], ["Volume Without Number"]))
            self.describe("folder", remarkable.CHOSEN, kind="CollectionType")
            self.describe("new", "Volume Without Number", "folder")
            self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 1))

    def test_an_entry_with_notes_is_never_taken_back(self):
        self.held("The Made Book", ["Ann Writer"], "Another scan", STORY)
        self.document("new", "The Made Book")
        with mock.patch.object(remarkable, "has_notes", return_value=True):
            self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 2))

    def test_an_error_in_the_last_check_leaves_the_entry(self):
        self.document("new", "The Made Book")
        with mock.patch.object(remarkable, "already_there", side_effect=OSError("away")), contextlib.redirect_stderr(io.StringIO()):
            for _ in range(8):
                self.work(self.BOOK)
                self.conn.execute("UPDATE remarkable_documents SET available_at='2000'")
                self.conn.commit()
        self.assertEqual((self.status("new"), len(self.items()), self.lane.left_out), ("taken", 1, []))

    def test_a_removed_book_does_not_come_back(self):
        self.document("new", "The Made Book")
        self.work(self.BOOK)
        self.conn.execute("UPDATE items SET deleted_at='2026-01-01'")
        self.work(self.BOOK)
        self.assertEqual((self.status("new"), len(self.items())), ("taken", 1))

    def test_a_scan_is_read_on_this_computer_first(self):
        self.document("scan", "Scan0001")
        blank = {"front": ["", ""], "about": "", "is_pdf": True, "pages": 40, "letters": 0, "passages": []}
        with mock.patch.object(self.lane.reader, "ask", side_effect=lambda task, path, wanted=None: json.loads(json.dumps(blank))):
            self.work()
            self.assertEqual(self.status("scan"), "scan")
            engine = mock.Mock(read=lambda path: IMPRINT + "\n\f\n" + STORY)
            with mock.patch.dict(os.environ, {"BABEL_REMARKABLE": str(self.root)}):
                self.assertTrue(remarkable.Scans().step(self.conn, engine))
            self.work(self.BOOK)
        self.assertEqual(self.status("scan"), "taken")

    def test_a_part_of_a_book_is_marked(self):
        self.document("new", "Writer - The Made Book - Chapter 3")
        self.work(self.BOOK)
        self.assertIn("excerpt", json.loads(self.items()[0]["keywords"]))
        self.assertTrue(remarkable.near(100, 201) and remarkable.near(200, 101) and not remarkable.near(100, 140))
        for one, two in (("Works, Volume II", "Works, Volume III"), ("红宝书考试N1文字", "红宝书考试 N2 文字"), ("新版 初级 上", "新版 初级 下")):
            self.assertNotEqual(remarkable.numbers(one), remarkable.numbers(two))

    def test_it_is_off_without_a_folder(self):
        with mock.patch.dict(os.environ, {"BABEL_REMARKABLE": ""}):
            self.assertFalse(remarkable.is_on())


if __name__ == "__main__":
    unittest.main()
