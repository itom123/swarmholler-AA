from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-cover-search-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import catalogue  # noqa: E402
import closed_browser  # noqa: E402
import cover_choice  # noqa: E402
import cover_find  # noqa: E402
import cover_lane  # noqa: E402
import cover_make  # noqa: E402
import cover_search  # noqa: E402
import covers  # noqa: E402
import ocr_engine  # noqa: E402
import ocr_render  # noqa: E402
import server  # noqa: E402
import weread  # noqa: E402

server.init_db()

IMPRINT = "First published 1999 by Made University Press. All rights reserved. ISBN 978-0-306-40615-7 (cloth)"


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def cells(paint) -> list[int]:
    wide, high = cover_choice.SMALL
    return [value for down in range(high) for across in range(wide) for value in paint(across, down)]


RED = cells(lambda across, down: (200, 30, 30) if down < 9 else (20, 20, 20 + across * 9))
RED_AGAIN = cells(lambda across, down: (190, 45, 40) if down < 9 else (30, 28, 30 + across * 9))
BLUE = cells(lambda across, down: (20, 20, 220) if across < 5 else (240, 240, 230))
PAPER = cells(lambda across, down: (240, 238, 225) if (across + down) % 7 else (215, 213, 200))
GOLD = cells(lambda across, down: (160, 130, 60))
TEAL = cells(lambda across, down: (90, 200, 195))


def found(*pictures: tuple[str, str, list[int]], size=(320, 500)) -> dict:
    return cover_choice.choose([{"name": str(number), "source": source, "isbn": isbn, "width": size[0], "height": size[1], "small": small} for number, (source, isbn, small) in enumerate(pictures)])


class Choice(unittest.TestCase):
    def test_two_sources_that_agree_are_sure(self):
        self.assertIn("sure", found(("open library", "1", RED), ("shop", "1", RED_AGAIN)))
        self.assertIn("sure", found(("open library", "1", GOLD), ("shop", "1", GOLD)))

    def test_a_library_and_its_archive_are_one_source(self):
        self.assertIn("alone", found(("open library", "1", RED), ("archive", "1", RED_AGAIN)))

    def test_a_title_page_does_not_speak_against_the_cover(self):
        self.assertEqual(found(("open library", "1", PAPER), ("shop", "1", RED)), {"alone": "1"})
        self.assertIn("pages of text", found(("open library", "1", PAPER))["none"])

    def test_a_title_page_with_large_letters_is_no_cover(self):
        page = cells(lambda across, down: (170, 170, 172) if 3 <= down < 9 and across < 8 else (250, 250, 250))
        self.assertIn("none", found(("open library", "1", page)))
        self.assertIn("alone", found(("shop", "1", page)))

    def test_a_picture_with_white_bars_gives_way_to_the_cover(self):
        barred = cells(lambda across, down: (255, 255, 255) if across in (0, 1, 10, 11) else (200, 30, 30) if down < 9 else (20, 20, 90))
        self.assertIn("none", found(("open library", "1", barred), size=(500, 500)))
        self.assertIn("alone", found(("open library", "1", barred)))

    def test_different_covers_are_never_chosen_from(self):
        self.assertIn("do not agree", found(("open library", "1", RED), ("shop", "1", BLUE))["none"])
        self.assertIn("two covers", found(*((source, "1", small) for source in ("open library", "shop") for small in (RED, BLUE)))["none"])
        self.assertIn("different covers", found(("open library", "1", RED), ("shop", "1", RED), ("shop", "2", BLUE))["none"])
        self.assertNotIn("sure", found(("open library", "1", GOLD), ("shop", "1", TEAL)))

    def test_small_and_wide_pictures_do_not_count(self):
        for size in ((120, 190), (900, 500)):
            self.assertIn("large enough", found(("open library", "1", RED), size=size)["none"])


class Editions(unittest.TestCase):
    ITEM = {"title": "The Made Book: A Story", "subtitle": None, "authors": ["Ann Writer"], "isbn": None}

    def test_the_numbers_of_both_forms_are_the_same(self):
        self.assertEqual((cover_find.isbn10("9780306406157"), cover_find.isbn13("0306406152")), ("0306406152", "9780306406157"))
        self.assertIsNone(cover_find.isbn10("9791095543459"))

    def test_titles(self):
        for one, two, is_same in (
            ("Time After Time", "What Comes After Farce? Art at a Time of Debacle", False), ("Of Grammatology", "Of grammatology", True), ("Reason: Hegel and the Rise", "Reason", True),
            ("Selected Writings, Volume 1", "Selected Writings", False), ("词与物", "词与物 : 人文科学考古学", True), ("From the Soil", "From the soil, the foundations of a society", True), ("The Made Book", "The made book, volume 2", False),
        ):
            with self.subTest(one):
                self.assertIs(cover_find.is_same_title(one, two), is_same)

    def test_the_number_in_the_book_names_the_edition(self):
        asked = []

        def ask(url, **params):
            asked.append(params)
            return {"ISBN:9780306406157": {"details": {"title": "The made book", "covers": [7, -1], "publish_date": "1999", "publishers": ["Made"], "ocaid": "madebook00writ"}}}

        with mock.patch.object(catalogue, "ask", side_effect=ask):
            edition, = cover_find.editions(self.ITEM, ["The Made Book", IMPRINT])
            self.assertEqual((edition.isbn, edition.covers, edition.copy), ("9780306406157", (7,), "madebook00writ"))
            self.assertEqual(len(asked), 1)

    def test_a_number_of_another_book_is_not_used(self):
        with mock.patch.object(catalogue, "ask", side_effect=lambda url, **params: {"ISBN:9780306406157": {"details": {"title": "Something else"}}} if "bibkeys" in params else {"docs": []}):
            self.assertEqual(cover_find.editions(self.ITEM, [IMPRINT]), [])

    def test_all_printed_numbers_of_the_book_are_compared(self):
        both = "All rights reserved. ISBN 978-0-306-40615-7 (hbk) ISBN 978-0-306-40616-4 (pbk)"
        self.assertEqual(cover_find.isbns_of({"isbn": "9780306406157"}, [both]), ["9780306406157", "9780306406164"])
        self.assertEqual(cover_find.isbns_of({"isbn": "9780262514774"}, [both]), ["9780262514774"])

    def test_the_number_of_the_entry_counts_without_a_record(self):
        for found, is_named in (({}, False), ({"ISBN:9780306406157": {"details": {"title": "Something else"}}}, False), ({"ISBN:9780306406157": {"details": {"title": "The Made Book"}}}, True)):
            with mock.patch.object(catalogue, "ask", return_value=found):
                edition, = cover_find.editions({**self.ITEM, "isbn": "9780306406157"}, [])
                self.assertEqual((edition.isbn, edition.is_named), ("9780306406157", is_named))

    def test_year_and_publisher_of_the_entry_name_the_edition(self):
        entries = [{"title": "The Made Book", "publish_date": year, "publishers": ["Made University Press"], "covers": [int(year)]} for year in ("1950", "1970")]
        with mock.patch.object(catalogue, "ask", side_effect=lambda url, **params: {"entries": entries} if "editions" in url else {"docs": [{"key": "/works/OL1W", "title": "The Made Book", "author_name": ["Ann Writer"]}]}):
            edition, = cover_find.editions({**self.ITEM, "year": 1950, "publisher": "Made University Press"}, [])
        self.assertEqual(edition.covers, (1950,))

    def test_a_service_that_refuses_is_not_a_book_without_a_cover(self):
        for status, is_away in ((404, False), (403, True), (429, True), (500, True)):
            answer = mock.MagicMock(status_code=status)
            answer.__enter__.return_value = answer
            with self.subTest(status), mock.patch.object(cover_find.httpx, "stream", return_value=answer), mock.patch.object(cover_find.time, "sleep"):
                if is_away:
                    self.assertRaises(catalogue.Unreachable, cover_find.fetch, "https://example.org/x")
                else:
                    self.assertIsNone(cover_find.fetch("https://example.org/x"))

    def test_without_a_number_year_and_publisher_must_be_printed(self):
        entries = [
            {"title": "The Made Book", "publish_date": "1950", "publishers": ["Made University Press"], "covers": [1]},
            {"title": "The Made Book", "publish_date": "1950", "publishers": ["Other House"], "covers": [2]},
            {"title": "The Made Book", "publish_date": "1970", "publishers": ["Made University Press"], "covers": [3]},
        ]

        def ask(url, **params):
            return {"entries": entries} if "editions" in url else {"docs": [{"key": "/works/OL1W", "title": "The Made Book", "author_name": ["Ann Writer"]}]}

        with mock.patch.object(catalogue, "ask", side_effect=ask):
            self.assertEqual([edition.covers for edition in cover_find.editions(self.ITEM, ["Copyright 1950 by Made University Press. All rights reserved. Printed in Madeland."])], [(1,)])
            self.assertEqual(cover_find.editions(self.ITEM, ["No sign of a publisher"]), [])

    def test_a_chinese_book_gets_the_cover_of_exactly_its_number(self):
        item = {"title": "虚构的花园", "authors": ["某人"], "isbn": "9780306406157", "year": 2016, "publisher": "虚构出版社"}
        books = [{"bookInfo": {"title": title, "publisher": "虚构出版社", "cover": f"https://pictures.example/{number}/s_{number}.jpg", "deepLink": f"{link}/book-detail?v={number}"}}
                 for number, title, link in ((1, "虚构的花园（新版）", weread.SHELF), (2, "虚构的花园（某丛书）", weread.SHELF), (3, "虚构的花园", "https://elsewhere.example"), (4, "另一本书", weread.SHELF))]
        pages = {f"{weread.SHELF}/book-detail?v=1": 'isbn:"9780306406164"', f"{weread.SHELF}/book-detail?v=2": 'publishTime:"2016-02-01",isbn:"978-0-306-40615-7"'}
        with mock.patch.object(catalogue, "ask", return_value={"books": books}), mock.patch.object(catalogue, "page", side_effect=pages.__getitem__):
            edition, = cover_find.editions(item, [])
        self.assertEqual((edition.isbn, edition.year, edition.picture), ("9780306406157", 2016, "https://pictures.example/2/t9_2.jpg"))
        picture, = cover_find.pictures_of(edition, lambda url: url.encode())
        self.assertEqual(picture, ("weread", "9780306406157", b"https://pictures.example/2/t9_2.jpg"))
        self.assertEqual(found((picture.source, picture.isbn, PAPER)), {"sure": "0"})

    def test_a_photo_of_the_goods_is_no_cover(self):
        photo = cells(lambda across, down: (220, 150, 20) if 1 <= across < 10 and 3 <= down < 15 else (255, 255, 255))
        self.assertIn("goods", found(("weread", "1", photo), size=(500, 500))["none"])
        self.assertEqual(found(("weread", "1", RED), size=(500, 500)), {"sure": "0"})

    def test_the_store_is_asked_only_for_chinese_books_with_one_number(self):
        with mock.patch.object(catalogue, "ask", side_effect=AssertionError):
            self.assertIsNone(cover_find.by_store(["9780306406157"], {"title": "The Made Book"}))
            self.assertIsNone(cover_find.by_store(["9780306406157", "9780306406164"], {"title": "虚构的花园"}))

    def test_the_slow_archive_is_asked_last(self):
        edition = cover_find.Edition("9780306406157", "x", 1999, "x", (7,), "copy")
        for missing, sources in ((None, ["open library", "shop"]), ("images/P", ["open library", "archive"])):
            asked = []

            def get(url):
                asked.append(url)
                return None if missing and missing in url else b"picture"

            self.assertEqual([picture.source for picture in cover_find.pictures_of(edition, get)], sources)


class Maker:
    def __init__(self, *answers):
        self.data, self.folder, self.answers, self.beat = server.DATA_DIR, server.DATA_DIR / cover_search.FOLDER, list(answers), lambda: None

    def run(self, seconds, *task):
        return self.answers.pop(0)

    def cover(self, source, extension, target):
        covers.part_of(target, 160).write_bytes(b"small")
        return {"done": {"width": 320, "height": 500, "tint": "aabbcc"}} if Path(source).read_bytes() != b"broken" else {"none": "no"}

    def interrupt(self):
        pass


class Reader:
    child, pages = None, 200

    def ask(self, task, path, wanted=None):
        return {"front": [IMPRINT], "pages": self.pages}

    def interrupt(self):
        pass


class Search(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("cover_searches", "covers", "full_texts", "item_files", "items", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash) VALUES(1,'a@example.org','a','A','x')")
        self.conn.commit()
        (server.DATA_DIR / cover_search.FOLDER).mkdir(parents=True, exist_ok=True)
        edition = cover_find.Edition("9780306406157", "The Made Book", 1999, "Made", (7,), "")
        for target in (
            mock.patch.object(cover_find, "editions", return_value=[edition]),
            mock.patch.object(cover_find, "pictures_of", return_value=[cover_find.Picture("shop", "9780306406157", b"picture")]),
        ):
            target.start()
            self.addCleanup(target.stop)

    def add(self, title="The Made Book", kind="book", isbn=None, sha256="a" * 64) -> str:
        item_id, now = str(uuid.uuid4()), server.now_iso()
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,isbn,metadata_state,created_at,updated_at) VALUES(?,1,?,?,'[\"Ann Writer\"]',?,'ready',?,?)", (item_id, kind, title, isbn, now, now))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'a.pdf','pdf','application/pdf',1,?,?)",
            (str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.pdf", sha256, now))
        self.conn.execute("INSERT INTO covers(sha256,status,recipe,available_at,created_at) VALUES(?,'none',1,?,?)", (sha256, now, now))
        self.conn.commit()
        return item_id

    def work(self, lane, said="THE MADE BOOK Ann Writer") -> str:
        engine = mock.Mock(read_page=lambda picture: said)
        for _ in range(8):
            if not (lane.step(self.conn) or cover_search.Words().step(self.conn, engine)):
                break
        return self.conn.execute("SELECT status FROM cover_searches").fetchone()[0]

    def shown(self) -> tuple:
        return tuple(self.conn.execute("SELECT status, width, reason FROM covers").fetchone())

    def test_a_lone_picture_with_the_title_becomes_the_cover(self):
        self.add()
        self.assertEqual(self.work(cover_search.Lane(Maker({"alone": "0.picture"}), Reader())), "found")
        self.assertEqual(self.shown(), ("made", 320, "found: shop 9780306406157"))
        self.assertEqual(covers.file_of(server.DATA_DIR, "a" * 64, 160).read_bytes(), b"small")

    def test_a_lone_picture_without_the_title_is_refused(self):
        item_id = self.add()
        self.assertEqual(self.work(cover_search.Lane(Maker({"alone": "0.picture"}), Reader()), "SOMETHING ELSE"), "none")
        self.assertEqual(self.shown()[0], "none")
        self.assertFalse(cover_search.picture_of(server.DATA_DIR, item_id).exists())

    def test_letters_that_are_drawn_are_read_with_some_errors(self):
        for title, said, is_shown in (("Baroque Reason", "Barioque\nReason", True), ("Failure", "F A I L\nU R E", True), ("Time", "Tine", False), ("Dissemination", "Jacques Derrida", False)):
            with self.subTest(title):
                self.assertIs(cover_search.shows_title(title, said), is_shown)

    def test_the_author_is_enough_if_the_catalogue_names_the_book(self):
        for is_named, wanted in ((True, "found"), (False, "none")):
            self.setUp()
            self.add()
            edition = cover_find.Edition("9780306406157", "", None, "", (), "", is_named)
            with self.subTest(is_named), mock.patch.object(cover_find, "editions", return_value=[edition]):
                self.assertEqual(self.work(cover_search.Lane(Maker({"alone": "0.picture"}), Reader()), "D R A W N\nAnn Writer"), wanted)

    def test_a_picture_of_another_volume_is_refused(self):
        for title, said, is_shown in (("Garden, Volume II", "GARDEN [Volume One]", False), ("Garden, Volume II", "GARDEN Volume Two", True), ("Garden", "GARDEN Library of Trees, Volume 77", True), ("Garden II", "GARDEN", True)):
            with self.subTest((title, said)):
                self.assertIs(cover_search.shows_volume(title, said), is_shown)
        self.add(title="The Made Book, Volume II")
        self.assertEqual(self.work(cover_search.Lane(Maker({"sure": "0.picture"}), Reader()), "THE MADE BOOK VOLUME ONE"), "none")

    def test_a_picture_of_another_edition_is_refused(self):
        for front, wanted in (("Copyright 1969", "none"), ("Second, expanded edition", "found"), ("ISBN 0-306-40615-2", "found"), ("Third Edition", "none")):
            self.setUp()
            self.add()
            reader = Reader()
            reader.ask = lambda task, path, wanted=None, front=front: {"front": [front], "pages": 200}
            with self.subTest(front):
                self.assertEqual(self.work(cover_search.Lane(Maker({"sure": "0.picture"}), reader), "THE MADE BOOK Expanded Edition"), wanted)

    def test_agreed_pictures_need_no_title_but_a_stand_in_is_refused(self):
        self.add()
        self.assertEqual(self.work(cover_search.Lane(Maker({"sure": "0.picture"}), Reader()), "nothing"), "found")
        for said in ("The Made Book COVER COMING\nSOON", "The Made Book Note: This is not the actual book cover", "Image not available"):
            self.setUp()
            self.add()
            with self.subTest(said):
                self.assertEqual(self.work(cover_search.Lane(Maker({"sure": "0.picture"}), Reader()), said), "none")

    def test_a_new_file_of_the_book_keeps_the_found_cover(self):
        item_id = self.add()
        lane = cover_search.Lane(Maker({"sure": "0.picture"}), Reader())
        self.work(lane)
        now = server.now_iso()
        self.conn.execute("UPDATE item_files SET sha256=? WHERE item_id=?", ("b" * 64, item_id))
        self.conn.execute("INSERT INTO covers(sha256,status,recipe,available_at,created_at) VALUES(?,'none',1,?,?)", ("b" * 64, now, now))
        self.assertEqual(self.work(lane), "found")
        self.assertEqual(self.conn.execute("SELECT status FROM covers WHERE sha256=?", ("b" * 64,)).fetchone()[0], "made")

    def test_a_better_recipe_for_files_keeps_a_found_cover(self):
        self.add()
        self.work(cover_search.Lane(Maker({"sure": "0.picture"}), Reader()))
        maker = mock.Mock(folder=server.DATA_DIR, data=server.DATA_DIR, cover=lambda *_: {"none": "the first pages have no cover"})
        self.assertFalse(cover_lane.make(self.conn, maker, "a" * 64, Path("x"), "pdf"))
        self.assertEqual(self.shown()[:2], ("made", 320))

    def test_a_better_search_looks_again_and_can_take_a_cover_down(self):
        self.add()
        lane = cover_search.Lane(Maker({"sure": "0.picture"}, {"sure": "0.picture"}, {"none": "the sources do not agree"}), Reader())
        self.work(lane)
        self.assertIsNone(cover_search.next_item(self.conn))
        for found, shown in (("found", "made"), ("none", "none")):
            self.conn.execute("UPDATE cover_searches SET asked='1|old'")
            self.assertEqual((self.work(lane), self.shown()[0]), (found, shown))
        self.assertFalse(covers.file_of(server.DATA_DIR, "a" * 64, 160).exists())

    def test_an_edition_without_a_record_must_show_the_title(self):
        self.add()
        edition = cover_find.Edition("9780306406157", "", None, "", (), "", False)
        with mock.patch.object(cover_find, "editions", return_value=[edition]):
            self.assertEqual(self.work(cover_search.Lane(Maker({"sure": "0.picture"}), Reader()), "ANOTHER BOOK"), "none")

    def test_a_file_of_a_few_pages_gets_no_book_cover(self):
        self.add(isbn="9780306406157")
        reader = Reader()
        reader.pages = 4
        self.assertEqual(self.work(cover_search.Lane(Maker({"sure": "0.picture"}), reader)), "none")

    def test_articles_and_books_that_are_still_read_wait(self):
        self.add(kind="journal")
        self.assertIsNone(cover_search.next_item(self.conn))
        self.conn.execute("UPDATE items SET kind='book'")
        self.conn.execute("INSERT INTO full_texts(sha256,status,available_at,created_at) VALUES(?,'scan','2000','2000')", ("a" * 64,))
        self.assertIsNone(cover_search.next_item(self.conn))
        self.conn.execute("UPDATE items SET isbn='9780306406157'")
        self.assertIsNotNone(cover_search.next_item(self.conn))

    def test_nothing_is_asked_twice_until_the_details_change(self):
        self.add()
        lane = cover_search.Lane(Maker({"none": "the sources do not agree"}, {"sure": "0.picture"}), Reader())
        self.assertEqual(self.work(lane), "none")
        self.assertIsNone(cover_search.next_item(self.conn))
        self.conn.execute("UPDATE items SET isbn='9780306406157'")
        self.assertEqual(self.work(lane), "found")

    def test_a_service_that_is_away_costs_no_attempt(self):
        self.add()
        with mock.patch.object(cover_find, "editions", side_effect=catalogue.Unreachable("away")):
            self.assertTrue(cover_search.Lane(Maker(), Reader()).step(self.conn))
        self.assertEqual(tuple(self.conn.execute("SELECT status, attempts FROM cover_searches").fetchone()), ("queued", 0))

    def test_a_busy_graphics_card_lets_the_picture_wait(self):
        self.add()
        lane = cover_search.Lane(Maker({"sure": "0.picture"}), Reader())
        lane.step(self.conn)
        self.assertFalse(cover_search.Words().step(self.conn, mock.Mock(start=mock.Mock(side_effect=ocr_engine.Unavailable("in use")))))
        self.assertEqual(self.conn.execute("SELECT status FROM cover_searches").fetchone()[0], "unread")


@unittest.skipUnless(closed_browser.program(), "needs Chrome")
class RealBrowser(unittest.TestCase):
    def test_pictures_are_compared_in_the_closed_browser(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        red = [bytes((210, 20, 20)) * 320] * 250 + [bytes((10, 10, 60)) * 320] * 250
        blue = [bytes((20, 20, 220)) * 100 + bytes((240, 240, 240)) * 220] * 500
        for name, rows in (("0", red), ("1", red), ("2", blue)):
            (folder / name).write_bytes(ocr_render.png(320, 500, rows))
        (folder / "3").write_bytes(b"no picture")
        listed = [{"name": name, "source": source, "isbn": "1"} for name, source in (("0", "open library"), ("1", "shop"), ("3", "archive"))]
        (folder / "list.json").write_text(json.dumps(listed))
        self.assertIn("sure", cover_make.compare(folder))
        listed[1]["name"] = "2"
        (folder / "list.json").write_text(json.dumps(listed))
        self.assertIn("do not agree", cover_make.compare(folder)["none"])
        with contextlib.redirect_stdout(io.StringIO()) as said:
            cover_make.main(str(folder), cover_make.PICTURES, "")
        self.assertIn("none", json.loads(said.getvalue()))


if __name__ == "__main__":
    unittest.main()
