import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))
import server  # noqa: E402
import traffic  # noqa: E402
import watchdog  # noqa: E402
from traffic import BETTER, BUSY, GIB, GROWS, NORMAL, ORDERED, PROTECT, QUIET, WAITED_FOR, Control, Look, Mood, Said, Usual, judge  # noqa: E402

HOUR = 3600
USUAL = Usual(frozenset(range(5, 11)), frozenset((15, 16, 17)))


class StatesTest(unittest.TestCase):
    def state(self, **look):
        return judge(Look(**look), USUAL)[:2]

    def test_each_state_has_its_reason(self):
        for look, said in (
                ({"alone_for": 2 * HOUR}, (QUIET, "nobody")), ({"hour": 6}, (QUIET, "nobody")), ({"alone_for": 700}, (NORMAL, "nobody")), ({"members": 1}, (NORMAL, "members")),
                ({"members": 1, "hour": 16}, (BUSY, "usual")), ({"members": 2}, (BUSY, "members")), ({"load": 0.7}, (BUSY, "load")),
                ({"load": 0.55, "hour": 6}, (NORMAL, "nobody")), ({"memory": 7 * GIB}, (PROTECT, "memory")), ({"reserve": 15 * GIB}, (PROTECT, "reserve")),
                ({"space": 49 * GIB}, (PROTECT, "space")), ({"system_space": 19 * GIB}, (PROTECT, "system_space")), ({"least_load": 0.9, "load": 0.95}, (PROTECT, "load"))):
            with self.subTest(look=look):
                self.assertEqual(self.state(**look), said)

    def test_it_is_strict_at_once_and_relaxes_after_five_calm_minutes(self):
        mood, busy, normal, quiet = Mood(0), Said(BUSY, "members", 2), Said(NORMAL, "nobody"), Said(QUIET, "nobody")
        self.assertEqual(mood.follow(busy, 10), busy)
        self.assertEqual(mood.follow(quiet, 20), busy)
        self.assertEqual(mood.follow(normal, 200), busy)
        self.assertEqual(mood.follow(quiet, 319), busy)
        self.assertEqual(mood.follow(quiet, 320), normal)
        self.assertEqual(mood.since, 320)
        self.assertEqual(mood.follow(quiet, 330), normal)
        self.assertEqual(mood.follow(busy, 340), busy)
        self.assertEqual(mood.follow(quiet, 350), busy)
        self.assertEqual(mood.follow(quiet, 650), quiet)

    def test_the_hours_are_learned_from_the_visits_of_four_weeks(self):
        self.assertEqual(traffic.learned([("2027-01-02T14", 3)]), traffic.FIRST_GUESS)
        days = [f"2027-01-{day:02}" for day in range(1, 21)]
        found = traffic.learned([(f"{day}T{hour:02}", 2 if hour in (1, 2, 3) else 1 if 8 <= hour < 18 else 0) for day in days for hour in range(24)])
        self.assertEqual(found.busy, {1, 2, 3})
        self.assertEqual(found.quiet, set(range(18, 24)))

    def test_the_work_stays_off_the_first_half_and_takes_a_third(self):
        self.assertEqual(traffic.threads_for_work(24), list(range(12, 20)))
        self.assertEqual(traffic.threads_for_work(4), [])
        self.assertEqual(traffic.threads_for_work(24, "0-2,20"), [0, 1, 2, 20])


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000.0
        self.control = self.make()

    def make(self, **how):
        return Control(lambda: self.now, **how)

    def begin(self, name, rank=BETTER, heavy=False, alone=False):
        return self.control.ask(name, rank, heavy, alone)

    def test_each_state_opens_its_classes(self):
        for state, most in ((QUIET, GROWS), (NORMAL, BETTER), (BUSY, ORDERED), (PROTECT, WAITED_FOR)):
            for rank in (WAITED_FOR, ORDERED, BETTER, GROWS):
                with self.subTest(state=state, rank=rank):
                    self.control = self.make()
                    self.control.state = state
                    self.assertEqual(self.begin("one", rank), rank <= most)
        self.assertFalse(self.begin("two", WAITED_FOR, heavy=True))

    def test_the_places_are_counted_and_come_back(self):
        self.assertTrue(self.begin("a", heavy=True))
        self.assertTrue(self.begin("a", heavy=True))
        self.assertTrue(self.begin("b", heavy=True))
        self.assertFalse(self.begin("c", heavy=True))
        self.assertTrue(self.begin("d"))
        self.control.give_back("a")
        self.assertTrue(self.begin("c", heavy=True))

    def test_the_lanes_take_turns(self):
        self.control.state = BUSY
        turns = []
        for _ in range(9):
            self.now += 1
            for name in ("a", "b", "c"):
                if self.begin(name, ORDERED, heavy=True):
                    turns.append(name)
                    self.control.give_back(name)
        self.assertEqual({name: turns.count(name) for name in "abc"}["a"], turns.count("c"))
        self.control = self.make()
        self.control.state = BUSY
        self.assertTrue(self.begin("a", ORDERED, heavy=True))
        self.assertFalse(self.begin("b", ORDERED, heavy=True))
        self.now += 1
        self.control.give_back("a")
        self.assertFalse(self.begin("a", ORDERED, heavy=True))
        self.assertTrue(self.begin("b", ORDERED, heavy=True))

    def test_the_wish_of_a_member_goes_first(self):
        self.begin("a", heavy=True)
        self.begin("b", heavy=True)
        self.assertFalse(self.begin("old", BETTER, heavy=True))
        self.now += 5
        self.assertFalse(self.begin("new", ORDERED, heavy=True))
        self.control.give_back("a")
        self.assertFalse(self.begin("old", BETTER, heavy=True))
        self.assertTrue(self.begin("new", ORDERED, heavy=True))

    def test_who_does_not_ask_again_holds_nobody_up(self):
        self.begin("a", heavy=True)
        self.begin("b", heavy=True)
        self.begin("gone", WAITED_FOR, heavy=True)
        self.control.give_back("a")
        self.assertFalse(self.begin("c", heavy=True))
        self.now += traffic.WISH_SECONDS + 1
        self.assertTrue(self.begin("c", heavy=True))

    def test_nobody_waits_forever_but_nobody_passes_an_order(self):
        self.assertFalse(self.begin("seeds", GROWS))
        for hours in range(1, 6):
            self.now += HOUR
            self.assertFalse(self.begin("seeds", GROWS), hours)
        self.now += HOUR
        self.assertTrue(self.begin("seeds", GROWS))
        self.control.state = BUSY
        self.control.give_back("seeds")
        self.assertFalse(self.begin("seeds", GROWS))
        self.now += 50 * HOUR
        self.assertTrue(self.begin("seeds", GROWS))
        self.control.state = PROTECT
        self.control.give_back("seeds")
        self.assertFalse(self.begin("seeds", GROWS))
        self.now += 500 * HOUR
        self.assertFalse(self.begin("seeds", GROWS))

    def test_the_waiting_time_survives_a_restart(self):
        self.begin("seeds", GROWS)
        self.now += 7 * HOUR
        self.control = self.make(waits=self.control.waiting())
        self.assertEqual(self.control.waiting(), {})
        self.control = self.make(waits={"seeds/4": self.now - 7 * HOUR})
        self.assertTrue(self.begin("seeds", GROWS))
        self.control = self.make(waits={"gone/4": self.now - 7 * HOUR})
        self.now += traffic.FORGET_SECONDS + 1
        self.assertEqual(self.control.waiting(), {})

    def test_what_failed_before_runs_alone(self):
        self.begin("a", heavy=True)
        self.assertFalse(self.begin("big", heavy=True, alone=True))
        self.now += 1
        self.assertFalse(self.begin("b", heavy=True))
        self.control.give_back("a")
        self.assertTrue(self.begin("big", heavy=True, alone=True))
        self.assertFalse(self.begin("b", heavy=True))
        self.assertTrue(self.begin("light"))

    def test_while_it_only_watches_everything_runs_and_is_counted(self):
        self.control = self.make(only_watches=True)
        self.control.state = PROTECT
        self.assertTrue(all(self.begin(name, GROWS, heavy=True) for name in "abcd"))
        self.assertEqual(self.control.counts(), (4, 4))
        self.assertEqual(self.control.counts(), (0, 0))

    def test_run_everything_opens_all_but_protect(self):
        self.control.state, self.control.is_free = BUSY, True
        self.assertTrue(self.begin("a", GROWS, heavy=True))
        self.control.state = PROTECT
        self.assertFalse(self.begin("b", GROWS, heavy=True))

    def test_without_a_control_all_work_runs(self):
        with mock.patch.object(traffic, "CONTROL", None):
            self.assertTrue(traffic.may_begin(GROWS, is_heavy=True))

    def test_one_piece_gives_its_ticket_back_after_trouble_too(self):
        with mock.patch.object(traffic, "CONTROL", self.control):
            @traffic.one_piece
            def work(fails):
                self.assertTrue(traffic.may_begin(is_heavy=True))
                if fails:
                    raise ValueError
            work(False)
            self.assertEqual(self.control.tickets, {})
            with self.assertRaises(ValueError):
                work(True)
            self.assertEqual(self.control.tickets, {})

    def test_a_lane_that_waits_gives_signs_of_life_and_stops_when_told(self):
        lane, halt = watchdog.Watched("waits"), threading.Event()
        lane.last_sign -= 1000
        with mock.patch.object(traffic, "CONTROL", self.control):
            self.control.state = PROTECT
            threading.Timer(0.1, halt.set).start()
            self.assertFalse(lane.wait_for_a_ticket(halt, GROWS, 0.02))
        self.assertLess(lane.silent_for(), 5)


class LibraryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.ready = Path(folder.name) / "data"
        kept = {name: getattr(server, name) for name in ("DATA_DIR", "DB_PATH", "VAULT", "UPLOADS", "BACKUPS", "MAIL_PREVIEW")}
        with mock.patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.ready)}):
            server.init_db()
        for name, value in kept.items():
            setattr(server, name, value)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "data"
        shutil.copytree(self.ready, self.data)
        kept = {name: getattr(server, name) for name in ("DATA_DIR", "DB_PATH", "VAULT", "UPLOADS", "BACKUPS", "MAIL_PREVIEW")}
        self.addCleanup(lambda: [setattr(server, name, value) for name, value in kept.items()])
        for patch in (mock.patch.dict(os.environ, {"BABEL_DATA_DIR": str(self.data)}), mock.patch.object(traffic, "CONTROL", None)):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("BABEL_TRAFFIC", None)
        server.DATA_DIR, server.DB_PATH = self.data, self.data / traffic.DATABASE
        self.conn = server.db()
        self.addCleanup(self.conn.close)
        for number in (1, 2):
            self.conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,?,?,?)", (number, f"member{number}", f"{number}@example.org", f"Member {number}", "x", "member", "active"))
        self.conn.commit()
        self.now = time.time()
        self.numbers = {"load": 0.1}

    def book(self, number, owner=1, extra="{}", days=0):
        sha256 = f"{number:064x}"
        added = server.iso_after(days=-days)
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,extra,created_at) VALUES(?,?,?,?,?,?)", (f"item-{number}", owner, "book", f"Book {number}", extra, added))
        self.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,mime_type,extension,size_bytes,sha256) VALUES(?,?,?,?,?,?,?,?)", (f"file-{number}", f"item-{number}", f"uploads/{number}", f"{number}.pdf", "application/pdf", "pdf", 10, sha256))
        self.conn.commit()
        return sha256

    def keeper(self):
        keeper = traffic.Keeper(server.db, self.data)
        keeper.meter.measured = lambda: self.numbers
        return keeper

    def test_it_watches_for_three_days_and_then_controls_by_itself(self):
        keeper = self.keeper()
        keeper.turn(self.conn, self.now)
        self.assertTrue(keeper.control.only_watches)
        self.assertTrue(traffic.may_run(self.data, GROWS, self.now))
        self.assertGreater(traffic.shown(self.conn, server.now_iso(), self.now)["controlsFrom"], self.now * 1000)
        keeper = self.keeper()
        self.assertTrue(keeper.control.only_watches)
        later = self.now + 3 * 86400 + 1
        with mock.patch("builtins.print"):
            keeper.turn(self.conn, later)
        self.assertFalse(keeper.control.only_watches)
        self.assertIsNone(traffic.shown(self.conn, server.now_iso(), later)["controlsFrom"])

    def test_the_members_set_the_state(self):
        visits = traffic.Visits(lambda: self.now)
        keeper = self.keeper()
        keeper.turn(self.conn, self.now)
        self.assertEqual(traffic.row_of(self.conn)["state"], NORMAL)
        visits.note(server.db, 1)
        visits.note(server.db, 2)
        with mock.patch("builtins.print"):
            keeper.turn(self.conn, self.now + 10)
        row = traffic.row_of(self.conn)
        self.assertEqual((row["state"], row["reason"], row["amount"]), (BUSY, "members", 2))
        self.assertEqual(traffic.state_in(row, self.now + 10), BUSY)
        self.assertEqual(traffic.state_in(row, self.now + 200), NORMAL)

    def test_a_page_that_asks_alone_is_not_a_visit(self):
        visits = traffic.Visits(lambda: self.now)
        for address in ("/api/v2/client-state", "/api/v2/desk/answers", "/api/jobs", "/api/live/status", "/api/v2/tablet/notebooks"):
            visits.note(server.db, 1, address)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM presence").fetchone()[0], 0)
        visits.note(server.db, 1, "/search")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM presence").fetchone()[0], 1)

    def test_a_visit_is_written_once_a_minute_and_keeps_the_open_book(self):
        visits = traffic.Visits(lambda: self.now)
        connect = mock.Mock(side_effect=server.db)
        visits.note(connect, 1, sha256="a" * 64)
        visits.note(connect, 1, sha256="a" * 64)
        visits.note(connect, 1)
        self.assertEqual(connect.call_count, 1)
        self.now += 61
        visits.note(connect, 1)
        row = self.conn.execute("SELECT * FROM presence").fetchone()
        self.assertEqual((row["seen_at"], row["sha256"]), (int(self.now), "a" * 64))

    def test_a_locked_database_never_stops_a_page(self):
        self.conn.execute("BEGIN IMMEDIATE")
        traffic.Visits(lambda: self.now).note(server.db, 1)
        self.conn.rollback()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM presence").fetchone()[0], 0)

    def test_an_open_book_comes_before_an_order_and_an_order_before_an_import(self):
        old, new, imported = self.book(1, days=9), self.book(2), self.book(3, extra='{"source":"import"}')
        traffic.Visits(lambda: self.now).note(server.db, 2, sha256=old)
        traffic.set_wanted(self.conn, self.now)
        self.assertEqual([traffic.rank_of(self.conn, one) for one in (old, new, imported)], [WAITED_FOR, ORDERED, BETTER])
        self.assertEqual(traffic.rank_of(self.conn, imported, GROWS), GROWS)
        traffic.set_wanted(self.conn, self.now + 700)
        self.assertEqual(traffic.rank_of(self.conn, old), BETTER)

    def test_a_great_upload_is_not_an_order(self):
        made = [self.book(number) for number in range(1, traffic.MOST_NEW + 2)]
        other = self.book(100, owner=2)
        traffic.set_wanted(self.conn, self.now)
        self.assertEqual(traffic.rank_of(self.conn, made[0]), BETTER)
        self.assertEqual(traffic.rank_of(self.conn, other), ORDERED)

    def test_the_wanted_book_is_taken_first(self):
        import cut_lane
        for number in (1, 2):
            self.book(number, days=9 - number)
            self.conn.execute("UPDATE items SET metadata_state='ready' WHERE id=?", (f"item-{number}",))
        cut_lane.fill(self.conn)
        traffic.Visits(lambda: self.now).note(server.db, 2, sha256=f"{2:064x}")
        traffic.set_wanted(self.conn, self.now)
        self.conn.commit()
        self.assertEqual(cut_lane.claim(self.conn)["sha256"], f"{2:064x}")

    def test_a_lane_without_a_ticket_leaves_its_work_waiting(self):
        import cut_lane
        self.book(1)
        self.conn.execute("UPDATE items SET metadata_state='ready'")
        cut_lane.fill(self.conn)
        control = Control()
        control.state = PROTECT
        with mock.patch.object(traffic, "CONTROL", control):
            self.assertIsNone(cut_lane.claim(self.conn))
            row = self.conn.execute("SELECT status, attempts FROM page_cuts").fetchone()
            self.assertEqual(tuple(row), ("queued", 0))
            control.state = NORMAL
            self.assertIsNotNone(cut_lane.claim(self.conn))

    def test_other_programs_follow_the_control(self):
        self.assertTrue(traffic.may_run(self.data / "nowhere", GROWS))
        keeper = self.keeper()
        keeper.turn(self.conn, self.now)
        self.conn.execute("UPDATE traffic SET controls_from=0, state='busy'")
        self.conn.commit()
        self.assertTrue(traffic.may_run(self.data, ORDERED, self.now))
        self.assertFalse(traffic.may_run(self.data, BETTER, self.now))
        self.assertTrue(traffic.may_run(self.data, BETTER, self.now + 300))
        self.assertFalse(traffic.may_run(self.data, GROWS, self.now + 300))

    def test_run_everything_ends_after_an_hour_or_by_hand(self):
        keeper = self.keeper()
        traffic.run_everything(self.conn, True, self.now)
        keeper.turn(self.conn, self.now)
        self.assertTrue(keeper.control.is_free)
        self.assertEqual(traffic.state_in(traffic.row_of(self.conn), self.now), QUIET)
        self.assertEqual(traffic.shown(self.conn, server.now_iso(), self.now)["freeUntil"], int(self.now + HOUR) * 1000)
        keeper.turn(self.conn, self.now + HOUR + 1)
        self.assertFalse(keeper.control.is_free)
        traffic.run_everything(self.conn, True, self.now)
        traffic.run_everything(self.conn, False, self.now)
        keeper.turn(self.conn, self.now)
        self.assertFalse(keeper.control.is_free)

    def test_the_admin_sees_the_state_and_the_queues(self):
        self.assertIsNone(traffic.shown(self.conn, server.now_iso()))
        self.keeper().turn(self.conn, self.now)
        self.book(1)
        self.conn.execute("INSERT INTO covers(sha256,status,available_at,created_at) VALUES(?,?,?,?)", ("1" * 64, "queued", server.now_iso(), server.now_iso()))
        self.conn.commit()
        said = traffic.shown(self.conn, server.now_iso(), self.now)
        self.assertEqual((said["state"], said["queues"]), (NORMAL, {"covers": 1}))

    def test_the_hours_are_kept_for_five_weeks(self):
        self.conn.execute("INSERT INTO traffic_hours(hour) VALUES(?)", (traffic.hour_of(self.now - 40 * 86400),))
        keeper = self.keeper()
        keeper.turn(self.conn, self.now)
        keeper.turn(self.conn, self.now + 1)
        rows = self.conn.execute("SELECT * FROM traffic_hours").fetchall()
        self.assertEqual([(row["hour"], row["normal"]) for row in rows], [(traffic.hour_of(self.now), 20)])

    def test_real_numbers_of_this_computer_can_be_read(self):
        meter = traffic.Meter(self.data)
        meter.measured()
        time.sleep(0.05)
        found = meter.measured()
        self.assertGreater(found["space"], 0)
        self.assertIn(judge(Look(**found)).state, traffic.STATES)


@unittest.skipUnless(sys.platform == "win32", "threads are chosen on Windows")
class ThreadsTest(unittest.TestCase):
    def test_the_worker_and_its_children_stay_on_the_chosen_threads(self):
        script = (
            "import ctypes, subprocess, sys; sys.path.insert(0, sys.argv[1]); import traffic; print(traffic.keep_off_other_threads(), flush=True);"
            "subprocess.run([sys.executable, '-c', 'import ctypes; k=ctypes.WinDLL(\"kernel32\"); k.GetCurrentProcess.restype=ctypes.c_void_p; a,b=ctypes.c_size_t(),ctypes.c_size_t();"
            "k.GetProcessAffinityMask(ctypes.c_void_p(k.GetCurrentProcess()),ctypes.byref(a),ctypes.byref(b)); print(a.value)'])")
        said = subprocess.run([sys.executable, "-c", script, str(ROOT / "babel")], env={**os.environ, "BABEL_WORK_THREADS": "1"}, capture_output=True, text=True, timeout=60)
        self.assertEqual(said.stdout.split(), ["True", "2"], said.stderr)


if __name__ == "__main__":
    unittest.main()
