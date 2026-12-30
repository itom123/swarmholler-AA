from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import test_babel_paper as made

OWNER, ADMIN, MEMBER, GUEST = made.OWNER, made.ADMIN, made.MEMBER, made.GUEST


class TabletCase(made.PaperCase):
    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM tablet_keys")
        self.tablet = self.server.tablet
        self.key_id, self.key = self.add(OWNER)

    def add(self, who: int, name: str = "Paper Pro") -> tuple[str, str]:
        said = self.tablet.add_key(self.conn, who, name, self.server.now_iso())
        self.conn.commit()
        return said

    def file(self, title: str, data: bytes, owner: int = OWNER, extension: str = "pdf", visibility: str = "private", **more) -> tuple[str, str]:
        name, digest = str(uuid.uuid4()), hashlib.sha256(data).hexdigest()
        place = self.server.VAULT / "uploads" / f"{name}.{extension}"
        place.write_bytes(data)
        said = {"id": name, "owner_id": owner, "kind": "book", "title": title, "visibility": visibility, "created_at": made.WHEN, "updated_at": made.WHEN, **more}
        self.conn.execute(f"INSERT INTO items({','.join(said)}) VALUES({','.join('?' * len(said))})", tuple(said.values()))
        self.conn.execute(
            "INSERT INTO item_files(item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,?,?)",
            (name, f"uploads/{place.name}", f"secret name of {title}.{extension}", extension, "application/pdf", len(data), digest))
        self.conn.commit()
        return name, digest

    def get(self, path: str, key: str | None = None, method: str = "GET", **headers) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        given = {"Authorization": f"Bearer {self.key if key is None else key}", **{name.replace("_", "-"): value for name, value in headers.items()}}
        connection.request(method, "/api/v2" + path, headers=given)
        answer = connection.getresponse()
        said = answer.status, {name.lower(): value for name, value in answer.getheaders()}, answer.read()
        connection.close()
        return said

    def books(self, **more) -> list[list]:
        status, _, data = self.get("/tablet/catalogue", **more)
        self.assertEqual(status, 200, data[:200])
        return json.loads(data)["books"]


class Keys(TabletCase):
    def test_a_wrong_missing_or_cancelled_key_gets_nothing(self):
        item, _ = self.file("Harbour", b"%PDF harbour")
        for path in ("/tablet/catalogue", f"/tablet/items/{item}/file"):
            for authorization in ("", "Bearer ", "Bearer bt_" + "a" * 43, f"Basic {self.key}", f"Bearer {self.key}x", f"Bearer {self.key_id}", self.key):
                with self.subTest(path=path, authorization=authorization[:12]):
                    self.assertEqual(self.get(path, Authorization=authorization)[0], 401)
            self.assertEqual(self.get(path)[0], 200)
        self.assertTrue(self.tablet.revoke(self.conn, self.key_id, self.server.now_iso()))
        self.conn.commit()
        self.assertEqual([self.get(path)[0] for path in ("/tablet/catalogue", f"/tablet/items/{item}/file")], [401, 401])
        self.assertFalse(self.tablet.revoke(self.conn, self.key_id, self.server.now_iso()))

    def test_a_signed_in_browser_is_not_a_tablet(self):
        self.assertEqual(self.get("/tablet/catalogue", Authorization="", Cookie=f"babel_session={self.sessions[OWNER]}")[0], 401)

    def test_the_key_opens_no_other_part_of_the_library(self):
        item, _ = self.file("Harbour", b"%PDF harbour")
        for path in ("/items", f"/items/{item}", f"/items/{item}/download", "/admin/users", "/admin/items"):
            with self.subTest(path):
                self.assertIn(self.get(path)[0], (401, 404))
        self.assertIsNone(json.loads(self.get("/client-state")[2])["state"].get("user"))

    def test_it_can_only_read(self):
        item, _ = self.file("Harbour", b"%PDF harbour")
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for path in ("/tablet/catalogue", f"/tablet/items/{item}/file"):
                self.assertIn(self.get(path, method=method, Cookie="babel_csrf=token-1234567890-1234567890", X_CSRF_Token="token-1234567890-1234567890")[0], (403, 404))
        self.assertEqual([row[0] for row in self.books()], ["Harbour"])

    def test_the_key_ends_with_the_access_of_the_account(self):
        _, key = self.add(MEMBER)
        self.assertEqual(self.get("/tablet/catalogue", key)[0], 200)
        self.conn.execute("UPDATE users SET status='suspended' WHERE id=?", (MEMBER,))
        self.conn.commit()
        self.assertEqual(self.get("/tablet/catalogue", key)[0], 401)
        self.assertEqual(self.get("/tablet/catalogue", self.add(GUEST)[1])[0], 401)

    def test_a_suspension_cancels_the_key_for_good(self):
        member_id, key = self.add(MEMBER)
        for status in ("suspended", "active"):
            self.ask(f"/admin/users/{MEMBER}/status", {"status": status})
            self.assertEqual(self.get("/tablet/catalogue", key)[0], 401)
        self.assertIsNotNone(self.conn.execute("SELECT revoked_at FROM tablet_keys WHERE id=?", (member_id,)).fetchone()[0])
        self.assertEqual(self.get("/tablet/catalogue")[0], 200)

    def test_the_studio_cannot_make_or_change_a_key(self):
        import studio_api
        for action, allowed in ((made.sqlite3.SQLITE_INSERT, False), (made.sqlite3.SQLITE_UPDATE, False), (made.sqlite3.SQLITE_DELETE, True)):
            said = studio_api._authorizer({"mode": "write"})(action, "tablet_keys", None, "main", None)
            self.assertEqual(said == made.sqlite3.SQLITE_OK, allowed)

    def test_the_sync_and_the_log_know_a_key(self):
        spec = importlib.util.spec_from_file_location("tablet_auto_sync", made.ROOT / "tools" / "auto_sync.py")
        sync = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"tablet_auto_sync": sync}):
            spec.loader.exec_module(sync)
        self.assertTrue(any(pattern.search(self.key.encode()) for name, pattern in sync.SECRET_PATTERNS if name == "tablet-key"))
        import logsetup
        self.assertNotIn(self.key, logsetup._KEYSHAPE.sub("", f"said {self.key} here"))

    def test_only_the_hash_of_the_key_is_kept(self):
        row = self.conn.execute("SELECT * FROM tablet_keys").fetchone()
        self.assertNotIn(self.key, [str(value) for value in tuple(row)])
        self.assertEqual(row["key_hash"], hashlib.sha256(self.key.encode()).hexdigest())
        self.assertIsNone(row["last_used_at"])
        self.books()
        self.assertIsNotNone(self.conn.execute("SELECT last_used_at FROM tablet_keys").fetchone()[0])


class Books(TabletCase):
    def test_only_own_books_are_listed_and_given(self):
        own, _ = self.file("Harbour", b"%PDF harbour", authors='["Ines Varga"]', year=1999)
        others = [self.file("Private of another", b"%PDF two", MEMBER)[0], self.file("Public of another", b"%PDF three", MEMBER, visibility="public")[0]]
        trashed = self.file("Trash", b"%PDF four", deleted_at=made.WHEN)[0]
        self.assertEqual([(row[0], row[1], row[2], row[5]) for row in self.books()], [("Harbour", "Ines Varga", "1999", own)])
        for item in (*others, trashed, str(uuid.uuid4())):
            self.assertEqual(self.get(f"/tablet/items/{item}/file")[0], 404)

    def test_a_book_keeps_its_bytes(self):
        data = b"%PDF " + bytes(range(256)) * 999
        item, digest = self.file("Harbour", data)
        status, headers, found = self.get(f"/tablet/items/{item}/file")
        self.assertEqual((status, hashlib.sha256(found).hexdigest()), (200, digest))
        self.assertIn("no-store", headers["cache-control"])
        self.assertEqual(self.get(f"/tablet/items/{item}/file", Range="bytes=5-9")[2], data[5:10])

    def test_the_tablet_can_check_a_book(self):
        item, digest = self.file("Harbour", b"%PDF harbour", extension="PDF")
        status, headers, data = self.get(f"/tablet/items/{item}/sum")
        self.assertEqual((status, data, headers["cache-control"]), (200, f"{digest} pdf\n".encode(), "private, no-store"))
        other, _ = self.file("Private of another", b"%PDF two", MEMBER)
        self.assertEqual([self.get(f"/tablet/items/{other}/sum")[0], self.get(f"/tablet/items/{item}/sum", "")[0]], [404, 401])

    def test_the_list_says_what_kind_of_book_it_is(self):
        self.file("Harbour", b"%PDF harbour", extension="PDF")
        self.file("Orchard", b"epub", extension="epub")
        self.assertEqual({row[0]: row[6] for row in self.books()}, {"Harbour": "pdf", "Orchard": "epub"})

    def test_the_same_file_is_listed_one_time(self):
        self.file("Harbour", b"%PDF same")
        self.file("Harbour, second entry", b"%PDF same", MEMBER)
        self.conn.execute("UPDATE items SET owner_id=?", (OWNER,))
        self.conn.commit()
        self.assertEqual(len(self.books()), 1)

    def test_only_the_exact_tablet_file_is_linked(self):
        _, digest = self.file("Harbour", b"%PDF harbour")
        self.file("Orchard", b"%PDF orchard")
        ledger = made.sqlite3.connect(self.path.with_name("identity.sqlite3"))
        ledger.executescript(made.LEDGER)
        for document, kind, sum_, is_whole in (("same", "pdf", digest, 1), ("other", "pdf", "f" * 64, 1), ("part", "pdf", digest, 0)):
            ledger.execute("INSERT INTO originals VALUES(?,?,1,1,?,?,?)", (document, kind, sum_, is_whole, made.WHEN))
            ledger.execute("INSERT INTO latest VALUES(?,?,1,1)", (document, kind))
        ledger.commit()
        self.assertEqual([(row[0], row[3]) for row in self.books()], [("Harbour", ["same"]), ("Orchard", [])])
        ledger.execute("CREATE TABLE listed(document TEXT PRIMARY KEY, kind TEXT, size INTEGER, sha256 TEXT, read_at TEXT)")
        ledger.executemany("INSERT INTO listed VALUES(?,'pdf',1,?,?)", [("only on the tablet", digest, made.WHEN), ("same", digest, made.WHEN)])
        ledger.commit()
        self.assertEqual([row[3] for row in self.books()], [["same", "only on the tablet"], []])
        ledger.execute("UPDATE facts SET value='2' WHERE name='account'")
        ledger.commit()
        ledger.close()
        self.assertEqual([row[3] for row in self.books()], [[], []])

    def test_file_names_and_checksums_stay_in_the_library(self):
        _, digest = self.file("Harbour", b"%PDF harbour", description="a private remark")
        text = self.get("/tablet/catalogue")[2].decode()
        for private in ("secret name", digest, "a private remark"):
            self.assertNotIn(private, text)

    def test_a_busy_database_does_not_stop_reading(self):
        item, _ = self.file("Harbour", b"%PDF harbour")
        busy = made.sqlite3.connect(self.server.DB_PATH, isolation_level=None)
        self.addCleanup(busy.close)
        busy.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        self.assertEqual([self.get(path)[0] for path in ("/tablet/catalogue", f"/tablet/items/{item}/file")], [200, 200])
        self.assertLess(time.monotonic() - started, 4)
        busy.execute("ROLLBACK")

    def test_a_head_request_has_no_body(self):
        self.file("Harbour", b"%PDF harbour")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(connection.close)
        for method in ("HEAD", "GET"):
            connection.request(method, "/api/v2/tablet/catalogue", headers={"Authorization": f"Bearer {self.key}"})
            answer = connection.getresponse()
            self.assertEqual((answer.status, bool(answer.read())), (200, method == "GET"))

    def test_the_tablet_gets_the_wide_handwriting_of_its_own_account(self):
        notes = made.Notes(self.home / "ink.sqlite3")
        for owner, text in ((OWNER, "港口 笔记, abc"), (MEMBER, "别人的字")):
            page = notes.page(notes.document("Notes", "notebook", owner), ink=True)
            notes.guess(page, text, language="zh-Hans")
            notes.guess(page, "harbour", language="en")
        notes.conn.commit()
        self.assertEqual(json.loads(self.get("/tablet/handwriting")[2]), {"version": 1, "pages": []})
        with patch.object(self.tablet.paper_index, "_place", self.home / "ink.sqlite3"):
            status, headers, data = self.get("/tablet/handwriting")
            self.assertEqual((status, [row[1:] for row in json.loads(data)["pages"]]), (200, [["Notes", 1, "港口笔记"]]))
            self.assertEqual(self.get("/tablet/handwriting", If_None_Match=headers["etag"])[0], 304)
        self.assertEqual(self.get("/tablet/handwriting", "")[0], 401)

    def test_an_unchanged_catalogue_is_not_sent_again(self):
        self.file("Harbour", b"%PDF harbour")
        tag = self.get("/tablet/catalogue")[1]["etag"]
        for known in (tag, f"W/{tag}"):
            self.assertEqual(self.get("/tablet/catalogue", If_None_Match=known)[::2], (304, b""))
        self.file("Orchard", b"%PDF orchard")
        self.assertEqual(self.get("/tablet/catalogue", If_None_Match=tag)[0], 200)


class Commands(TabletCase):
    def run_command(self, command: str, /, **said) -> tuple[int, str]:
        with patch.dict(sys.modules, {"server": self.server}), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            spec = importlib.util.spec_from_file_location("tablet_admin_cli", made.ROOT / "babel" / "admin_cli.py")
            cli = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cli)
            return getattr(cli, command)(Namespace(**{"send": False, **said})), out.getvalue()

    def test_the_key_is_only_in_the_file(self):
        output = Path(tempfile.mkdtemp(dir=self.home)) / "key"
        code, said = self.run_command("add_tablet", username="librarian", name="Paper Pro", output=str(output))
        key = output.read_text()
        self.assertEqual((code, self.get("/tablet/catalogue", key)[0]), (0, 200))
        self.assertNotIn(key, said + self.run_command("list_tablets")[1])
        self.assertEqual(self.run_command("add_tablet", username="librarian", name="Again", output=str(output))[0], 2)
        self.assertEqual(output.read_text(), key)
        name = self.conn.execute("SELECT id FROM tablet_keys WHERE key_hash=?", (hashlib.sha256(key.encode()).hexdigest(),)).fetchone()[0]
        self.assertEqual((self.run_command("cancel_tablet", id=name)[0], self.get("/tablet/catalogue", key)[0]), (0, 401))

    def test_a_key_is_not_written_where_it_could_be_published(self):
        checkout = Path(tempfile.mkdtemp(dir=self.home))
        (checkout / ".git").mkdir()
        (checkout / "deep").mkdir()
        for folder in (made.ROOT, made.ROOT / "babel", self.server.DATA_DIR, checkout, checkout / "deep"):
            output = folder / f"key-{uuid.uuid4()}"
            with self.subTest(folder.name):
                self.assertEqual(self.run_command("add_tablet", username="librarian", name="Paper Pro", output=str(output))[0], 2)
                self.assertFalse(output.exists())
        self.assertEqual(self.conn.execute("SELECT count(*) FROM tablet_keys").fetchone()[0], 1)

    def test_a_name_in_any_script_can_be_listed(self):
        self.add(OWNER, "我的平板")
        code, said = self.run_command("list_tablets")
        self.assertEqual((code, said.isascii(), len(said.splitlines())), (0, True, 2))

    def test_an_account_without_the_library_gets_no_key(self):
        output = Path(tempfile.mkdtemp(dir=self.home)) / "key"
        for name in ("guest", "nobody"):
            self.assertEqual(self.run_command("add_tablet", username=name, name="Paper Pro", output=str(output))[0], 2)
        self.assertFalse(output.exists())


class Sending(TabletCase):
    def setUp(self):
        super().setUp()
        self.home_of_files = self.server.DATA_DIR / "tablet-inbox"
        shutil.rmtree(self.home_of_files, ignore_errors=True)
        inbox = self.server.tablet.tablet_inbox
        for held in (inbox._held, inbox._today, inbox._turns):
            held.clear()
        self.enterContext(patch.object(inbox, "LEAST_FREE", 0))
        self.inbox, self.name = inbox, str(uuid.uuid4())
        self.reading = self.key
        self.key = self.tablet.add_key(self.conn, OWNER, "Paper Pro", self.server.now_iso(), True)[1]
        self.conn.commit()

    def post(self, path: str, data: bytes = b"", key: str | None = None, sum_: str | None = None, method: str = "POST", **more) -> tuple[int, str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        guard = "tablet-1234567890-1234567890"
        connection.request(method, "/api/v2/tablet/inbox" + path, data, {
            "Authorization": f"Bearer {self.key if key is None else key}", "Cookie": f"babel_csrf={guard}", "X-CSRF-Token": guard,
            "X-Sum": hashlib.sha256(data).hexdigest() if sum_ is None else sum_, **{name.replace("_", "-"): value for name, value in more.items()}})
        answer = connection.getresponse()
        said = answer.status, answer.read().decode()
        connection.close()
        return said

    def held(self) -> dict[str, bytes]:
        return {path.relative_to(self.home_of_files / str(OWNER)).as_posix(): path.read_bytes() for path in self.home_of_files.rglob("*") if path.is_file()}

    def rows(self, *files: tuple[str, str, bytes]) -> bytes:
        return "".join(f"{name} {kind} {len(data)} 1700000000 {hashlib.sha256(data).hexdigest()}\n" for name, kind, data in files).encode()

    def test_one_key_reads_and_the_other_sends(self):
        item, _ = self.file("Harbour", b"%PDF harbour")
        for path in ("/tablet/catalogue", f"/tablet/items/{item}/file", f"/tablet/items/{item}/sum", "/items", "/admin/users", "/tablet/inbox/originals"):
            self.assertIn(self.get(path)[0], (401, 404))
        self.assertEqual(self.post(f"/notes/{self.name}.metadata", b"{}", key=self.reading)[0], 404)
        self.assertEqual(self.post(f"/notes/{self.name}.metadata", b"{}", key="")[0], 401)
        self.assertEqual(self.post(f"/notes/{self.name}.metadata", b"{}")[:2], (200, "ok\n"))
        self.assertEqual(self.held(), {f"notes/{self.name}.metadata": b"{}"})

    def test_a_cancelled_or_suspended_key_sends_nothing(self):
        self.tablet.revoke_all(self.conn, OWNER, self.server.now_iso())
        self.conn.commit()
        self.assertEqual((self.post(f"/notes/{self.name}.metadata", b"{}")[0], self.home_of_files.exists()), (401, False))

    def test_the_list_of_documents_is_kept_and_checked(self):
        listing = f"{self.name}\n{uuid.uuid4()}\n".encode()
        self.assertEqual(self.post("/documents", listing)[:2], (200, "ok\n"))
        for wrong in (b"", b"../x\n", f"{self.name} more\n".encode()):
            self.assertEqual(self.post("/documents", wrong)[0], 400)
        self.assertEqual(self.held()["documents.txt"], listing)
        self.assertEqual(self.post("/documents", listing, key=self.reading)[0], 404)

    def test_only_known_names_are_kept(self):
        good = (f"{self.name}.metadata", f"{self.name}.content", f"{self.name}.pagedata", f"{self.name}/{uuid.uuid4()}.rm", f"{self.name}/12-metadata.json", f"{self.name}.highlights/{uuid.uuid4()}.json", f"{self.name}/{uuid.uuid4()}/{uuid.uuid4()}.png")
        for name in good:
            self.assertEqual(self.post(f"/notes/{name}", b"x")[0], 200, name)
        for name in (
            "../../user-library.sqlite3", f"{self.name}/../../x.rm", f"{self.name}/%2e%2e/x.rm", f"{self.name}\\x.rm", f"{self.name}.pdf", f"{self.name}.metadata/", f"{self.name}.metadata%00", "C:/x.rm",
            f"{self.name}.metadata:stream", f"{self.name.upper()}.metadata", f"{self.name}/123456.rm", "", "con.metadata", f"{self.name}.metadata%0a",
            f"{self.name}/{uuid.uuid4()}/{uuid.uuid4()}.svg", f"{self.name}/{uuid.uuid4()}/x.png", f"{self.name}/{uuid.uuid4()}/{uuid.uuid4()}/{uuid.uuid4()}.png",
        ):
            self.assertEqual(self.post(f"/notes/{name}", b"x")[0], 404, name)
        self.assertEqual(set(self.held()), {f"notes/{name}" for name in good})

    def test_a_file_that_is_not_whole_or_too_large_is_refused(self):
        path = f"/notes/{self.name}.metadata"
        self.assertEqual(self.post(path, b"{}", sum_="0" * 64)[0], 400)
        self.assertEqual(self.post(path, b"{}", sum_="")[0], 400)
        with patch.object(self.inbox, "MOST_BODY", 10):
            self.assertEqual(self.post(path, b"x" * 11)[0], 413)
        for name, limit in (("MOST_HELD", 507), ("MOST_FILES", 507), ("MOST_A_DAY", 429)):
            with patch.object(self.inbox, name, 0):
                self.assertEqual(self.post(path, b"{}")[0], limit, name)
        with patch.object(self.inbox, "LEAST_FREE", 1 << 62):
            self.assertEqual(self.post(path, b"{}")[0], 507)
        self.assertFalse(self.home_of_files.exists() and self.held())

    def test_the_library_asks_only_for_files_that_it_does_not_have(self):
        here, new, cut = b"%PDF here\n%%EOF", b"%PDF new\n%%EOF", b"%PDF two pages on one\n%%EOF"
        self.file("Harbour", here)
        self.file("Private of another", b"%PDF theirs\n%%EOF", MEMBER)
        made_from = self.file("Cut", b"%PDF single pages\n%%EOF")[1]
        self.conn.execute("INSERT INTO page_cuts(sha256,status,made,available_at,created_at) VALUES(?,'cut',?,?,?)", (hashlib.sha256(cut).hexdigest(), made_from, made.WHEN, made.WHEN))
        known = str(uuid.uuid4())
        self.conn.execute("INSERT INTO remarkable_documents(id,status,available_at,created_at) VALUES(?,'left_out',?,?)", (known, made.WHEN, made.WHEN))
        self.conn.commit()
        ids = [str(uuid.uuid4()) for _ in range(5)]
        data = self.rows((ids[0], "pdf", here), (ids[1], "pdf", new), (ids[2], "pdf", new), (ids[3], "pdf", cut), (known, "pdf", b"private paper"), (ids[4], "pdf", b"%PDF theirs\n%%EOF"))
        self.assertEqual(self.post("/originals", data), (200, f"{ids[1]}.pdf\n{ids[4]}.pdf\n"))
        self.assertEqual(self.held()["originals.txt"], data)
        self.assertEqual(self.post("/originals", data + b"../x pdf 1 1 " + b"0" * 64)[0], 400)

    def send_book(self, data: bytes, kind: str = "pdf", size: int = 1, start: str = "ask") -> list[str]:
        mebibyte, address, said = 1024 * 1024, f"/books/{self.name}.{kind}/{hashlib.sha256(data).hexdigest()}/{len(data)}", []
        at = self.post(f"{address}/{start}")[1].strip()
        said.append(at)
        while at.isdigit():
            at = self.post(f"{address}/{at}", data[int(at):int(at) + size * mebibyte])[1].strip()
            said.append(at)
        return said

    def test_a_large_book_comes_in_parts_and_goes_on_where_it_stopped(self):
        data = b"%PDF " + bytes(range(256)) * 10_000 + b"\n%%EOF"
        digest, mebibyte = hashlib.sha256(data).hexdigest(), 1024 * 1024
        address = f"/books/{self.name}.pdf/{digest}/{len(data)}"
        self.assertEqual(self.post(f"{address}/0", data[:mebibyte]), (200, f"{mebibyte}\n"))
        for at, part in ((0, data[:mebibyte]), (2 * mebibyte, data[2 * mebibyte:]), (mebibyte, b""), (mebibyte, data[mebibyte:mebibyte + 5]), (mebibyte, data[mebibyte:] + b"more")):
            self.assertEqual(self.post(f"{address}/{at}", part)[0], 409)
        self.assertEqual(self.send_book(data), [str(mebibyte), str(2 * mebibyte), "have"])
        self.assertEqual({name: hashlib.sha256(held).hexdigest() for name, held in self.held().items()}, {f"books/{self.name}.pdf": digest})
        self.assertEqual(self.send_book(data), ["have"])

    def test_the_pages_of_an_epub_lie_apart_from_the_books(self):
        data = b"%PDF " + b"y" * (1024 * 1024) + b"\n%%EOF"
        address = f"/renderings/{self.name}.pdf/{hashlib.sha256(data).hexdigest()}/{len(data)}"
        said = [self.post(f"{address}/ask", b""), self.post(f"{address}/0", data[:1024 * 1024]), self.post(f"{address}/{1024 * 1024}", data[1024 * 1024:]), self.post(f"{address}/ask", b"")]
        self.assertEqual(said, [(200, "0\n"), (200, f"{1024 * 1024}\n"), (200, "have\n"), (200, "have\n")])
        self.assertEqual(self.held(), {f"renderings/{self.name}.pdf": data})
        self.assertEqual(self.post(f"/renderings/{self.name}.pdf/{'0' * 64}/{129 * 1024 * 1024}/ask", b"")[0], 400)
        self.assertEqual(self.post(f"/renderings/{self.name}.epub/{'0' * 64}/9/ask", b"")[0], 404)

    def test_a_part_that_was_cut_off_is_taken_back_to_a_whole_step(self):
        data = b"%PDF " + b"x" * (2 * 1024 * 1024) + b"\n%%EOF"
        part = self.home_of_files / str(OWNER) / "parts" / f"{self.name}.pdf.{hashlib.sha256(data).hexdigest()}"
        part.parent.mkdir(parents=True)
        part.write_bytes(data[:1024 * 1024 + 77])
        self.assertEqual(self.send_book(data)[0], str(1024 * 1024))
        self.assertEqual(self.held(), {f"books/{self.name}.pdf": data})

    def test_a_book_with_the_wrong_sum_or_without_its_end_is_not_kept(self):
        data = b"%PDF words"
        address = f"/books/{self.name}.pdf/{hashlib.sha256(data).hexdigest()}/{len(data)}"
        self.assertEqual(self.post(f"{address}/0", data)[0], 400)
        self.assertEqual(self.post(f"/books/{self.name}.pdf/{'0' * 64}/{len(data)}/0", data)[0], 400)
        self.assertEqual(self.held(), {})

    def test_one_tablet_sends_one_thing_at_a_time_and_a_slow_one_is_cut_off(self):
        path = f"/api/v2/tablet/inbox/notes/{self.name}.metadata"
        guard = "tablet-1234567890-1234567890"
        slow = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(slow.close)
        with patch.object(self.inbox, "PATIENCE_SECONDS", 1.5):
            slow.putrequest("POST", path)
            for name, value in {"Authorization": f"Bearer {self.key}", "Cookie": f"babel_csrf={guard}", "X-CSRF-Token": guard, "X-Sum": "0" * 64, "Content-Length": str(1 << 20)}.items():
                slow.putheader(name, value)
            slow.endheaders()
            time.sleep(0.6)
            self.assertEqual(self.post(f"/notes/{self.name}.metadata", b"{}")[0], 429)
            self.assertEqual(slow.getresponse().status, 408)
        self.assertEqual(self.post(f"/notes/{self.name}.metadata", b"{}")[0], 200)

    def test_the_time_limit_does_not_stay_on_a_connection_that_others_use_next(self):
        guard = "tablet-1234567890-1234567890"
        shared = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(shared.close)
        with patch.object(self.inbox, "PATIENCE_SECONDS", 0.4):
            shared.request("POST", f"/api/v2/tablet/inbox/notes/{self.name}.metadata", b"{}", {
                "Authorization": f"Bearer {self.key}", "Cookie": f"babel_csrf={guard}", "X-CSRF-Token": guard, "X-Sum": hashlib.sha256(b"{}").hexdigest()})
            self.assertEqual(shared.getresponse().read(), b"ok\n")
            before = shared.sock
            time.sleep(0.9)
            shared.request("GET", "/api/v2/tablet/catalogue", headers={"Authorization": f"Bearer {self.reading}"})
            self.assertEqual(shared.getresponse().status, 200)
            self.assertIs(shared.sock, before)

    def test_a_list_with_a_time_from_the_future_is_refused(self):
        self.assertEqual(self.post("/originals", f"{self.name} pdf 5 999999999999 {'0' * 64}\n".encode())[0], 400)

    def test_the_log_does_not_name_what_was_sent(self):
        with self.assertLogs("access", "INFO") as log:
            self.send_book(b"%PDF new\n%%EOF")
            self.post(f"/notes/{self.name}.metadata", b"{}")
            time.sleep(0.2)
        self.assertNotIn(self.name, "\n".join(log.output))
        self.assertIn("/tablet/inbox/books/…", "\n".join(log.output))

    def test_a_body_can_come_as_text(self):
        ink = bytes(range(256)) * 40
        path, digest = f"/notes/{self.name}/1.rm", hashlib.sha256(ink).hexdigest()
        self.assertEqual(self.post(path, base64.b64encode(ink), sum_=digest, X_Encoding="base64")[0], 200)
        self.assertEqual(self.held(), {f"notes/{self.name}/1.rm": ink})
        for body in (b"not*base64", base64.b64encode(ink)[:-3]):
            self.assertEqual(self.post(path, body, sum_=digest, X_Encoding="base64")[0], 400)
        with patch.object(self.inbox, "MOST_BODY", 12):
            self.assertEqual(self.post(path, base64.b64encode(b"x" * 13), sum_=digest, X_Encoding="base64")[0], 413)

    def test_the_folders_have_the_rights_of_the_data_folder(self):
        import os
        with patch.object(os, "mkdir", wraps=os.mkdir) as made:
            self.assertEqual(self.post(f"/notes/{self.name}/1.rm", b"ink")[0], 200)
        self.assertTrue(made.call_args_list)
        self.assertEqual({call.args[1] if len(call.args) > 1 else 0o777 for call in made.call_args_list}, {0o777})

    def test_nothing_that_arrives_changes_the_library(self):
        before = [tuple(row) for table in ("items", "item_files", "remarkable_documents") for row in self.conn.execute(f"SELECT * FROM {table}")]
        self.send_book(b"%PDF new\n%%EOF")
        self.post(f"/notes/{self.name}.metadata", b"{}")
        self.assertEqual([tuple(row) for table in ("items", "item_files", "remarkable_documents") for row in self.conn.execute(f"SELECT * FROM {table}")], before)

    def test_an_old_table_gets_the_new_column_and_old_keys_only_read(self):
        self.conn.execute("ALTER TABLE tablet_keys DROP COLUMN can_send")
        self.conn.commit()
        self.server.init_db()
        self.assertEqual({row[0] for row in self.conn.execute("SELECT can_send FROM tablet_keys")}, {0})


if __name__ == "__main__":
    unittest.main()
