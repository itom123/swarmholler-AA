from __future__ import annotations

import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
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
            return getattr(cli, command)(Namespace(**said)), out.getvalue()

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


if __name__ == "__main__":
    unittest.main()
