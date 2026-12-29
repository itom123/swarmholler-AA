"""Host-local operator CLI for The Library of Babel. No HTTP exposure.

Usage:
  python babel/admin_cli.py create-admin --username admin --email you@example.com --display-name Librarian [--password-stdin] [--additional]
  python babel/admin_cli.py list-users
  python babel/admin_cli.py purge-expired
  python babel/admin_cli.py add-tablet --username librarian --name "Paper Pro" --output FILE
  python babel/admin_cli.py add-tablet --username librarian --name "Paper Pro" --send --output FILE
  python babel/admin_cli.py list-tablets
  python babel/admin_cli.py cancel-tablet --id ID
"""
from __future__ import annotations

import argparse
import getpass
import sqlite3
import subprocess
import sys
from pathlib import Path

import covers
import original_pages
import server
import tablet


def create_admin(args) -> int:
    server.load_env_file()
    server.init_db()
    conn = server.db()
    try:
        active = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND status='active'").fetchone()[0]
        if active and not args.additional:
            print("An active admin already exists. Pass --additional to add another.", file=sys.stderr)
            return 2
        username = args.username.strip().lower()
        if not server.re.fullmatch(r"[a-z0-9_]{3,32}", username) or username in server.RESERVED_USERNAMES:
            print("Invalid username.", file=sys.stderr); return 2
        if conn.execute("SELECT 1 FROM users WHERE lower(username)=? OR lower(email)=?", (username, args.email.lower())).fetchone():
            print("Username or email already exists.", file=sys.stderr); return 2
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
        else:
            password = getpass.getpass("Admin password (min 12 chars): ")
            again = getpass.getpass("Repeat password: ")
            if password != again:
                print("Passwords do not match.", file=sys.stderr); return 2
        weak = server.validate_password(password)
        if weak:
            print(weak, file=sys.stderr); return 2
        conn.execute("INSERT INTO users(username,email,display_name,password_hash,role,status,bio,show_on_public_items,created_at,updated_at) VALUES(?,?,?,?, 'admin','active','',1,?,?)", (username, args.email.strip().lower(), args.display_name.strip(), server.ARGON.hash(password), server.now_iso(), server.now_iso()))
        conn.execute("INSERT INTO audit_log(actor_user_id,action,target_type,target_id,detail_json,created_at) VALUES(NULL,'user.bootstrap_admin','user',?,'{}',?)", (str(conn.execute("SELECT last_insert_rowid()").fetchone()[0]), server.now_iso()))
        conn.commit()
        print(f"Created admin @{username}.")
        return 0
    finally:
        conn.close()


def list_users(_args) -> int:
    server.load_env_file(); server.init_db(); conn = server.db()
    try:
        for r in conn.execute("SELECT id,username,email,role,status,created_at FROM users ORDER BY id"):
            print(r["id"], r["username"], r["role"], r["status"], r["email"])
        return 0
    finally:
        conn.close()


def purge_expired(_args) -> int:
    server.load_env_file(); server.init_db(); conn = server.db()
    try:
        now = int(server.time.time() * 1000)
        rows = conn.execute("SELECT id, purge_after FROM items WHERE deleted_at IS NOT NULL AND purge_after IS NOT NULL").fetchall()
        removed = 0
        for r in rows:
            if (server.ms(r["purge_after"]) or 0) < now:
                f = conn.execute("SELECT storage_key, sha256 FROM item_files WHERE item_id=?", (r["id"],)).fetchone()
                if f:
                    p = (server.VAULT / f["storage_key"]).resolve()
                    try:
                        p.relative_to(server.VAULT.resolve()); p.unlink(missing_ok=True)
                    except Exception:
                        pass
                conn.execute("DELETE FROM items WHERE id=?", (r["id"],)); removed += 1
                if f:
                    original_pages.forget(conn, server.DATA_DIR, f["sha256"])
                    covers.forget(conn, server.DATA_DIR, f["sha256"])
        conn.commit(); print(f"Purged {removed} expired item(s).")
        return 0
    finally:
        conn.close()


def add_tablet(args) -> int:
    server.load_env_file(); server.init_db(); conn = server.db()
    try:
        user = conn.execute("SELECT * FROM users WHERE username=? AND status='active'", (args.username.strip().lower(),)).fetchone()
        if server.library_access(conn, user) != "granted":
            print("This account cannot use the library.", file=sys.stderr); return 2
        output = Path(args.output)
        if tablet.is_open_place(output, (server.ROOT, server.DATA_DIR)):
            print("Choose a private folder outside each Git checkout and outside the data of the library.", file=sys.stderr); return 2
        key_id, key = tablet.add_key(conn, user["id"], args.name, server.now_iso(), args.send)
        tablet.write_alone(output, key)
        try:
            conn.commit()
        except sqlite3.Error:
            output.unlink(missing_ok=True)
            raise
        print(f"Tablet {key_id} belongs to @{user['username']}. Its key is only in the output file.")
        return 0
    except FileExistsError:
        print("The output file exists already.", file=sys.stderr); return 2
    except ValueError as trouble:
        print(trouble, file=sys.stderr); return 2
    except (OSError, subprocess.SubprocessError):
        print("The key could not be written to a file that only you can read.", file=sys.stderr); return 2
    finally:
        conn.close()


def list_tablets(_args) -> int:
    server.load_env_file(); server.init_db(); conn = server.db()
    try:
        for r in conn.execute("SELECT k.*, u.username FROM tablet_keys k JOIN users u ON u.id=k.user_id ORDER BY k.created_at, k.id"):
            print(r["id"], f"@{r['username']}", ascii(r["name"]), "sends" if r["can_send"] else "reads", "cancelled" if r["revoked_at"] else "active", "last used", r["last_used_at"] or "never")
        return 0
    finally:
        conn.close()


def cancel_tablet(args) -> int:
    server.load_env_file(); server.init_db(); conn = server.db()
    try:
        if not tablet.revoke(conn, args.id, server.now_iso()):
            print("No active tablet has this id.", file=sys.stderr); return 2
        conn.commit()
        print("Cancelled.")
        return 0
    finally:
        conn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-admin"); p.add_argument("--username", required=True); p.add_argument("--email", required=True); p.add_argument("--display-name", required=True); p.add_argument("--password-stdin", action="store_true"); p.add_argument("--additional", action="store_true"); p.set_defaults(func=create_admin)
    p = sub.add_parser("list-users"); p.set_defaults(func=list_users)
    p = sub.add_parser("purge-expired"); p.set_defaults(func=purge_expired)
    p = sub.add_parser("add-tablet"); p.add_argument("--username", required=True); p.add_argument("--name", required=True); p.add_argument("--output", required=True); p.add_argument("--send", action="store_true"); p.set_defaults(func=add_tablet)
    p = sub.add_parser("list-tablets"); p.set_defaults(func=list_tablets)
    p = sub.add_parser("cancel-tablet"); p.add_argument("--id", required=True); p.set_defaults(func=cancel_tablet)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
