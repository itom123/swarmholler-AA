from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

import watchdog  # noqa: E402


class Task(watchdog.Watched):
    def __init__(self, work):
        super().__init__("made-up task")
        self.work = work
        self.free = threading.Event()
        self.interrupts = 0

    def interrupt(self):
        self.interrupts += 1
        self.free.set()

    def run(self):
        self.work(self)


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        self.made = []
        self.gave_up = []
        for patch in (mock.patch.object(watchdog, "SILENT_SECONDS", 0.2),):
            patch.start()
            self.addCleanup(patch.stop)
        self.said = io.StringIO()
        quiet = contextlib.redirect_stdout(self.said)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def watch(self, work):
        def make():
            self.made.append(Task(work))
            return self.made[-1]

        guard = watchdog.Watchdog({"task": make}, give_up=lambda: self.gave_up.append(True))
        guard.begin("task")
        return guard

    def test_a_working_task_is_left_alone(self):
        def work(task):
            while not task.free.wait(0.02):
                task.beat()

        guard = self.watch(work)
        for _ in range(10):
            guard.check()
            time.sleep(0.05)
        self.assertEqual((len(self.made), self.made[0].interrupts, self.gave_up), (1, 0, []))
        self.made[0].free.set()

    def test_a_stuck_task_is_interrupted_and_continues(self):
        done = threading.Event()

        def work(task):
            task.free.wait()
            task.beat()
            done.set()
            time.sleep(0.5)

        guard = self.watch(work)
        time.sleep(0.25)
        guard.check()
        self.assertTrue(done.wait(2))
        guard.check()
        self.assertEqual((self.made[0].interrupts, len(self.made), self.gave_up), (1, 1, []))

    def test_a_task_that_does_not_react_restarts_the_worker(self):
        stay = threading.Event()
        guard = self.watch(lambda task: stay.wait())
        time.sleep(0.25)
        guard.check()
        self.assertEqual(self.gave_up, [])
        time.sleep(0.2)
        guard.check()
        self.assertEqual((self.made[0].interrupts, self.gave_up), (1, [True]))
        stay.set()

    def test_a_task_that_ended_is_started_again_unless_it_had_finished(self):
        guard = self.watch(lambda task: None)
        self.made[0].join()
        guard.check()
        self.assertEqual(len(self.made), 2)
        self.made[1].join()
        self.made[1].finished = True
        guard.check()
        self.assertEqual(len(self.made), 2)

    def test_a_planned_rest_is_not_silence(self):
        halt = threading.Event()
        task = Task(lambda task: None)
        with mock.patch.object(halt, "wait", side_effect=lambda seconds: time.sleep(0.05)):
            task.rest(halt, 0.4)
        self.assertLess(task.silent_for(), 0.1)

    def test_the_restart_ends_the_whole_process(self):
        script = "import sys;sys.path.insert(0,sys.argv[1]);import threading,watchdog;threading.Thread(target=watchdog.restart_worker).start();threading.Event().wait()"
        self.assertEqual(subprocess.run([sys.executable, "-c", script, str(ROOT / "babel")], timeout=30).returncode, watchdog.RESTART_CODE)


if __name__ == "__main__":
    unittest.main()
