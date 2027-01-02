from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-sets-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_READING_ROOM_ROOT"] = str(Path(_TMP) / "room")
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import box_lane  # noqa: E402
import box_make  # noqa: E402
import box_pdf  # noqa: E402
import box_set  # noqa: E402
import cut_lane  # noqa: E402
import epub_pack  # noqa: E402
import excerpts  # noqa: E402
import paper_index  # noqa: E402
import server  # noqa: E402
import vault  # noqa: E402
import worker  # noqa: E402
from epub_source import Epub  # noqa: E402

server.init_db()
OLD = "2000-01-01T00:00:00.000Z"
WORDS = "The tide came in over the made up harbour and nobody counted the boats. "
COVER = b"\xff\xd8\xffcover"


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, {"BABEL_BOX_SETS": "1"}))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def isbn(number: int) -> str:
    digits = f"9787{number:08d}"
    return digits + str(-sum(int(digit) * (1, 3)[place % 2] for place, digit in enumerate(digits)) % 10)


def rights(title: str, number: int | None) -> str:
    return f"图书在版编目（CIP）数据\n{title} / 某人著. — 某地：某出版社，2001\nISBN {isbn(number)}\n版权所有" if number else "A page about nothing."


def book(title: str, number: int | None, *, chapters: int = 3, letters: int = 9000, link: str = "") -> dict:
    return {"title": title, "pages": [("cover", ""), ("rights", rights(title, number)), *((f"Chapter {one + 1}", f"{title} {one} " + WORDS * (letters // 60)) for one in range(chapters))], "link": link}


def made(path: Path, books: list[dict], *, title: str = "A Made Set", front: str = "总目录", unlisted: int = -1) -> Path:
    files, items, spine, entries = [("front.xhtml", f"<html><body><p>{front}</p></body></html>".encode())], [], [], [epub_pack.Entry("总目录", "front.xhtml", [])]
    for number, one in enumerate(books):
        files.append((f"b{number}/cover.jpg", COVER + str(number).encode()))
        kept = []
        for place, (name, text) in enumerate(one["pages"]):
            inside = '<img src="cover.jpg"/>' if name == "cover" else "".join(f"<p>{line}</p>" for line in text.split("\n"))
            if place == 2:
                inside += f'<p><a href="p3.xhtml">inside</a> <a href="../front.xhtml">{one["link"] or "outside"}</a></p>'
            files.append((f"b{number}/p{place}.xhtml", f"<html><body>{inside}</body></html>".encode()))
            if place > 1:
                kept.append(epub_pack.Entry(name, f"b{number}/p{place}.xhtml", []))
        if number != unlisted:
            entries.append(epub_pack.Entry(one["title"], f"b{number}/p0.xhtml", kept))
    for number, (name, _) in enumerate(files):
        kind = "image/jpeg" if name.endswith(".jpg") else "application/xhtml+xml"
        items.append(f'<item id="i{number}" href="{name}" media-type="{kind}"/>')
        if kind != "image/jpeg":
            spine.append(f'<itemref idref="i{number}"/>')
    package = (
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">x</dc:identifier><dc:title>{title}</dc:title><dc:language>zh</dc:language></metadata><manifest><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>{"".join(items)}</manifest>'
        f'<spine toc="ncx">{"".join(spine)}</spine></package>')
    box = '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="p.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
    epub_pack.pack(path, [("META-INF/container.xml", box.encode()), ("p.opf", package.encode()), ("toc.ncx", epub_pack.ncx(entries, title, "x").encode()), *files])
    return path


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=_TMP))

    def titles(self, books: list[dict], name: str = "", **how) -> list[str]:
        with Epub(made(self.folder / "set.epub", books, **how)) as epub:
            return [one.title for one in box_set.find(epub, [name])]


class WhatIsASet(Files):
    def test_books_with_an_imprint_of_their_own_are_a_set(self):
        self.assertEqual(self.titles([book("潮汐", 11), book("港口", 12), book("灯塔", 13)]), ["潮汐", "港口", "灯塔"])

    def test_a_book_without_an_imprint_belongs_to_a_set_that_is_proven(self):
        self.assertEqual(self.titles([book("潮汐", 11), book("港口", None), book("灯塔", 13)]), ["潮汐", "港口", "灯塔"])

    def test_chapters_and_essays_are_no_set(self):
        self.assertEqual(self.titles([book("潮汐", 11), book("港口", None), book("灯塔", None), book("沙滩", None)]), [])
        self.assertEqual(self.titles([book("潮汐", None), book("港口", None)], "The Collected Works"), [])

    def test_parts_with_the_imprint_of_one_book_are_no_set(self):
        same = [book("Part One", 11), book("Part Two", 11)]
        for one in same:
            one["pages"][1] = ("rights", rights("潮汐", 11))
        self.assertEqual(self.titles(same), [])

    def test_two_halves_of_a_work_are_one_book(self):
        halves = [book("潮汐（上）", 11), book("潮汐（下）", 12)]
        self.assertEqual(self.titles(halves), [])
        self.assertEqual(self.titles([*halves, book("港口", 13)]), ["潮汐", "港口"])

    def test_volumes_with_a_number_of_their_own_are_books(self):
        self.assertEqual(self.titles([book("潮汐1", 11), book("潮汐2", 12)]), ["潮汐1", "潮汐2"])

    def test_a_file_that_says_how_many_books_it_has_is_believed_if_they_are_there(self):
        books = [book("潮汐", None), book("港口", None), book("灯塔", None)]
        self.assertEqual(self.titles(books, "某人作品（套装共三册）"), ["潮汐", "港口", "灯塔"])
        self.assertEqual(self.titles(books, "某人作品（套装共4册）"), [])
        self.assertEqual(self.titles(books, "某人作品（全3册）"), [])
        self.assertEqual(self.titles(books, "Three Books: A Box Set of 3 books"), ["潮汐", "港口", "灯塔"])

    def test_a_first_book_that_the_contents_forget_is_found(self):
        self.assertEqual(self.titles([book("潮汐", 11), book("港口", 12), book("灯塔", 13)], unlisted=0), ["潮汐", "港口", "灯塔"])

    def test_words_that_belong_to_no_book_leave_the_file_whole(self):
        self.assertEqual(self.titles([book("潮汐", 11), book("港口", 12)], front=WORDS * 200), [])

    def test_the_number_of_books_is_read(self):
        self.assertEqual([box_set.number_of(text) for text in ("7", "三", "十", "十二", "二十", "三十二")], [7, 3, 10, 12, 20, 32])

    def test_the_count_of_the_volumes_and_the_number_of_the_part_leave_the_title(self):
        self.assertEqual(self.titles([book("潮汐（共2册）", 11), book("2.港口", 12), book("3.5 Tides", 13)]), ["潮汐", "港口", "3.5 Tides"])


class TheCut(Files):
    def cut(self, books: list[dict], looks=None) -> list[Path]:
        source = made(self.folder / "set.epub", books)
        folder = self.folder / "books"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        seen = {"width": 600, "height": 900, "small": [200, 20, 20] * 216}
        with mock.patch.object(box_make.cover_make, "seen_together", looks or (lambda pictures: [seen] * len(pictures))):
            return [folder / one["file"] for one in box_make.of_epub(source, folder, [])]

    def test_each_book_has_its_own_pages_contents_number_and_cover(self):
        first, second = self.cut([book("潮汐", 11), book("港口", 12)])
        with Epub(second) as epub:
            self.assertEqual((epub.title, epub.chapters), ("港口", [f"b1/p{number}.xhtml" for number in range(5)]))
            self.assertEqual([entry.title for entry in epub.contents], ["Chapter 1", "Chapter 2", "Chapter 3"])
            self.assertEqual((epub.cover, epub.read(epub.cover)), ("b1/cover.jpg", COVER + b"1"))
            self.assertIn(f"urn:isbn:{isbn(12)}", [mark.text for mark in epub.find("identifier")])
            self.assertFalse([name for name in epub.names if name.startswith("b0/") or name == "front.xhtml"])

    def test_links_inside_stay_and_links_to_the_set_go(self):
        first, _ = self.cut([book("潮汐", 11, link="返回总目录"), book("港口", 12)])
        with Epub(first) as epub:
            page = epub.read("b0/p2.xhtml").decode()
        self.assertIn('href="p3.xhtml"', page)
        self.assertNotIn("front.xhtml", page)

    def test_the_last_page_goes_only_if_it_is_the_list_of_the_set(self):
        for text, count in (("返回总目录", 5), ("封底", 6)):
            books = [book("潮汐", 11), book("港口", 12)]
            books[0]["pages"].append(("end", text))
            with self.subTest(text=text), Epub(self.cut(books)[0]) as epub:
                self.assertEqual(len(epub.chapters), count)

    def test_the_same_set_gives_the_same_files(self):
        books = [book("潮汐", 11), book("港口", 12)]
        self.assertEqual([one.read_bytes() for one in self.cut(books)], [one.read_bytes() for one in self.cut(books)])

    def test_a_plain_page_is_no_cover(self):
        white = {"width": 600, "height": 900, "small": [255, 255, 255] * 216}
        for looks in (lambda pictures: [white] * len(pictures), lambda pictures: [None] * len(pictures), mock.Mock(side_effect=box_make.closed_browser.Trouble("no"))):
            with Epub(self.cut([book("潮汐", 11), book("港口", 12)], looks)[0]) as epub:
                self.assertIsNone(epub.cover)

    def test_a_lost_word_is_found(self):
        source = made(self.folder / "set.epub", [book("潮汐", 11), book("港口", 12)])
        with Epub(source) as epub:
            cut = box_set.Cut(epub, box_set.find(epub, [])[0])
            cut.files["b0/p3.xhtml"] = cut.files["b0/p3.xhtml"].replace(b"harbour", b"", 1)
            cut.write(self.folder / "one.epub")
            with self.assertRaises(box_set.WordsLost):
                cut.check(self.folder / "one.epub")

    def test_the_program_answers(self):
        source = made(self.folder / "set.epub", [book("潮汐", 11), book("港口", None)])
        with contextlib.redirect_stdout(io.StringIO()) as said:
            box_make.main(str(source), "epub", str(self.folder), "[]")
        self.assertEqual(json.loads(said.getvalue()), {"whole": "one book"})
        source.write_bytes(b"PK damaged")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            box_make.main(str(source), "epub", str(self.folder), "[]")
        self.assertIn("cannot be read", json.loads(said.getvalue())["whole"])


class Page:
    def __init__(self, text):
        self.text = text

    def get_textpage(self):
        return self

    def get_text_range(self):
        return self.text

    def close(self):
        pass


class Document(list):
    marks: list = []

    def get_toc(self, max_depth):
        return self.marks

    def get_page_size(self, place):
        return (300, 400)

    def close(self):
        pass


class Papers(Files):
    def setUp(self):
        super().setUp()
        change = mock.patch.dict(sys.modules, {"pypdfium2": types.SimpleNamespace(PdfiumError=RuntimeError, PdfDocument=lambda path: self.opened)})
        change.start()
        self.addCleanup(change.stop)

    def document(self) -> Document:
        pages = [text for number, title in ((11, "潮汐"), (12, "港口")) for text in ("", rights(title, number), *[f"{title} " + WORDS * 60] * 3)]
        found = Document(Page(text) for text in pages)
        found.marks = [types.SimpleNamespace(level=0, get_title=lambda title=title: title, get_dest=lambda place=place: types.SimpleNamespace(get_index=lambda: place)) for title, place in (("潮汐", 0), ("港口", 5))]
        return found

    def test_the_bookmarks_of_a_pdf_show_its_books(self):
        self.assertEqual([(one.title, one.first, one.last) for one in box_pdf.find(self.document(), [])], [("潮汐", 0, 5), ("港口", 5, 10)])

    def test_a_pdf_without_bookmarks_stays(self):
        found = self.document()
        found.marks = []
        self.assertEqual(box_pdf.find(found, []), [])

    def test_each_book_gets_its_pages_and_bookmarks(self):
        whole = box_pdf.pypdf.PdfWriter()
        for _ in range(10):
            whole.add_blank_page(300, 400)
        for title, place in (("潮汐", 0), ("港口", 5)):
            whole.add_outline_item(title="One", page_number=place + 2, parent=whole.add_outline_item(title=title, page_number=place))
        whole.write(self.folder / "set.pdf")
        document, target = self.document(), self.folder / "one.pdf"
        second = box_pdf.find(document, [])[1]
        box_pdf.write(box_pdf.pypdf.PdfReader(self.folder / "set.pdf"), second, target)
        read = box_pdf.pypdf.PdfReader(target)
        self.assertEqual((len(read.pages), read.outline[0].title, read.metadata.title), (5, "港口", "港口"))
        self.opened = Document(document[5:])
        box_pdf.check(document, second, target)
        self.opened = Document([*document[5:9], Page("other words")])
        with self.assertRaises(box_set.WordsLost):
            box_pdf.check(document, second, target)


class Maker(box_lane.Maker):
    def books(self, source, extension, target, names):
        with mock.patch.object(box_make.cover_make, "seen_together", lambda pictures: [None] * len(pictures)), contextlib.redirect_stdout(io.StringIO()) as said:
            box_make.main(str(source), extension, str(target), json.dumps(names))
        return json.loads(said.getvalue())


class TheLane(Files):
    def setUp(self):
        super().setUp()
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("box_sets", "text_marks", "full_texts", "page_cuts", "file_sums", "audit_log", "kept_books", "arrivals", "reading_shelf", "enrichment_jobs", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        for number in (1, 2):
            self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(?,?,?,'A','x')", (number, f"a{number}@example.org", f"a{number}"))
        self.conn.commit()
        self.told = []
        for change in (mock.patch.object(box_lane.notices, "tell", lambda *said: self.told.append(said)), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            change.__enter__()
            self.addCleanup(change.__exit__, None, None, None)
        self.data = made(self.folder / "set.epub", [book("潮汐", 11), book("港口", 12), book("灯塔", 13)]).read_bytes()

    def add(self, data: bytes | None = None, *, owner: int = 1, name: str = "A Made Set.epub", from_trash: bool = False, **values) -> str:
        item_id = str(uuid.uuid4())
        user = self.conn.execute("SELECT * FROM users WHERE id=?", (owner,)).fetchone()
        with vault.arriving(server, item_id) as path:
            file = vault.write(path, [data or self.data])
            return vault.store(server, self.conn, user, item_id, file, name, {"kind": "book", "title": "A Made Set", "visibility": "private", **values}, from_trash=from_trash).item_id

    def work(self, lane=None) -> int:
        lane, count = lane or box_lane.Lane(Maker(server.DATA_DIR)), 0
        box_lane.fill(self.conn)
        while lane.step(self.conn):
            count += 1
        return count

    def live(self, owner: int = 1) -> list[str]:
        return [row["title"] for row in self.conn.execute("SELECT title FROM items WHERE deleted_at IS NULL AND owner_id=? ORDER BY created_at, rowid", (owner,))]

    def state(self) -> list[tuple]:
        return [tuple(row) for row in self.conn.execute("SELECT status, reason FROM box_sets WHERE reason IS NOT ?", (box_lane.OF_A_SET,))]

    def test_a_set_becomes_its_books_and_goes_to_the_trash(self):
        item_id = self.add(visibility="public")
        self.assertEqual((self.work(), self.live(), self.state()), (1, ["潮汐", "港口", "灯塔"], [("cut", "3 books")]))
        gone = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertTrue(gone["deleted_at"] and gone["purge_after"])
        rows = self.conn.execute("SELECT i.*, f.sha256 FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.deleted_at IS NULL").fetchall()
        self.assertEqual({(row["visibility"], row["metadata_state"]) for row in rows}, {("public", "queued")})
        self.assertEqual(sorted(json.loads(row["extra"])["from_set"]["number"] for row in rows), [1, 2, 3])
        self.assertEqual((server.DATA_DIR / box_lane.KEPT / f"{hashlib.sha256(self.data).hexdigest()}.epub").read_bytes(), self.data)
        self.assertEqual(self.told[0][0], "A set became 3 books")
        self.assertFalse((server.DATA_DIR / box_lane.KEPT / box_lane.BOOKS).exists())

    def test_details_wait_for_the_books_and_then_begin(self):
        self.add()
        self.assertIsNone(worker.claim_job(self.conn))
        self.work()
        titles = {self.conn.execute("SELECT title FROM items WHERE id=?", (job["item_id"],)).fetchone()["title"] for job in iter(lambda: worker.claim_job(self.conn), None)}
        self.assertEqual(titles, {"潮汐", "港口", "灯塔"})

    def test_the_same_set_again_makes_no_second_books(self):
        for from_trash in (False, True):
            self.add(from_trash=from_trash)
            self.assertEqual((self.work(), len(self.live())), (1, 3))

    def test_a_set_that_a_person_restores_stays(self):
        item_id = self.add()
        self.work()
        vault.restore(server, self.conn, 1, item_id)
        self.conn.commit()
        self.assertEqual((self.work(), len(self.live())), (0, 4))

    def test_each_member_gets_the_books(self):
        self.add(), self.add(owner=2)
        self.work()
        self.assertEqual((len(self.live()), len(self.live(2))), (3, 3))

    def test_a_book_stays_and_its_details_begin(self):
        item_id = self.add(made(self.folder / "one.epub", [book("潮汐", 11)]).read_bytes())
        self.assertEqual((self.work(), self.state(), self.live()), (1, [("whole", "one book")], ["A Made Set"]))
        self.assertEqual(worker.claim_job(self.conn)["item_id"], item_id)
        self.assertEqual(self.work(), 0)

    def test_a_set_with_a_reader_stays(self):
        self.add()
        with mock.patch.object(box_lane.doubles, "has_reader", return_value=True):
            self.work()
        self.assertEqual((self.live(), self.state()[0][0]), (["A Made Set"], "whole"))

    def test_a_set_that_is_on_the_tablet_stays_also_if_the_tablet_gets_it_during_the_work(self):
        for answers in ([True], [False, True]):
            with self.subTest(answers), mock.patch.object(box_lane.noted_files, "is_noted", side_effect=answers) as asked:
                self.add()
                self.work()
                self.assertEqual((asked.call_count, self.live(), self.state()[0][0]), (len(answers), ["A Made Set"], "whole"))
            self.conn.execute("DELETE FROM items")
            self.conn.execute("DELETE FROM box_sets")
            self.conn.commit()

    def test_a_set_waits_while_the_index_of_the_tablet_cannot_be_read(self):
        self.add()
        with mock.patch.object(box_lane.noted_files, "is_noted", side_effect=paper_index.Unreadable("made up")):
            self.assertEqual(self.work(), 1)
        row = self.conn.execute("SELECT * FROM box_sets").fetchone()
        self.assertEqual((self.live(), row["status"], row["attempts"], self.work()), (["A Made Set"], "queued", 0, 0))
        self.assertIn("index of the tablet", row["reason"])
        self.conn.execute("UPDATE box_sets SET available_at=?", (OLD,))
        self.assertEqual((self.work(), len(self.live())), (1, 3))

    def test_work_that_breaks_off_is_done_again_without_second_books(self):
        self.add()
        with mock.patch.object(box_lane, "let_go", side_effect=OSError("no")):
            self.work()
        self.assertEqual((len(self.live()), self.state()[0][0]), (4, "queued"))
        self.conn.execute("UPDATE box_sets SET status='running' WHERE status='queued'")
        box_lane.recover(self.conn)
        self.conn.execute("UPDATE box_sets SET available_at=?", (OLD,))
        self.assertEqual((self.work(), len(self.live())), (1, 3))

    def test_trouble_ends_after_three_tries_and_the_details_begin(self):
        self.add()
        lane = box_lane.Lane(Maker(server.DATA_DIR))
        with mock.patch.object(Maker, "books", side_effect=RuntimeError("no")):
            for _ in range(3):
                self.conn.execute("UPDATE box_sets SET available_at=?", (OLD,))
                self.conn.commit()
                self.assertEqual(self.work(lane), 1)
        self.assertEqual(self.state()[0][0], "failed")
        self.assertIsNotNone(worker.claim_job(self.conn))

    def test_a_pdf_waits_for_its_text_and_is_compared_after_that(self):
        buffer = io.BytesIO()
        paper = box_pdf.pypdf.PdfWriter()
        paper.add_blank_page(300, 400)
        paper.write(buffer)
        self.add(buffer.getvalue(), name="A Paper.pdf", metadata_state="ready")
        with mock.patch.object(box_lane.full_text, "is_on", return_value=True), mock.patch.object(excerpts.full_text, "is_on", return_value=True):
            self.assertEqual(self.work(), 0)
            self.conn.execute("INSERT INTO full_texts(sha256,status,available_at,created_at) SELECT sha256,'has_text',?,? FROM item_files", (OLD, OLD))
            excerpts.fill(self.conn)
            self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM text_marks").fetchone()[0], 0)
            with mock.patch.object(Maker, "books", return_value={"whole": "one book"}):
                self.assertEqual(self.work(), 1)
            excerpts.fill(self.conn)
            self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM text_marks").fetchone()[0], 1)

    def test_an_arrival_shows_the_first_book(self):
        item_id = self.add()
        self.conn.execute("INSERT INTO arrivals(id,user_id,found,result,details,state,item_id,created_at) VALUES('a',1,'f','{}','{}','ready',?,?)", (item_id, OLD))
        self.conn.commit()
        self.work()
        row = self.conn.execute("SELECT i.title FROM arrivals a JOIN items i ON i.id=a.item_id WHERE i.deleted_at IS NULL").fetchone()
        self.assertEqual(row["title"], "潮汐")


if __name__ == "__main__":
    unittest.main()
