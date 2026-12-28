import importlib.util
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


BABEL = Path(__file__).resolve().parent / "babel"
EMAIL = "player@example.invalid"
PASSWORD = "a synthetic passphrase"


class SharedAccountsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("shared_accounts_server_test", BABEL / "server.py")
        cls.server = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.server
        cls.addClassCleanup(sys.modules.pop, spec.name)
        spec.loader.exec_module(cls.server)
        import shared_accounts
        cls.accounts = shared_accounts
        cls.server.ARGON = cls.server.QueuedHasher(time_cost=1, memory_cost=1024, parallelism=1)

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript((BABEL / "schema.sql").read_text(encoding="utf-8"))
        self.accounts.init_schema(self.db)
        self.mail = self.enterContext(patch.object(self.server, "enqueue_mail"))
        self.clock = self.enterContext(patch.object(self.accounts, "time"))
        self.clock.time.return_value = 10000
        self.body = {"purpose": "register", "email": EMAIL, "username": "Player", "password": PASSWORD}

    def call(self, action, **changes):
        with self.db:
            return action(self.db, self.body | changes, self.server)

    def reject(self, action, error, **changes):
        with self.assertRaises(self.server.ApiError) as caught:
            self.call(action, **changes)
        self.assertEqual(caught.exception.code, error)

    def issue(self):
        self.assertEqual(self.call(self.accounts.start), {"ok": True})
        self.body["code"] = self.mail.call_args.args[3]["code"]

    def member(self):
        self.db.execute("INSERT INTO users(username,email,display_name,password_hash) VALUES('member',?,'Member','old')", (EMAIL,))
        self.db.commit()
        self.body["purpose"] = "recover"
        del self.body["username"]

    def test_registration_is_locked_and_leaves_waitlist_alone(self):
        self.db.execute("""INSERT INTO waitlist_requests(display_name,email,desired_username,status)
                           VALUES('Reader',?,'reader','approved')""", (EMAIL,))
        with patch.object(self.accounts.secrets, "randbelow", return_value=42):
            self.call(self.accounts.start, email=" Player@EXAMPLE.invalid ")
        self.mail.assert_called_once_with(self.db, "account_code", EMAIL, {"code": "00000042", "purpose": "register"})
        self.body["code"] = "00000042"
        self.assertTrue(self.db.execute("SELECT code_hash FROM account_codes").fetchone()[0].startswith("$argon2"))
        self.reject(self.accounts.finish, "invalid_code", purpose="recover")
        self.reject(self.accounts.finish, "invalid_code", email="another@example.invalid")
        self.reject(self.accounts.finish, "weak_password", password="short")
        self.reject(self.accounts.finish, "bad_request", password=PASSWORD + "\ud800")
        self.reject(self.accounts.finish, "username_taken", username="admin")
        self.call(self.accounts.finish)
        row = self.db.execute("SELECT * FROM users").fetchone()
        self.assertEqual((row["username"], row["account_scope"], row["role"]), ("player", "shared", "member"))
        self.assertTrue(self.server.ARGON.verify(row["password_hash"], PASSWORD))
        self.assertEqual(tuple(self.db.execute("SELECT * FROM product_access").fetchone()), (row["id"], "library", "locked"))
        self.assertEqual(tuple(self.db.execute("SELECT status,registered_user_id FROM waitlist_requests").fetchone()), ("approved", None))
        self.reject(self.accounts.finish, "invalid_code")

    def test_existing_invitation_is_used_only_on_application(self):
        self.issue()
        self.call(self.accounts.finish)
        user = self.db.execute("SELECT * FROM users").fetchone()
        with self.db:
            self.db.execute("DELETE FROM product_access")
            self.db.execute("INSERT INTO waitlist_requests(display_name,email,desired_username,status) VALUES('Reader',?,'reader','approved')", (EMAIL,))
            self.db.execute("INSERT INTO invitations(waitlist_id,email,token_hash,expires_at) VALUES(1,?,?,?)", (EMAIL, "a" * 64, self.server.iso_after(hours=1)))
        self.assertEqual(self.server.library_access(self.db, user), "locked")
        with self.db:
            self.assertEqual(self.server.apply_for_library(self.db, user, ""), "granted")
        self.assertIsNotNone(self.db.execute("SELECT used_at FROM invitations").fetchone()[0])
        self.assertEqual(self.db.execute("SELECT registered_user_id FROM waitlist_requests").fetchone()[0], user["id"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)

    def test_no_partial_registration_on_access_failure(self):
        self.issue()
        self.db.execute("""CREATE TRIGGER deny BEFORE INSERT ON product_access
                           BEGIN SELECT RAISE(ABORT,'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.call(self.accounts.finish)
        self.assertIsNone(self.db.execute("SELECT id FROM users").fetchone())
        self.db.execute("DROP TRIGGER deny")
        self.call(self.accounts.finish)

    def test_reset_revokes_sessions_and_tokens_but_preserves_membership(self):
        self.member()
        for _ in range(2):
            self.server.make_session(self.db, 1)
        self.db.execute("INSERT INTO password_reset_tokens(user_id,token_hash,expires_at) VALUES(1,?,?)",
                        ("a" * 64, self.server.iso_after(hours=1)))
        self.db.execute("""INSERT INTO email_change_requests(user_id,old_email,new_email,token_hash,expires_at)
                           VALUES(1,?,'new@example.invalid',?,?)""", (EMAIL, "b" * 64, self.server.iso_after(hours=1)))
        self.issue()
        self.call(self.accounts.finish)
        self.reject(self.accounts.finish, "invalid_code")
        row = self.db.execute("SELECT * FROM users").fetchone()
        self.assertEqual((row["username"], row["account_scope"]), ("member", "library"))
        self.assertTrue(self.server.ARGON.verify(row["password_hash"], PASSWORD))
        self.assertIsNone(self.db.execute("SELECT * FROM product_access").fetchone())
        for table in ("sessions", "password_reset_tokens", "email_change_requests"):
            self.assertIsNone(self.db.execute(f"SELECT id FROM {table} WHERE revoked_at IS NULL").fetchone())

    def test_reset_code_does_not_survive_password_change(self):
        self.member()
        self.issue()
        self.db.execute("UPDATE users SET password_hash='changed'")
        self.db.commit()
        self.reject(self.accounts.finish, "invalid_code")

    def test_wrong_attempts_survive_error_rollback(self):
        self.issue()
        wrong = f"{(int(self.body['code']) + 1) % 100_000_000:08d}"
        for _ in range(5):
            self.reject(self.accounts.finish, "invalid_code", code=wrong)
        self.reject(self.accounts.finish, "invalid_code")

    def test_resend_supersedes_code_and_expiry_is_strict(self):
        with patch.object(self.accounts.secrets, "randbelow", side_effect=[1, 2]):
            self.issue()
            self.clock.time.return_value += 60
            self.issue()
        self.reject(self.accounts.finish, "invalid_code", code="00000001")
        self.clock.time.return_value += 600
        self.reject(self.accounts.finish, "invalid_code")

    def test_same_response_and_throttle_even_without_mail(self):
        self.member()
        self.body["purpose"] = "register"
        for _ in range(5):
            self.assertEqual(self.call(self.accounts.start), {"ok": True})
            self.reject(self.accounts.start, "slow_down", email=EMAIL.upper(), purpose="recover")
            self.clock.time.return_value += 60
        self.reject(self.accounts.start, "slow_down")
        self.clock.time.return_value += 3300
        self.db.execute("UPDATE users SET status='suspended'")
        self.assertEqual(self.call(self.accounts.start, purpose="recover"), {"ok": True})
        self.assertEqual(self.call(self.accounts.start, purpose="recover", email="unknown@example.invalid"), {"ok": True})
        self.mail.assert_not_called()

    def test_invalid_input(self):
        self.reject(self.accounts.start, "bad_request", email="invalid")
        self.reject(self.accounts.start, "bad_request", purpose=[])
        self.reject(self.accounts.finish, "invalid_code", code=12345678)
        self.reject(self.accounts.finish, "invalid_code", code="１２３４５６７８")


if __name__ == "__main__":
    unittest.main()
