from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import test_babel_desk as desk_tests
from test_babel_desk import CHAPTERS, HARBOUR, work

import book_pages
import catalogues
import growth

NOW = datetime(2027, 3, 1, 5, tzinfo=timezone.utc)
LAMPS = "Brandt, Iva. A Study of Lamps. London: Harbour Press, 1971. Pike, Tom. Night Ferries. London: Harbour Press, 1980."


def at(days=0):
    return NOW + timedelta(days=days)


class Growing(desk_tests.Members):
    def setUp(self):
        super().setUp()
        for table in ("topics", "suggestions", "presence"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("INSERT INTO presence(user_id, seen_at) VALUES(1,?)", (int(at().timestamp()),))
        self.conn.commit()
        self.pieces = 0

    @contextlib.contextmanager
    def piece(self):
        self.pieces += 1
        self.assertFalse(self.conn.in_transaction)
        yield

    def user(self, uid=1):
        return self.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def suggest(self, days=0, uid=1):
        return growth.suggest(self.mod.HERE, self.conn, self.user(uid), self.piece, at(days))

    def shelf(self):
        return self.page("GET", "/answers")[1]["answers"]

    def topic(self, *words, shown=()):
        growth.remember(self.conn, 1, {"words": list(words), "author": "", "kind": "book", "languages": [], "from_year": 0, "to_year": 0, "limit": 12}, list(shown), growth.deep_index.stamp(at()))

    def read(self, *names, marks=None, spread=40):
        for name in names:
            sha256 = self.conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (name,)).fetchone()[0]
            self.conn.execute("INSERT OR IGNORE INTO reading_names(user_id, sha256) VALUES(1,?)", (sha256,))
            self.conn.execute("INSERT OR REPLACE INTO reading_shelf(user_id, sha256, book, marks, updated_at) VALUES(1,?,?,?,'2027-01-01')", (sha256, json.dumps({"pages": 100, "spread": spread}), marks))
        self.conn.commit()

    def write_pages(self, name, *pages):
        sha256 = self.conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (name,)).fetchone()[0]
        with contextlib.closing(book_pages.connect(self.mod.DATA_DIR)) as index:
            before = [book_pages.text_of(row) for row in index.execute("SELECT p.text FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=? ORDER BY p.key", (sha256,))]
            book_pages.add(index, sha256, list(pages), 1.0)
        self.addCleanup(self.restore, sha256, before)

    def restore(self, sha256, pages):
        with contextlib.closing(book_pages.connect(self.mod.DATA_DIR)) as index:
            book_pages.add(index, sha256, pages, 1.0)


class Gaps(Growing):
    def test_the_searches_of_an_agent_are_remembered_with_what_they_showed(self):
        self.works = [work("Lamp Making", "Tom Pike")]
        self.call("search_catalogues", words=["Lamp  making", "lamps"])
        self.works = [work("Lamp Songs", "Ada Verrell")]
        self.call("search_catalogues", words=["lamp making"])
        [row] = self.conn.execute("SELECT * FROM topics").fetchall()
        self.assertEqual(json.loads(row["shown"]), [catalogues.name_of(work("Lamp Making", "Tom Pike")), catalogues.name_of(work("Lamp Songs", "Ada Verrell"))])
        for number in range(growth.MOST_TOPICS + 3):
            self.topic(f"topic {number}")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM topics").fetchone()[0], growth.MOST_TOPICS)

    def test_new_works_for_a_thin_topic_stand_on_the_shelf(self):
        known = work("Lamp Making", "Tom Pike")
        self.works = [known, work("Lamp Songs", "Ada Verrell"), work("Lamp Law", "Iva Brandt"), work("Lamp Oil", "Mei Tan", "uncertain", "few_seeds"), {**work("Ferries", "Mei Tan"), "found_by": ["boats"]}]
        for one in self.works[:4]:
            one["found_by"] = ["lamp"]
        self.topic("lamp", "boats", shown=[catalogues.name_of(known)])
        name = self.suggest()
        path, asked = self.asked[-1]
        self.assertEqual((path, asked["is_local"], asked["words"]), ("wide", True, ["lamp", "boats"]))
        [answer] = self.shelf()
        self.assertEqual((answer["id"], answer["question"], answer["isNew"]), (name, "More on lamp", True))
        self.assertEqual([(find["row"]["title"], find["state"]) for find in answer["finds"]], [("Lamp Songs", "ready"), ("Lamp Law", "ready")])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM orders").fetchone()[0], 0)
        self.page("POST", "/answers")
        self.assertIsNone(self.suggest(60))

    def test_a_topic_that_the_library_has_now_is_forgotten(self):
        self.works = [work("Lamp Songs", "Ada Verrell"), work("Lamp Law", "Iva Brandt")]
        self.topic("lanterns")
        with patch.object(growth.desk_books, "DEEP", 0):
            self.assertIsNone(self.suggest())
        self.assertEqual(self.conn.execute("SELECT count(*) FROM topics").fetchone()[0], 0)

    def test_old_topics_go(self):
        self.works = [work("Lamp Songs", "Ada Verrell"), work("Lamp Law", "Iva Brandt")]
        self.topic("lamp")
        self.conn.execute("UPDATE presence SET seen_at=?", (int(at(growth.TOPIC_DAYS + 1).timestamp()),))
        self.assertIsNone(self.suggest(growth.TOPIC_DAYS + 1))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM topics").fetchone()[0], 0)


class Footnotes(Growing):
    def setUp(self):
        super().setUp()
        self.write_pages(HARBOUR, "Brandt says it. " * 20, LAMPS)
        self.write_pages(CHAPTERS, "1 Iva Brandt, A Study of Lamps (London: Harbour Press, 1971), p. 3. 2 Tom Pike, Night Ferries (London: Harbour Press, 1980). " * 2)
        self.known = {"A Study of Lamps": work("A Study of Lamps", "Iva Brandt"), "Night Ferries": work("Night Ferries", "Tom Pike")}
        self.enterContext(patch.object(growth.catalogues.beyond, "ask_service", self.look))

    def look(self, _context, _user, path, asked):
        self.asked.append((path, asked))
        found = self.known.get(asked["words"][0])
        return 200, {"works": [work("Lamps for Nobody", "Iva Brandt"), *([found] if found else [])], "count": 2, "asked": ["local index"], "silent": []}, None

    def test_what_two_books_cite_is_suggested_with_its_reason(self):
        self.read(HARBOUR, CHAPTERS)
        self.suggest()
        [answer] = self.shelf()
        self.assertEqual(answer["question"], growth.CITED)
        self.assertEqual([find["row"]["title"] for find in answer["finds"]], ["A Study of Lamps", "Night Ferries"])
        titles = [row[0] for row in self.conn.execute("SELECT title FROM items WHERE id IN (?,?) ORDER BY id", (HARBOUR, CHAPTERS))]
        for title in titles:
            self.assertIn(f"“{title}”", answer["finds"][0]["reason"])

    def test_a_book_that_is_only_open_or_cited_once_gives_nothing(self):
        self.read(HARBOUR, spread=2)
        self.assertIsNone(self.suggest())
        self.read(HARBOUR)
        self.assertIsNone(self.suggest())
        self.assertEqual(self.asked, [])

    def test_what_is_here_or_was_suggested_is_not_asked_again(self):
        self.read(HARBOUR, CHAPTERS)
        self.conn.execute("UPDATE items SET title='A Study of Lamps', authors='[\"Iva Brandt\"]' WHERE id=?", (desk_tests.PAPER,))
        before = self.conn.execute("SELECT title, authors FROM items WHERE id=?", (desk_tests.PAPER,)).fetchone()
        self.conn.rollback()
        self.assertIsNotNone(before)
        self.suggest()
        self.page("POST", "/answers")
        self.assertIsNone(self.suggest(200))


class Times(Growing):
    def made(self, days, is_removed=False, is_used=False):
        name = f"s{days}"
        self.conn.execute("INSERT INTO suggestions(id, user_id, kind, works, made_at, removed_at) VALUES(?,1,'gap',?,?,?)", (name, json.dumps([f"w_{abs(days):012x}"]), growth.deep_index.stamp(at(days)), "x" if is_removed else None))
        if is_used:
            self.conn.execute("INSERT INTO orders(id, user_id, work_id, work, state, ways, created_at, changed_at) VALUES(?,1,?,'{}','ready','[]','x','x')", (name, f"w_{abs(days):012x}"))
        self.conn.commit()

    def test_a_week_lies_between_two_and_more_if_nobody_wants_them(self):
        wait = lambda: growth.days_to_wait(self.conn.execute(growth.LATEST, (1,)).fetchall())
        waits = [wait()]
        for days in range(-60, -53):
            self.made(days)
            waits.append(wait())
        self.assertEqual(waits, [7, 7, 7, 14, 28, 56, 112, 112])
        self.made(-50, is_used=True)
        self.assertEqual(wait(), 7)
        self.made(-49, is_removed=True)
        self.assertEqual(wait(), 7)
        self.made(-48, is_removed=True)
        self.assertEqual(wait(), 28)

    def test_the_next_one_waits_for_its_day_and_for_the_eyes_of_the_member(self):
        self.assertTrue(growth.is_due(self.conn, 1, at()))
        self.made(-6)
        self.assertFalse(growth.is_due(self.conn, 1, at()))
        self.assertTrue(growth.is_due(self.conn, 1, at(1)))
        self.conn.execute("INSERT INTO answers(id, user_id, question, finds, created_at) VALUES('s-6',1,'?','[]','x')")
        self.assertFalse(growth.is_due(self.conn, 1, at(1)))
        self.conn.execute("UPDATE answers SET seen_at='x'")
        self.assertTrue(growth.is_due(self.conn, 1, at(1)))

    def test_a_member_who_is_away_gets_none(self):
        self.assertEqual([row["id"] for row in growth.readers(self.conn, at())], [1])
        self.assertEqual(growth.readers(self.conn, at(growth.AWAY_DAYS + 1)), [])

    def test_the_library_hears_that_a_suggestion_was_removed(self):
        self.works = [work("Lamp Songs", "Ada Verrell"), work("Lamp Law", "Iva Brandt")]
        for one in self.works:
            one["found_by"] = ["lamp"]
        self.topic("lamp")
        name = self.suggest()
        self.assertEqual(self.page("DELETE", f"/answers/{name}", member=2)[0], 404)
        self.assertIsNone(self.conn.execute("SELECT removed_at FROM suggestions").fetchone()[0])
        self.assertEqual(self.page("DELETE", f"/answers/{name}")[0], 200)
        self.assertIsNotNone(self.conn.execute("SELECT removed_at FROM suggestions").fetchone()[0])


class TheLane(Growing):
    def test_each_piece_needs_a_ticket_and_an_end_stops_it(self):
        import growth_lane
        lane = growth_lane.Lane(self.mod.HERE)
        said = []
        with patch.object(growth_lane, "PAUSE_SECONDS", 0), patch.object(growth_lane.traffic, "may_begin", lambda rank: said.append(rank) or True), patch.object(growth_lane.traffic, "give_back", lambda: said.append("back")), patch.object(growth_lane.growth, "readers", lambda *_: [self.user()]):
            with lane.piece():
                self.assertEqual(said, [growth_lane.traffic.GROWS])
            self.assertEqual(said[-1], "back")
            self.works = [work("Lamp Songs", "Ada Verrell"), work("Lamp Law", "Iva Brandt")]
            for one in self.works:
                one["found_by"] = ["lamp"]
            self.topic("lamp")
            self.assertEqual([lane.round(self.conn), lane.round(self.conn)], [1, 0])
            lane.halt.set()
            with self.assertRaises(growth_lane.Stopped), lane.piece():
                self.fail("no ticket")

    def test_trouble_with_one_member_does_not_stop_the_others(self):
        import growth_lane
        lane = growth_lane.Lane(self.mod.HERE)
        asked = []

        def suggest(_context, _conn, user, _piece):
            asked.append(user["id"])
            if user["id"] == 1:
                raise KeyError("a strange book")
            if user["id"] == 2:
                raise growth_lane.server.ApiError(503, "silent", "The catalogues do not answer.")
            return "a suggestion"

        people = [{"id": number} for number in (1, 2, 3)]
        with patch.object(growth_lane.growth, "readers", lambda *_: people), patch.object(growth_lane.growth, "suggest", suggest), \
                contextlib.redirect_stderr(io.StringIO()) as trouble, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([lane.round(self.conn), lane.round(self.conn)], [1, 0])
        self.assertEqual(asked, [1, 2, 3, 2])
        self.assertIn("a strange book", trouble.getvalue())


if __name__ == "__main__":
    unittest.main()
