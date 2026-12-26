from __future__ import annotations

import csv
import http.client
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


class StudioIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="babel-studio-test-")
        os.environ["BABEL_DATA_DIR"] = cls.tmp
        spec = importlib.util.spec_from_file_location("babel_server_studio_test", ROOT / "babel" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.mod
        spec.loader.exec_module(cls.mod)
        cls.mod.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        conn = sqlite3.connect(Path(cls.tmp) / "user-library.sqlite3")
        conn.row_factory = sqlite3.Row
        conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'admin_synth','admin@example.invalid','Admin','fake-secret','admin','active')")
        conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(2,'member_synth','member@example.invalid','Member','fake-member-secret','member','active')")
        conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility) VALUES('item-a',1,'book','=formula','[\"Author\"]','private')")
        conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES('file-a','item-a','uploads/item-a/original.txt','book.txt','txt','text/plain',4,substr(printf('%064d',0),1,64))")
        conn.commit()
        cls.tokens = {uid: cls.mod.make_session(conn, uid) for uid in (1, 2)}
        conn.commit()
        cls.conn = conn

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        os.environ.pop("BABEL_DATA_DIR", None)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, method, path, uid=None, body=None, csrf=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {"Accept": "application/json", "Connection": "close"}
        if uid is not None:
            headers["Cookie"] = f"babel_session={self.tokens[uid]}"
        if body is not None:
            headers["Content-Type"] = "application/json"
        if csrf and method not in ("GET", "HEAD") and uid is not None:
            token = "studio-csrf-token-1234567890"
            headers["Cookie"] = headers.get("Cookie", "") + f"; babel_csrf={token}"
            headers["X-CSRF-Token"] = token
        connection.request(method, path, None if body is None else json.dumps(body), headers=headers)
        response = connection.getresponse()
        raw = response.read()
        headers = {k.lower(): v for k, v in response.getheaders()}
        connection.close()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            payload = raw
        return response.status, payload, headers

    def query(self, uid=1, **body):
        return self.req("POST", "/api/v2/admin/database/query", uid=uid, body=body)

    def test_01_every_studio_route_rejects_visitor_and_member(self):
        routes = [
            ("GET", "/schema", None),
            ("GET", "/tables/items/rows", None),
            ("POST", "/query", {"sql": "SELECT 1"}),
            ("POST", "/export", {"format": "json", "table": "items"}),
            ("GET", "/backups", None),
            ("POST", "/backups", {}),
            ("GET", "/backups/bad/download", None),
        ]
        for method, suffix, body in routes:
            status, payload, _ = self.req(method, "/api/v2/admin/database" + suffix, body=body, csrf=False)
            if method == "POST":
                self.assertEqual(status, 403, (method, suffix, payload))
            else:
                self.assertEqual(status, 401, (method, suffix, payload))
            status, payload, _ = self.req(method, "/api/v2/admin/database" + suffix, uid=2, body=body)
            self.assertEqual(status, 403, (method, suffix, payload))

    def test_rejected_post_body_is_consumed_before_the_next_request(self):
        for path, expected in (("/api/v2/admin/database/query", 403), ("/api/jobs", 401)):
            with self.subTest(path=path):
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
                try:
                    connection.request("POST", path, json.dumps({"sql": "SELECT 1"}), {"Content-Type": "application/json"})
                    response = connection.getresponse()
                    response.read()
                    self.assertEqual(response.status, expected)
                    self.assertIsNotNone(connection.sock)
                    connection.request("GET", "/api/v2/client-state")
                    response = connection.getresponse()
                    response.read()
                    self.assertEqual(response.status, 200)
                finally:
                    connection.close()

    def test_02_schema_metadata_hides_fts_shadows(self):
        status, data, _ = self.req("GET", "/api/v2/admin/database/schema", uid=1)
        self.assertEqual(status, 200)
        names = {obj["name"] for obj in data["objects"]}
        self.assertIn("items", names)
        self.assertIn("items_fts", names)
        self.assertNotIn("items_fts_data", names)
        item = next(obj for obj in data["objects"] if obj["name"] == "items")
        self.assertIn("columns", item)
        self.assertIn("indexes", item)
        self.assertIn("foreign_keys", item)
        self.assertIn("journal_mode", data["file"])

    def test_03_rows_paging_sort_filter_and_mask_reveal(self):
        status, data, _ = self.req("GET", "/api/v2/admin/database/tables/users/rows?page=1&page_size=1&sort=id&dir=desc", uid=1)
        self.assertEqual(status, 200)
        self.assertEqual(data["page_size"], 1)
        self.assertEqual(data["rows"][0][data["columns"].index("password_hash")], "••••••••")
        status, data, _ = self.req("GET", "/api/v2/admin/database/tables/users/rows?fcol=username&fop=contains&fval=admin&reveal=1", uid=1)
        self.assertEqual(status, 200)
        self.assertEqual(data["rows"][0][data["columns"].index("password_hash")], "fake-secret")
        for op in ("eq", "ne", "contains", "starts", "gt", "lt", "is_null", "not_null"):
            params = {"fcol": "id", "fop": op, "fval": "1"}
            if op in ("is_null", "not_null"):
                params.pop("fval")
            status, _, _ = self.req("GET", "/api/v2/admin/database/tables/users/rows?" + urllib.parse.urlencode(params), uid=1)
            self.assertEqual(status, 200, op)
        for path in ("/tables/not_a_table/rows", "/tables/users/rows?sort=nope"):
            status, data, _ = self.req("GET", "/api/v2/admin/database" + path, uid=1)
            self.assertEqual(status, 404)
            self.assertEqual(data["error"]["code"], "not_found")

    def test_04_query_read_write_forbidden_and_audit(self):
        status, data, _ = self.query(sql="SELECT id,password_hash FROM users", mode="read")
        self.assertEqual(status, 200)
        self.assertEqual(data["elapsed_ms"] >= 0, True)
        self.assertEqual(data["rows"][0][1], "••••••••")
        for sql in ("INSERT INTO items(id,owner_id,kind,authors) VALUES('x',1,'book','[]')", "UPDATE items SET title='x'", "DELETE FROM items"):
            status, data, _ = self.query(sql=sql, mode="read")
            self.assertEqual(status, 400)
            self.assertEqual(data["error"]["code"], "studio_read_only")
        forbidden = ("ATTACH DATABASE 'x' AS x", "DETACH x", "PRAGMA journal_mode=DELETE", "VACUUM INTO 'x'", "CREATE TABLE x(a)", "DROP TABLE items", "SELECT 1; SELECT 2", "SELECT load_extension('x')")
        for mode in ("read", "write"):
            for sql in forbidden:
                status, data, _ = self.query(sql=sql, mode=mode, confirm_write=True)
                self.assertEqual(status, 400, (mode, sql, data))
                self.assertEqual(data["error"]["code"], "studio_forbidden_statement")
        status, data, _ = self.query(sql="UPDATE items SET title='new' WHERE id='item-a'", mode="write")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "studio_write_unconfirmed")
        status, data, _ = self.query(sql="UPDATE items SET title='changed' WHERE id='item-a'", mode="write", confirm_write=True)
        self.assertEqual(status, 200)
        self.assertEqual(data["changes"], 1)
        self.assertIsNotNone(data["backup"])
        status, data2, _ = self.query(sql="UPDATE items SET title='changed-again' WHERE id='item-a'", mode="write", confirm_write=True)
        self.assertEqual(status, 200)
        self.assertIsNone(data2["backup"])
        audits = self.conn.execute("SELECT * FROM audit_log WHERE action='database.write'").fetchall()
        self.assertTrue(audits)
        self.assertNotIn("changed-again", audits[-1]["detail_json"])

    def test_first_write_after_boot_is_backed_up(self):
        self.assertEqual(self.req("GET", "/api/v2/admin/database/schema", uid=1)[0], 200)
        booted = time.monotonic() - 60
        studio = self.mod._BABEL_STUDIO_API
        clock = types.SimpleNamespace(monotonic=lambda: time.monotonic() - booted)
        with patch.object(studio, "time", clock), patch.dict(studio._LAST_WRITE_BACKUPS, clear=True):
            status, data, _ = self.query(sql="UPDATE items SET visibility='private' WHERE id='item-a'", mode="write", confirm_write=True)
        self.assertEqual(status, 200)
        self.assertIsNotNone(data["backup"])

    def test_05_sql_error_timeout_and_export(self):
        status, data, _ = self.query(sql="SELECT * FROM no_such_table", mode="read")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "studio_sql_error")
        self.assertNotIn(str(Path(self.tmp)), data["error"]["message"])
        status, data, _ = self.query(sql="WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT x FROM c", mode="read")
        self.assertIn(status, (200, 408))
        if status == 408:
            self.assertEqual(data["error"]["code"], "studio_timeout")
        status, raw, headers = self.req("POST", "/api/v2/admin/database/export", uid=1, body={"format": "csv", "table": "items"})
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["content-type"])
        text = raw.decode("utf-8")
        self.assertIn("title", text)
        self.assertIn("changed", text)
        status, raw, headers = self.req("POST", "/api/v2/admin/database/export", uid=1, body={"format": "json", "table": "users"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(raw[0]["password_hash"], "••••••••")

    def test_06_backups_download_and_csrf(self):
        status, data, _ = self.req("POST", "/api/v2/admin/database/backups", uid=1, body={}, csrf=False)
        self.assertEqual(status, 403)
        status, data, _ = self.req("POST", "/api/v2/admin/database/backups", uid=1, body={})
        self.assertEqual(status, 201)
        self.assertRegex(data["id"], r"^library-[0-9A-Za-z-]+\.sqlite3$")
        status, raw, headers = self.req("GET", "/api/v2/admin/database/backups/" + data["id"] + "/download", uid=1)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/vnd.sqlite3")
        self.assertGreater(len(raw), 100)
        status, bad, _ = self.req("GET", "/api/v2/admin/database/backups/not-a-backup/download", uid=1)
        self.assertEqual(status, 404)
        self.assertEqual(bad["error"]["code"], "not_found")


    def test_07_title_edits_keep_search_index_consistent_and_old_trigger_migrates(self):
        for title in ("one two", "one two-three", "alpha-beta", "=formula"):
            status, data, _ = self.query(sql=f"UPDATE items SET title='{title}' WHERE id='item-a'", mode="write", confirm_write=True)
            self.assertEqual(status, 200, (title, data))
        check = sqlite3.connect(Path(self.tmp) / "user-library.sqlite3")
        try:
            check.execute("INSERT INTO items_fts(items_fts) VALUES('integrity-check')")
            check.executescript("""
                DROP TRIGGER items_fts_after_update;
                CREATE TRIGGER items_fts_after_update AFTER UPDATE ON items BEGIN
                  INSERT INTO items_fts(items_fts, rowid, title) VALUES ('delete', old.rowid, old.title);
                  INSERT INTO items_fts(rowid, title) VALUES (new.rowid, new.title);
                END;
            """)
        finally:
            check.close()
        self.mod.init_db()
        check = sqlite3.connect(Path(self.tmp) / "user-library.sqlite3")
        try:
            sql = check.execute("SELECT sql FROM sqlite_master WHERE name='items_fts_after_update'").fetchone()[0]
            self.assertIn("UPDATE OF", sql.upper())
            check.execute("INSERT INTO items_fts(items_fts) VALUES('integrity-check')")
        finally:
            check.close()

    def test_08_a_deleted_item_takes_along_what_belongs_to_it(self):
        sha256 = "b" * 64
        self.conn.execute("INSERT INTO items(id,owner_id,kind) VALUES('item-b',2,'book')")
        self.conn.execute("INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES('file-b','item-b','uploads/item-b/original.txt','b.txt','txt','text/plain',4,?)", (sha256,))
        self.conn.execute("INSERT INTO reading_names(user_id,sha256,book_id) VALUES(2,?,'item-b')", (sha256,))
        self.conn.execute("INSERT INTO reading_shelf(user_id,sha256,book,updated_at) VALUES(2,?,'{}','2026-12-26T00:00:00Z')", (sha256,))
        self.conn.commit()
        status, _, _ = self.query(sql="DELETE FROM items WHERE id='item-b'", mode="write", confirm_write=True)
        left = [self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE sha256=?", (sha256,)).fetchone()[0] for table in ("item_files", "reading_names", "reading_shelf")]
        self.assertEqual((status, left), (200, [0, 0, 0]))


if __name__ == "__main__":
    unittest.main()
