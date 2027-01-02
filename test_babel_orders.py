from __future__ import annotations

import contextlib
import json
import time
import unittest
import uuid
from unittest.mock import patch

import test_babel_vault as vault_tests
from test_babel_vault import ADMIN, MEMBER, OTHER, pdf
from test_home_made import IMPRINT, OFFICE, WORDS, made_pdf

import zlib_live

PLACE, SECOND, THIRD = "a" * 40, "b" * 40, "c" * 40
POOR, POORER, GOOD = made_pdf([WORDS] * 30, OFFICE), made_pdf([WORDS] * 31, OFFICE), made_pdf([WORDS, IMPRINT, *[WORDS] * 30])


class Orders(vault_tests.VaultTests):
    def setUp(self):
        super().setUp()
        self.orders, self.catalogues, self.now = self.mod.orders, self.mod.orders.catalogues, time.time()
        self.live, self.left, self.asked_live, self.pause = [], 7, [], None
        self.enterContext(patch.object(self.orders, "has_room", lambda *_: True))
        self.at_once = self.orders.TRANSFERS
        self.enterContext(patch.object(self.orders, "TRANSFERS", 9))
        self.make_follower()

    def tearDown(self):
        for table in ("orders", "way_results", "found_works", "traffic"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.commit()
        super().tearDown()

    def make_follower(self):
        self.follower = self.orders.Follower(self.mod.HERE, self.mod.FOLLOWER, lambda: self.now)
        self.call, self.follower.service.call = self.follower.service.call, self.answer
        self.mod.ORDERS = self.follower

    def answer(self, client, method, path, *args, **more):
        if path == "/api/live/status":
            return 200, {"available": "ready", "downloads_enabled": True, "allowance": {"remaining": self.left}}
        if path.startswith("/api/live/search"):
            self.asked_live.append(path)
            if self.pause:
                return 429, {"error": {"code": "rate_limited"}, "retry_after": self.pause}
            return 200, {"rows": self.live}
        more.pop("more", None)
        return self.call(client, method, path, *args, **more)

    def at_z(self, result=None, title="Lantern Making", author="Ada Verrell", extension="pdf", language="English", size="2 MB", **more):
        if isinstance(result, str):
            result, title = None, result
        return zlib_live.normalize_book({"id": (result or self.zlive())["id"], "name": title, "authors": [author], "extension": extension, "language": language, "size": size, **more})

    def edition(self, state="ready", place=PLACE, reason=None, seeds=9, **plan):
        result = self.file(**plan)
        return {"title": "Lantern Making", "year": 1987, "format": "pdf", "size": 9_000_000, "language": "en", "md5": result["md5"], "state": state, "reason": reason if reason is not None else "" if state == "ready" else "few_seeds", "way": result, "place": place, "seeds": seeds}

    def work(self, *editions, title="Lantern Making", uid=MEMBER, **more):
        work = {"name": title.lower(), "title": title, "author": "Ada Verrell", "year": 1987, "language": "en", "kind": "book", "found_by": ["lantern"], "state": editions[0]["state"] if editions else "uncertain", "reason": "", "at_source_z": False, "editions": list(editions), **more}
        self.catalogues.keep(self.conn, uid, [work])
        return self.catalogues.name_of(work)

    def user(self, uid=MEMBER):
        return self.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def order(self, *names, uid=MEMBER):
        return self.orders.add(self.mod.HERE, self.conn, self.user(uid), list(names))

    def row(self, name, uid=MEMBER):
        if "-" in name:
            return super().row(name)
        return self.conn.execute("SELECT * FROM orders WHERE work_id=? AND user_id=?", (name, uid)).fetchone()

    def turn(self):
        self.follower.round(self.conn)

    def until(self, reached):
        def look():
            self.turn()
            return reached()
        return self.wait(look)

    def over(self, name, uid=MEMBER):
        row = self.until(lambda: (row := self.row(name, uid))["state"] != "coming" and row)
        return row["state"], row["reason"]

    def results(self):
        return [(row["way"], row["place"], row["result"]) for row in self.rows("SELECT * FROM way_results ORDER BY tried_at, place")]

    def test_an_order_becomes_a_book_and_the_way_is_noted(self):
        name = self.work(self.edition(data=pdf("lantern")))
        self.assertEqual(self.order(name), [{"work": name, "title": "Lantern Making", "state": "on_the_way"}])
        self.assertEqual(self.order(name)[0]["state"], "on_the_way")
        self.assertEqual(self.over(name), ("ready", None))
        item = self.item(self.row(name)["item_id"])
        self.assertEqual((item["title"], item["authors"], item["year"], item["language"], item["visibility"], item["owner_id"]), ("Lantern Making", '["Ada Verrell"]', 1987, "en", "private", MEMBER))
        self.assertEqual(self.results(), [("torrent", PLACE, "arrived")])
        self.assertEqual([row["action"] for row in self.rows("SELECT action FROM audit_log WHERE action LIKE 'order.%' ORDER BY id")], ["order.added", "order.ready"])
        self.change("UPDATE items SET title='A name that the details gave' WHERE id=?", item["id"])
        self.assertEqual(self.order(name)[0]["book"], item["id"])
        self.assertEqual(len(self.jobs.posts), 1)

    def test_what_cannot_be_ordered_is_refused_in_words(self):
        name, hopeless = self.work(self.edition()), self.work(self.edition("not_available", reason="no_seeds"), title="Nothing")
        others = self.work(self.edition(), title="Of another member", uid=OTHER)
        self.assertEqual([one["state"] for one in self.order("w_000000000000", others, "x")], ["refused"] * 3)
        with patch.object(self.orders, "has_room", lambda *_: False):
            self.assertIn("no room", self.order(name)[0]["reason"])
        with patch.object(self.orders, "A_DAY", 1):
            self.assertEqual([one["state"] for one in self.order(name, self.work(self.edition(), title="Second"))], ["on_the_way", "refused"])
        self.assertEqual(self.rows("SELECT * FROM orders WHERE user_id=?", OTHER), [])
        self.change("DELETE FROM orders")
        self.change("UPDATE users SET role=role WHERE id=?", MEMBER)
        with patch.object(self.orders, "ways_of", lambda *_: []):
            self.assertEqual(self.order(hopeless)[0]["reason"], "No source has it now.")

    def test_the_next_copy_comes_if_one_fails(self):
        name = self.work(self.edition(error="MD5 mismatch"), self.edition(place=SECOND, data=pdf("second")))
        self.order(name)
        self.assertEqual(self.over(name), ("ready", None))
        self.assertEqual(sorted(self.results()), [("torrent", PLACE, "unreadable"), ("torrent", SECOND, "arrived")])
        self.assertEqual([row["state"] for row in self.rows("SELECT state FROM arrivals")], ["ready"])

    def test_a_way_that_sends_nothing_for_a_minute_gives_its_place_to_the_next(self):
        silent, second = self.edition(held=True), self.edition(place=SECOND, data=pdf("second"))
        name = self.work(silent, second)
        self.order(name)
        [job] = self.until(lambda: self.jobs.jobs_for(silent["way"]))
        job.update(status="downloading", started_at=self.now, bytes_downloaded=0)
        self.until(lambda: self.conn.execute("SELECT job_id FROM arrivals").fetchone()[0])
        self.now += 50
        self.turn()
        self.assertIsNotNone(self.row(name)["arrival_id"])
        self.now += 11
        job["bytes_downloaded"] = 10
        self.turn()
        self.assertIsNotNone(self.row(name)["arrival_id"])
        job["bytes_downloaded"] = 0
        self.assertEqual(self.over(name), ("ready", None))
        self.assertIn(("torrent", PLACE, "silent"), self.results())
        self.wait(lambda: job["status"] == "failed")

    def test_a_book_in_a_large_block_gets_more_time(self):
        heavy = self.edition(held=True) | {"load": 256 * 1024 ** 2}
        name = self.work(heavy, self.edition(place=SECOND, data=pdf("second")) | {"load": 512 * 1024 ** 2})
        self.order(name)
        [job] = self.until(lambda: self.jobs.jobs_for(heavy["way"]))
        job.update(status="downloading", started_at=self.now, bytes_downloaded=0)
        self.until(lambda: self.conn.execute("SELECT job_id FROM arrivals").fetchone()[0])
        self.now += 1070
        self.turn()
        self.assertIsNotNone(self.row(name)["arrival_id"])
        self.now += 15
        self.assertEqual(self.over(name), ("ready", None))
        self.assertIn(("torrent", PLACE, "silent"), self.results())

    def test_the_last_way_has_all_the_time_it_needs_if_nobody_waits(self):
        slow = self.edition("uncertain", seeds=1, held=True, data=pdf("slow"))
        name = self.work(slow)
        with patch.object(self.orders, "ways_of", lambda work, _: [{"by": "torrent", "edition": slow}]):
            self.order(name)
        [job] = self.until(lambda: self.jobs.jobs_for(slow["way"]))
        job.update(status="downloading", started_at=self.now, bytes_downloaded=0)
        self.now += 7200
        for _ in range(5):
            self.turn()
        self.assertEqual(self.row(name)["state"], "coming")
        with patch.object(self.orders, "TRANSFERS", 1):
            second = self.work(self.edition(data=pdf("second")), title="Second")
            self.order(second)
            self.assertEqual(self.over(second), ("ready", None))
        self.assertEqual((self.row(name)["state"], self.row(name)["reason"]), ("coming", "silent"))
        self.jobs.let_go(slow["way"])
        self.now += self.orders.LATER_SECONDS + 1
        self.assertEqual(self.over(name), ("ready", None))

    def test_a_torrent_without_seeds_gets_one_more_try_and_then_it_ends(self):
        name = self.work(self.edition(error="No seeds answered before the stall window elapsed."))
        self.order(name)
        row = self.until(lambda: (row := self.row(name))["not_before"] and row)
        self.assertEqual((row["state"], round(row["not_before"] - self.now)), ("coming", self.orders.LATER_SECONDS))
        self.assertTrue(self.orders.listed(self.conn, MEMBER, lambda _: (None, None))[name]["is_late"])
        self.turn()
        self.assertEqual(len(self.jobs.posts), 1)
        self.now += self.orders.LATER_SECONDS + 1
        self.assertEqual(self.over(name), ("failed", "not_found"))
        self.assertEqual(len(self.jobs.posts), 2)
        self.assertEqual(self.orders.listed(self.conn, MEMBER, lambda _: (None, None))[name]["reason"], "No source has it now.")

    def test_source_z_comes_first_if_a_member_waits_and_is_asked_one_time(self):
        good = self.zlive(pdf("live"))
        self.live = [
            self.at_z(author="Tom Pike"), self.at_z("Lantern Making, vol. 2"), self.at_z("Lantern Making: Study Guide"), self.at_z("Lantern Making: a documentary collection"), self.at_z(extension="zip"),
            self.at_z(language="French"), self.at_z(size="557 MB"), self.at_z(good, author="Verrell, Ada", size="5 KB"), self.at_z(extension="mobi", size="1 MB")]
        name = self.work(self.edition())
        self.order(name)
        self.assertEqual(self.over(name), ("ready", None))
        self.assertEqual(([post["mode"] for post in self.jobs.posts], self.jobs.downloads, len(self.asked_live)), (["zlive"], 1, 1))
        self.assertEqual(self.results(), [("source z", "source z", "arrived")])

    def test_source_z_is_left_alone_if_few_downloads_are_left_or_many_books_come(self):
        self.live = [self.at_z()]
        self.left = 2
        name = self.work(self.edition(data=pdf("a")), at_source_z=True)
        self.order(name)
        self.assertEqual(self.over(name), ("ready", None))
        self.left = 7
        many = [self.work(self.edition(data=pdf(f"many {number}")), title=f"Lantern Number {number}", at_source_z=True) for number in "ABCD"]
        self.order(*many)
        for one in many:
            self.assertEqual(self.over(one), ("ready", None))
        self.assertEqual(({post["mode"] for post in self.jobs.posts}, self.asked_live), ({"file"}, []))

    def test_an_order_without_a_download_for_today_waits_for_the_next_day(self):
        good = self.zlive(pdf("live"))
        self.live, self.left = [self.at_z(good, extension="epub")], 0
        name = self.work(at_source_z=True)
        self.order(name)
        self.until(lambda: self.row(name)["not_before"])
        self.assertEqual(self.orders.listed(self.conn, MEMBER, lambda _: (None, None))[name]["state"], "waits")
        self.left, self.now = 10, self.now + self.orders.LATER_SECONDS + 1
        self.assertEqual(self.over(name), ("ready", None))

    def test_the_order_of_the_ways(self):
        ready, few = self.edition(), self.edition("uncertain", seeds=2)
        copies = {**self.edition(), "way": {"mode": "manycopies", "kind": "book", "key": "libgenrs:nonfiction:7"}, "place": ""}
        paper = {**self.edition("uncertain", reason="open_paper"), "way": {"mode": "open", "doi": "10.5555/x"}, "place": ""}
        package = self.edition("uncertain", reason="package") | {"package": 7 * 10 ** 8}
        work = {"at_source_z": True, "editions": [ready, copies, paper, few]}
        self.assertEqual([way["by"] for way in self.orders.ways_of(work, True)], ["copies", "source z", "torrent", "paper"])
        self.assertEqual([way["by"] for way in self.orders.ways_of(work, False)], ["copies", "torrent", "source z", "paper"])
        self.assertEqual([way["by"] for way in self.orders.ways_of({"editions": [ready, package]}, True)], ["source z", "torrent", "package"])
        self.assertEqual([way["by"] for way in self.orders.ways_of({"editions": [ready, package]}, False)], ["torrent", "package"])
        self.assertEqual([way["by"] for way in self.orders.ways_of({"kind": "article", "editions": [ready]}, True)], ["torrent"])
        self.assertEqual([way["by"] for way in self.orders.ways_of({"editions": [self.edition("not_available"), few]}, False)], ["source z", "torrent"])

    def test_the_copy_that_loads_least_comes_first(self):
        def copy(name, size, load=0, **more):
            return self.edition(place=name * 40, **more) | {"size": size * 10 ** 6, "load": load * 1024 ** 2}
        block, whole = copy("a", 25, 256, seeds=13), copy("b", 52, seeds=7)
        small, rare = copy("c", 30, seeds=11), copy("d", 2, seeds=5)
        unchecked = copy("e", 66, state="uncertain", reason="not_checked", seeds=13)
        foreign, kindle = copy("f", 1, seeds=20) | {"language": "fr"}, copy("1", 1, seeds=20) | {"format": "mobi"}
        def places(*editions):
            return [way["edition"]["place"][0] for way in self.orders.ways_of({"title": "Lantern Making", "editions": list(editions)}, False)]
        self.assertEqual(places(block, whole, unchecked), ["b", "e", "a"])
        self.assertEqual(places(block, small, rare), ["c", "d", "a"])
        self.assertEqual(places(block, foreign, kindle), ["a", "1", "f"])
        self.assertEqual(places(rare | {"year": None}, small, block), ["c", "a", "d"])

    def kept(self, name):
        self.assertEqual(self.over(name), ("ready", None))
        [file] = self.rows("SELECT size_bytes FROM item_files WHERE item_id=?", self.row(name)["item_id"])
        self.assertEqual([row["state"] for row in self.rows("SELECT state FROM arrivals")], ["ready"])
        return file["size_bytes"]

    def test_a_home_made_copy_gives_its_place_to_a_good_one(self):
        name = self.work(self.edition(data=POOR), self.edition(place=SECOND, data=GOOD))
        self.order(name)
        self.assertEqual(self.kept(name), len(GOOD))
        self.assertEqual(self.results(), [("torrent", PLACE, "poor"), ("torrent", SECOND, "arrived")])
        self.assertEqual(len(self.rows("SELECT 1 FROM items")), 1)

    def test_the_first_home_made_copy_comes_back_without_a_second_download_if_nothing_is_better(self):
        name = self.work(self.edition(data=POOR), self.edition(place=SECOND, data=POORER), self.edition(place=THIRD, error="MD5 mismatch"))
        self.order(name)
        self.assertEqual(self.kept(name), len(POOR))
        self.assertEqual(sorted(self.results()), [("torrent", PLACE, "arrived"), ("torrent", SECOND, "poor"), ("torrent", THIRD, "unreadable")])
        self.assertEqual(len(self.jobs.posts), 3)

    def test_source_z_gives_its_next_copy_if_the_first_one_is_home_made(self):
        known = {"year": 1987, "publisher": "Lantern Press"}
        nameless, poor, good = self.zlive(POORER), self.zlive(POOR), self.zlive(GOOD)
        self.live = [self.at_z(nameless), self.at_z(poor, **known), self.at_z(good, extension="epub", **known)]
        name = self.work(at_source_z=True)
        self.order(name)
        self.assertEqual(self.kept(name), len(GOOD))
        self.assertEqual([post["id"] for post in self.jobs.posts], [poor["id"], good["id"]])

    def test_source_z_with_one_home_made_copy_spends_one_download(self):
        self.live = [self.at_z(self.zlive(POOR))]
        name = self.work(at_source_z=True)
        self.order(name)
        self.assertEqual(self.kept(name), len(POOR))
        self.assertEqual(len(self.jobs.posts), 1)

    def test_a_paper_is_not_judged_as_a_book(self):
        name = self.work(self.edition(data=POOR), self.edition(place=SECOND, data=GOOD), kind="article")
        self.order(name)
        self.assertEqual(self.kept(name), len(POOR))

    def test_a_member_who_chose_the_same_file_gets_it(self):
        poor = self.edition(data=POOR, held=True)
        name = self.work(poor, self.edition(place=SECOND, data=GOOD))
        self.order(name)
        self.until(lambda: self.jobs.jobs_for(poor["way"]))
        look = self.arrivals.home_made.is_home_made

        def press_meanwhile(path, extension):
            with contextlib.closing(self.mod.db()) as conn:
                self.arrivals.ask(self.mod.HERE, conn, {"id": MEMBER}, {"result": poor["way"], "details": {"title": "Lantern Making"}})
            return look(path, extension)

        with patch.object(self.arrivals.home_made, "is_home_made", press_meanwhile):
            self.jobs.let_go(poor["way"])
            self.assertEqual(self.kept(name), len(POOR))

    def test_a_transfer_that_stands_still_gives_its_place(self):
        still, second = self.edition(held=True), self.edition(place=SECOND, data=pdf("second"))
        name = self.work(still, second)
        self.order(name)
        [job] = self.until(lambda: self.jobs.jobs_for(still["way"]))
        job.update(status="downloading", started_at=self.now, bytes_downloaded=900_000)
        self.until(lambda: self.conn.execute("SELECT job_id FROM arrivals").fetchone()[0])
        self.turn()
        self.now += 80
        job["bytes_downloaded"] = 950_000
        self.turn()
        self.now += 80
        self.turn()
        self.assertIsNotNone(self.row(name)["arrival_id"])
        self.now += 11
        self.assertEqual(self.over(name), ("ready", None))
        self.assertIn(("torrent", PLACE, "slow"), self.results())

    def test_a_companion_is_not_the_book(self):
        book, companion = self.edition(), {**self.edition(), "title": "Lantern Making : a documentary collection"}
        self.assertEqual([way["edition"]["title"] for way in self.orders.ways_of({"title": "Lantern Making", "editions": [companion, book]}, False)], ["Lantern Making"])
        self.assertEqual([way["edition"]["title"] for way in self.orders.ways_of({"title": companion["title"], "editions": [companion, book]}, False)], [companion["title"]])

    def test_a_slow_transfer_gives_its_place_and_comes_back_if_nothing_is_better(self):
        slow, second = self.edition(held=True, data=pdf("slow")), self.edition(place=SECOND, error="MD5 mismatch")
        name = self.work(slow, second)
        self.order(name)
        [job] = self.until(lambda: self.jobs.jobs_for(slow["way"]))
        job.update(status="downloading", started_at=self.now, bytes_downloaded=900_000, eta_seconds=1481)
        self.until(lambda: self.conn.execute("SELECT job_id FROM arrivals").fetchone()[0])
        self.now += 80
        self.turn()
        self.assertIsNotNone(self.row(name)["arrival_id"])
        self.now += 11
        self.until(lambda: ("torrent", SECOND, "unreadable") in self.results())
        self.assertIn(("torrent", PLACE, "slow"), self.results())
        self.until(lambda: len(self.jobs.jobs_for(slow["way"])) == 2)
        job = self.jobs.jobs_for(slow["way"])[1]
        job.update(status="downloading", started_at=self.now, bytes_downloaded=900_000, eta_seconds=1481)
        self.now += 500
        for _ in range(3):
            self.turn()
        self.assertEqual(self.row(name)["state"], "coming")
        self.jobs.let_go(slow["way"])
        self.assertEqual(self.over(name), ("ready", None))

    def test_a_short_pause_of_source_z_is_waited_for_and_a_long_one_is_not(self):
        good = self.zlive(pdf("live"))
        self.live, self.pause = [self.at_z(good)], 12
        name = self.work(self.edition(held=True))
        self.order(name)
        self.turn()
        self.assertEqual((round(self.row(name)["not_before"] - self.now), self.jobs.posts), (12, []))
        self.now, self.pause = self.now + 13, None
        self.assertEqual(self.over(name), ("ready", None))
        self.pause = 3000
        second = self.work(self.edition(data=pdf("second")), title="Second Lantern")
        self.order(second)
        self.assertEqual(self.over(second), ("ready", None))
        self.assertEqual([post["mode"] for post in self.jobs.posts], ["zlive", "file"])

    def test_a_source_z_that_stays_busy_does_not_hold_an_order(self):
        self.pause = 12
        name = self.work(self.edition(data=pdf("second")))
        self.order(name)
        self.turn()
        self.assertEqual(self.jobs.posts, [])
        self.now += 620
        self.assertEqual(self.over(name), ("ready", None))
        self.assertEqual([post["mode"] for post in self.jobs.posts], ["file"])

    def test_the_page_hears_the_share_and_the_time_that_is_left(self):
        name = self.work(self.edition(held=True))
        self.order(name)
        self.until(lambda: self.row(name)["arrival_id"])
        arrival = self.row(name)["arrival_id"]
        told = self.orders.listed(self.conn, MEMBER, lambda one: (0.08, 95) if one == arrival else (None, None))[name]
        self.assertEqual((told["state"], told["share"], told["left"]), ("coming", 0.08, 95))

    def test_three_copies_at_most_and_then_the_reason(self):
        name = self.work(*(self.edition(place=place * 40, error="MD5 mismatch") for place in "abcde"))
        self.order(name)
        self.assertEqual(self.over(name), ("failed", "unreadable"))
        self.assertEqual(len(self.jobs.posts), 3)
        self.assertEqual(self.rows("SELECT * FROM arrivals"), [])

    def test_a_member_can_cancel_here_and_in_the_vault(self):
        first, second = self.edition(held=True), self.edition(held=True, place=SECOND)
        one, other = self.work(first), self.work(second, title="Second")
        self.order(one, other)
        self.until(lambda: self.jobs.jobs_for(first["way"]) and self.jobs.jobs_for(second["way"]))
        self.wait(lambda: self.conn.execute("SELECT count(*) FROM arrivals WHERE job_id IS NOT NULL").fetchone()[0] == 2)
        self.assertFalse(self.orders.cancel(self.mod.HERE, self.conn, OTHER, one, self.mod.FOLLOWER.cancel))
        self.assertTrue(self.orders.cancel(self.mod.HERE, self.conn, MEMBER, one, self.mod.FOLLOWER.cancel))
        self.assertEqual(self.req("DELETE", f"/arrivals/{self.row(other)['arrival_id']}")[0], 200)
        self.assertEqual(self.over(other), ("failed", "cancelled"))
        self.assertEqual((self.row(one)["reason"], self.rows("SELECT * FROM arrivals"), self.results()), ("cancelled", [], []))
        self.wait(lambda: all(job["status"] == "failed" for job in self.jobs.made.values()))

    def test_orders_go_on_after_a_restart_without_a_second_download(self):
        good = self.zlive(pdf("live"), held=True)
        self.live = [self.at_z(good)]
        name = self.work(at_source_z=True)
        self.order(name)
        self.until(lambda: self.jobs.jobs_for(good))
        self.wait(lambda: self.conn.execute("SELECT job_id FROM arrivals").fetchone()[0])
        self.mod.FOLLOWER.stop()
        self.start_follower()
        self.make_follower()
        self.jobs.let_go(good)
        self.assertEqual(self.over(name), ("ready", None))
        self.assertEqual((self.jobs.downloads, len(self.asked_live)), (1, 1))

    def test_two_members_order_the_same_book(self):
        shared = self.edition(data=pdf("shared"), held=True)
        names = [self.work(shared, uid=uid) for uid in (MEMBER, OTHER)]
        self.assertEqual(names[0], names[1])
        self.order(names[0])
        self.order(names[0], uid=OTHER)
        self.until(lambda: self.conn.execute("SELECT count(*) FROM arrivals WHERE job_id IS NOT NULL").fetchone()[0] == 2)
        self.jobs.let_go(shared["way"])
        self.assertEqual([self.over(names[0], uid) for uid in (MEMBER, OTHER)], [("ready", None)] * 2)
        self.assertEqual(len(self.jobs.made), 1)

    def test_a_public_book_needs_no_download(self):
        item = self.make_item(title="Another title", publisher="Harbour Press")
        edition = self.edition()
        self.change("INSERT INTO file_sums(sha256,md5) VALUES(?,?)", self.item(item)["sha256"], edition["md5"])
        self.assertEqual(self.order(self.work(edition))[0], {"work": self.rows("SELECT id FROM found_works")[0][0], "title": "Lantern Making", "state": "here", "book": item})
        self.assertEqual(self.jobs.posts, [])
        self.change("DELETE FROM file_sums")

    def test_members_take_turns(self):
        names = [self.work(self.edition(held=True), title=f"Lantern {number}") for number in range(4)]
        late = self.work(self.edition(held=True), title="Of another member", uid=OTHER)
        with patch.object(self.orders, "ways_of", lambda work, _: [{"by": "torrent", "edition": work["editions"][0]}]):
            self.order(*names)
            self.order(late, uid=OTHER)
        seen, plain = [], self.follower.step
        self.follower.step = lambda conn, row: (seen.append(row["user_id"]), plain(conn, row))
        self.turn()
        self.assertEqual(seen, [MEMBER, OTHER, MEMBER, MEMBER, MEMBER])

    def test_one_transfer_at_a_time_and_few_seeds_last(self):
        few = self.edition("uncertain", seeds=1, data=pdf("few"))
        first, second = self.edition(data=pdf("first"), held=True), self.edition(data=pdf("second"), held=True)
        names = [self.work(few, title="Few"), self.work(first, title="First"), self.work(second, title="Second")]
        with patch.object(self.orders, "ways_of", lambda work, _: [{"by": "torrent", "edition": work["editions"][0]}]):
            self.order(*names)
        seen = []
        with patch.object(self.orders, "TRANSFERS", 1):
            for edition in (first, second, few):
                self.until(lambda: self.jobs.jobs_for(edition["way"]))
                seen.append(len(self.rows("SELECT 1 FROM orders WHERE arrival_id IS NOT NULL")))
                self.jobs.let_go(edition["way"])
            self.assertEqual([self.over(name) for name in names], [("ready", None)] * 3)
        self.assertEqual((seen, [post["title"] for post in self.jobs.posts]), ([1, 1, 1], ["First", "Second", "Few"]))

    def test_three_load_at_the_same_time_and_the_next_one_takes_the_first_free_place(self):
        editions = [self.edition(data=pdf(f"at once {count}"), held=True) | {"load": (40 + count) * 1024 ** 2} for count in range(5)]
        names = [self.work(edition, title=f"Lantern {count}") for count, edition in enumerate(editions)]
        with patch.object(self.orders, "ways_of", lambda work, _: [{"by": "torrent", "edition": work["editions"][0]}]), patch.object(self.orders, "TRANSFERS", self.at_once):
            for name in names:
                self.order(name)
            self.until(lambda: len(self.jobs.posts) == 3)
            for _ in range(3):
                self.turn()
            self.assertEqual(sorted(post["title"] for post in self.jobs.posts), ["Lantern 0", "Lantern 1", "Lantern 2"])
            self.jobs.let_go(editions[1]["way"])
            self.until(lambda: len(self.jobs.posts) == 4)
            self.assertEqual(self.jobs.posts[-1]["title"], "Lantern 3")
            for edition in (editions[0], *editions[2:]):
                self.jobs.let_go(edition["way"])
            self.assertEqual([self.over(name) for name in names], [("ready", None)] * 5)

    def test_nothing_new_begins_while_the_pc_is_protected_and_packages_wait_for_quiet(self):
        def state(name):
            self.change("INSERT OR REPLACE INTO traffic(id,state,reason,since,seen_at,free_until,controls_from) VALUES(1,?,'',0,?,0,0)", name, time.time())
        name = self.work(self.edition(data=pdf("a")))
        package = self.work(self.edition("uncertain", reason="package", data=pdf("b")) | {"package": 600 * 1024 ** 2}, title="In a package")
        large = self.edition("uncertain", reason="package") | {"package": 9 * 1024 ** 3}
        self.assertEqual(self.orders.ways_of({"editions": [large]}, True), [{"by": "source z"}])
        state("protect")
        self.order(name, package)
        self.turn()
        self.assertEqual(self.rows("SELECT * FROM arrivals"), [])
        state("busy")
        self.assertEqual(self.over(name), ("ready", None))
        for _ in range(3):
            self.turn()
        self.assertIsNone(self.row(package)["arrival_id"])
        state("quiet")
        self.assertEqual(self.over(package), ("ready", None))

    def test_a_full_vault_ends_the_order(self):
        self.setting("user_quota_bytes", 1)
        name = self.work(self.edition(), self.edition(place=SECOND))
        self.order(name)
        with patch.object(self.mod.vault, "check_room", side_effect=self.mod.vault.Refused("no_space")):
            self.assertEqual(self.over(name), ("failed", "no_space"))
        self.assertEqual(self.jobs.posts, [])

    def test_a_service_that_is_away_is_waited_for(self):
        name = self.work(self.edition(data=pdf("a")))
        self.order(name)
        self.jobs.go_away()
        for _ in range(3):
            self.turn()
        self.assertEqual(self.row(name)["state"], "coming")
        self.jobs.listen()
        self.assertEqual(self.over(name), ("ready", None))

    def note(self, place, result, days=0, seeds=9):
        self.change("INSERT INTO way_results(way,place,tried_at,seconds,seeds,result) VALUES('torrent',?,?,1,?,?)", place, self.catalogues.stamp(self.now - days * 86400 - len(self.rows("SELECT 1 FROM way_results")) / 100), seeds, result)

    def test_the_library_learns_from_failures(self):
        for place, results in ((PLACE, ("silent", "silent")), (SECOND, ("silent", "not_found", "unreadable")), (THIRD, ("arrived", "silent", "silent", "silent"))):
            for result in results:
                self.note(place, result)
        for _ in range(4):
            self.note("d" * 40, "silent", days=40)
            self.note("e" * 40, "cancelled")
        self.assertEqual(self.catalogues.lessons(self.conn), {PLACE: 2, SECOND: 3})
        work = {"state": "ready", "reason": "", "editions": [self.edition(), self.edition(place=SECOND), self.edition(place="f" * 40)]}
        found = self.catalogues.learned(work, self.catalogues.lessons(self.conn))
        self.assertEqual([(edition["place"], edition["state"]) for edition in found["editions"]], [("f" * 40, "ready"), (PLACE, "uncertain"), (SECOND, "not_available")])

    def test_the_limit_of_seeds_rises_if_promises_are_broken(self):
        self.assertEqual(self.catalogues.least_seeds(self.conn), 5)
        for number in range(40):
            self.note(f"{number:040x}", "silent" if number % 5 == 0 else "arrived", seeds=6)
        self.assertEqual(self.catalogues.least_seeds(self.conn), 8)
        for number in range(40, 300):
            self.note(f"{number:040x}", "arrived", seeds=6)
        self.assertEqual(self.catalogues.least_seeds(self.conn), 5)

    def test_an_older_audit_log_keeps_its_lines_and_takes_orders(self):
        self.mod.audit(self.conn, MEMBER, "item.upload", "item", "x", {"by": "arrival"})
        self.conn.commit()
        plain = self.conn.execute("SELECT sql FROM sqlite_master WHERE name='audit_log'").fetchone()[0]
        lines = self.conn.execute("SELECT * FROM audit_log").fetchall()
        self.conn.executescript("ALTER TABLE audit_log RENAME TO x; " + plain.replace(", 'live.cache.clear',", ", 'live.cache.clear'").replace("'order.added', 'order.ready', 'order.failed', 'order.cancelled'", "") + "; INSERT INTO audit_log SELECT * FROM x; DROP TABLE x;")
        self.assertRaises(self.mod.sqlite3.IntegrityError, self.mod.audit, self.conn, MEMBER, "order.added")
        self.conn.rollback()
        for _ in range(2):
            self.mod._widen_audit_log(self.conn, self.mod.SCHEMA_PATH.read_text(encoding="utf-8"))
        self.conn.executescript(self.mod.SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual([tuple(row) for row in self.conn.execute("SELECT * FROM audit_log")], [tuple(row) for row in lines])
        self.mod.audit(self.conn, MEMBER, "order.added", "work", "w")
        self.assertEqual(len(self.rows("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='audit_log'")), 4)

    def test_the_helper_runs_by_itself(self):
        name = self.work(self.edition(data=pdf("by itself")))
        with patch.object(self.orders, "LOOK_SECONDS", 0.02):
            self.follower.start()
            self.order(name)
            self.follower.wake()
            self.wait(lambda: self.row(name)["state"] == "ready")
            self.follower.stop()
        self.assertFalse(self.follower._thread.is_alive())


for inherited in [name for name in dir(vault_tests.VaultTests) if name.startswith("test_") and name not in vars(Orders)]:
    setattr(Orders, inherited, None)


if __name__ == "__main__":
    unittest.main()
