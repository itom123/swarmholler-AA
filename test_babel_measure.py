from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import test_babel_growth as growth_tests
from test_babel_desk import HARBOUR, work

import catalogues
import measure

NOW = datetime(2027, 3, 1, 5, tzinfo=timezone.utc)
stamp = measure.deep_index.stamp


class Measures(growth_tests.Growing):
    def setUp(self):
        super().setUp()
        for table in ("measures", "way_results"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("UPDATE items SET visibility='public' WHERE id=?", (HARBOUR,))
        self.conn.commit()
        self.addCleanup(lambda: (self.conn.rollback(), self.conn.execute("UPDATE items SET visibility='private' WHERE id=?", (HARBOUR,)), self.conn.commit()))

    def month(self, now=NOW):
        return measure.month(self.mod.HERE, self.conn, self.piece, now)

    def told(self, now=NOW):
        return measure.told(self.conn, now)

    def test_each_question_names_its_topic_and_its_wordings(self):
        questions = json.loads(measure.QUESTIONS.read_text(encoding="utf-8"))
        self.assertEqual((len(questions), len({one["name"] for one in questions})), (30, 30))
        for one in questions:
            self.assertTrue(one["topic"] and one["words"] and len(one["words"]) <= 6, one["name"])

    def test_the_topics_are_counted_once_a_month_with_the_change(self):
        self.works = [work("Lamp Songs", "Ada Verrell"), work("The Winter Harbour", "Aiko Tanabe"), work("Lamp Law", "Iva Brandt", "not_available", "no_seeds")]
        with patch.object(measure, "treated", side_effect=[*range(30), *range(2, 32)]):
            self.assertEqual([self.month(), self.month(), self.pieces], [True, False, 30])
            first = self.told()["topics"]
            self.assertTrue(self.month(NOW + timedelta(days=31)))
        self.assertEqual(self.asked[-1][1]["is_local"], True)
        self.assertEqual((first[3]["books"], first[3]["ready"], "more" in first[3]), (3, 1, False))
        said = self.told()
        self.assertEqual((said["topics"][3]["books"], said["topics"][3]["more"], said["measuredAt"]), (5, 2, stamp(NOW + timedelta(days=31))))

    def test_a_book_that_treats_a_topic_by_two_names_counts_once(self):
        self.write_pages(HARBOUR, *["The lantern and the lamp stand on the breakwater before the snow. " * 5] * 12)
        holdings = catalogues.Holdings(self.conn, measure.NOBODY)
        self.assertEqual([measure.treated(self.mod.DATA_DIR, holdings, words) for words in (["lantern"], ["lantern", "lamp"], ["submarine"])], [1, 1, 0])

    def test_orders_and_promises_of_the_last_days_are_told(self):
        self.assertEqual({name: value for name, value in self.told().items() if name != "topics"}, {"orders": {"ended": 0, "arrived": 0, "minutes": None}, "promises": {"made": 0, "kept": 0}, "seconds": None, "measuredAt": None})
        ends = [("ready", None, 4, 1), ("ready", None, 8, 2), ("failed", "silent", 9, 3), ("failed", "cancelled", 1, 4), ("coming", None, 1, 5), ("ready", None, 500, 90)]
        for number, (state, reason, minutes, days) in enumerate(ends):
            began = NOW - timedelta(days=days)
            self.conn.execute("INSERT INTO orders(id,user_id,work_id,work,state,reason,ways,created_at,changed_at) VALUES(?,1,?,'{}',?,?,'[]',?,?)", (f"o{number}", f"w{number}", state, reason, stamp(began), stamp(began + timedelta(minutes=minutes))))
        for number, (way, seeds, result, days) in enumerate((("torrent", 7, "arrived", 1), ("torrent", 5, "silent", 2), ("torrent", 2, "silent", 3), ("manycopies", 9, "silent", 3), ("torrent", 9, "interrupted", 90), ("torrent", 9, "no_space", 1))):
            self.conn.execute("INSERT INTO way_results(way,place,tried_at,seeds,result) VALUES(?,?,?,?,?)", (way, f"p{number}", stamp(NOW - timedelta(days=days)), seeds, result))
        self.conn.commit()
        said = self.told()
        self.assertEqual((said["orders"], said["promises"]), ({"ended": 3, "arrived": 2, "minutes": 6.0}, {"made": 2, "kept": 1}))

    def test_only_an_administrator_sees_the_numbers(self):
        self.assertEqual(self.send("GET", "/admin/growth", None, {"Cookie": f"babel_session={self.sessions[1]}"})[0], 403)
        self.conn.execute("UPDATE users SET role='admin' WHERE id=2")
        self.conn.commit()
        status, said, _ = self.send("GET", "/admin/growth", None, {"Cookie": f"babel_session={self.sessions[2]}"})
        self.conn.execute("UPDATE users SET role='member' WHERE id=2")
        self.conn.commit()
        self.assertEqual((status, said["topics"]), (200, []))


for inherited in [name for name in dir(growth_tests.Growing) if name.startswith("test_")]:
    setattr(Measures, inherited, None)


if __name__ == "__main__":
    unittest.main()
