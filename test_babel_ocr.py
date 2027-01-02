from __future__ import annotations

import contextlib
import hashlib
import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zipfile
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

_TMP = tempfile.mkdtemp(prefix="babel-ocr-test-")
os.environ["BABEL_DATA_DIR"] = _TMP
os.environ["BABEL_CONGRESS_URL"] = "http://127.0.0.1:9"
os.environ["BABEL_LLM_API_KEY"] = ""
os.environ["BABEL_OCR"] = "0"

import ocr_engine  # noqa: E402
import ocr_queue  # noqa: E402
import ocr_render  # noqa: E402
import server  # noqa: E402

server.init_db()
os.environ["BABEL_LLM_API_KEY"] = ""
import worker  # noqa: E402

os.environ["BABEL_LLM_API_KEY"] = ""


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


LOW_PRIORITY = """
import ctypes, time
system = ctypes.WinDLL("ntdll")
for kind, level in ((33, 0), (39, 1)):
    value = ctypes.c_uint32(level)
    system.NtSetInformationProcess(ctypes.c_void_p(-1), kind, ctypes.byref(value), 4)
print("ready", flush=True)
time.sleep(60)
"""


class FakeEngine:
    def __init__(self, answer="A made-up title page\nby A. Writer"):
        self.answer = answer
        self.read_paths: list[Path] = []
        self.running = False
        self.last_used = 0.0
        self.stops = 0

    def read(self, path):
        self.read_paths.append(path)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def stop(self):
        self.stops += 1

    def interrupt(self):
        pass


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.conn = server.db()
        for table in ("ocr_jobs", "enrichment_suggestions", "enrichment_jobs", "item_files", "items"):
            self.conn.execute(f"DELETE FROM {table}")
        for number in (1, 2):
            self.conn.execute("INSERT OR IGNORE INTO users(id,username,email,display_name,password_hash) VALUES(?,?,?,'Member','x')", (number, f"member{number}", f"m{number}@example.invalid"))
        self.conn.commit()
        self.engine = FakeEngine()
        self.lane = ocr_queue.Lane(self.engine)
        self.lane.halt.set()
        for patch in (mock.patch.object(worker, "OCR", self.lane), mock.patch.object(worker, "extract_isolated", self.extract)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.conn.close)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def extract(self, path, extension):
        text = path.read_text(encoding="utf-8")
        return {"title": None, "authors": [], "page_count": 10, "text": text, "text_chars": len(text), "language": None, "year": None}

    def add(self, text="", owner=1, name="scan.pdf"):
        item, now = str(uuid.uuid4()), server.now_iso()
        key = f"uploads/{item}/original.pdf"
        target = server.VAULT / key
        target.parent.mkdir(parents=True)
        target.write_text(text, encoding="utf-8")
        self.conn.execute("INSERT INTO items(id,owner_id,kind,metadata_state,created_at,updated_at) VALUES(?,?,'book','queued',?,?)", (item, owner, now, now))
        self.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,'pdf','application/pdf',1,?)", (str(uuid.uuid4()), item, key, name, hashlib.sha256(item.encode()).hexdigest()))
        self.conn.execute("INSERT INTO enrichment_jobs(item_id,available_at,created_at) VALUES(?,?,?)", (item, now, now))
        self.conn.commit()
        return item

    def work(self):
        done = 0
        while row := worker.claim_job(self.conn):
            worker.process_job(self.conn, row)
            done += 1
        return done

    def job(self, item):
        return self.conn.execute("SELECT * FROM enrichment_jobs WHERE item_id=?", (item,)).fetchone()

    def warnings(self, item):
        return json.loads(self.conn.execute("SELECT payload FROM enrichment_suggestions WHERE item_id=?", (item,)).fetchone()[0])["warnings"]

    def make_due(self):
        self.conn.execute("UPDATE ocr_jobs SET available_at='2000-01-01T00:00:00.000Z' WHERE status='queued'")
        self.conn.execute("UPDATE enrichment_jobs SET available_at='2000-01-01T00:00:00.000Z' WHERE status='queued' AND available_at<>?", (ocr_queue.PARKED,))
        self.conn.commit()

    def test_a_scan_waits_without_holding_up_a_book_with_text(self):
        scan, book = self.add(), self.add("Readable words. " * 200)
        self.assertEqual(self.work(), 2)
        self.assertEqual((self.job(scan)["status"], self.job(scan)["attempts"]), ("queued", 0))
        self.assertEqual(self.job(book)["status"], "needs_review")
        self.assertIsNone(worker.claim_job(self.conn))

    def test_the_text_of_a_scan_reaches_the_model_and_is_then_removed(self):
        scan = self.add()
        self.work()
        self.assertTrue(self.lane.step(self.conn))
        seen = []

        def model(conn, kind, filename, extracted):
            seen.append(extracted["text"])
            return worker.build_local_suggestion(kind, {"title": "A Made-Up Title"}, True)

        with mock.patch.object(worker, "llm_enabled", return_value=True), mock.patch.object(worker, "call_model", model), mock.patch.object(worker.catalogue, "ask", return_value=None):
            self.work()
        self.assertEqual(seen, ["A made-up title page\nby A. Writer"])
        self.assertIn("text_from_scan", self.warnings(scan))
        self.assertIsNone(ocr_queue.entry(self.conn, scan))

    def test_without_an_engine_a_scan_finishes_as_before(self):
        scan = self.add()
        with mock.patch.object(worker, "OCR", None):
            self.work()
        self.assertEqual(self.job(scan)["status"], "needs_review")
        self.assertIn("no_extractable_text", self.warnings(scan))

    def test_a_scan_without_text_keeps_a_complete_listing_and_asks_nobody(self):
        listed, bare = self.add(), self.add()
        self.conn.execute("UPDATE items SET title='A Made-Up Atlas', authors='[\"Ann Writer\"]', year=1960, publisher='Made Press' WHERE id=?", (listed,))
        self.conn.commit()
        with mock.patch.object(worker, "OCR", None), mock.patch.object(worker.catalogue, "ask", return_value=None):
            self.work()
        self.assertEqual([self.job(item)["status"] for item in (listed, bare)], ["succeeded", "needs_review"])
        item = self.conn.execute("SELECT * FROM items WHERE id=?", (listed,)).fetchone()
        self.assertEqual((item["title"], item["authors"], item["metadata_state"]), ("A Made-Up Atlas", '["Ann Writer"]', "ready"))
        self.assertIsNone(worker.backlog.attention(item, "succeeded", None, None))

    def test_a_busy_graphics_card_costs_no_attempt(self):
        scan = self.add()
        self.work()
        self.engine.answer = ocr_engine.Unavailable("busy")
        for _ in range(6):
            self.lane.step(self.conn)
        entry = ocr_queue.entry(self.conn, scan)
        self.assertEqual((entry["status"], entry["attempts"]), ("queued", 0))
        self.engine.answer = "text"
        self.lane.step(self.conn)
        self.assertEqual(ocr_queue.entry(self.conn, scan)["status"], "done")
        self.assertIsNone(self.lane.down_since)

    def test_an_engine_that_stays_away_releases_every_waiting_scan(self):
        scans = [self.add() for _ in range(3)]
        self.work()
        self.engine.answer = ocr_engine.Unavailable("busy")
        self.lane.down_since = time.monotonic() - ocr_queue.GIVE_UP_SECONDS
        self.lane.step(self.conn)
        self.assertEqual(self.work(), 3)
        for scan in scans:
            self.assertEqual(self.job(scan)["status"], "needs_review")
            self.assertIn("scan_not_read", self.warnings(scan))

    def test_a_file_that_breaks_the_engine_is_given_up_after_three_attempts(self):
        broken, good = self.add(name="broken.pdf"), self.add(name="good.pdf")
        self.work()
        self.engine.answer = None
        self.engine.read = lambda path: (_ for _ in ()).throw(RuntimeError("crash")) if broken in str(path) else "good text"
        with mock.patch("sys.stderr", io.StringIO()):
            for _ in range(8):
                self.make_due()
                self.lane.step(self.conn)
        self.assertEqual((ocr_queue.entry(self.conn, broken)["status"], ocr_queue.entry(self.conn, broken)["attempts"]), ("failed", 3))
        self.assertEqual(ocr_queue.entry(self.conn, good)["status"], "done")
        self.assertEqual(self.engine.stops, 3)
        self.work()
        self.assertEqual(self.job(broken)["status"], "needs_review")

    def test_a_scan_that_was_open_when_the_worker_died_is_read_again(self):
        scan = self.add()
        self.work()
        ocr_queue.claim(self.conn)
        for expected in ("queued", "queued", "failed"):
            ocr_queue.recover(self.conn)
            self.assertEqual(ocr_queue.entry(self.conn, scan)["status"], expected)
            self.make_due()
            ocr_queue.claim(self.conn)

    def test_a_job_that_was_open_when_the_worker_died_is_free_at_the_next_start(self):
        book = self.add("Readable words. " * 200)
        worker.claim_job(self.conn)
        self.conn.execute("UPDATE enrichment_jobs SET worker_id='worker-gone', last_heartbeat_at=?", (server.iso_after(seconds=-5),))
        self.conn.commit()
        worker.reclaim_orphans(self.conn)
        self.assertEqual(self.job(book)["status"], "running")
        worker.reclaim_orphans(self.conn, silent_seconds=0)
        self.assertEqual(self.job(book)["status"], "queued")

    def test_the_graphics_card_is_freed_when_nothing_waits(self):
        self.engine.running = True
        self.lane.halt.clear()
        self.engine.stop = self.lane.halt.set
        with mock.patch.object(ocr_queue, "IDLE_SECONDS", 0):
            self.lane.start()
            self.lane.join(timeout=10)
        self.assertFalse(self.lane.is_alive())

    def test_switching_scan_reading_off_leaves_nothing_waiting(self):
        scan = self.add()
        self.work()
        self.assertFalse(ocr_queue.is_on(self.conn))
        self.work()
        self.assertEqual(self.job(scan)["status"], "needs_review")

    def test_a_burst_is_read_once_each_and_one_member_cannot_block_another(self):
        many = [self.add(owner=1) for _ in range(120)]
        single = self.add(owner=2)
        first = [worker.claim_job(self.conn) for _ in range(1)]
        for row in first:
            worker.process_job(self.conn, row)
        self.work()
        order = []
        while self.lane.step(self.conn):
            order.append(self.engine.read_paths[-1].parent.name)
            self.work()
        self.assertEqual(sorted(order), sorted([*many, single]))
        self.assertLess(order.index(single), 2)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM ocr_jobs").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM enrichment_jobs WHERE status<>'needs_review'").fetchone()[0], 0)

    def test_lanes_never_take_the_same_job(self):
        items = {self.add("Readable words. " * 200) for _ in range(40)}
        taken, guard = [], threading.Lock()

        def lane():
            conn = server.db()
            misses = 0
            while misses < 20:
                row = worker.claim_job(conn)
                if row:
                    with guard:
                        taken.append(row["item_id"])
                else:
                    misses += 1
                    time.sleep(0.01)
            conn.close()

        threads = [threading.Thread(target=lane) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((len(taken), set(taken)), (40, items))

    def test_the_lane_setting_has_limits(self):
        for stored, wanted in ((0, 1), (1, 1), (3, 3), (500, worker.MOST_LANES)):
            with mock.patch.object(server, "setting", return_value=stored):
                self.assertEqual(worker.lanes_wanted(self.conn), wanted)

    def test_a_busy_model_service_is_tried_again_before_the_file_name_is_used(self):
        book = self.add("Readable words. " * 200)
        with mock.patch.object(worker, "llm_enabled", return_value=True), mock.patch.object(worker, "call_model", side_effect=RuntimeError("llm_rate_limited")):
            self.work()
            self.assertEqual(self.job(book)["status"], "queued")
            self.assertGreater(self.job(book)["available_at"], server.iso_after(seconds=30))
            for _ in range(2):
                self.make_due()
                self.work()
        self.assertEqual((self.job(book)["status"], self.job(book)["attempts"]), ("needs_review", 3))
        self.assertIn("llm_rate_limited", self.warnings(book))


class ReadingTests(unittest.TestCase):
    def test_only_pdf_files_with_hardly_any_text_need_reading(self):
        def needs(extension, pages, characters):
            return ocr_queue.needs_reading(extension, {"page_count": pages, "text": ("the amber birch stands near the cedar " * 40)[:characters]}, 30)

        self.assertTrue(needs("pdf", 300, 0))
        self.assertTrue(needs("pdf", 300, 900))
        self.assertFalse(needs("pdf", 300, 1500))
        self.assertFalse(needs("pdf", 1, 60))
        self.assertFalse(needs("epub", None, 0))

    def test_layout_marks_are_removed_from_the_answer(self):
        answer = "<|det|>title [93, 28, 893, 160]<|/det|>THE\nMADE-UP BOOK\n<|det|>text [1, 2, 3, 4]<|/det|>1 < 2 and [Unreadable]\n<table><tr><td>One</td></tr></table><｜end▁of▁sentence｜>"
        self.assertEqual(ocr_engine.plain_text(answer), "THE\nMADE-UP BOOK\n1 < 2 and\nOne")
        self.assertEqual(ocr_engine.plain_text("<|det|>text [1, 2"), "")
        self.assertEqual(ocr_engine.plain_text("A\n" * 50), "A\nA\nA")

    def test_blank_pages_are_found_and_pictures_are_valid(self):
        blank = [bytes([240] * 100)] * 100
        written = [bytes([240] * 100)] * 50 + [bytes([240] * 40 + [20] * 20 + [240] * 40)] * 2 + [bytes([240] * 100)] * 48
        dark_edge = [bytes([10] * 5 + [240] * 95)] * 100
        self.assertEqual([ocr_render.has_ink(rows) for rows in (blank, written, dark_edge)], [False, True, False])
        image = ocr_render.png(2, 2, [b"abcdef", b"ghijkl"])
        size = int.from_bytes(image[33:37], "big")
        self.assertEqual(zlib.decompress(image[41:41 + size]), b"\0abcdef\0ghijkl")

    def test_children_do_not_receive_secrets(self):
        with mock.patch.dict(os.environ, {"BABEL_LLM_API_KEY": "made-up"}):
            self.assertNotIn("BABEL_LLM_API_KEY", ocr_engine.bare_environment())


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=_TMP))
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            for name in ("tool.exe", "notes.txt", "../outside.exe"):
                archive.writestr(name, b"made up")
        files = {"/engine.zip": packed.getvalue(), "/model.gguf": b"model"}
        self.asked = asked = []

        class Files(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", str(len(files[self.path])))
                self.end_headers()
                self.wfile.write(files[self.path])

            def log_message(self, *args):
                pass

        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        base = f"http://127.0.0.1:{web.server_port}/"
        self.parts = [
            ocr_engine.Part(name, base + name, hashlib.sha256(files["/" + name]).hexdigest(), folder, r"[\w.-]+\.exe")
            for name, folder in (("engine.zip", "engine"), ("model.gguf", ""))
        ]

    def install(self, parts):
        with mock.patch.object(ocr_engine, "PARTS", parts), mock.patch.object(ocr_engine, "FREE_DISK_BYTES", 0):
            return ocr_engine.install(self.folder)

    def test_the_engine_is_installed_once_with_only_the_wanted_files(self):
        ready = self.install(self.parts)
        self.assertEqual(sorted(p.relative_to(ready).as_posix() for p in ready.rglob("*") if p.is_file()), ["engine/tool.exe", "model.gguf"])
        self.install(self.parts)
        self.assertEqual(len(self.asked), 2)
        self.assertFalse((self.folder / "outside.exe").exists())

    def test_a_changed_download_is_refused_and_the_good_part_is_kept(self):
        wrong = [self.parts[0], self.parts[1]._replace(sha256="0" * 64)]
        with self.assertRaises(ocr_engine.Unavailable):
            self.install(wrong)
        self.assertFalse((self.folder / ocr_engine.RELEASE).exists())
        self.install(self.parts)
        self.assertEqual(self.asked.count("/engine.zip"), 1)

    def test_no_space_means_no_download(self):
        with mock.patch.object(ocr_engine, "PARTS", self.parts), mock.patch.object(ocr_engine, "FREE_DISK_BYTES", 1 << 62), self.assertRaises(ocr_engine.Unavailable):
            ocr_engine.install(self.folder)
        self.assertEqual(self.asked, [])


@unittest.skipUnless(sys.platform == "win32", "Windows job objects")
class StartTests(unittest.TestCase):
    def start(self, script):
        home = Path(tempfile.mkdtemp(dir=_TMP))
        real, seen = subprocess.Popen, []

        def stand_in(command, **options):
            seen.append(command)
            port = command[command.index("--port") + 1]
            return real([sys._base_executable, "-c", script, port, str(len(seen))], **{**options, "cwd": home})

        engine = ocr_engine.Engine(home)
        self.addCleanup(engine.stop)
        with mock.patch.object(ocr_engine, "install", return_value=home), mock.patch.object(ocr_engine, "free_gpu_mib", return_value=9000), \
                mock.patch.object(ocr_engine, "START_SECONDS", 4), mock.patch.object(ocr_engine.subprocess, "Popen", stand_in), contextlib.redirect_stdout(io.StringIO()) as said:
            try:
                engine.start()
            finally:
                self.started, self.said, self.home = len(seen), said.getvalue(), home
        return engine

    def test_an_engine_that_hangs_is_started_again(self):
        engine = self.start(
            "import http.server,sys,time\n"
            "if sys.argv[2]=='1': print('stuck',flush=True); time.sleep(60)\n"
            "class Reply(http.server.BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.send_response(200); self.end_headers(); self.wfile.write(b'{\"media_marker\":\"<m>\"}')\n"
            "http.server.HTTPServer(('127.0.0.1',int(sys.argv[1])),Reply).serve_forever()\n")
        self.assertEqual((self.started, engine.marker, engine.running), (2, "<m>", True))
        self.assertIn("stuck", (self.home / "engine-failed.log").read_text())

    def test_the_engine_gets_normal_disk_and_memory_priority(self):
        import ctypes
        system = ctypes.WinDLL("ntdll")
        system.NtSetInformationProcess.argtypes = system.NtQueryInformationProcess.argtypes = None
        system.NtQueryInformationProcess.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        child = subprocess.Popen([sys._base_executable, "-c", LOW_PRIORITY], stdout=subprocess.PIPE)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        child.stdout.readline()

        def levels():
            found = []
            for kind in (ocr_engine.IO_PRIORITY, ocr_engine.PAGE_PRIORITY):
                value = ctypes.c_uint32()
                system.NtQueryInformationProcess(int(child._handle), kind, ctypes.byref(value), 4, None)
                found.append(value.value)
            return found

        self.assertEqual(levels(), [0, 1])
        ocr_engine.give_normal_disk_access(child)
        self.assertEqual(levels(), [2, 5])

    def test_damaged_engine_files_are_downloaded_again_once(self):
        home = Path(tempfile.mkdtemp(dir=_TMP))
        model = home / ocr_engine.RELEASE / "model.gguf"
        engine = ocr_engine.Engine(home)
        parts = [ocr_engine.Part("model.gguf", "", hashlib.sha256(b"good").hexdigest())]
        with mock.patch.object(ocr_engine, "PARTS", parts), contextlib.redirect_stdout(io.StringIO()):
            for content, kept in ((b"damaged", False), (b"damaged", True)):
                model.parent.mkdir(exist_ok=True)
                model.write_bytes(content)
                engine.repair()
                self.assertEqual(model.exists(), kept)
            engine.repaired = False
            model.write_bytes(b"good")
            engine.repair()
            self.assertTrue(model.exists())

    def test_an_engine_that_never_starts_is_given_up(self):
        with self.assertRaises(ocr_engine.Unavailable):
            self.start("raise SystemExit(3)")
        self.assertEqual(self.started, ocr_engine.STARTS)
        self.assertIn("exit 3", self.said)


@unittest.skipUnless(sys.platform == "win32", "Windows job objects")
class LeftoverTests(unittest.TestCase):
    def test_the_engine_ends_when_the_worker_is_killed(self):
        script = (
            "import os,subprocess,sys;sys.path.insert(0,sys.argv[1]);import ocr_engine;"
            "child=subprocess.Popen([sys._base_executable,'-c','import time;time.sleep(60)']);"
            "ocr_engine.end_with_this_process(child);print(child.pid,flush=True);os._exit(1)"
        )
        done = subprocess.run([sys.executable, "-c", script, str(ROOT / "babel")], stdout=subprocess.PIPE, text=True, timeout=30)
        pid = done.stdout.strip()
        for _ in range(50):
            listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], stdout=subprocess.PIPE, text=True).stdout
            if pid not in listed:
                return
            time.sleep(0.1)
        self.fail("the engine is still running")


class TrafficTests(unittest.TestCase):
    def test_two_hundred_callers_at_once_are_all_answered(self):
        web = server.LibraryServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        gate, answers = threading.Barrier(200), []

        def call():
            gate.wait()
            try:
                with socket.create_connection(web.server_address, timeout=30) as caller:
                    caller.sendall(b"GET /api/v2/health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                    answers.append(caller.recv(64).split(b" ")[1])
            except OSError as exc:
                answers.append(type(exc).__name__)

        threads = [threading.Thread(target=call) for _ in range(200)]
        with mock.patch.object(server.Handler, "log_message"):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual({answer: answers.count(answer) for answer in set(answers)}, {b"200": 200})

    def test_only_two_passwords_are_checked_at_the_same_time(self):
        active, most, guard = 0, 0, threading.Lock()

        def slow(*args, **options):
            nonlocal active, most
            with guard:
                active += 1
                most = max(most, active)
            time.sleep(0.02)
            with guard:
                active -= 1
            return True

        with mock.patch.object(server.PasswordHasher, "verify", slow):
            threads = [threading.Thread(target=server.ARGON.verify, args=("hash", "password")) for _ in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(most, server.HASHING_AT_ONCE)


if __name__ == "__main__":
    unittest.main()
