import re
import secrets
import time


LIFETIME = 600
ATTEMPTS = 5


def init_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS account_codes (
        email TEXT NOT NULL,
        purpose TEXT NOT NULL,
        issued INTEGER NOT NULL,
        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
        code_hash TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(email, issued)
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS account_codes_issued ON account_codes(issued)")


def _request(body, server):
    if isinstance(body, dict) and isinstance(body.get("email"), str):
        email = body["email"].strip().lower()
        purpose = body.get("purpose")
        if (purpose in ("register", "recover") and len(email) <= 254
                and re.fullmatch(r"[a-z0-9_+%.'-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email)):
            return email, purpose
    raise server.ApiError(400, "bad_request", "Check the email address and request type.")


def _begin(conn):
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    return int(time.time())


def _account(conn, email):
    return conn.execute("SELECT id, status, password_hash FROM users WHERE email=?", (email,)).fetchone()


def _proof(code, user):
    return code + ":" + (user["password_hash"] if user else "")


def start(conn, body, server):
    email, purpose = _request(body, server)
    now = _begin(conn)
    conn.execute("DELETE FROM account_codes WHERE issued<=?", (now - 3600,))
    count, latest = conn.execute("SELECT count(*), max(issued) FROM account_codes WHERE email=?", (email,)).fetchone()
    if count >= 5 or (latest is not None and now - latest < 60):
        raise server.ApiError(429, "slow_down", "Wait before you request another code.")
    user = _account(conn, email)
    code = f"{secrets.randbelow(100_000_000):08d}"
    eligible = (purpose == "register" and not user) or (purpose == "recover" and user and user["status"] == "active")
    digest = server.ARGON.hash(_proof(code, user) if eligible else secrets.token_hex(32))
    conn.execute("UPDATE account_codes SET code_hash=NULL WHERE email=? AND purpose=?", (email, purpose))
    conn.execute("INSERT INTO account_codes(email,purpose,issued,user_id,code_hash) VALUES(?,?,?,?,?)",
                 (email, purpose, now, user["id"] if user else None, digest))
    if eligible:
        server.enqueue_mail(conn, "account_code", email, {"code": code, "purpose": purpose})
    return {"ok": True}


def _verify(conn, email, purpose, code, server):
    invalid = server.ApiError(400, "invalid_code", "Request a new code or check the one you entered.")
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code):
        raise invalid
    now = _begin(conn)
    row = conn.execute("""SELECT * FROM account_codes WHERE email=? AND purpose=? AND issued>?
                          AND code_hash IS NOT NULL AND attempts<?""", (email, purpose, now - LIFETIME, ATTEMPTS)).fetchone()
    if not row:
        raise invalid
    user = _account(conn, email)
    try:
        matches = server.ARGON.verify(row["code_hash"], _proof(code, user))
    except server.VerificationError:
        matches = False
    if not matches:
        conn.execute("UPDATE account_codes SET attempts=attempts+1 WHERE email=? AND issued=?", (email, row["issued"]))
        conn.commit()
        raise invalid
    if purpose == "recover":
        if not user or user["status"] != "active" or user["id"] != row["user_id"]:
            raise invalid
    elif user or row["user_id"] is not None:
        raise invalid
    return user


def finish(conn, body, server):
    email, purpose = _request(body, server)
    user = _verify(conn, email, purpose, body.get("code"), server)
    password = body.get("password")
    weak = server.validate_password(password)
    if weak:
        raise server.ApiError(400, "weak_password", weak)
    if re.search(r"[\ud800-\udfff]", password):
        raise server.ApiError(400, "bad_request", "Check the password characters.")
    if purpose == "register":
        name = body.get("username")
        username = name.strip().lower() if isinstance(name, str) else ""
        if (not re.fullmatch(r"[a-z0-9_]{3,32}", username) or username in server.RESERVED_USERNAMES
                or conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone()):
            raise server.ApiError(409, "username_taken", "That username is not available.")
        uid = conn.execute("""INSERT INTO users(username,email,display_name,password_hash,account_scope,show_on_public_items)
                              VALUES(?,?,?,?,'shared',0)""", (username, email, username, server.ARGON.hash(password))).lastrowid
        conn.execute("INSERT INTO product_access(user_id,product,status) VALUES(?,'library','locked')", (uid,))
        server.audit(conn, uid, "registration.complete", "user", uid)
    else:
        uid = user["id"]
        now = server.now_iso()
        conn.execute("UPDATE users SET password_hash=?, updated_at=? WHERE id=?", (server.ARGON.hash(password), now, uid))
        conn.execute("UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (now, uid))
        conn.execute("""UPDATE password_reset_tokens SET revoked_at=? WHERE user_id=?
                        AND used_at IS NULL AND revoked_at IS NULL""", (now, uid))
        conn.execute("""UPDATE email_change_requests SET status='revoked', revoked_at=? WHERE user_id=?
                        AND status IN ('pending','verified')""", (now, uid))
        server.audit(conn, uid, "password.reset.complete", "user", uid)
    conn.execute("UPDATE account_codes SET code_hash=NULL WHERE email=?", (email,))
    return {"ok": True}
