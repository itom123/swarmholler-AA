from __future__ import annotations

import gzip
import hashlib
import http.client
import importlib.util
import json
import os
import random
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
ADMIN, MEMBER, OTHER = 1, 2, 3
TOKEN = "sync-csrf-token-1234567890"
JOB = "a" * 32
BROKEN = "b" * 32
FILE = bytes(range(256)) * 4096
EXTRAS = ("shownAs", "readsAs", "found")


class FakeCatalogue(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/search"):
            body = json.dumps([{"title": "Made-up record", "n": n} for n in range(200)]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        broken = BROKEN in self.path
        wanted = self.headers.get("Range")
        body = FILE[100:200] if wanted == "bytes=100-199" else FILE
        self.send_response(206 if wanted else 200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", 'attachment; filename="made-up.pdf"')
        if wanted:
            self.send_header("Content-Range", f"bytes 100-199/{len(FILE)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[:1000] if broken else body)
        if broken:
            self.close_connection = True


class LibrarySyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="babel-sync-test-"))
        (cls.tmp / "room").mkdir()
        cls.page = cls.tmp / "page.html"
        cls.page.write_text("<!doctype html><title>Made-up page</title>" + "x" * 5000, encoding="utf-8")
        cls.env = patch.dict(os.environ, {"BABEL_DATA_DIR": str(cls.tmp / "data"), "BABEL_READING_ROOM_ROOT": str(cls.tmp / "room"), "BABEL_PAGE": str(cls.page)})
        cls.env.start()
        spec = importlib.util.spec_from_file_location("babel_server_sync_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.mod
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.catalogue = ThreadingHTTPServer(("127.0.0.1", 0), FakeCatalogue)
        cls.mod.LEGACY_ORIGIN = f"http://127.0.0.1:{cls.catalogue.server_address[1]}"
        cls.conn = sqlite3.connect(cls.mod.DB_PATH, timeout=10)
        cls.conn.row_factory = sqlite3.Row
        cls.tokens = {}
        for uid, name, role in ((ADMIN, "admin_synth", "admin"), (MEMBER, "member_synth", "member"), (OTHER, "other_synth", "member")):
            cls.conn.execute(
                "INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'fake-secret',?,'active')",
                (uid, name, f"{name}@example.invalid", name, role),
            )
            cls.tokens[uid] = cls.mod.make_session(cls.conn, uid)
        cls.conn.commit()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        for service in (cls.httpd, cls.catalogue):
            threading.Thread(target=service.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        for service in (cls.httpd, cls.catalogue):
            service.shutdown()
            service.server_close()
        cls.mod.library_feed().close()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def change(self, sql, *values):
        self.conn.execute(sql, values)
        self.conn.commit()

    def make_item(self, owner=MEMBER, visibility="private", words=None, day=25):
        item_id = str(uuid.uuid4())
        self.conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,created_at) VALUES(?,?,'book','Synthetic','[]',?,?)", (item_id, owner, visibility, f"2026-12-{day}T10:00:00.000Z"))
        self.change(
            "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,'notes.txt','txt','text/plain',10,?)",
            str(uuid.uuid4()), item_id, f"uploads/{item_id}/original.txt", self.sha256(words or item_id),
        )
        return item_id

    def sha256(self, words):
        return hashlib.sha256(words.encode()).hexdigest()

    def name(self, words, book_id, uid=MEMBER):
        self.change("INSERT INTO reading_names(user_id,sha256,book_id) VALUES(?,?,?)", uid, self.sha256(words), book_id)

    def show(self, item_id, visibility):
        self.change("UPDATE items SET visibility=? WHERE id=?", visibility, item_id)

    def trash(self, item_id, deleted_at="2026-12-25T12:00:00Z"):
        self.change("UPDATE items SET deleted_at=?, visibility='private' WHERE id=?", deleted_at, item_id)

    def purge(self, item_id):
        self.conn.execute("DELETE FROM item_files WHERE item_id=?", (item_id,))
        self.change("DELETE FROM items WHERE id=?", item_id)

    def extras(self, items, *wanted):
        return {item["id"]: {key: item[key] for key in EXTRAS if key in item} for item in items if not wanted or item["id"] in wanted}

    def seen(self, *wanted, uid=MEMBER):
        return self.extras(self.state(uid)["state"]["items"], *wanted)

    def news(self, cursor, uid=MEMBER):
        answer = self.state(uid, cursor)
        return (self.extras(answer["items"]), answer["gone"]) if answer else None

    def get(self, path, uid=MEMBER, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        cookie = f"babel_session={self.tokens[uid]}; babel_csrf={TOKEN}" if uid else f"babel_csrf={TOKEN}"
        connection.request("GET", path, headers={"Cookie": cookie, **{key.replace("_", "-"): value for key, value in headers.items()}})
        response = connection.getresponse()
        try:
            raw = response.read()
        except http.client.IncompleteRead as cut:
            raw = cut.partial
        connection.close()
        return response.status, raw, {key.lower(): value for key, value in response.getheaders()}

    def state(self, uid=MEMBER, since=""):
        status, raw, _ = self.get(f"/api/v2/client-state?since={since}" if since else "/api/v2/client-state", uid)
        return json.loads(raw) if status == 200 else None

    def test_shared_registration_stays_closed_until_enabled(self):
        conn = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        with patch.dict(os.environ, {"BABEL_SHARED_ACCOUNTS": "0"}):
            conn.request("POST", "/api/v2/auth/account/start", "{}", {"Cookie": f"babel_csrf={TOKEN}", "X-CSRF-Token": TOKEN, "X-Forwarded-For": "test"})
            response = conn.getresponse()
            self.assertEqual(response.status, 503)
            response.read()
        conn.close()

    @patch.dict(os.environ, {"BABEL_SHARED_ACCOUNTS": "1"})
    def test_shared_identity_requires_a_separate_library_grant(self):
        def post(path, body, uid=None):
            conn = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
            cookie = f"babel_csrf={TOKEN}" + (f"; babel_session={self.tokens[uid]}" if uid else "")
            conn.request("POST", "/api/v2" + path, json.dumps(body), {"Cookie": cookie, "X-CSRF-Token": TOKEN, "Content-Type": "application/json"})
            response = conn.getresponse()
            data = json.loads(response.read())
            conn.close()
            return response.status, data

        details = {"email": "new@example.invalid", "purpose": "register"}
        with patch.object(self.mod, "enqueue_mail", wraps=self.mod.enqueue_mail) as mail, patch.dict(os.environ, {"BABEL_MAIL_TRANSPORT": "console"}):
            self.assertEqual(post("/auth/account/start", details), (202, {"ok": True}))
            code = mail.call_args.args[3]["code"]
            sent = self.conn.execute("SELECT * FROM email_outbox WHERE recipient=?", (details["email"],)).fetchone()
            self.assertNotIn(code, sent["vars_json"])
            self.assertNotIn(code, self.mod.shown_mail(sent)["body"])
            self.assertNotIn("Library", self.mod.shown_mail(sent)["body"])
        password = uuid.uuid4().hex
        self.assertEqual(post("/auth/account/finish", {**details, "code": code, "username": "new_player", "password": password}), (200, {"ok": True}))
        status, login = post("/auth/login", {"identifier": details["email"], "password": password})
        self.assertEqual((status, login["libraryAccess"]), (200, "locked"))
        uid = login["user"]["id"]
        self.tokens[uid] = self.mod.make_session(self.conn, uid)
        self.conn.commit()
        item = self.make_item(visibility="public")
        self.assertNotIn(uid, [u["id"] for u in self.state(MEMBER)["state"]["users"]])
        for expected in ("locked", "pending", "rejected"):
            state = self.state(uid)["state"]
            self.assertEqual((state["libraryAccess"], state["viewerId"], state["items"]), (expected, None, []))
            for path in ("/api/v2/me", "/api/v2/reading", f"/api/v2/items/{item}/download", "/reader/index.html", "/search"):
                self.assertEqual(self.get(path, uid)[0], 401, path)
            if expected == "locked":
                for _ in range(2):
                    self.assertEqual(post("/auth/apply", {}, uid)[1]["libraryAccess"], "pending")
                rows = self.conn.execute("SELECT id FROM waitlist_requests WHERE registered_user_id=?", (uid,)).fetchall()
                self.assertEqual(len(rows), 1)
                route = f"/admin/waitlist/{rows[0][0]}/"
            elif expected == "pending":
                self.assertEqual(post(route + "approve", {}, uid)[0], 401)
                self.assertEqual(post(route + "approve", {}, ADMIN)[1]["libraryAccess"], "granted")
                self.assertEqual(self.get("/api/v2/me", uid)[0], 200)
                active = self.state(uid)
                self.assertIn(item, [i["id"] for i in active["state"]["items"]])
                self.assertEqual(post(route + "revoke", {}, ADMIN)[1]["libraryAccess"], "rejected")
                self.assertEqual(self.state(uid, active["cursor"])["state"]["items"], [])
        self.assertEqual(post("/auth/logout", {}, uid)[0], 200)
        self.assertIsNone(self.state(uid)["state"]["libraryAccess"])

    def test_nothing_is_sent_when_nothing_changed(self):
        self.make_item()
        cursor = self.state()["cursor"]
        status, raw, _ = self.get(f"/api/v2/client-state?since={cursor}")
        self.assertEqual((status, raw), (204, b""))

    def test_only_the_changed_item_is_sent(self):
        kept, renamed = self.make_item(), self.make_item()
        first = self.state()
        self.assertLessEqual({kept, renamed}, {item["id"] for item in first["state"]["items"]})
        self.change("UPDATE items SET title='New title' WHERE id=?", renamed)
        after = self.state(since=first["cursor"])
        self.assertEqual([(item["id"], item["meta"]["title"]) for item in after["items"]], [(renamed, "New title")])
        self.assertEqual((after["changes"], after["gone"]), ({}, []))
        self.assertIsNone(self.state(since=after["cursor"]))

    def test_file_and_worker_changes_reach_the_reader(self):
        item_id = self.make_item()
        cursor = self.state()["cursor"]
        self.change("UPDATE item_files SET page_count=12 WHERE item_id=?", item_id)
        after = self.state(since=cursor)
        self.assertEqual(after["items"][0]["file"]["pages"], 12)
        self.change("INSERT INTO enrichment_jobs(item_id,status,phase,progress,available_at) VALUES(?,'running','extract',40,'2026-12-25T00:00:00Z')", item_id)
        working = self.state(since=after["cursor"])
        self.assertEqual((working["items"][0]["job"]["state"], working["items"][0]["job"]["progress"]), ("extracting", 40))

    def test_an_item_made_private_leaves_other_members(self):
        item_id = self.make_item(owner=OTHER, visibility="public")
        cursor = self.state()["cursor"]
        self.change("UPDATE items SET visibility='private' WHERE id=?", item_id)
        after = self.state(since=cursor)
        self.assertEqual((after["items"], after["gone"]), ([], [item_id]))
        self.change("UPDATE items SET visibility='public' WHERE id=?", item_id)
        back = self.state(since=cursor)
        self.assertEqual(([item["id"] for item in back["items"]], back["gone"]), ([item_id], []))

    def test_private_items_of_others_are_never_named(self):
        cursor = self.state()["cursor"]
        item_id = self.make_item(owner=OTHER)
        self.assertIsNone(self.state(since=cursor))
        self.change("UPDATE items SET title='Still private' WHERE id=?", item_id)
        self.change("DELETE FROM items WHERE id=?", item_id)
        self.assertIsNone(self.state(since=cursor))

    def test_deleted_items_leave_their_owner_and_the_admin(self):
        item_id = self.make_item()
        before = {uid: self.state(uid)["cursor"] for uid in (MEMBER, ADMIN)}
        self.change("DELETE FROM items WHERE id=?", item_id)
        for uid, cursor in before.items():
            with self.subTest(uid=uid):
                self.assertEqual(self.state(uid, cursor)["gone"], [item_id])

    def test_a_page_that_slept_hears_of_a_book_that_was_withdrawn_and_then_deleted(self):
        item_id, late = self.make_item(OTHER, "public"), self.make_item(OTHER)
        cursor = self.state()["cursor"]
        self.show(item_id, "private")
        self.assertEqual(self.news(cursor), ({}, [item_id]))
        self.purge(item_id)
        self.assertEqual(self.news(cursor), ({}, [item_id]))
        between = self.state(OTHER)["cursor"]
        self.show(late, "public")
        self.state(OTHER)
        self.show(late, "private")
        self.assertEqual(self.news(cursor), ({}, [item_id]))
        self.assertEqual(self.news(between, OTHER), ({late: {}}, []))

    def test_a_file_shows_once_and_the_own_item_stands_for_it(self):
        words = "One file, three items"
        late, early = self.make_item(ADMIN, "public", words, 9), self.make_item(OTHER, "public", words, 8)
        self.assertEqual(self.seen(late, early), {early: {}, late: {"shownAs": early}})
        own = self.make_item(words=words, day=10)
        self.assertEqual(self.seen(late, early, own), {own: {}, early: {"shownAs": own}, late: {"shownAs": own}})
        self.assertEqual(self.seen(late, early, own, uid=OTHER), {early: {}, late: {"shownAs": early}})
        self.assertEqual(self.seen(late, early, own, uid=ADMIN), {late: {}, early: {"shownAs": late}, own: {}})
        self.trash(own)
        self.assertEqual(self.seen(late, early, own), {own: {}, early: {}, late: {"shownAs": early}})

    def test_a_copy_and_its_way_back_reach_the_other_items_of_the_file(self):
        words = "Copies in the news"
        shared = self.make_item(OTHER, "public", words)
        before = {uid: self.state(uid)["cursor"] for uid in (MEMBER, OTHER, ADMIN)}
        own = self.make_item(words=words)
        self.name(words, shared)
        self.assertEqual(self.news(before[MEMBER]), ({own: {"readsAs": shared}, shared: {"shownAs": own}}, []))
        self.assertIsNone(self.news(before[OTHER], OTHER))
        self.assertEqual(self.news(before[ADMIN], ADMIN), ({own: {}}, []))
        cursor = self.state()["cursor"]
        self.trash(own)
        self.assertEqual(self.news(cursor), ({own: {"readsAs": shared}, shared: {}}, []))
        cursor = self.state()["cursor"]
        self.trash(own, None)
        self.assertEqual(self.news(cursor), ({own: {"readsAs": shared}, shared: {"shownAs": own}}, []))
        cursor = self.state()["cursor"]
        self.show(shared, "private")
        self.assertEqual(self.news(cursor), ({}, [shared]))
        self.assertEqual(self.seen(own, shared), {own: {"readsAs": shared}})

    def test_the_oldest_public_item_hands_over_to_the_next(self):
        words = "Handed over"
        early, late = self.make_item(ADMIN, "public", words, 8), self.make_item(OTHER, "public", words, 9)
        cursor = self.state()["cursor"]
        self.show(early, "private")
        self.assertEqual(self.news(cursor), ({late: {}}, [early]))
        cursor = self.state()["cursor"]
        self.show(early, "public")
        self.assertEqual(self.news(cursor), ({early: {}, late: {"shownAs": early}}, []))

    def test_the_private_twin_of_another_member_leaves_no_trace(self):
        words = "Private twins"
        mine, shared = self.make_item(words=words), self.make_item(ADMIN, "public", words)
        self.name(words, shared)
        cursor, before = self.state()["cursor"], self.seen()
        theirs = self.make_item(OTHER, words=words)
        self.name(words, theirs, OTHER)
        for step in (lambda: None, lambda: self.trash(theirs), lambda: self.trash(theirs, None), lambda: self.purge(theirs)):
            step()
            self.assertIsNone(self.news(cursor))
            self.assertEqual(self.seen(), before)
        self.assertNotIn(theirs, json.dumps(self.state()))
        self.assertEqual(before[mine], {"readsAs": shared})

    def test_the_first_reading_of_a_book_is_no_news(self):
        words = "First reading"
        item_id = self.make_item(OTHER, "public", words)
        cursor = self.state()["cursor"]
        self.name(words, item_id)
        self.assertIsNone(self.news(cursor))
        again = self.make_item(ADMIN, "public", words, 26)
        self.assertEqual(self.news(cursor), ({again: {"shownAs": item_id, "readsAs": item_id}}, []))

    def test_the_owner_of_an_item_sees_what_it_was_found_as(self):
        arrive = lambda uid, found, state, item_id: self.change("INSERT INTO arrivals(id,user_id,found,result,details,state,item_id,created_at) VALUES(?,?,?,'{}','{\"kind\":\"book\"}',?,?,'2026-12-25T10:00:00Z')", str(uuid.uuid4()), uid, found, state, item_id)
        item_id = self.make_item(visibility="public")
        cursors = {uid: self.state(uid)["cursor"] for uid in (MEMBER, OTHER, ADMIN)}
        arrive(MEMBER, "zlive:made-up", "ready", item_id)
        arrive(MEMBER, "md5:made-up", "ready", item_id)
        arrive(MEMBER, "doi:made-up", "coming", None)
        arrive(OTHER, "zlive:made-up", "coming", None)
        self.assertEqual(self.news(cursors[MEMBER]), ({item_id: {"found": ["md5:made-up", "zlive:made-up"]}}, []))
        for uid, news in ((OTHER, ({}, [])), (ADMIN, None)):
            self.assertEqual(self.news(cursors[uid], uid), news)
            self.assertEqual(self.seen(item_id, uid=uid), {item_id: {}})
        cursor = self.state()["cursor"]
        self.trash(item_id)
        self.assertEqual(self.news(cursor), ({item_id: {}}, []))

    def test_an_item_without_a_file_stands_for_itself(self):
        bare = [str(uuid.uuid4()) for _ in range(2)]
        for item_id in bare:
            self.change("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES(?,?,'book','Synthetic','[]','public')", item_id, OTHER)
        self.assertEqual(self.seen(*bare), dict.fromkeys(bare, {}))

    def test_every_page_is_right_after_any_story(self):
        for seed in range(int(os.environ.get("STORIES", "12"))):
            with self.subTest(seed=seed):
                self.tell_a_story(random.Random(seed))

    def tell_a_story(self, chance):
        for table in ("reading_names", "item_files", "items"):
            self.change(f"DELETE FROM {table}")
        viewers = [self.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() for uid in (ADMIN, MEMBER, OTHER)]
        feed = self.mod.LibraryFeed(self.mod.db(shared=True), self.mod.item_object)
        self.addCleanup(feed.close)
        pages = {(viewer["id"], sleepy): (feed.changes(viewer).version, {}) for viewer in viewers for sleepy in (False, True)}
        met = {viewer["id"]: set() for viewer in viewers}
        for _ in range(60):
            self.next_deed(chance, {viewer["id"]: pages[viewer["id"], False][1] for viewer in viewers})
            for viewer in viewers:
                whole = self.mod.LibraryFeed(self.conn, self.mod.item_object).changes(viewer).items
                self.check_the_lists_of(viewer["id"], whole)
                met[viewer["id"]] |= {item["id"] for item in whole}
                self.assertLessEqual({item[key] for item in whole for key in ("shownAs", "readsAs") if key in item}, met[viewer["id"]])
                for sleepy in (False, True):
                    if sleepy and chance.random() < 0.8:
                        continue
                    version, known = pages[viewer["id"], sleepy]
                    version, items, gone = feed.changes(viewer, version)
                    self.assertLessEqual(set(gone), set(known))
                    if not sleepy:
                        self.assertEqual([item["id"] for item in items if known.get(item["id"]) == item], [])
                    known = {item_id: item for item_id, item in known.items() if item_id not in gone} | {item["id"]: item for item in items}
                    self.assertEqual(known, {item["id"]: item for item in whole})
                    pages[viewer["id"], sleepy] = version, known

    def next_deed(self, chance, seen):
        items = [row["id"] for row in self.conn.execute("SELECT id FROM items ORDER BY rowid")]
        deed = chance.choice(("make", "make", "show", "show", "hide", "trash", "restore", "purge", "read", "read", "rename"))
        if deed == "make" or not items:
            self.make_item(chance.choice((ADMIN, MEMBER, OTHER)), chance.choice(("private", "public")), chance.choice(("one", "two", "three")), chance.randint(10, 25))
            return
        item_id = chance.choice(items)
        if deed == "read":
            uid = chance.choice((ADMIN, MEMBER, OTHER))
            if item_id in seen[uid]:
                self.change("INSERT OR IGNORE INTO reading_names(user_id,sha256,book_id) VALUES(?,?,?)", uid, seen[uid][item_id]["file"]["sha256"], item_id)
        elif deed in ("show", "hide"):
            self.change("UPDATE items SET visibility=? WHERE id=? AND deleted_at IS NULL", "public" if deed == "show" else "private", item_id)
        elif deed == "rename":
            self.change("UPDATE items SET title=? WHERE id=?", str(chance.random()), item_id)
        elif deed == "purge":
            self.purge(item_id)
        else:
            self.trash(item_id, "2026-12-25T12:00:00Z" if deed == "trash" else None)

    def check_the_lists_of(self, uid, items):
        names = dict(self.conn.execute("SELECT sha256, book_id FROM reading_names WHERE user_id=?", (uid,)).fetchall())
        self.assertEqual([item.get("readsAs", item["id"]) for item in items], [names.get(item["file"]["sha256"], item["id"]) for item in items])
        listed = [item for item in items if item["deletedAt"] is None and (item["ownerId"] == uid or item["visibility"] == "public")]
        entries = {item["file"]["sha256"]: item for item in listed if "shownAs" not in item}
        self.assertEqual(len(entries), sum("shownAs" not in item for item in listed))
        for item in items:
            entry = entries.get(item["file"]["sha256"])
            self.assertEqual(item.get("shownAs"), entry["id"] if item in listed and item is not entry else None)
            self.assertTrue(entry is None or item not in listed or item["ownerId"] != uid or entry["ownerId"] == uid)

    def test_a_cursor_only_works_for_the_person_it_was_made_for(self):
        self.make_item(owner=ADMIN)
        cursor = self.state(ADMIN)["cursor"]
        for uid in (MEMBER, None):
            with self.subTest(uid=uid):
                answer = self.state(uid, cursor)
                self.assertEqual(answer["state"]["viewerId"], uid)
        for wrong in ("x", "a/b", cursor.replace("admin", "member"), cursor + ".1"):
            with self.subTest(cursor=wrong):
                self.assertIn("state", self.state(ADMIN, wrong))

    def test_only_the_changed_section_is_sent(self):
        cursor = self.state()["cursor"]
        self.change("INSERT OR REPLACE INTO settings(key,value) VALUES('invite_ttl_hours','48')")
        after = self.state(since=cursor)
        self.assertEqual(list(after["changes"]), ["settings"])
        self.assertEqual(after["changes"]["settings"]["inviteDays"], 2)

    def test_a_heartbeat_is_news_only_when_the_worker_stops(self):
        beat = "INSERT INTO worker_heartbeats(worker_id,version,model_label,last_seen,state) VALUES('made-up','1','made-up-model',?,?) ON CONFLICT(worker_id) DO UPDATE SET last_seen=excluded.last_seen, state=excluded.state"
        self.change(beat, self.mod.iso_after(seconds=-9), "idle")
        cursor = self.state()["cursor"]
        self.change(beat, self.mod.iso_after(seconds=-3), "idle")
        self.assertIsNone(self.state(since=cursor))
        self.change(beat, self.mod.iso_after(seconds=-2), "offline")
        worker = self.state(since=cursor)["changes"]["worker"]
        self.assertFalse(worker["online"])
        self.assertGreater(worker["lastHeartbeat"], 0)

    def test_the_admin_reads_a_message_as_it_was_sent_without_its_link(self):
        details = {"display_name": "Reader One", "invitation_url": "https://library.invalid/register?token=secret-link", "expiry_hours": 168, "expires_at": "2026-12-31T10:00:00Z"}
        number, _ = self.mod.enqueue_mail(self.conn, "waitlist_approved", "reader.one@example.invalid", details)
        self.conn.commit()
        listed = next(mail for mail in self.state(ADMIN)["state"]["outbox"] if mail["id"] == number)
        self.assertEqual(set(listed), {"id", "template", "recipient", "status", "createdAt"})
        status, raw, _ = self.get(f"/api/v2/admin/outbox/{number}", ADMIN)
        letter = json.loads(raw)
        self.assertEqual((status, letter["subject"]), (200, "Your invitation to The Library of Babel"))
        for part in ("Hello Reader One", "for reader.one@example.invalid", "on 31 December 2026", "[link hidden]"):
            self.assertIn(part, letter["body"])
        self.assertNotIn("secret-link", raw.decode())
        self.assertEqual(self.get(f"/api/v2/admin/outbox/{number}", MEMBER)[0], 403)
        self.assertEqual(self.get("/api/v2/admin/outbox/999999", ADMIN)[0], 404)

    def test_a_sent_message_keeps_its_words_but_not_its_link(self):
        kept = self.mod.mail_details({"display_name": "Reader One", "reset_url": "https://library.invalid/reset-password?token=secret-link", "expiry_minutes": 60})
        self.assertEqual(kept, {"display_name": "Reader One", "expiry_minutes": 60})

    def test_answers_are_compressed_for_browsers(self):
        for _ in range(4):
            self.make_item()
        _, plain, headers = self.get("/api/v2/client-state")
        self.assertNotIn("content-encoding", headers)
        _, packed, headers = self.get("/api/v2/client-state", Accept_Encoding="gzip, br")
        self.assertEqual(headers["content-encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(packed))["state"], json.loads(plain)["state"])
        self.assertLess(len(packed), len(plain) / 2)

    def test_the_page_is_sent_once(self):
        status, packed, headers = self.get("/", uid=None, Accept_Encoding="gzip")
        self.assertEqual((status, gzip.decompress(packed)), (200, self.page.read_bytes()))
        for mark in (headers["etag"], "W/" + headers["etag"]):
            with self.subTest(mark=mark):
                status, raw, _ = self.get("/me", uid=None, Accept_Encoding="gzip", If_None_Match=mark)
                self.assertEqual((status, raw), (304, b""))
        status, raw, _ = self.get("/", uid=None, If_None_Match=headers["etag"])
        self.assertEqual((status, raw), (200, self.page.read_bytes()))

    def test_downloads_pass_through_whole_and_in_parts(self):
        status, raw, headers = self.get(f"/api/jobs/{JOB}/file")
        self.assertEqual((status, raw, headers["content-disposition"]), (200, FILE, 'attachment; filename="made-up.pdf"'))
        status, raw, headers = self.get(f"/api/jobs/{JOB}/file", Range="bytes=100-199")
        self.assertEqual((status, raw, headers["content-range"]), (206, FILE[100:200], f"bytes 100-199/{len(FILE)}"))

    def test_a_download_that_breaks_off_is_not_padded(self):
        status, raw, headers = self.get(f"/api/jobs/{BROKEN}/file")
        self.assertEqual((status, raw, headers["content-length"]), (200, FILE[:1000], str(len(FILE))))

    def test_catalogue_answers_are_compressed(self):
        _, plain, _ = self.get("/search?q=made-up")
        _, packed, headers = self.get("/search?q=made-up", Accept_Encoding="gzip")
        self.assertEqual((headers["content-encoding"], gzip.decompress(packed)), ("gzip", plain))


if __name__ == "__main__":
    unittest.main()
