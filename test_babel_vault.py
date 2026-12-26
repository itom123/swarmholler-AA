from __future__ import annotations

import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
ADMIN, MEMBER, OTHER = 1, 2, 3
TOKEN = "vault-csrf-token-1234567890"
QUICK = {
    "LOOK_SECONDS": 0.02, "QUEUE_SECONDS": 0.02, "PAUSE_SECONDS": 0.05, "ERROR_SECONDS": 0.02,
    "CALL_SECONDS": 5, "ASK_SECONDS": 5, "FILE_SECONDS": 5,
}
ACTIVE = ("queued", "downloading")
LOST_MIDWAY = "The server restarted before this download finished."
UNCERTAIN = "Outcome uncertain — not retried automatically"
KILLED = """
import importlib.util, json, os, sys, threading, time
root, origin, quick = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
spec = importlib.util.spec_from_file_location("babel_server_killed", os.path.join(root, "babel", "server.py"))
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
server.init_db()
server.LEGACY_ORIGIN = origin
arrivals, vault = server.arrivals, server.vault
for name, value in quick.items():
    setattr(arrivals, name, value)
arrivals.AT_THE_SERVICE = arrivals.JOBS_AT_ONCE = 4
reached = threading.Semaphore(0)

def stay():
    reached.release()
    time.sleep(60)

def audit_live_request(user_id, asked, answer):
    if asked["title"] == "asked":
        stay()

def blocks(follower, answer, plain=arrivals.Follower._blocks):
    data = answer.read()
    yield data[:10]
    if b"half" in data:
        stay()
    if b"moved" in data:
        for _ in range(3):
            reached.acquire()
    yield data[10:]

def add(*args, plain=vault._add):
    if args[8]["title"] == "moved":
        os._exit(9)
    plain(*args)

def store(api, conn, user, item_id, file, name, item, plain=vault.store, **rest):
    kept = plain(api, conn, user, item_id, file, name, item, **rest)
    if item["title"] == "kept":
        stay()
    return kept

server.audit_live_request = audit_live_request
arrivals.Follower._blocks = blocks
vault._add, vault.store = add, store
server.FOLLOWER.start()
time.sleep(20)
os._exit(1)
"""


def pdf(text):
    return b"%PDF-1.4 made-up " + text.encode()


def epub(text):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", "<container/>")
        archive.writestr("text.xhtml", f"<p>{text}</p>")
    return data.getvalue()


class Answers(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def handle(self):
        with contextlib.suppress(ConnectionError):
            super().handle()

    def answer(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def pass_on(self):
        jobs = self.server.jobs
        address = urllib.parse.urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw) if raw else {}
        query = dict(urllib.parse.parse_qsl(address.query, keep_blank_values=True))
        jobs.calls.append((self.command, address.path, query))
        jobs.answering.wait(20)
        netloc = f"127.0.0.1:{jobs.port}"
        if self.headers.get("Host") != netloc or self.headers.get("Origin") != f"http://{netloc}":
            self.answer(403, {"error": "Cross-origin requests are not allowed"})
            return
        if not address.path.startswith("/api/jobs"):
            self.answer(200, {})
            return
        client = body.get("client") or query.get("client") or self.headers.get("X-Swarmholler-Client") or ""
        name = address.path.removeprefix("/api/jobs").strip("/")
        if name.endswith("/file"):
            self.send_file(jobs, name.removesuffix("/file"))
            return
        status, answer = jobs.answer_to(self.command, name, client, body, query)
        if jobs.lose:
            jobs.lose -= 1
            self.close_connection = True
            return
        self.answer(status, answer)

    do_GET = do_POST = do_DELETE = pass_on

    def send_file(self, jobs, job_id):
        job = jobs.made.get(job_id)
        if job is None or job["file"] is None:
            self.answer(410, {"error": "The file is no longer in downloads"})
            return
        jobs.files_asked.release()
        jobs.sending.wait(20)
        data = job["file"]
        sent = data[:len(data) // 2] if jobs.cut else data
        jobs.cut = max(0, jobs.cut - 1)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(sent)
        self.close_connection = len(sent) < len(data)


class MadeUpJobs:
    def __init__(self):
        self.port = 0
        self.reset()
        self.listen()

    def reset(self):
        self.lock = threading.RLock()
        self.made, self.files, self.refusals = {}, {}, []
        self.posts, self.calls = [], []
        self.downloads = self.lose = self.cut = 0
        self.most_active = 1000
        self.answering, self.sending = threading.Event(), threading.Event()
        self.answering.set()
        self.sending.set()
        self.files_asked = threading.Semaphore(0)

    def listen(self):
        for port in [self.port] if self.port else random.sample(range(21000, 22000), 50):
            with contextlib.suppress(OSError):
                self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Answers)
                break
        self.httpd.daemon_threads = True
        self.httpd.jobs = self
        self.port = port
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def go_away(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def has(self, result, data, name="made-up.pdf", held=False, error=None):
        self.files[self.key(result)] = {"data": data, "name": name, "held": held, "error": error}

    def key(self, asked):
        return ":".join(str(asked[field]) for field in ("mode", "doi", "md5", "id") if asked.get(field))

    def let_go(self, *results):
        for result in results:
            self.files[self.key(result)]["held"] = False

    def jobs_for(self, result):
        return [job for job in self.made.values() if job["key"] == self.key(result)]

    def restart(self):
        with self.lock:
            for job in self.made.values():
                if job["status"] in ACTIVE:
                    job.update(status="failed", error=UNCERTAIN if job["mode"] == "zlive" else LOST_MIDWAY)

    def lose_files(self):
        with self.lock:
            for job in self.made.values():
                job.update(file=None, status="expired")

    def advance(self, job):
        plan = self.files.get(job["key"], {"error": "No unique local mapping for this edition"})
        if job["status"] not in ACTIVE or plan.get("held"):
            return
        if plan["error"]:
            job.update(status="failed", error=plan["error"])
        else:
            job.update(status="ready", progress=100, file=plan["data"], filename=plan["name"])

    def seen(self, job):
        shown = {name: value for name, value in job.items() if name not in ("key", "clients", "file")}
        return {**shown, "available": job["file"] is not None, "file_url": f"/api/jobs/{job['id']}/file" if job["file"] is not None else None}

    def answer_to(self, method, name, client, body, query):
        with self.lock:
            if method == "POST":
                return self.take(client, body)
            if not name and method == "GET":
                own = [job for job in self.made.values() if client in job["clients"]]
                return 200, {"jobs": [self.seen(job) for job in own[::-1]][:int(query.get("limit", 25))], "cursor": 1.0}
            if not name:
                named = query["ids"].split(",") if query.get("ids") else list(self.made)
                gone = [self.made.pop(job_id) for job_id in named if job_id in self.made and self.made[job_id]["status"] not in ACTIVE]
                return 200, {"cleared": len(gone), "remaining": len(self.made), "files_removed": len(gone)}
            job = self.made.get(name)
            if job is None:
                return 404, {"error": "Download job not found"}
            if method == "DELETE" and client not in job["clients"]:
                return 403, {"error": "This job belongs to another client"}
            if method == "DELETE" and job["status"] in ACTIVE:
                job.update(status="failed", error="Cancelled")
            self.advance(job)
            return 200, {"job": self.seen(job)}

    def take(self, client, body):
        self.posts.append(body)
        if self.refusals:
            return self.refusals.pop(0)
        costs, key = body["mode"] == "zlive", self.key(body)
        for job in self.made.values():
            if job["key"] == key and (job["status"] in ACTIVE or job["file"] is not None):
                reused = costs and job["file"] is not None
                if not reused:
                    job["clients"].add(client)
                return 202, {"job": self.seen(job), "reused": reused}
        if sum(client in job["clients"] and job["status"] in ACTIVE for job in self.made.values()) >= self.most_active:
            return 429, {"error": "This device already has the maximum number of active jobs."}
        self.downloads += costs
        title = " — ".join(filter(None, (body.get("title"), ", ".join((body.get("authors") or "").split("; ")[:2]))))
        job = {
            "id": uuid.uuid4().hex, "key": key, "result": key, "clients": {client}, "mode": body["mode"], "title": title, "status": "queued",
            "progress": 0, "error": None, "file": None, "filename": None, "created_at": time.time(),
        }
        self.made[job["id"]] = job
        return 202, {"job": self.seen(job), "reused": False}


class VaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="babel-vault-test-"))
        cls.room = cls.tmp / "reading-room"
        cls.room.mkdir()
        cls.env = patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.tmp / "data"), "BABEL_READING_ROOM_ROOT": str(cls.room)})
        cls.env.start()
        spec = importlib.util.spec_from_file_location("babel_server_vault_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.mod
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.arrivals, cls.vault = cls.mod.arrivals, cls.mod.vault
        cls.quick = patch.multiple(cls.arrivals, **QUICK)
        cls.quick.start()
        cls.jobs = MadeUpJobs()
        cls.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{cls.jobs.port}"
        cls.conn = sqlite3.connect(cls.mod.DB_PATH, timeout=10)
        cls.conn.row_factory = sqlite3.Row
        cls.conn.execute("PRAGMA foreign_keys=ON")
        cls.tokens = {}
        for uid, name, role in ((ADMIN, "admin_synth", "admin"), (MEMBER, "member_synth", "member"), (OTHER, "other_synth", "member")):
            cls.conn.execute(
                "INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'fake-secret',?,'active')",
                (uid, name, f"{name}@example.invalid", name, role),
            )
            cls.tokens[uid] = cls.mod.make_session(cls.conn, uid)
        cls.conn.execute("INSERT INTO user_live_limits(user_id,daily_limit) VALUES(?,7)", (MEMBER,))
        cls.conn.commit()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        cls.httpd.daemon_threads = True
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.jobs.go_away()
        cls.mod.library_feed().close()
        cls.quick.stop()
        cls.env.stop()
        sys.modules.pop("babel_server_vault_test", None)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.jobs.reset()
        self.start_follower()

    def tearDown(self):
        self.mod.FOLLOWER.stop()
        try:
            self.assert_tidy()
        finally:
            for table in ("items", "arrivals", "member_jobs", "audit_log", "settings"):
                self.conn.execute(f"DELETE FROM {table}")
            self.conn.commit()
            for folder in self.mod.UPLOADS.iterdir():
                shutil.rmtree(folder, ignore_errors=True)

    def start_follower(self):
        self.mod.FOLLOWER = self.arrivals.Follower(self.mod.HERE)
        self.mod.FOLLOWER.start()

    def assert_tidy(self):
        stored = {row["storage_key"] for row in self.rows("SELECT storage_key FROM item_files WHERE storage_key LIKE 'uploads/%'")}
        there = {path.relative_to(self.mod.VAULT).as_posix() for path in self.mod.UPLOADS.rglob("*") if path.is_file()}
        self.assertEqual(there, stored)
        self.assertEqual({path.name for path in self.mod.UPLOADS.iterdir()}, {key.split("/")[1] for key in stored})
        self.assertEqual(self.rows("SELECT id FROM items WHERE id NOT IN (SELECT item_id FROM item_files)"), [])

    def rows(self, sql, *values):
        return self.conn.execute(sql, values).fetchall()

    def change(self, sql, *values):
        self.conn.execute(sql, values)
        self.conn.commit()

    def setting(self, name, value):
        self.change("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", name, json.dumps(value))

    def raw(self, method, path, uid=MEMBER, body=None, seconds=20):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=seconds)
        headers = {"Cookie": f"babel_session={self.tokens[uid]}; babel_csrf={TOKEN}", "X-CSRF-Token": TOKEN, "Connection": "close"}
        if isinstance(body, dict):
            headers["Content-Type"] = "application/json"
            body = json.dumps(body)
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    def req(self, method, path, uid=MEMBER, body=None):
        status, data = self.raw(method, "/api/v2" + path, uid, body)
        return status, json.loads(data) if data else None

    def ask(self, result, uid=MEMBER, **details):
        status, answer = self.req("POST", "/arrivals", uid, {"result": result, "details": {"title": "Made-up book", **details}})
        self.assertEqual((status, answer["ok"]), (200, True), answer)
        return answer["arrival"]

    def again(self, uid=MEMBER, **named):
        status, answer = self.req("POST", "/arrivals", uid, named)
        self.assertEqual(status, 200, answer)
        return answer["arrival"]

    def download(self, result, uid=MEMBER, **body):
        status, data = self.raw("POST", "/api/jobs", uid, {**result, "title": "Made-up book", "client": "someone-else", **body})
        self.assertEqual(status, 202, data)
        return json.loads(data)["job"]["id"]

    def downloads(self, uid=MEMBER, query=""):
        return [job["id"] for job in json.loads(self.raw("GET", f"/api/jobs{query}", uid)[1])["jobs"]]

    def state(self, uid=MEMBER):
        return self.req("GET", "/client-state", uid)[1]["state"]

    def section(self, uid=MEMBER):
        return self.state(uid)["arrivals"]

    def row(self, arrival_id):
        return self.conn.execute("SELECT * FROM arrivals WHERE id=?", (arrival_id,)).fetchone()

    def item(self, item_id):
        return self.conn.execute("SELECT i.*, f.sha256, f.storage_key, f.size_bytes, f.page_count, f.original_filename, f.extension FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.id=?", (item_id,)).fetchone()

    def wait(self, reached, seconds=20):
        deadline = time.monotonic() + seconds
        while not (value := reached()):
            self.assertLess(time.monotonic(), deadline, "It did not happen in time")
            time.sleep(0.005)
        return value

    def end(self, arrival):
        row = self.wait(lambda: (row := self.row(arrival["id"])) is None or row["state"] != "coming" and row)
        return row["state"], row["error"]

    def arrived(self, arrival):
        self.assertEqual(self.end(arrival), ("ready", None))
        return self.item(self.row(arrival["id"])["item_id"])

    def job_of(self, arrival):
        return self.wait(lambda: self.row(arrival["id"])["job_id"])

    def path_of(self, item):
        return self.mod.resolve_storage_path(item["storage_key"])

    def make_item(self, owner=OTHER, visibility="public", data=None, room=False, **fields):
        item_id = str(uuid.uuid4())
        data = data or pdf(item_id)
        key = f"reading-room/{item_id}.pdf" if room else f"uploads/{item_id}/original.pdf"
        path = self.mod.resolve_storage_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        values = {"id": item_id, "owner_id": owner, "kind": "book", "title": "Made-up public book", "visibility": visibility, "metadata_state": "ready", **fields}
        self.vault.put(self.conn, "items", values)
        self.vault.put(self.conn, "item_files", {
            "id": str(uuid.uuid4()), "item_id": item_id, "storage_key": key, "original_filename": "public.pdf", "extension": "pdf",
            "mime_type": "application/pdf", "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "page_count": 12,
        })
        self.conn.commit()
        return item_id

    def zlive(self, data=None, name="made-up.pdf", **plan):
        result = {"mode": "zlive", "id": f"{random.randrange(10**9)}:{uuid.uuid4().hex[:8]}"}
        self.jobs.has(result, data or pdf(result["id"]), name, **plan)
        return result

    def file(self, data=None, name="made-up.pdf", **plan):
        result = {"mode": "file", "md5": uuid.uuid4().hex, "id": f"made-up:{uuid.uuid4().hex}"}
        self.jobs.has(result, data or pdf(result["md5"]), name, **plan)
        return result

    def test_a_found_book_comes_into_the_vault_as_a_private_item(self):
        data = epub("whole")
        result = self.zlive(data, "0123.epub", held=True)
        details = {"authors": ["A. Writer", "B. Writer"], "year": "2019", "publisher": "Made-up Press", "isbn": "0-306-40615-2, 978-0-306-40615-7", "language": "en", "doi": "10.1000/Made.Up", "size": 5000}
        arrival = self.ask(result, title="A Made-up Book", **details)
        self.assertEqual((arrival["found"], arrival["state"], arrival["kind"], arrival["title"], arrival["authors"]), (f"zlive:{result['id']}", "coming", "book", "A Made-up Book", ["A. Writer", "B. Writer"]))
        self.assertEqual((arrival["share"], arrival["error"], arrival["itemId"]), (None, None, None))
        self.job_of(arrival)
        self.jobs.let_go(result)
        item = self.arrived(arrival)
        self.assertEqual(item["id"], arrival["id"])
        self.assertEqual((item["owner_id"], item["visibility"], item["published_at"], item["metadata_state"]), (MEMBER, "private", None, "queued"))
        self.assertEqual((item["title"], json.loads(item["authors"]), item["year"], item["publisher"]), ("A Made-up Book", ["A. Writer", "B. Writer"], 2019, "Made-up Press"))
        self.assertEqual((item["isbn"], item["language"], item["doi"], item["original_filename"]), ("9780306406157", "en", "10.1000/made.up", "A. Writer - A Made-up Book.epub"))
        self.assertEqual(self.path_of(item).read_bytes(), data)
        self.assertEqual(len(self.rows("SELECT 1 FROM enrichment_jobs WHERE item_id=? AND status='queued'", item["id"])), 1)
        asked = self.jobs.posts
        self.assertEqual([(body["id"], body["confirm"], body["client_limit"], body["client"]) for body in asked], [(result["id"], True, 7, self.mod.legacy_client_id({"id": MEMBER}))])
        shown = next(shown for shown in self.state()["items"] if shown["id"] == item["id"])
        self.assertEqual((shown["coverHue"], shown["extra"]["hue"]), (arrival["coverHue"], arrival["coverHue"]))
        log = [(row["action"], row["actor_user_id"], json.loads(row["detail_json"]).get("by")) for row in self.rows("SELECT * FROM audit_log ORDER BY id")]
        self.assertEqual(log, [("live.fetch.request", MEMBER, None), ("live.fetch.ready", MEMBER, None), ("item.upload", MEMBER, "arrival")])

    def test_each_kind_of_result_has_its_name_and_its_request(self):
        md5 = uuid.uuid4().hex
        results = {
            f"md5:{md5}": {"mode": "file", "md5": md5.upper(), "id": "made-up:7"},
            "doi:10.1000/one": {"mode": "open", "doi": "https://doi.org/10.1000/ONE"},
            f"md5:{md5[::-1]}": {"mode": "scimag", "doi": "doi:10.1000/Two", "md5": md5[::-1]},
        }
        sent = [{"mode": "file", "md5": md5, "id": "made-up:7"}, {"mode": "open", "doi": "10.1000/one"}, {"mode": "scimag", "doi": "10.1000/two", "md5": md5[::-1]}]
        for name, asked in zip(results, sent):
            self.jobs.has(asked, pdf(name))
        arrivals = [self.ask(result, authors=["A. Writer"]) for result in results.values()]
        self.assertEqual([arrival["found"] for arrival in arrivals], list(results))
        self.assertEqual([self.arrived(arrival)["kind"] for arrival in arrivals], ["book", "journal", "journal"])
        self.assertEqual(self.arrived(arrivals[1])["doi"], "10.1000/one")
        for asked in sent:
            body = next(body for body in self.jobs.posts if body["mode"] == asked["mode"])
            self.assertEqual({**asked, "title": "Made-up book", "authors": "A. Writer", "client": self.mod.legacy_client_id({"id": MEMBER})}, body)

    def test_a_result_that_is_not_known_is_refused_and_bad_details_are_left_out(self):
        for result in (None, {}, {"mode": "cd", "id": "1"}, {"mode": "zlive", "id": "../x"}, {"mode": "file", "md5": "x", "id": "1"}, {"mode": "file", "md5": "a" * 32}, {"mode": "open", "doi": "none"}, {"mode": "scimag", "md5": "a" * 32, "doi": ""}):
            with self.subTest(result=result):
                self.assertEqual(self.req("POST", "/arrivals", body={"result": result})[0], 400)
        self.assertEqual(self.section(), [])
        bad = {"title": " two\n lines\x00 ", "authors": ["", 5, None, "x" * 400], "year": 99, "isbn": "9780306406158", "language": "English", "doi": "none", "size": -1, "publisher": ["x"], "kind": "film"}
        self.assertEqual(self.arrivals.details_of(bad, {"mode": "zlive"}), {"title": "two lines", "authors": ["5", "x" * 300], "kind": "book"})
        self.assertEqual(self.arrivals.details_of("nothing", {"mode": "open", "doi": "10.1000/one"}), {"doi": "10.1000/one", "kind": "journal"})
        self.assertEqual(self.arrivals.details_of({"size": 12.7, "year": 2020.0, "isbn": "080442957x"}, {"mode": "file"}), {"size": 12, "year": 2020, "isbn": "080442957X", "kind": "book"})
        self.assertEqual(self.arrivals.ZLIVE_ID.pattern, __import__("zlib_live").BOOK_ID_PATTERN.strip("^$"))

    def test_two_clicks_at_the_same_moment_make_one_book(self):
        result = self.zlive()
        with ThreadPoolExecutor(8) as clicks:
            arrivals = list(clicks.map(lambda _: self.ask(result), range(8)))
        self.assertEqual(len({arrival["id"] for arrival in arrivals}), 1)
        item = self.arrived(arrivals[0])
        self.assertEqual((self.ask(result)["state"], self.ask(result)["itemId"]), ("ready", item["id"]))
        self.assertEqual((len(self.rows("SELECT 1 FROM items")), len(self.jobs.posts), self.jobs.downloads), (1, 1, 1))

    def test_the_book_also_arrives_after_a_restart_in_the_middle(self):
        running, waiting = self.zlive(held=True), self.file(held=True)
        arrivals = [self.ask(running), self.ask(waiting)]
        self.wait(lambda: len(self.jobs.made) == 2 and all(self.row(arrival["id"])["job_id"] for arrival in arrivals))
        self.mod.FOLLOWER.stop()
        asked_while_stopped = self.ask(self.zlive())
        self.jobs.let_go(running, waiting)
        self.assertEqual([self.row(arrival["id"])["state"] for arrival in arrivals], ["coming", "coming"])
        self.start_follower()
        for arrival in (*arrivals, asked_while_stopped):
            self.assertEqual(self.arrived(arrival)["id"], arrival["id"])
        self.assertEqual((len(self.jobs.posts), self.jobs.downloads), (3, 2))

    def test_a_killed_server_leaves_nothing_half_done(self):
        self.mod.FOLLOWER.stop()
        points = ("asked", "half", "kept", "moved")
        results = [self.zlive(pdf(point)) for point in points]
        arrivals = [self.ask(result, title=point) for result, point in zip(results, points)]
        ended = subprocess.run([sys.executable, "-B", "-c", KILLED, str(ROOT), self.mod.LEGACY_ORIGIN, json.dumps(QUICK)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ended.returncode, 9, ended.stderr)
        self.assertEqual([self.row(arrival["id"])["state"] for arrival in arrivals], ["coming", "coming", "ready", "coming"])
        self.assertEqual(sorted(len(list(folder.iterdir())) for folder in self.mod.UPLOADS.iterdir()), [2, 2, 2])
        with patch.object(self.arrivals, "STARTED", time.time() + 1):
            self.start_follower()
            for arrival, point in zip(arrivals, points):
                self.assertEqual(self.path_of(self.arrived(arrival)).read_bytes(), pdf(point))
        self.assertEqual((len(self.rows("SELECT 1 FROM items")), self.jobs.downloads), (4, 4))

    def test_the_sweep_leaves_alone_what_it_does_not_know(self):
        self.mod.FOLLOWER.stop()
        kept = self.make_item(MEMBER)
        lost, running, foreign, empty = (self.mod.UPLOADS / name for name in ("lost", "running", "foreign", "empty"))
        for folder, names in ((lost, (".incoming-1", "original.pdf")), (running, (".incoming-1", ".incoming-2")), (foreign, ("original.pdf",)), (empty, ()), (self.mod.UPLOADS / kept, (".incoming-1",))):
            folder.mkdir(exist_ok=True)
            for name in names:
                (folder / name).write_bytes(b"x")
                os.utime(folder / name, (1, 1))
            os.utime(folder, (1, 1))
        os.utime(running / ".incoming-1")
        with contextlib.closing(self.mod.db()) as conn:
            self.vault.sweep(self.mod.HERE, conn, time.time() - 60)
        left = {path.relative_to(self.mod.UPLOADS).as_posix() for path in self.mod.UPLOADS.rglob("*") if path.is_file()}
        self.assertEqual(left, {"running/.incoming-1", "running/.incoming-2", "foreign/original.pdf", f"{kept}/original.pdf"})
        self.assertFalse(lost.exists() or empty.exists())
        shutil.rmtree(running)
        shutil.rmtree(foreign)

    def test_a_download_that_broke_off_is_asked_for_again_but_not_if_it_costs(self):
        free, costly = self.file(held=True), self.zlive(held=True)
        arrivals = [self.ask(free), self.ask(costly)]
        self.job_of(arrivals[1])
        for tries in range(1, 5):
            self.wait(lambda: len(self.jobs.jobs_for(free)) == tries and self.row(arrivals[0]["id"])["job_id"] == self.jobs.jobs_for(free)[-1]["id"])
            self.jobs.restart()
        self.assertEqual([self.end(arrival) for arrival in arrivals], [("failed", "interrupted")] * 2)
        self.assertEqual((len(self.jobs.jobs_for(free)), len(self.jobs.jobs_for(costly))), (4, 1))
        self.jobs.let_go(free, costly)
        for arrival in arrivals:
            self.assertEqual(self.again(arrival=arrival["id"])["state"], "coming")
            self.assertEqual(self.arrived(arrival)["id"], arrival["id"])
        self.assertEqual(self.jobs.downloads, 2)

    def test_a_file_that_is_gone_is_fetched_again_but_not_if_it_costs(self):
        for result, ending, jobs in ((self.file(), ("ready", None), 2), (self.zlive(), ("failed", "interrupted"), 1)):
            with self.subTest(mode=result["mode"]):
                job_id = self.download(result)
                self.jobs.advance(self.jobs.made[job_id])
                self.jobs.lose_files()
                self.assertEqual(self.end(self.again(job=job_id)), ending)
                self.assertEqual(len(self.jobs.jobs_for(result)), jobs)

    def test_a_lost_answer_does_not_use_a_second_download_of_the_day(self):
        result = self.zlive(held=True)
        arrival = self.ask(result)
        self.job_of(arrival)
        self.jobs.restart()
        self.assertEqual(self.end(arrival), ("failed", "interrupted"))
        self.jobs.lose = 1
        self.again(arrival=arrival["id"])
        self.wait(lambda: len(self.jobs.made) == 2 and not self.jobs.lose)
        self.jobs.let_go(result)
        self.arrived(arrival)
        self.assertEqual(self.jobs.downloads, 2)

    def test_a_lost_answer_on_the_last_download_of_the_day_is_waited_for(self):
        result = self.zlive(held=True)
        self.jobs.lose = 1
        arrival = self.ask(result)
        self.wait(lambda: self.jobs.jobs_for(result) and not self.jobs.lose)
        self.jobs.refusals = [(429, {"error": {"code": "client_cap", "message": "Made up"}})]
        self.job_of(arrival)
        self.jobs.let_go(result)
        self.arrived(arrival)
        self.assertEqual((self.jobs.downloads, len(self.jobs.posts), len(self.jobs.refusals)), (1, 1, 1))
        self.assertEqual(len(self.rows("SELECT * FROM audit_log WHERE action='live.fetch.request'")), 1)

    def test_a_job_that_ended_unheard_ends_only_its_own_arrival(self):
        for downloads, ending in ((2, self.jobs.restart), (4, self.jobs.lose_files)):
            with self.subTest(ending=ending.__name__):
                self.mod.FOLLOWER.stop()
                waiting, lost = self.zlive(), self.zlive()
                arrivals = [self.ask(waiting, title="Another book"), self.ask(lost, authors=["A. Writer"])]
                self.change("UPDATE arrivals SET sent_at=?, spent=1 WHERE state='coming'", time.time())
                self.jobs.take(self.mod.legacy_client_id({"id": MEMBER}), {**lost, "title": "Made-up  book", "authors": "A. Writer"})
                ending()
                with patch.object(self.arrivals, "AT_THE_SERVICE", 1):
                    self.start_follower()
                    self.assertEqual([self.end(arrival) for arrival in arrivals], [("ready", None), ("failed", "interrupted")])
                self.assertEqual(self.jobs.downloads, downloads)
        self.assertEqual({row["target_id"] for row in self.rows("SELECT target_id FROM audit_log WHERE action='live.fetch.request'")}, set(self.jobs.made))

    def test_a_job_that_ended_unheard_is_known_by_its_result_and_not_by_its_title(self):
        self.mod.FOLLOWER.stop()
        result = self.zlive()
        arrival = self.ask(result, title="The Contract Book")
        self.change("UPDATE arrivals SET sent_at=?, spent=1 WHERE state='coming'", time.time())
        self.jobs.take(self.mod.legacy_client_id({"id": MEMBER}), {**result, "title": "The <i>Contract</i> Book"})
        self.jobs.restart()
        self.start_follower()
        self.assertEqual((self.end(arrival), self.jobs.downloads), (("failed", "interrupted"), 1))

    def test_a_service_that_is_away_is_waited_for(self):
        self.jobs.go_away()
        try:
            with patch.multiple(self.arrivals, CALL_SECONDS=0.1, ASK_SECONDS=0.1):
                arrivals = [self.ask(self.zlive()), self.ask(self.file())]
                time.sleep(0.4)
            self.assertEqual({row["state"] for row in self.rows("SELECT state FROM arrivals")}, {"coming"})
        finally:
            self.jobs.listen()
        for arrival in arrivals:
            self.assertEqual(self.arrived(arrival)["id"], arrival["id"])
        self.assertEqual(self.jobs.downloads, 1)

    def test_a_service_that_stays_away_ends_the_wait_with_an_error(self):
        self.jobs.go_away()
        try:
            with patch.multiple(self.arrivals, SILENCE_SECONDS=0.4, CALL_SECONDS=0.1, ASK_SECONDS=0.1):
                arrival = self.ask(self.file())
                self.assertEqual(self.end(arrival), ("failed", "unavailable"))
        finally:
            self.jobs.listen()
        self.again(arrival=arrival["id"])
        self.arrived(arrival)

    def test_a_question_that_never_gets_an_answer_ends_its_arrival_although_the_service_answers_others(self):
        plain = MadeUpJobs.answer_to

        def tells_nothing(jobs, method, name, *asked):
            return (200, {}) if name and method == "GET" else plain(jobs, method, name, *asked)

        for silent in (patch.object(MadeUpJobs, "take", side_effect=ConnectionError), patch.object(MadeUpJobs, "answer_to", tells_nothing), patch.object(Answers, "send_file", side_effect=ConnectionError)):
            with self.subTest(silent=silent.attribute), patch.object(self.arrivals, "SILENCE_SECONDS", 0.4), silent:
                self.assertEqual(self.end(self.ask(self.zlive())), ("failed", "unavailable"))

    def test_a_service_that_hangs_holds_up_nobody(self):
        source = self.make_item(OTHER)
        self.change("INSERT INTO arrivals(id,user_id,found,result,details,state,item_id,created_at) VALUES('x',?,'zlive:1:abcd','{}','{\"kind\":\"book\"}','ready',?,'2026-01-01')", OTHER, source)
        self.jobs.answering.clear()
        slow = [self.ask(self.file()) for _ in range(6)]
        self.wait(lambda: len(self.jobs.calls) == self.arrivals.AT_THE_SERVICE)
        item = self.arrived(self.ask({"mode": "zlive", "id": "1:abcd"}))
        self.assertEqual(item["sha256"], self.item(source)["sha256"])
        self.assertEqual((len(self.section()), self.jobs.posts), (7, []))
        self.jobs.answering.set()
        for arrival in slow:
            self.arrived(arrival)

    def test_nothing_is_locked_while_a_file_is_on_its_way(self):
        self.jobs.sending.clear()
        arrival = self.ask(self.file())
        self.assertTrue(self.jobs.files_asked.acquire(timeout=20))
        with contextlib.closing(sqlite3.connect(self.mod.DB_PATH, timeout=0)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()
        self.assertEqual(self.row(arrival["id"])["state"], "coming")
        self.jobs.sending.set()
        self.arrived(arrival)

    def test_a_full_queue_is_waited_for(self):
        self.jobs.most_active = 2
        results = [self.file(held=True) for _ in range(6)]
        arrivals = [self.ask(result) for result in results]
        self.wait(lambda: len(self.jobs.made) == 2 and len(self.jobs.posts) > 4)
        self.assertEqual({row["state"] for row in self.rows("SELECT state FROM arrivals")}, {"coming"})
        self.jobs.let_go(*results)
        for arrival in arrivals:
            self.arrived(arrival)
        self.assertEqual(len(self.jobs.made), 6)

    def test_many_books_on_their_way_leave_a_place_for_the_own_downloads(self):
        self.jobs.most_active, most = 10, self.arrivals.JOBS_AT_ONCE
        files, live = ([make(held=True) for _ in range(5)] for make in (self.file, self.zlive))
        self.jobs.answering.clear()
        with patch.object(self.arrivals, "AT_THE_SERVICE", 4):
            arrivals = [self.ask(result) for result in files]
            self.wait(lambda: len(self.jobs.calls) == most)
            time.sleep(0.1)
            self.assertEqual(len(self.jobs.calls), most)
            self.jobs.answering.set()
            arrivals += [self.ask(result) for result in live]
            self.wait(lambda: len(self.jobs.made) == 2 * most)
            asked = len(self.jobs.calls)
            self.wait(lambda: len(self.jobs.calls) > asked + 20)
        self.assertEqual(len(self.jobs.posts), 2 * most)
        self.download(self.file())
        self.jobs.let_go(*files, *live)
        for arrival in arrivals:
            self.arrived(arrival)

    def test_waiting_writes_nothing_into_the_database(self):
        self.jobs.most_active = 1
        results = [self.zlive(held=True) for _ in range(3)]
        arrivals = [self.ask(result) for result in results]
        self.wait(lambda: len({body["id"] for body in self.jobs.posts}) == 3 and any(self.row(arrival["id"])["job_id"] for arrival in arrivals))
        version, asked = self.rows("PRAGMA data_version")[0][0], len(self.jobs.posts)
        self.wait(lambda: len(self.jobs.posts) > asked + 3)
        self.assertEqual(self.rows("PRAGMA data_version")[0][0], version)
        self.jobs.let_go(*results)
        for arrival in arrivals:
            self.arrived(arrival)
        self.assertEqual(self.jobs.downloads, 3)

    def test_each_refusal_shows_its_error_and_can_be_tried_again(self):
        live = [(429, "quota_exhausted", "no_downloads_left"), (429, "client_cap", "no_downloads_left"), (403, "disabled", "off"), (400, "unknown_book", "not_found"), (400, "invalid_id", "not_found"), (503, "network", "unavailable"), (503, "signed_out", "unavailable")]
        for status, code, error in live:
            with self.subTest(code=code):
                self.jobs.refusals = [(status, {"error": {"code": code, "message": "Made up"}})]
                result = self.zlive()
                arrival = self.ask(result)
                self.assertEqual(self.end(arrival), ("failed", error))
                self.assertEqual([(shown["state"], shown["error"], shown["itemId"]) for shown in self.section() if shown["id"] == arrival["id"]], [("failed", error, None)])
                self.assertEqual(self.rows("SELECT 1 FROM items WHERE id=?", arrival["id"]), [])
                retried = self.ask(result, title="") if status == 429 else self.again(arrival=arrival["id"])
                self.assertEqual((retried["id"], retried["state"], retried["error"], retried["title"]), (arrival["id"], "coming", None, "Made-up book"))
                self.arrived(arrival)
        self.jobs.refusals = [(409, {"error": {"code": "busy", "message": "Made up"}}), (429, {"error": "The download queue is full."}), (500, {"error": "Made up"})]
        self.arrived(self.ask(self.zlive()))

    def test_each_failure_of_a_job_shows_its_error_and_can_be_tried_again(self):
        failures = (
            ("No seeds answered before the stall window elapsed. Try again later.", "not_found"), ("Catalog MD5 mismatch. Download discarded.", "unreadable"),
            ("Could not reach the download server over SSH. Nothing was downloaded. ", "unavailable"), ("Something nobody expected", "unavailable"),
        )
        for text, error in failures:
            with self.subTest(text=text):
                result = self.file(error=text)
                arrival = self.ask(result)
                self.assertEqual(self.end(arrival), ("failed", error))
                self.jobs.files[self.jobs.key(result)]["error"] = None
                self.again(arrival=arrival["id"])
                self.arrived(arrival)
                self.assertEqual(len(self.jobs.jobs_for(result)), 2)

    def test_the_live_source_that_is_busy_is_asked_again_without_a_cost_to_the_tries(self):
        result = self.zlive(error="A live download is already in progress.")
        arrival = self.ask(result)
        self.wait(lambda: len(self.jobs.jobs_for(result)) > self.arrivals.MOST_TRIES + 1)
        self.jobs.files[self.jobs.key(result)]["error"] = None
        self.arrived(arrival)

    def test_every_message_of_the_download_code_has_its_error(self):
        import zlib_live

        def verdict(text):
            return next((verdict for pattern, verdict in self.arrivals.VERDICTS if pattern.search(text)), "unavailable")

        live = {
            "disabled": "off", "quota_exhausted": "no_downloads_left", "client_cap": "no_downloads_left", "busy": "busy", "ambiguous": "interrupted", "cancelled": "interrupted",
            "invalid_id": "not_found", "unknown_book": "not_found", "verification_failed": "unreadable",
        }
        for code in ("network", "upstream", "signed_out", "not_installed", "timeout", "bad_output", "rate_limited", "circuit_open", "download_failed", "nothing_known", *live):
            with self.subTest(code=code):
                self.assertEqual(verdict(zlib_live.member_message(code)), live.get(code, "unavailable"))
        others = {
            "Cancelled": "broken", LOST_MIDWAY: "broken", UNCERTAIN: "interrupted", "Transfer or conversion timed out. Try again later.": "unavailable",
            "Torrent timed out waiting for seeds. Try again later; large files get more time automatically.": "not_found", "No unique local mapping for this edition": "not_found",
            "No open PDF location in OpenAlex for 10.1000/one": "not_found", "The local copy no longer matches its catalog MD5. Remove that file from downloads and request it again.": "unreadable",
            "Extracted PDF hash mismatch": "unreadable", "Calibre did not produce an EPUB": "unreadable", "Converted EPUB could not be read": "unreadable", "Calibre ebook-convert is required to convert MOBI to EPUB": "unavailable",
            "No remote download tunnel host configured": "unavailable", "Insufficient disk space for PDF": "unavailable",
        }
        for text, error in others.items():
            with self.subTest(text=text):
                self.assertEqual(verdict(text), error)

    def test_a_file_that_does_not_fit_is_refused_before_a_download_is_used(self):
        self.setting("upload_max_bytes", 1000)
        self.setting("user_quota_bytes", 1500)
        big, first, second = (self.zlive(held=True) for _ in range(3))
        refused = self.ask(big, size=1001)
        self.assertEqual((refused["state"], refused["error"]), ("failed", "too_large"))
        self.assertEqual(self.ask(first, size=900)["state"], "coming")
        late = self.ask(second, size=700)
        self.assertEqual((late["state"], late["error"]), ("failed", "no_space"))
        self.setting("user_quota_bytes", 5000)
        self.assertEqual(self.again(arrival=late["id"])["state"], "coming")
        self.wait(lambda: self.jobs.downloads == 2)
        self.assertEqual(self.jobs.jobs_for(big), [])
        self.jobs.let_go(first, second)
        self.arrived(late)

    def test_a_file_that_turns_out_too_large_or_unreadable_leaves_nothing(self):
        self.setting("upload_max_bytes", 200)
        for data, name, error in ((pdf("x" * 300), "made-up.pdf", "too_large"), (b"<html>Not a book</html>", "made-up.pdf", "unreadable"), (pdf("x"), "made-up.cbz", "unreadable")):
            with self.subTest(error=error, name=name):
                result = self.zlive(data, name)
                arrival = self.ask(result)
                self.assertEqual(self.end(arrival), ("failed", error))
                self.setting("upload_max_bytes", 5000)
                self.jobs.jobs_for(result)[0].update(file=pdf(name * 20), filename="made-up.pdf")
                self.again(arrival=arrival["id"])
                self.arrived(arrival)
                self.setting("upload_max_bytes", 200)
        self.assertEqual(self.jobs.downloads, 3)

    def test_a_transfer_that_is_cut_off_begins_again(self):
        self.jobs.cut = 2
        with self.assertLogs("arrivals", "WARNING") as logs:
            item = self.arrived(self.ask(self.zlive(pdf("x" * 1000))))
        self.assertEqual((item["size_bytes"], len(logs.records), self.jobs.downloads), (len(pdf("x" * 1000)), 2, 1))
        self.jobs.cut = 99
        with self.assertLogs("arrivals", "WARNING"):
            self.assertEqual(self.end(self.ask(self.zlive(pdf("y" * 1000)))), ("failed", "unavailable"))

    def test_the_space_also_holds_when_many_books_arrive_at_once(self):
        results = [self.file(pdf(str(number) * 100)) for number in range(4)]
        self.setting("user_quota_bytes", 2 * len(pdf("0" * 100)) + 50)
        self.jobs.sending.clear()
        with patch.multiple(self.arrivals, AT_THE_SERVICE=4, JOBS_AT_ONCE=4):
            arrivals = [self.ask(result) for result in results]
            for _ in arrivals:
                self.assertTrue(self.jobs.files_asked.acquire(timeout=20))
            self.jobs.sending.set()
            ends = sorted(str(self.end(arrival)[1]) for arrival in arrivals)
        self.assertEqual(ends, ["None", "None", "no_space", "no_space"])
        self.assertEqual(len(self.rows("SELECT 1 FROM items")), 2)

    def test_two_uploads_at_once_share_the_space(self):
        self.setting("user_quota_bytes", 250)
        together = threading.Barrier(2)
        plain = self.vault.write

        def write(path, blocks):
            file = plain(path, blocks)
            together.wait(20)
            return file

        with patch.object(self.vault, "write", write), ThreadPoolExecutor(2) as uploads:
            answers = list(uploads.map(lambda sign: self.req("POST", f"/items/upload?kind=book&filename={sign}.pdf", body=pdf(sign * 150)), "ab"))
        self.assertEqual(sorted(status for status, _ in answers), [201, 413])
        self.assertEqual(next(answer for status, answer in answers if status == 413), {"error": "quota", "ok": False})

    def test_only_a_hundred_books_can_be_on_their_way(self):
        self.mod.FOLLOWER.stop()
        with patch.object(self.arrivals, "MOST_COMING", 3):
            arrivals = [self.ask(self.file()) for _ in range(3)]
            self.assertEqual(self.req("POST", "/arrivals", body={"result": self.file()})[0], 429)
            self.assertEqual(self.req("DELETE", f"/arrivals/{arrivals[0]['id']}")[0], 200)
            self.assertEqual(self.ask(self.file())["state"], "coming")

    def test_the_same_file_in_the_vault_is_used(self):
        data = pdf("the same file")
        own = self.make_item(MEMBER, "private", data)
        self.make_item(OTHER, "private", data)
        arrival = self.ask(self.zlive(data))
        self.assertEqual(self.arrived(arrival)["id"], own)
        self.assertEqual(self.ask(self.zlive(data), OTHER)["state"], "coming")
        shown = self.section()[0]
        self.assertEqual((shown["id"], shown["state"], shown["itemId"]), (arrival["id"], "ready", own))
        self.assertEqual(len(self.rows("SELECT 1 FROM items WHERE owner_id=?", MEMBER)), 1)

    def test_a_book_in_the_own_trash_comes_back(self):
        result = self.zlive()
        arrival = self.ask(result)
        item = self.arrived(arrival)
        self.assertEqual(self.req("DELETE", f"/items/{item['id']}")[0], 200)
        self.assertEqual(self.section(), [])
        back = self.ask(result)
        self.assertEqual((back["state"], back["itemId"], self.item(item["id"])["deleted_at"]), ("ready", item["id"], None))
        self.assertEqual(self.jobs.downloads, 1)
        self.req("DELETE", f"/items/{item['id']}")
        other = self.ask(self.zlive(self.path_of(item).read_bytes()))
        self.assertEqual(self.arrived(other)["id"], item["id"])
        self.assertIsNone(self.item(item["id"])["deleted_at"])

    def test_a_book_that_an_admin_removed_does_not_come_back_but_can_be_added_anew(self):
        result = self.zlive()
        arrival = self.ask(result)
        item = self.arrived(arrival)
        self.assertEqual(self.req("DELETE", f"/items/{item['id']}", ADMIN)[0], 200)
        anew = self.ask(result)
        self.assertNotEqual(anew["id"], arrival["id"])
        self.assertEqual(self.arrived(anew)["id"], anew["id"])
        self.assertIsNotNone(self.item(item["id"])["deleted_at"])
        self.assertEqual(self.jobs.downloads, 1)

    def test_a_book_deleted_for_good_can_be_added_anew(self):
        result = self.file()
        first = self.ask(result)
        self.arrived(first)
        self.req("DELETE", f"/items/{first['id']}")
        self.assertEqual(self.req("DELETE", f"/items/{first['id']}?permanent=1")[0], 200)
        self.assertIsNone(self.row(first["id"]))
        self.arrived(self.ask(result))

    def test_dropping_an_arrival_stops_only_what_nobody_else_wants(self):
        alone, shared, fetched, downloaded = (make(held=True) for make in (self.file, self.file, self.file, self.zlive))
        arrivals = [self.ask(result) for result in (alone, shared, fetched, downloaded)]
        jobs = [self.job_of(arrival) for arrival in arrivals]
        others = self.ask(shared, OTHER)
        self.job_of(others)
        self.assertEqual([self.download(fetched, OTHER), self.download(downloaded)], jobs[2:])
        self.assertEqual(self.req("DELETE", f"/arrivals/{arrivals[0]['id']}", OTHER), (200, {"ok": True}))
        self.assertEqual(self.row(arrivals[0]["id"])["state"], "coming")
        for arrival in arrivals:
            self.assertEqual(self.req("DELETE", f"/arrivals/{arrival['id']}"), (200, {"ok": True}))
        self.assertEqual([(row["state"], row["jobId"]) for row in self.section()], [("offered", jobs[3])])
        self.wait(lambda: self.jobs.made[jobs[0]]["error"] == "Cancelled")
        self.wait(lambda: not self.mod.FOLLOWER._cancels)
        self.jobs.let_go(shared, fetched, downloaded)
        self.arrived(others)
        self.assertEqual([self.jobs.made[job]["error"] for job in jobs], ["Cancelled", None, None, None])
        self.assertEqual(self.rows("SELECT 1 FROM items WHERE owner_id=?", MEMBER), [])
        self.arrived(self.again(job=jobs[3]))
        self.assertEqual(self.jobs.downloads, 1)

    def test_an_arrival_dropped_during_its_request_stops_its_job(self):
        self.jobs.answering.clear()
        result = self.zlive(held=True)
        arrival = self.ask(result)
        self.wait(lambda: self.row(arrival["id"])["sent_at"])
        self.req("DELETE", f"/arrivals/{arrival['id']}")
        self.jobs.answering.set()
        self.wait(lambda: self.jobs.made and self.jobs.jobs_for(result)[0]["error"] == "Cancelled")
        self.assertEqual(self.downloads(), [])

    def test_an_arrival_dropped_while_its_file_comes_is_not_stored(self):
        self.jobs.sending.clear()
        arrival = self.ask(self.file())
        self.assertTrue(self.jobs.files_asked.acquire(timeout=20))
        self.req("DELETE", f"/arrivals/{arrival['id']}")
        self.jobs.sending.set()
        self.wait(lambda: not list(self.mod.UPLOADS.iterdir()))
        self.assertEqual((self.rows("SELECT 1 FROM items"), self.section()), ([], []))

    def test_a_stopped_follower_writes_nothing_more(self):
        arrival = self.ask(self.zlive(held=True))
        self.job_of(arrival)
        before = len(self.jobs.calls)
        self.jobs.answering.clear()
        self.wait(lambda: len(self.jobs.calls) > before)
        stopped = self.mod.FOLLOWER
        stopped.stop(seconds=0)
        self.jobs.restart()
        self.jobs.answering.set()
        stopped.stop()
        self.assertEqual(self.row(arrival["id"])["state"], "coming")
        self.start_follower()
        self.assertEqual(self.end(arrival), ("failed", "interrupted"))

    def test_the_share_is_never_smaller_than_before(self):
        result = self.file(held=True)
        arrival = self.ask(result)
        job = self.job_of(arrival)

        def share():
            return self.section()[0]["share"]

        self.assertIsNone(share())
        self.jobs.made[job].update(status="downloading", progress=40)
        self.wait(lambda: share() == 0.4)
        self.jobs.restart()
        self.wait(lambda: len(self.jobs.jobs_for(result)) == 2 and self.job_of(arrival) != job)
        second = self.jobs.made[self.job_of(arrival)]
        second.update(status="downloading", progress=10)
        time.sleep(0.1)
        self.assertEqual(share(), 0.4)
        second.update(progress=70)
        self.wait(lambda: share() == 0.7)
        second.update(progress=None)
        time.sleep(0.1)
        self.assertEqual((share(), self.again(arrival=arrival["id"])["share"]), (0.7, 0.7))

    def test_a_ready_arrival_always_comes_with_its_item(self):
        results = [self.file() for _ in range(8)]
        answer = self.req("GET", "/client-state")[1]
        items, arrivals, cursor = {item["id"] for item in answer["state"]["items"]}, [], answer["cursor"]
        for result in results:
            self.ask(result)
        seen = 0

        def look():
            nonlocal cursor, arrivals, seen
            status, answer = self.req("GET", f"/client-state?since={cursor}")
            if status == 204:
                return False
            cursor = answer["cursor"]
            items.update(item["id"] for item in answer["items"])
            arrivals = answer["changes"].get("arrivals", arrivals)
            ready = [arrival for arrival in arrivals if arrival["state"] == "ready"]
            self.assertLessEqual({arrival["itemId"] for arrival in ready}, items)
            seen = max(seen, len(ready))
            return seen == len(results)

        self.wait(look)

    def test_a_member_sees_only_the_own_arrivals(self):
        result = self.zlive(held=True)
        own, others = self.ask(result), self.ask(result, OTHER)
        self.assertNotEqual(own["id"], others["id"])
        for uid, seen in ((MEMBER, [own["id"]]), (OTHER, [others["id"]]), (ADMIN, [])):
            self.assertEqual([arrival["id"] for arrival in self.section(uid)], seen)
        self.assertEqual(self.req("POST", "/arrivals", OTHER, {"arrival": own["id"]})[0], 404)
        self.jobs.let_go(result)
        self.arrived(own)
        self.arrived(others)
        self.assertEqual(self.jobs.downloads, 1)
        for uid, seen in ((MEMBER, {own["id"]}), (OTHER, {others["id"]}), (ADMIN, {own["id"], others["id"]})):
            self.assertEqual({item["id"] for item in self.state(uid)["items"]}, seen)
        self.assertEqual(self.raw("GET", f"/api/v2/items/{own['id']}/download", OTHER)[0], 404)
        self.req("PATCH", f"/items/{own['id']}", body={"visibility": "public"})
        self.assertIn(own["id"], {item["id"] for item in self.state(OTHER)["items"]})
        self.req("PATCH", f"/items/{own['id']}", body={"visibility": "private"})
        self.assertNotIn(own["id"], {item["id"] for item in self.state(OTHER)["items"]})

    def test_a_found_book_that_is_public_is_copied_without_a_download(self):
        result = self.zlive()
        first = self.ask(result, OTHER, title="The title of the other member")
        source = self.arrived(first)
        self.arrived(self.ask(result))
        self.assertEqual([len(self.jobs.posts), self.jobs.downloads], [2, 1])
        same_book = self.file(self.path_of(source).read_bytes())
        self.arrived(self.ask(same_book, OTHER))
        self.req("PATCH", f"/items/{source['id']}", OTHER, {"visibility": "public"})
        self.jobs.lose_files()
        copy = self.arrived(self.ask(result, ADMIN))
        self.assertEqual((copy["title"], copy["visibility"]), ("The title of the other member", "private"))
        self.assertTrue(self.path_of(copy).samefile(self.path_of(source)))
        self.assertEqual((self.ask(same_book, ADMIN)["itemId"], len(self.jobs.posts)), (copy["id"], 3))

    def test_a_download_offers_its_book_and_adds_nothing_by_itself(self):
        result = self.zlive(epub("offered"), "0123.epub", held=True)
        job_id = self.download(result, details={"title": "An Offered Book", "authors": ["A. Writer"], "year": 2001, "kind": "book"})
        self.assertNotIn("details", self.jobs.posts[0])
        shown = self.section()[0]
        self.assertEqual((shown["state"], shown["jobId"], shown["title"], shown["authors"], shown["itemId"]), ("offered", job_id, "An Offered Book", ["A. Writer"], None))
        self.assertEqual((self.section(OTHER), self.downloads()), ([], [job_id]))
        self.jobs.let_go(result)
        self.downloads()
        time.sleep(0.1)
        self.assertEqual((self.rows("SELECT 1 FROM items"), self.section()[0]["state"]), ([], "offered"))
        self.assertEqual(self.req("POST", "/arrivals", OTHER, {"job": job_id})[0], 404)
        arrival = self.again(job=job_id)
        self.assertEqual((arrival["id"], arrival["state"]), (shown["id"], "coming"))
        item = self.arrived(arrival)
        self.assertEqual((item["title"], item["year"], item["id"]), ("An Offered Book", 2001, shown["id"]))
        self.assertEqual((len(self.jobs.posts), self.jobs.downloads, self.downloads()), (1, 1, [job_id]))

    def test_an_offer_can_be_taken_while_the_file_is_on_its_way(self):
        result = self.zlive(held=True)
        job_id = self.download(result, authors="A. Writer; B. Writer")
        arrival = self.again(arrival=self.section()[0]["id"])
        self.assertEqual((arrival["state"], arrival["share"], arrival["error"], arrival["authors"]), ("coming", None, None, ["A. Writer", "B. Writer"]))
        self.jobs.let_go(result)
        self.arrived(arrival)
        self.assertEqual((len(self.jobs.posts), self.downloads()), (1, [job_id]))

    def test_an_old_offer_goes_away_at_the_start(self):
        jobs = [self.download(self.file()) for _ in range(2)]
        self.change("UPDATE arrivals SET changed_at=? WHERE job_id=?", self.mod.iso_after(hours=-73), jobs[0])
        self.mod.FOLLOWER.stop()
        self.start_follower()
        self.wait(lambda: len(self.rows("SELECT 1 FROM arrivals")) == 1)
        self.assertEqual([shown["jobId"] for shown in self.section()], jobs[1:])

    def test_a_download_of_a_book_in_the_vault_shows_the_book(self):
        result = self.zlive()
        arrival = self.ask(result)
        item = self.arrived(arrival)
        self.change("UPDATE arrivals SET changed_at='2026-01-01T00:00:00.000Z'")
        self.assertEqual(self.section(), [])
        job_id = self.download(result)
        shown = self.section()[0]
        self.assertEqual((shown["state"], shown["jobId"], shown["itemId"]), ("ready", job_id, item["id"]))
        self.change("UPDATE arrivals SET changed_at=?", self.mod.iso_after(hours=-5))
        self.assertEqual(len(self.section()), 1)
        self.req("DELETE", f"/items/{item['id']}")
        shown = self.section()[0]
        self.assertEqual((shown["state"], shown["itemId"]), ("offered", None))
        self.assertEqual(self.again(job=job_id)["itemId"], item["id"])
        self.change("UPDATE arrivals SET changed_at=?", self.mod.iso_after(hours=-73))
        self.assertEqual(self.section(), [])

    def test_a_download_after_a_failure_is_an_offer_again(self):
        self.jobs.refusals = [(403, {"error": {"code": "disabled", "message": "Made up"}})]
        result = self.zlive()
        arrival = self.ask(result)
        self.assertEqual(self.end(arrival), ("failed", "off"))
        self.download(result)
        shown = self.section()[0]
        self.assertEqual((shown["id"], shown["state"], shown["error"]), (arrival["id"], "offered", None))

    def test_jobs_that_only_an_arrival_started_are_not_in_downloads(self):
        hidden, both, plain = self.zlive(held=True), self.file(held=True), self.file(held=True)
        first, second = self.ask(hidden), self.ask(both)
        jobs = [self.job_of(first), self.job_of(second), self.download(plain)]
        self.assertEqual(self.downloads(), [jobs[2]])
        self.assertEqual(self.download(both), jobs[1])
        self.assertEqual(self.downloads(), [jobs[2], jobs[1]])
        self.assertEqual(self.downloads(query="?limit=1"), [jobs[2]])
        self.assertEqual(self.downloads(OTHER), [])
        limits = [query.get("limit") for method, path, query in self.jobs.calls if (method, path) == ("GET", "/api/jobs")]
        self.assertEqual(limits, ["100"] * 3 + [None])

    def test_a_cancelled_download_takes_its_arrival_along(self):
        result = self.zlive(held=True)
        job_id = self.download(result)
        arrival = self.again(job=job_id)
        self.assertEqual(self.raw("DELETE", f"/api/jobs/{job_id}")[0], 200)
        self.assertIsNone(self.row(arrival["id"]))
        time.sleep(0.1)
        self.assertEqual((self.section(), self.jobs.made[job_id]["error"], len(self.jobs.posts)), ([], "Cancelled", 1))

    def test_a_cancel_does_not_stop_a_download_that_another_member_paid_and_waits_for(self):
        arriving, downloading, unwanted = (self.zlive(held=True) for _ in range(3))
        arrival = self.ask(arriving, OTHER)
        jobs = [self.job_of(arrival), self.download(downloading, OTHER), self.download(unwanted, OTHER)]
        self.assertEqual([self.download(result) for result in (arriving, downloading, unwanted)], jobs)
        for uid, job_id in [(MEMBER, job_id) for job_id in jobs] + [(OTHER, jobs[2])]:
            self.assertEqual(self.raw("DELETE", f"/api/jobs/{job_id}", uid)[0], 200)
        self.jobs.let_go(arriving, downloading, unwanted)
        self.arrived(arrival)
        self.assertEqual([self.jobs.made[job_id]["error"] for job_id in jobs], [None, None, "Cancelled"])
        self.assertEqual((self.downloads(), self.section(), self.downloads(OTHER)), ([], [], [jobs[2], jobs[1]]))

    def test_clearing_downloads_keeps_a_file_that_is_on_its_way_into_the_vault(self):
        offered, wanted = self.zlive(), self.zlive()
        jobs = [self.download(result) for result in (offered, wanted)]
        self.downloads()
        for job_id in jobs:
            self.jobs.advance(self.jobs.made[job_id])
        self.jobs.sending.clear()
        arrival = self.again(job=jobs[1])
        self.assertTrue(self.jobs.files_asked.acquire(timeout=20))
        for ids, left in ((jobs[1:], set(jobs)), (jobs, {jobs[1]})):
            self.assertEqual(self.raw("DELETE", "/api/jobs?ids=" + ",".join(ids))[0], 200)
            self.assertEqual(set(self.jobs.made), left)
        self.assertEqual([shown["id"] for shown in self.section()], [arrival["id"]])
        self.jobs.sending.set()
        self.arrived(arrival)

    def copy(self, item_id, uid=MEMBER):
        status, answer = self.req("POST", f"/items/{item_id}/copy", uid)
        self.assertEqual(status, 200, answer)
        return self.item(answer["item"]["id"]), answer["item"]

    def test_a_copy_is_an_own_private_book_with_the_same_file(self):
        source = self.make_item(OTHER, authors='["A. Writer"]', year=1999, publisher="Made-up Press", extra='{"shelf":"made-up"}')
        self.vault.put(self.conn, "enrichment_suggestions", {"item_id": source, "payload": '{"title":"Better"}', "source": "local"})
        self.conn.commit()
        copy, shown = self.copy(source)
        original = self.item(source)
        self.assertNotEqual(copy["id"], source)
        self.assertEqual((copy["owner_id"], copy["visibility"], copy["metadata_state"], copy["published_at"]), (MEMBER, "private", "ready", None))
        for field in ("title", "authors", "year", "publisher", "kind", "sha256", "page_count", "original_filename", "extension"):
            self.assertEqual(copy[field], original[field], field)
        others = next(item for item in self.state(OTHER)["items"] if item["id"] == source)
        self.assertEqual((shown["coverHue"], shown["suggestion"]["fields"], shown["extra"]["shelf"]), (others["coverHue"], {"title": "Better"}, "made-up"))
        self.assertEqual((os.stat(self.path_of(copy)).st_nlink, self.rows("SELECT 1 FROM enrichment_jobs")), (2, []))
        self.assertEqual(self.req("GET", "/me")[1]["usage"]["bytes"], copy["size_bytes"])
        self.assertEqual([(row["action"], row["detail_json"]) for row in self.rows("SELECT * FROM audit_log")], [("item.upload", '{"by": "copy"}')])
        self.assertEqual((self.copy(source)[0]["id"], self.copy(source, OTHER)[0]["id"]), (copy["id"], source))

    def test_deleting_one_copy_for_good_leaves_the_other_complete(self):
        for deleted, uid in ((0, OTHER), (1, MEMBER)):
            with self.subTest(deleted=deleted):
                source = self.make_item(OTHER)
                pair = [self.item(source), self.copy(source)[0]]
                data = self.path_of(pair[0]).read_bytes()
                self.req("DELETE", f"/items/{pair[deleted]['id']}", uid)
                self.assertEqual(self.req("DELETE", f"/items/{pair[deleted]['id']}?permanent=1", uid)[0], 200)
                left = pair[1 - deleted]
                self.assertFalse(self.path_of(pair[deleted]).exists())
                self.assertEqual(self.raw("GET", f"/api/v2/items/{left['id']}/download", MEMBER), (200, data))

    def test_a_copy_from_the_reading_room_has_a_file_of_its_own(self):
        source = self.make_item(ADMIN, room=True)
        copy, _ = self.copy(source)
        self.assertEqual((copy["storage_key"], os.stat(self.path_of(copy)).st_nlink), (f"uploads/{copy['id']}/original.pdf", 1))
        self.assertEqual(self.path_of(copy).read_bytes(), self.path_of(self.item(source)).read_bytes())
        self.path_of(self.item(source)).unlink()
        self.assertEqual(self.req("POST", f"/items/{source}/copy", OTHER)[0], 503)

    def test_only_a_public_book_can_be_copied(self):
        private, trashed = self.make_item(OTHER, "private"), self.make_item(OTHER)
        self.change("UPDATE items SET deleted_at=? WHERE id=?", self.mod.now_iso(), trashed)
        for item_id in (private, trashed, str(uuid.uuid4())):
            for uid in (MEMBER, ADMIN):
                self.assertEqual(self.req("POST", f"/items/{item_id}/copy", uid)[0], 404)
        public = self.make_item(OTHER)
        self.setting("user_quota_bytes", 10)
        status, answer = self.req("POST", f"/items/{public}/copy")
        self.assertEqual((status, answer["error"]["code"]), (413, "quota_exceeded"))

    def test_a_copy_that_is_in_the_trash_comes_back(self):
        source = self.make_item(OTHER)
        copy, _ = self.copy(source)
        self.req("DELETE", f"/items/{copy['id']}")
        self.assertEqual((self.copy(source)[0]["id"], self.item(copy["id"])["deleted_at"]), (copy["id"], None))

    def test_a_copy_of_a_book_without_finished_details_gets_its_own_look(self):
        copy, _ = self.copy(self.make_item(OTHER, metadata_state="enriching"))
        self.assertEqual(copy["metadata_state"], "queued")
        self.assertEqual([row["item_id"] for row in self.rows("SELECT item_id FROM enrichment_jobs")], [copy["id"]])

    def test_a_copy_knows_the_results_that_lead_to_its_book(self):
        result = self.zlive()
        source = self.arrived(self.ask(result, OTHER))
        self.req("PATCH", f"/items/{source['id']}", OTHER, {"visibility": "public"})
        failed = self.zlive(error="No seeds answered")
        self.assertEqual(self.end(self.ask(failed)), ("failed", "not_found"))
        copy, _ = self.copy(source["id"])
        self.assertEqual([row["found"] for row in self.rows("SELECT found FROM arrivals WHERE user_id=? AND item_id=?", MEMBER, copy["id"])], [f"zlive:{result['id']}"])
        self.assertEqual([arrival["state"] for arrival in self.section()], ["failed"])
        self.assertEqual(self.ask(result)["itemId"], copy["id"])

    def test_two_copies_at_the_same_moment_make_one_book(self):
        source = self.make_item(OTHER)
        with ThreadPoolExecutor(6) as clicks:
            answers = list(clicks.map(lambda _: self.req("POST", f"/items/{source}/copy"), range(6)))
        self.assertEqual({status for status, _ in answers}, {200})
        self.assertEqual(len({answer["item"]["id"] for _, answer in answers}), 1)

    def test_a_suspended_member_waits(self):
        self.change("UPDATE users SET status='suspended' WHERE id=?", OTHER)
        self.addCleanup(self.change, "UPDATE users SET status='active' WHERE id=?", OTHER)
        self.change(
            "INSERT INTO arrivals(id,user_id,found,result,details,state,created_at,changed_at) VALUES('x',?,'md5:x',?,'{\"kind\":\"book\"}','coming','2026-01-01','2026-01-01')",
            OTHER, json.dumps(self.file()),
        )
        self.arrived(self.ask(self.file()))
        self.assertEqual((self.row("x")["state"], len(self.jobs.posts)), ("coming", 1))


if __name__ == "__main__":
    unittest.main()
