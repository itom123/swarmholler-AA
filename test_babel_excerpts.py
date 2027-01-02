from __future__ import annotations

import contextlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-excerpts-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"
os.environ["LOCALAPPDATA"] = str(Path(_TMP) / "local")

import book_text  # noqa: E402
import excerpts  # noqa: E402
import paper_index  # noqa: E402
import reading_shelf  # noqa: E402
import server  # noqa: E402

server.init_db()

SOUNDS = [first + second for first in "bdfgklmnprst" for second in "aeiou"]


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, {"BABEL_BOX_SETS": "0"}))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def page(number: int, words: int = 220) -> str:
    chance = random.Random(number)
    return " ".join("".join(chance.choice(SOUNDS) for _ in range(chance.randint(2, 4))) for _ in range(words))


BOOK = [page(number) for number in range(30)]
PAGES: dict[str, list[str]] = {}


def of(path) -> tuple[list[str], str]:
    return PAGES[Path(path).parent.name], ""


class Reader:
    child, data = None, server.DATA_DIR
    drawn: set[str] = set()

    def ask(self, task, path, wanted=None):
        if task == "drawn":
            return {"drawn": int(Path(path).parent.name in self.drawn)}
        with mock.patch.object(book_text, "of", side_effect=of):
            return book_text.marks(path) if task == "marks" else book_text.same(path, Path(wanted[0]))

    def interrupt(self):
        pass


class SamePages(unittest.TestCase):
    def test_pages_that_break_at_the_same_words_are_the_same(self):
        again = " ".join(BOOK[4:8]).split()
        reset = [" ".join(again[start:start + 170]) for start in range(0, len(again), 170)]
        noisy = [text.replace(text.split()[50], "xx") for text in BOOK[4:8]]
        PAGES.update(whole=BOOK, part=BOOK[4:8], reset=reset, noisy=noisy, other=[page(900)] * 4)
        with mock.patch.object(book_text, "of", side_effect=of):
            for name, inside, same in (("part", 1.0, 1.0), ("noisy", 0.9, 1.0), ("reset", 0.95, 0.0), ("other", 0.0, 0.0)):
                said = book_text.same(Path(name) / "x", Path("whole") / "x")
                with self.subTest(name):
                    self.assertGreaterEqual(said["inside"], inside)
                    self.assertLessEqual(abs(said["same"] - same), 0.2)

    def test_marks_are_the_same_for_the_same_words(self):
        PAGES.update(whole=BOOK, part=BOOK[4:12])
        with mock.patch.object(book_text, "of", side_effect=of):
            whole, part = (set(book_text.marks(Path(name) / "x")["marks"]) for name in ("whole", "part"))
        self.assertGreater(len(part & whole), 0.8 * len(part))

    def test_the_reader_runs_alone(self):
        folder = Path(tempfile.mkdtemp(dir=_TMP))
        import zipfile

        with zipfile.ZipFile(folder / "a.epub", "w") as book:
            book.writestr("0.xhtml", f"<html><body>{BOOK[0]}</body></html>")
        for task, said in (("marks", b"[]"), ("same", json.dumps([str(folder / "a.epub")]).encode())):
            done = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "babel/book_text.py"), "", task, str(folder / "a.epub")], input=said, capture_output=True, timeout=60)
            self.assertEqual(json.loads(done.stdout)["pages"], 1, done.stderr[-300:])


class Excerpts(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, LOCALAPPDATA=str(Path(_TMP) / 'local')))
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for table in ("text_marks", "kept_books", "reading_shelf", "item_files", "items", "audit_log", "users"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("UPDATE settings SET value='7' WHERE key='delete_grace_days'")
        for number, role in ((1, "admin"), (2, "member")):
            self.conn.execute("INSERT INTO users(id,email,username,display_name,password_hash,role) VALUES(?,?,?,'A','x',?)", (number, f"{number}@example.org", f"u{number}", role))
        self.conn.execute("INSERT INTO audit_log(action,target_id,created_at) VALUES('user.bootstrap_admin','1',?)", (server.now_iso(),))
        self.conn.commit()
        self.lane = excerpts.Lane(Reader())

    def add(self, title: str, pages: list[str], owner: int = 1, extension: str = "pdf", visibility: str = "private", **more) -> str:
        item_id, now = str(uuid.uuid4()), server.now_iso()
        PAGES[item_id] = pages
        values = {"id": item_id, "owner_id": owner, "kind": "book", "title": title, "authors": '["Ann Writer"]', "metadata_state": "ready", "visibility": visibility, "created_at": now, "updated_at": now, **more}
        self.conn.execute(f"INSERT INTO items({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
        self.conn.execute(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,'a.pdf',?,'application/pdf',1,?,?)",
            (str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.{extension}", extension, uuid.uuid4().hex * 2, now))
        self.conn.commit()
        return item_id

    def work(self) -> list[str]:
        excerpts.fill(self.conn)
        with contextlib.redirect_stdout(io.StringIO()):
            while self.lane.step(self.conn):
                pass
        return [row["title"] for row in self.conn.execute("SELECT title FROM items WHERE deleted_at IS NOT NULL ORDER BY title")]

    def left(self) -> set[str]:
        return {row["id"] for row in self.conn.execute("SELECT id FROM items WHERE deleted_at IS NULL")}

    def test_a_second_copy_goes_whatever_its_title_is(self):
        first = self.add("Invented Loam: The Future of Gardens", BOOK, visibility="public", isbn="9780306406157", authors="[]")
        self.work()
        upload = self.add("4 InventedLoam Complete Book", BOOK, year=2021, publisher="Made Press")
        self.assertEqual(self.work(), ["4 InventedLoam Complete Book"])
        kept = self.conn.execute("SELECT * FROM items WHERE id=?", (first,)).fetchone()
        self.assertEqual((kept["authors"], kept["year"], kept["publisher"], kept["isbn"], kept["title"]), ('["Ann Writer"]', 2021, "Made Press", "9780306406157", "Invented Loam: The Future of Gardens"))
        self.assertEqual(self.lane.doubled, ["Invented Loam: The Future of Gardens"])
        self.conn.execute("UPDATE items SET deleted_at=NULL, purge_after=NULL WHERE id=?", (upload,))
        self.conn.execute("DELETE FROM text_marks WHERE sha256=(SELECT sha256 FROM item_files WHERE item_id=?)", (upload,))
        self.assertEqual(self.work(), [])

    def test_the_result_that_brought_a_second_copy_leads_to_the_copy_that_stays(self):
        first = self.add("The Whole Book", BOOK, year=1960)
        self.work()
        second = self.add("The Whole Book", BOOK, year=1960)
        self.conn.execute("DELETE FROM arrivals")
        self.conn.execute(
            "INSERT INTO arrivals(id,user_id,found,result,details,state,item_id,created_at,changed_at) VALUES('a',1,'zlive:1:abcd','{}','{}','ready',?,?,?)", (second, server.now_iso(), server.now_iso()))
        self.conn.commit()
        self.assertEqual(self.work(), ["The Whole Book"])
        self.assertEqual(self.left(), {first})
        self.assertEqual(self.conn.execute("SELECT item_id FROM arrivals").fetchone()[0], first)

    def test_the_printed_number_decides_and_not_the_entry(self):
        first = "All rights reserved. ISBN 978-0-306-40615-7"
        self.add("The Whole Book", [first, *BOOK], year=1960, publisher="Made Press")
        self.add("Scan 004", [first, *BOOK], year=1999, publisher="Other House")
        self.assertEqual(self.work(), ["Scan 004"])
        self.add("The Whole Book", ["All rights reserved. ISBN 978-1-86197-876-9", *BOOK], year=1960, publisher="Made Press")
        self.assertEqual(self.work(), ["Scan 004"])

    def test_true_variations_stay(self):
        revised = [*BOOK[:22], *(page(number) for number in range(400, 408))]
        plain = {"year": 1960, "publisher": "Made Press"}
        for title, pages, more in (
            ("The Revised Book", revised, {}), ("The Book as EPUB", BOOK, {"extension": "epub"}), ("The Whole Book, Volume II", BOOK, {}), ("The Whole Book", BOOK, {"year": 1999}),
            ("The Whole Book", BOOK, {"publisher": "Other House"}), ("The Whole Book", ["Copyright 1960. All rights reserved. First published 1960, second edition 1972", *BOOK[1:]], {}),
            ("The Whole Book", ["arXiv:math/0101001v2", *BOOK], {}),
        ):
            self.setUp()
            self.add("The Whole Book, Volume I" if "Volume" in title else "The Whole Book", ["Copyright 1960. All rights reserved. First published 1960", *BOOK[1:]] if "Copyright" in pages[0] else BOOK, **plain)
            self.add(title, pages, **{**plain, **more})
            with self.subTest(title=title, **more):
                self.assertEqual(self.work(), [])

    def test_a_scan_that_was_read_badly_is_a_second_copy(self):
        bad = [" ".join("xx" if number % 23 == 0 else word for number, word in enumerate(text.split())) for text in BOOK]
        self.add("The Whole Book", ["All rights reserved. ISBN 978-0-306-40615-7", *BOOK], year=1960)
        self.add("Scan 005", ["All rights reserved. ISBN 9 78 -0 - 306- 4 06 15-7", *bad], year=1999)
        self.assertEqual(self.work(), ["Scan 005"])

    def test_the_fuller_copy_stays(self):
        self.add("The Whole Book", BOOK[:28], visibility="public")
        new = self.add("The Whole Book", BOOK)
        self.work()
        self.assertEqual(self.left(), {new})

    def test_a_private_copy_with_marks_or_a_thesis_does_not_become_public(self):
        for drawn, extra, gone in ((True, "{}", []), (False, '{"thesis_file": "x"}', ["The Clean Book"]), (False, "{}", ["The Clean Book"])):
            self.setUp()
            self.add("The Clean Book", BOOK[:28], visibility="public")
            own = self.add("The Book of the Librarian", BOOK, extra=extra)
            with self.subTest(drawn=drawn, extra=extra), mock.patch.object(self.lane, "has_drawings", lambda item: drawn and item["id"] == own):
                self.assertEqual(self.work(), gone)
                self.assertEqual(self.conn.execute("SELECT visibility FROM items WHERE id=?", (own,)).fetchone()[0], "public" if gone and extra == "{}" else "private")

    def test_the_copy_that_somebody_uses_stays(self):
        old = self.add("The Whole Book", BOOK, visibility="public")
        new = self.add("The Whole Book", BOOK)
        with mock.patch.object(excerpts.doubles, "on_shelf", side_effect=lambda conn, item: item["id"] == new):
            self.work()
        self.assertEqual((self.left(), self.conn.execute("SELECT visibility FROM items WHERE id=?", (new,)).fetchone()[0]), ({new}, "public"))
        self.setUp()
        old, new = self.add("The Whole Book", BOOK), self.add("The Whole Book", BOOK)
        with mock.patch.object(excerpts.doubles, "has_reader", return_value=True):
            self.work()
        self.assertEqual(self.left(), {old, new})

    def with_tablet_notes(self, *items: str):
        files = {row["sha256"] for row in self.conn.execute(f"SELECT sha256 FROM item_files WHERE item_id IN ({','.join('?' * len(items))})", items)}
        return mock.patch.object(excerpts.doubles.noted_files, "has_tablet_notes", side_effect=lambda conn, sha256: sha256 in files)

    def test_notes_of_the_tablet_count_like_notes_of_a_reader(self):
        old, new = self.add("The Whole Book", BOOK), self.add("The Whole Book", BOOK)
        with self.with_tablet_notes(new):
            self.work()
        self.assertEqual(self.left(), {new})
        self.setUp()
        old, new = self.add("The Whole Book", BOOK), self.add("The Whole Book", BOOK)
        with self.with_tablet_notes(old, new):
            self.work()
        self.assertEqual(self.left(), {old, new})
        for noted in (True, False):
            self.setUp()
            whole, part = self.add("The Whole Book", BOOK), self.add("Some Pages", BOOK[4:12])
            with self.subTest(noted), self.with_tablet_notes(*[part] * noted or [whole]):
                self.work()
                self.assertEqual(part in self.left(), noted)

    def test_an_excerpt_waits_while_the_index_of_the_tablet_cannot_be_read(self):
        whole, part = self.add("The Whole Book", BOOK), self.add("Some Pages", BOOK[4:12])
        with mock.patch.object(excerpts.doubles.noted_files, "has_tablet_notes", side_effect=paper_index.Unreadable("made up")):
            self.work()
        waits = self.conn.execute("SELECT * FROM text_marks WHERE status<>'done'").fetchall()
        self.assertEqual((self.left(), [(row["status"], row["attempts"]) for row in waits]), ({whole, part}, [("queued", 0)]))
        self.assertIn("index of the tablet", waits[0]["reason"])
        self.conn.execute("UPDATE text_marks SET available_at='2000'")
        self.work()
        self.assertEqual(self.left(), {whole})

    def test_a_file_with_drawings_is_never_deleted(self):
        self.addCleanup(Reader.drawn.clear)
        old, new = self.add("The Whole Book", BOOK), self.add("The Whole Book", BOOK)
        Reader.drawn.add(new)
        self.work()
        self.assertEqual(self.left(), {new})
        self.setUp()
        old, new = self.add("The Whole Book", BOOK), self.add("The Whole Book", BOOK)
        Reader.drawn.update((old, new))
        self.work()
        self.assertEqual(self.left(), {old, new})

    def test_other_members_and_files_that_wait_are_not_touched(self):
        self.add("The Whole Book", BOOK)
        self.add("The Whole Book", BOOK, owner=2)
        self.add("The Whole Book", BOOK, extra='{"arrival": "waiting"}')
        self.assertEqual(self.work(), [])

    def test_a_trash_that_never_empties_keeps_an_excerpt(self):
        self.conn.execute("UPDATE settings SET value='0' WHERE key='delete_grace_days'")
        self.add("The Whole Book", BOOK)
        part = self.add("One Chapter", BOOK[5:12])
        self.assertEqual(self.work(), ["One Chapter"])
        self.assertIsNone(self.conn.execute("SELECT purge_after FROM items WHERE id=?", (part,)).fetchone()[0])

    def test_an_excerpt_goes_to_the_trash_in_both_orders(self):
        self.add("The Whole Book", BOOK)
        part = self.add("One Chapter", BOOK[5:12])
        self.assertEqual(self.work(), ["One Chapter"])
        row = self.conn.execute("SELECT * FROM items WHERE id=?", (part,)).fetchone()
        self.assertTrue(row["purge_after"] > row["deleted_at"])
        self.add("Early Chapter", (other := [page(number) for number in range(100, 130)])[3:9])
        self.assertEqual(self.work(), ["One Chapter"])
        self.add("Later Book", other)
        self.assertEqual(self.work(), ["Early Chapter", "One Chapter"])
        self.assertEqual(self.lane.moved, ["One Chapter", "Early Chapter"])

    def test_a_book_that_came_only_over_wifi_moves_nothing_to_the_trash(self):
        self.add("The Whole Book", BOOK, extra='{"source":"remarkable","route":"wifi"}')
        self.add("One Chapter", BOOK[5:12])
        self.assertEqual(self.work(), [])

    def test_a_restored_excerpt_stays(self):
        self.add("The Whole Book", BOOK)
        part = self.add("One Chapter", BOOK[5:12])
        self.work()
        self.conn.execute("UPDATE items SET deleted_at=NULL, purge_after=NULL WHERE id=?", (part,))
        self.conn.execute("DELETE FROM text_marks")
        self.assertEqual(self.work(), [])

    def test_another_print_of_the_same_text_stays(self):
        words = " ".join(BOOK[5:12]).split()
        self.add("The Whole Book", BOOK)
        self.add("Journal Article", [" ".join(words[start:start + 170]) for start in range(0, len(words), 170)])
        self.assertEqual(self.work(), [])

    def test_a_publication_of_its_own_stays(self):
        self.add("The Whole Book", BOOK, publisher="Large House")
        for start, (title, first, more) in enumerate((
            ("Own Number", "All rights reserved. ISBN 978-0-306-40615-7", {}), ("Preprint", "arXiv:math/0101001v2", {}), ("Own House", "", {"publisher": "Small Press"}), ("Own Address", "", {"doi": "10.1234/x"}),
        )):
            self.add(title, [first, *BOOK[start * 7:start * 7 + 7]], **more)
        self.assertEqual(self.work(), [])

    def test_a_fragment_with_the_name_of_the_book_is_an_excerpt_in_any_printing(self):
        self.add("The Whole Book", BOOK, publisher="Large House")
        self.add("The Whole Book", BOOK[5:12], publisher="Paper Imprint")
        self.assertEqual(self.work(), ["The Whole Book"])

    def test_a_loose_cover_page_goes_when_the_whole_book_is_here(self):
        long = [page(number) for number in range(300, 345)]
        cover, poster, numbered, kept = (self.add("The Long Book", ["Ann Writer The Long Book"], **more) for more in ({}, {"authors": '["Bea Painter"]'}, {"isbn": "9780306406157"}, {}))
        alone = self.add("Another Leaf", ["Ann Writer Another Leaf"])
        self.conn.execute("INSERT INTO kept_books(user_id,item_id,kept_at) VALUES(2,?,'2026')", (kept,))
        self.work()
        self.lane.leave_no_leaf(self.conn)
        self.assertEqual(self.left(), {cover, poster, numbered, kept, alone})
        whole = self.add("The Long Book", long)
        self.work()
        with contextlib.redirect_stdout(io.StringIO()):
            self.lane.leave_no_leaf(self.conn)
        self.assertEqual((self.left(), self.lane.moved), ({poster, numbered, kept, alone, whole}, ["The Long Book"]))
        self.conn.execute("UPDATE items SET deleted_at=NULL, purge_after=NULL WHERE id=?", (cover,))
        self.lane.leave_no_leaf(self.conn)
        self.assertIn(cover, self.left())

    def test_most_of_a_book_is_no_excerpt_and_an_epub_has_no_pages(self):
        self.add("The Whole Book", BOOK)
        self.add("Nearly All", BOOK[:22])
        self.assertEqual(self.work(), [])
        self.add("Another Book", others := [page(number) for number in range(200, 230)], extension="epub")
        self.add("With Page Numbers", others[3:9])
        self.assertEqual(self.work(), [])

    def test_an_excerpt_that_names_its_source_needs_fewer_equal_pages(self):
        words = " ".join(BOOK[5:12]).split()
        pages = [" ".join(words[start:start + 170]) for start in range(0, len(words), 170)]
        self.add("The Whole Book", BOOK)
        self.add("Typed Again", pages, kind="journal", journal_name="The Whole Book", keywords='["excerpt"]')
        self.assertEqual(self.work(), ["Typed Again"])

    def test_notes_other_members_and_closed_books_protect_an_entry(self):
        self.add("The Whole Book", BOOK)
        self.add("Of A Member", BOOK[5:12], owner=2)
        noted = self.add("With Notes", BOOK[12:19])
        kept = self.add("In A Vault", BOOK[19:26], visibility="public")
        self.conn.execute("INSERT INTO kept_books(user_id,item_id,kept_at) VALUES(2,?,'2026')", (kept,))
        with mock.patch.object(reading_shelf, "noted", side_effect=lambda conn, item, sha256: {1: {1}} if item["id"] == noted else {}):
            self.assertEqual(self.work(), [])

    def test_a_whole_book_that_the_owner_cannot_open_does_not_count(self):
        self.add("The Whole Book", BOOK, owner=2)
        self.add("One Chapter", BOOK[5:12])
        self.assertEqual(self.work(), [])

    def test_a_notice_names_them_once(self):
        self.lane.moved, self.lane.tells_at = ["One Chapter"], 0.0
        self.lane.tell()
        self.lane.tell()
        said = [json.loads(path.read_text(encoding="utf-8"))["text"] for path in (Path(_TMP) / "local/SwarmhollerAutoSync/notices").iterdir()]
        self.assertEqual(len(said), 1)
        self.assertIn("One Chapter", said[0])

    def test_three_failures_are_the_end(self):
        self.add("Damaged", BOOK[:3])
        with mock.patch.object(self.lane.reader, "ask", side_effect=ValueError("no")), mock.patch.object(excerpts, "RETRY_SECONDS", 0), contextlib.redirect_stderr(io.StringIO()):
            self.work()
        self.assertEqual(self.conn.execute("SELECT status FROM text_marks").fetchone()[0], "failed")


if __name__ == "__main__":
    unittest.main()
