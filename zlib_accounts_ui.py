"""Local-only web desk for adding and operating zlib accounts.

Run:  python zlib_accounts_ui.py
Open: http://127.0.0.1:8765/

The UI binds loopback only.  E-mail/password pairs are stored in plaintext in
``account_pool.db`` (table ``account_credentials``) as requested by the operator.
Passwords are never returned by the API; the browser only sees whether a stored
password exists so it can offer Re-login.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import zlib_accounts

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 8765
MAX_BODY = 256 * 1024
ALIAS_FROM_PATH = re.compile(r"^/api/accounts/([a-z0-9][a-z0-9_-]{0,31})(?:/([a-z-]+))?$")


def next_alias(pool: zlib_accounts.AccountPool) -> str:
    return pool.next_alias()


def snapshot(pool: zlib_accounts.AccountPool) -> dict[str, Any]:
    return pool.admin_snapshot()


class UIHandler(BaseHTTPRequestHandler):
    server_version = "ZlibAccountDesk/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def pool(self) -> zlib_accounts.AccountPool:
        return self.server.pool  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if getattr(self.server, "quiet", False):  # type: ignore[attr-defined]
            return
        sys.stderr.write("[desk] " + (fmt % args) + "\n")

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"ok": False, "error": message})

    def _read_json(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._error(400, "invalid Content-Length")
            return None
        if length < 0 or length > MAX_BODY:
            self._error(413, "request body too large")
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
            self._error(400, "invalid JSON body")
            return None
        if not isinstance(payload, dict):
            self._error(400, "JSON body must be an object")
            return None
        return payload

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._send_bytes(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/accounts":
            try:
                self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
            except Exception as exc:  # keep the desk responsive on a corrupt DB
                self._error(500, zlib_accounts.redact_error(exc))
            return
        if path == "/api/health":
            self._json(200, {"ok": True, "time": zlib_accounts._iso(time.time())})
            return
        self._error(404, "not found")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        payload = self._read_json()
        if payload is None:
            return
        try:
            if path == "/api/accounts":
                self._add_account(payload)
                return
            if path == "/api/probe-all":
                self.pool.refresh_many(force=True, include_blocked=True, timeout=20)
                self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
                return
            if path == "/api/reset-all":
                self.pool.reset(None)
                self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
                return
            match = ALIAS_FROM_PATH.match(path)
            if match and match.group(2):
                alias, action = match.group(1), match.group(2)
                if action == "probe":
                    try:
                        self.pool.refresh(alias, timeout=20)
                    except zlib_accounts.AccountPoolError as exc:
                        # The error is already recorded on the account row; return
                        # a fresh snapshot with a human-readable notice.
                        self._json(400, {"ok": False, "error": zlib_accounts.redact_error(exc), "snapshot": snapshot(self.pool)})
                        return
                    self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
                    return
                if action == "reset":
                    self.pool.reset([alias])
                    note = None
                    try:
                        self.pool.refresh(alias, timeout=20)
                    except zlib_accounts.AccountPoolError as exc:
                        note = zlib_accounts.redact_error(exc)
                    self._json(200, {"ok": True, "notice": note, "snapshot": snapshot(self.pool)})
                    return
                if action == "relogin":
                    creds = self.pool.get_credentials(alias)
                    if not creds or not creds.get("email") or not creds.get("password"):
                        self._error(400, "No saved e-mail/password for this account (session was imported without a password).")
                        return
                    try:
                        self.pool.relogin(alias, creds["email"], creds["password"])
                    except zlib_accounts.AccountPoolError as exc:
                        self._json(502, {"ok": False, "error": zlib_accounts.redact_error(exc), "snapshot": snapshot(self.pool)})
                        return
                    self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
                    return
                if action == "touch":
                    self.pool.note_ok(alias)
                    self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
                    return
            self._error(404, "not found")
        except zlib_accounts.AccountNotFound:
            self._error(404, "account not found")
        except zlib_accounts.AccountExists:
            self._error(409, "That alias already exists. Choose another alias.")
        except zlib_accounts.AccountPoolError as exc:
            self._json(400, {"ok": False, "error": zlib_accounts.redact_error(exc)})
        except ValueError as exc:
            self._error(400, zlib_accounts.redact_error(exc))
        except Exception as exc:
            self._error(500, zlib_accounts.redact_error(exc) or "unexpected error")

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        match = ALIAS_FROM_PATH.match(parsed.path)
        if not match or match.group(2):
            self._error(404, "not found")
            return
        alias = match.group(1)
        query = parse_qs(parsed.query)
        purge = query.get("purge", ["1"])[0] not in ("0", "false", "False")
        try:
            self.pool.remove(alias, purge=purge)
            self._json(200, {"ok": True, "snapshot": snapshot(self.pool)})
        except zlib_accounts.AccountNotFound:
            self._error(404, "account not found")
        except Exception as exc:
            self._error(500, zlib_accounts.redact_error(exc))

    def _add_account(self, payload: dict[str, Any]) -> None:
        email = str(payload.get("email") or "").strip()
        password = str(payload.get("password") or "")
        alias = str(payload.get("alias") or "").strip().lower()
        if not email or "@" not in email:
            self._error(400, "Enter a valid e-mail address.")
            return
        if not password:
            self._error(400, "Enter the account password.")
            return
        if not alias:
            alias = next_alias(self.pool)
        account = self.pool.add(alias, email=email, password=password)
        self._json(200, {"ok": True, "account": account.public(), "snapshot": snapshot(self.pool)})


def make_server(
    pool: zlib_accounts.AccountPool,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    *,
    quiet: bool = False,
) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), UIHandler)
    server.pool = pool  # type: ignore[attr-defined]
    server.quiet = quiet  # type: ignore[attr-defined]
    server.daemon_threads = True
    return server


def _pick_port(host: str, preferred: int) -> int:
    for candidate in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    raise SystemExit(f"no free port in {preferred}-{preferred + 19}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local account desk for the zlib multi-account pool")
    parser.add_argument("--root", default=None, help="pool directory (default data/zlib-accounts)")
    parser.add_argument("--binary", default=None, help="zlib executable path")
    parser.add_argument("--host", default="127.0.0.1", help="bind address; keep loopback for local-only use")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="preferred port (first free in next 20 is used)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--quiet", action="store_true", help="suppress request logs")
    args = parser.parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        sys.stderr.write("warning: the desk is designed for loopback use; continuing with explicit --host\n")
    try:
        pool = zlib_accounts.AccountPool(args.root, binary=args.binary)
    except Exception as exc:
        sys.stderr.write(f"error: {zlib_accounts.redact_error(exc)}\n")
        return 2
    port = _pick_port(args.host, args.port)
    server = make_server(pool, args.host, port, quiet=args.quiet)
    url = f"http://{args.host}:{port}/"
    print(f"Account Desk: {url}")
    print(f"Pool database: {pool.db_path}")
    print(f"Accounts: {pool.count()} enabled · binary: {pool.binary or 'not found'}")
    print("Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.45, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Account Desk · Local Z-Library Pool</title>
<style>
:root {
  --bg: #f4f1ea;
  --panel: #fffdf8;
  --panel-2: #f9f6ef;
  --ink: #172126;
  --muted: #657078;
  --line: #ded8cb;
  --line-strong: #c9c1b2;
  --brand: #0f5c4e;
  --brand-2: #0b443a;
  --brand-soft: #e3f2ec;
  --amber: #9a5b08;
  --amber-soft: #fff0d5;
  --red: #a3322d;
  --red-soft: #fbe7e3;
  --blue: #1f5d8c;
  --blue-soft: #e4f0fa;
  --shadow: 0 18px 45px rgba(31, 38, 32, .08), 0 2px 6px rgba(31, 38, 32, .05);
  --radius: 16px;
  --mono: "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  --sans: "Segoe UI Variable", "Segoe UI", system-ui, -apple-system, sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0f1514;
    --panel: #17201f;
    --panel-2: #1d2927;
    --ink: #edf4f0;
    --muted: #9aa9a4;
    --line: #2d3c39;
    --line-strong: #3a4d49;
    --brand: #45c4a4;
    --brand-2: #78dcc2;
    --brand-soft: #173b33;
    --amber: #f1b45d;
    --amber-soft: #3c2e18;
    --red: #f08a80;
    --red-soft: #42211f;
    --blue: #82bff0;
    --blue-soft: #1a3145;
    --shadow: 0 18px 46px rgba(0, 0, 0, .32), 0 2px 6px rgba(0, 0, 0, .22);
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; min-height: 100%; }
body {
  font-family: var(--sans);
  background:
    radial-gradient(1100px 420px at 8% -8%, rgba(15, 92, 78, .12), transparent 60%),
    radial-gradient(900px 380px at 102% 0%, rgba(191, 139, 58, .10), transparent 55%),
    var(--bg);
  color: var(--ink);
  line-height: 1.45;
  -webkit-font-smoothing: antialiased;
}
.shell { max-width: 1320px; margin: 0 auto; padding: 28px 24px 44px; }
header { display: flex; align-items: center; gap: 16px; margin-bottom: 22px; flex-wrap: wrap; }
.mark {
  width: 48px; height: 48px; border-radius: 14px; display: grid; place-items: center;
  background: linear-gradient(155deg, var(--brand), var(--brand-2));
  color: #fff; font-weight: 800; font-size: 22px; letter-spacing: -.04em;
  box-shadow: 0 8px 20px rgba(15, 92, 78, .25);
}
.title-wrap { flex: 1 1 300px; min-width: 220px; }
h1 { font-size: 25px; line-height: 1.1; margin: 0 0 4px; letter-spacing: -.025em; font-weight: 720; }
.sub { margin: 0; color: var(--muted); font-size: 13.5px; }
.badges { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.pill {
  display: inline-flex; align-items: center; gap: 7px; padding: 6px 11px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--panel);
  font-size: 12.5px; color: var(--muted); white-space: nowrap;
}
.pill .dot { width: 7px; height: 7px; border-radius: 50%; background: #2aa886; box-shadow: 0 0 0 3px rgba(42, 168, 134, .14); }
.stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 18px; }
.stat {
  background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 15px 17px; box-shadow: var(--shadow); min-width: 0;
}
.stat .label { font-size: 11px; text-transform: uppercase; letter-spacing: .085em; color: var(--muted); font-weight: 650; }
.stat .value { font-size: 26px; line-height: 1.15; font-weight: 730; letter-spacing: -.03em; margin-top: 5px; font-variant-numeric: tabular-nums; }
.stat .hint { font-size: 12px; color: var(--muted); margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.layout { display: grid; grid-template-columns: minmax(300px, 380px) minmax(0, 1fr); gap: 18px; align-items: start; }
.card {
  background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  box-shadow: var(--shadow); overflow: hidden;
}
.card-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 16px 18px 0; }
.card-head h2 { margin: 0; font-size: 15.5px; letter-spacing: -.01em; font-weight: 690; }
.card-head .kicker { font-size: 11.5px; color: var(--muted); }
.card-body { padding: 15px 18px 18px; }
form .field { margin-bottom: 12px; }
label { display: block; font-size: 12.5px; color: var(--muted); font-weight: 600; margin-bottom: 5px; }
input, textarea, button { font: inherit; }
input[type=text], input[type=email], input[type=password], textarea {
  width: 100%; border: 1px solid var(--line-strong); border-radius: 10px; background: var(--panel-2);
  color: var(--ink); padding: 9px 11px; outline: none; transition: border-color .15s, box-shadow .15s, background .15s;
  font-size: 13.5px;
}
input:focus, textarea:focus { border-color: var(--brand); box-shadow: 0 0 0 3px rgba(15, 92, 78, .13); background: var(--panel); }
input::placeholder, textarea::placeholder { color: var(--muted); opacity: .72; }
.pw-wrap { position: relative; }
.pw-wrap input { padding-right: 42px; }
.eye {
  position: absolute; right: 5px; top: 50%; transform: translateY(-50%); width: 32px; height: 30px;
  border: 0; background: transparent; color: var(--muted); cursor: pointer; border-radius: 7px; font-size: 15px;
}
.eye:hover { background: var(--panel-2); color: var(--ink); }
.btn {
  border: 1px solid transparent; border-radius: 10px; padding: 9px 14px; cursor: pointer; font-weight: 650;
  font-size: 13.5px; display: inline-flex; align-items: center; justify-content: center; gap: 7px;
  transition: transform .08s, background .15s, border-color .15s, opacity .15s; white-space: nowrap;
}
.btn:active { transform: translateY(1px); }
.btn:disabled { opacity: .55; cursor: wait; }
.btn-primary { width: 100%; color: #fff; background: linear-gradient(160deg, var(--brand), var(--brand-2)); box-shadow: 0 6px 14px rgba(15, 92, 78, .2); }
.btn-primary:hover:not(:disabled) { filter: brightness(1.06); }
.btn-ghost { background: transparent; border-color: var(--line); color: var(--ink); }
.btn-ghost:hover:not(:disabled) { background: var(--panel-2); border-color: var(--line-strong); }
.btn-small { padding: 5px 9px; font-size: 12px; border-radius: 8px; }
.btn-danger { color: var(--red); border-color: transparent; background: transparent; }
.btn-danger:hover:not(:disabled) { background: var(--red-soft); }
.hint { font-size: 11.5px; color: var(--muted); margin: 10px 0 0; line-height: 1.45; }
.form-msg { margin: 11px 0 0; font-size: 12.5px; padding: 9px 11px; border-radius: 9px; display: none; white-space: pre-wrap; overflow-wrap: anywhere; }
.form-msg.show { display: block; }
.form-msg.ok { background: var(--brand-soft); color: var(--brand); }
.form-msg.err { background: var(--red-soft); color: var(--red); }
.form-msg.info { background: var(--blue-soft); color: var(--blue); }
.divider { border: 0; border-top: 1px solid var(--line); margin: 16px 0; }
details.bulk summary { cursor: pointer; font-size: 12.5px; color: var(--muted); font-weight: 600; list-style: none; user-select: none; }
details.bulk summary::-webkit-details-marker { display: none; }
details.bulk summary::before { content: "+"; display: inline-block; width: 16px; font-weight: 700; color: var(--brand); }
details.bulk[open] summary::before { content: "–"; }
details.bulk[open] summary { margin-bottom: 9px; }
details.bulk textarea { min-height: 108px; resize: vertical; font-family: var(--mono); font-size: 12px; line-height: 1.55; }
.bulk-actions { display: flex; gap: 8px; align-items: center; margin-top: 8px; }
.bulk-actions .hint { margin: 0; flex: 1; }
.table-card { min-width: 0; }
.table-tools { display: flex; gap: 7px; align-items: center; flex-wrap: wrap; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 760px; }
th {
  text-align: left; font-size: 10.5px; letter-spacing: .085em; text-transform: uppercase; color: var(--muted);
  font-weight: 700; padding: 11px 12px; border-bottom: 1px solid var(--line); white-space: nowrap;
}
th:first-child, td:first-child { padding-left: 18px; }
th:last-child, td:last-child { padding-right: 18px; }
td { padding: 13px 12px; border-bottom: 1px solid var(--line); vertical-align: middle; font-size: 13px; }
tbody tr:last-child td { border-bottom: 0; }
tbody tr { transition: background .12s; }
tbody tr:hover { background: var(--panel-2); }
tbody tr.flash { animation: flash 1.4s ease-out; }
@keyframes flash { 0% { background: var(--brand-soft); } 100% { background: transparent; } }
.alias { font-family: var(--mono); font-weight: 650; font-size: 12.5px; }
.email { color: var(--ink); overflow-wrap: anywhere; min-width: 170px; }
.email.missing { color: var(--muted); font-style: italic; }
.badge-state { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 4px 8px; font-size: 11.5px; font-weight: 650; white-space: nowrap; }
.badge-state::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.s-available { background: var(--brand-soft); color: var(--brand); }
.s-blocked, .s-signedout { background: var(--amber-soft); color: var(--amber); }
.s-exhausted, .s-disabled { background: var(--red-soft); color: var(--red); }
.quota { min-width: 140px; }
.quota-text { display: flex; justify-content: space-between; gap: 8px; font-size: 11.5px; color: var(--muted); margin-bottom: 5px; font-variant-numeric: tabular-nums; }
.quota-text strong { color: var(--ink); font-weight: 650; }
.bar { height: 5px; border-radius: 99px; background: var(--line); overflow: hidden; }
.bar > span { display: block; height: 100%; border-radius: inherit; background: var(--brand); }
.bar.warn > span { background: #d18a2e; }
.bar.empty > span { background: var(--red); }
.note { font-size: 11.5px; color: var(--muted); max-width: 170px; line-height: 1.4; overflow-wrap: anywhere; }
.note.err { color: var(--red); }
.note time { display: block; margin-top: 2px; opacity: .8; }
.actions { display: flex; gap: 4px; justify-content: flex-end; flex-wrap: nowrap; }
.empty { padding: 54px 20px; text-align: center; color: var(--muted); }
.empty .big { font-size: 34px; margin-bottom: 8px; opacity: .7; }
.empty strong { display: block; color: var(--ink); font-size: 15px; margin-bottom: 4px; }
footer { margin-top: 16px; font-size: 11.5px; color: var(--muted); display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
footer code { font-family: var(--mono); font-size: 11px; }
.global-msg { margin-bottom: 12px; padding: 9px 12px; border-radius: 10px; font-size: 12.5px; display: none; white-space: pre-wrap; overflow-wrap: anywhere; }
.global-msg.show { display: block; }
.global-msg.ok { background: var(--brand-soft); color: var(--brand); }
.global-msg.err { background: var(--red-soft); color: var(--red); }
.global-msg.info { background: var(--blue-soft); color: var(--blue); }
.spin { display: inline-block; width: 12px; height: 12px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: spin .7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (max-width: 1020px) { .layout { grid-template-columns: 1fr; } .stats { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 560px) { .shell { padding: 18px 13px 30px; } .stats { gap: 8px; } .stat { padding: 12px 13px; } .stat .value { font-size: 22px; } h1 { font-size: 21px; } }
</style>
</head>
<body>
<div class="shell">
  <header>
    <div class="mark" aria-hidden="true">A</div>
    <div class="title-wrap">
      <h1>Account Desk</h1>
      <p class="sub">Local Z-Library account pool · add, sign in, monitor quota, re-login</p>
    </div>
    <div class="badges">
      <span class="pill"><span class="dot"></span>127.0.0.1 only</span>
      <span class="pill" id="clockPill">local</span>
    </div>
  </header>

  <section class="stats" aria-label="Pool overview">
    <div class="stat"><div class="label">Accounts</div><div class="value" id="statTotal">–</div><div class="hint" id="statEnabled">–</div></div>
    <div class="stat"><div class="label">Ready now</div><div class="value" id="statAvailable">–</div><div class="hint" id="statBlockedHint">–</div></div>
    <div class="stat"><div class="label">Downloads left</div><div class="value" id="statRemaining">–</div><div class="hint" id="statQuotaHint">–</div></div>
    <div class="stat"><div class="label">Next quota reset</div><div class="value" style="font-size:17px;line-height:1.35" id="statReset">–</div><div class="hint">local estimate · override in settings</div></div>
  </section>

  <div id="globalMsg" class="global-msg" role="status" aria-live="polite"></div>

  <div class="layout">
    <section class="card">
      <div class="card-head"><h2>Add account</h2><span class="kicker">signs in immediately</span></div>
      <div class="card-body">
        <form id="addForm" autocomplete="off">
          <div class="field">
            <label for="alias">Alias <span style="font-weight:400;opacity:.8">(optional — auto acctNN)</span></label>
            <input id="alias" name="alias" type="text" placeholder="e.g. acct02" maxlength="32" pattern="[a-z0-9][a-z0-9_\-]{0,31}" spellcheck="false" autocapitalize="off">
          </div>
          <div class="field">
            <label for="email">Email address</label>
            <input id="email" name="email" type="email" placeholder="name@example.com" required autocomplete="off" spellcheck="false">
          </div>
          <div class="field">
            <label for="password">Password</label>
            <div class="pw-wrap">
              <input id="password" name="password" type="password" placeholder="Account password" required autocomplete="new-password">
              <button type="button" class="eye" id="eyeBtn" aria-label="Show password" title="Show password">👁</button>
            </div>
          </div>
          <button type="submit" class="btn btn-primary" id="addBtn">Add &amp; sign in</button>
          <p class="hint">Runs <code>zlib login</code> in its own isolated data folder, then caches that account’s quota. The e-mail and password are saved in plaintext in the local pool database.</p>
          <div id="formMsg" class="form-msg" role="status" aria-live="polite"></div>
        </form>

        <hr class="divider">

        <details class="bulk" id="bulkBox">
          <summary>Bulk add several accounts</summary>
          <textarea id="bulkText" placeholder="email1@example.com,password1&#10;email2@example.com,password2&#10;email3@example.com,password3" spellcheck="false" autocapitalize="off"></textarea>
          <div class="bulk-actions">
            <p class="hint">One per line: <code>email,password</code>. Aliases are assigned automatically.</p>
            <button type="button" class="btn btn-ghost btn-small" id="bulkBtn">Add all</button>
          </div>
          <div id="bulkMsg" class="form-msg" role="status" aria-live="polite"></div>
        </details>
      </div>
    </section>

    <section class="card table-card">
      <div class="card-head">
        <div><h2>Account pool</h2><div class="kicker" id="poolKicker">loading…</div></div>
        <div class="table-tools">
          <button type="button" class="btn btn-ghost btn-small" id="probeAllBtn" title="Run zlib profile --json for every account">Probe all</button>
          <button type="button" class="btn btn-ghost btn-small" id="resetAllBtn" title="Clear blocks and errors for every account">Reset all</button>
        </div>
      </div>
      <div class="card-body" style="padding-bottom:6px">
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Alias</th><th>Email</th><th>Status</th><th>Quota used</th><th>Last activity</th><th style="text-align:right">Actions</th></tr>
            </thead>
            <tbody id="rows"></tbody>
          </table>
        </div>
        <div id="emptyState" class="empty" hidden>
          <div class="big" aria-hidden="true">▤</div>
          <strong>No accounts in the pool yet</strong>
          Add the first e-mail and password on the left. The row will show its live quota here.
        </div>
      </div>
    </section>
  </div>

  <footer>
    <span>Local only · <code id="dbPath">data\zlib-accounts\account_pool.db</code></span>
    <span id="binaryInfo">zlib executable</span>
  </footer>
</div>

<script>
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let state = null;
  let busy = false;
  let flashAlias = null;

  const esc = (value) => String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

  function fmtTime(value) {
    if (!value) return "";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function fmtReset(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return "—";
    const now = new Date();
    const sameDay = d.toDateString() === now.toDateString();
    const day = sameDay ? "Today" : d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
    return day + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function showMsg(el, text, kind) {
    el.textContent = text || "";
    el.className = "form-msg" + (text ? " show " + (kind || "info") : "");
  }
  function globalMsg(text, kind) {
    const el = $("globalMsg");
    el.textContent = text || "";
    el.className = "global-msg" + (text ? " show " + (kind || "info") : "");
    if (text) setTimeout(() => { if (el.textContent === text) { el.className = "global-msg"; el.textContent = ""; } }, 6500);
  }
  function setBusy(value) {
    busy = value;
    const ids = ["addBtn", "bulkBtn", "probeAllBtn", "resetAllBtn"];
    for (const id of ids) $(id).disabled = value;
    for (const el of document.querySelectorAll("[data-action]")) el.disabled = value;
  }

  async function api(path, options) {
    const response = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, options || {}));
    let data = null;
    try { data = await response.json(); } catch (_) { data = { ok: false, error: "Server returned a non-JSON response." }; }
    if (!response.ok || data.ok === false) {
      const error = new Error(data.error || ("HTTP " + response.status));
      error.data = data;
      throw error;
    }
    return data;
  }

  function statusInfo(account) {
    if (account.state === "blocked") return { cls: "s-blocked", label: account.block_reason === "server_limit" ? "Server limit" : "Quota empty" };
    if (account.state === "exhausted") return { cls: "s-exhausted", label: "Quota empty" };
    if (account.state === "disabled") return { cls: "s-disabled", label: "Disabled" };
    if (account.last_error_code === "signed_out") return { cls: "s-signedout", label: "Signed out" };
    if (account.last_error_code === "network") return { cls: "s-blocked", label: "Network error" };
    return { cls: "s-available", label: "Ready" };
  }

  function quotaCell(account) {
    if (!account.quota_known || account.limit == null) {
      return '<div class="quota"><div class="quota-text"><span>Unknown</span></div><div class="bar"><span style="width:0%"></span></div></div>';
    }
    const used = Math.max(0, Number(account.used) || 0);
    const limit = Math.max(0, Number(account.limit) || 0);
    const remaining = account.remaining == null ? Math.max(0, limit - used) : Math.max(0, Number(account.remaining));
    const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
    const barCls = remaining <= 0 ? "empty" : (remaining <= Math.max(1, Math.floor(limit * 0.25)) ? "warn" : "");
    return '<div class="quota"><div class="quota-text"><span><strong>' + used + '</strong> / ' + limit + ' used</span><span>' + remaining + ' left</span></div><div class="bar ' + barCls + '"><span style="width:' + pct + '%"></span></div></div>';
  }

  function activityCell(account) {
    const bits = [];
    if (account.blocked_until) bits.push('<div class="note">Blocked until ' + esc(fmtTime(account.blocked_until)) + '</div>');
    if (account.last_error_code) {
      bits.push('<div class="note err" title="' + esc(account.last_error || "") + '">' + esc(account.last_error_code) + '</div>');
    } else if (account.last_ok_at) {
      bits.push('<div class="note">Last OK ' + esc(fmtTime(account.last_ok_at)) + '</div>');
    } else if (account.quota_checked_at) {
      bits.push('<div class="note">Checked ' + esc(fmtTime(account.quota_checked_at)) + '</div>');
    } else {
      bits.push('<div class="note">Not checked yet</div>');
    }
    if (account.last_used_at) bits.push('<div class="note"><time>Used ' + esc(fmtTime(account.last_used_at)) + '</time></div>');
    return bits.join("");
  }

  function render(snap) {
    state = snap;
    $("statTotal").textContent = snap.enabled + (snap.disabled ? " / " + snap.total : "");
    $("statEnabled").textContent = snap.enabled + " enabled" + (snap.disabled ? " · " + snap.disabled + " disabled" : "");
    $("statAvailable").textContent = snap.available;
    $("statBlockedHint").textContent = snap.blocked + " blocked · " + snap.exhausted + " empty";
    $("statRemaining").textContent = snap.quota_known ? (snap.remaining == null ? "–" : snap.remaining) : "–";
    $("statQuotaHint").textContent = snap.quota_known ? ("of " + (snap.limit == null ? "–" : snap.limit) + " · " + snap.used + " used") : (snap.unknown_quota + " account(s) with unknown quota");
    $("statReset").textContent = fmtReset(snap.reset_at);
    $("dbPath").textContent = snap.db_path || "";
    $("binaryInfo").textContent = snap.binary ? ("zlib: " + snap.binary) : "zlib executable not found";
    $("poolKicker").textContent = snap.total + " slot" + (snap.total === 1 ? "" : "s") + " · " + snap.available + " ready" + (snap.signed_out ? " · " + snap.signed_out + " signed out" : "");
    const rows = $("rows");
    const accounts = snap.accounts || [];
    if (!accounts.length) {
      rows.innerHTML = "";
      $("emptyState").hidden = false;
      return;
    }
    $("emptyState").hidden = true;
    rows.innerHTML = accounts.map((a) => {
      const st = statusInfo(a);
      const email = a.email ? '<span class="email">' + esc(a.email) + "</span>" : '<span class="email missing">session imported</span>';
      const actions = [
        '<button type="button" class="btn btn-ghost btn-small" data-action="probe" data-alias="' + esc(a.alias) + '" title="Run zlib profile --json">Probe</button>',
        '<button type="button" class="btn btn-ghost btn-small" data-action="reset" data-alias="' + esc(a.alias) + '" title="Clear block/error and probe again">Reset</button>'
      ];
      if (a.has_password) actions.push('<button type="button" class="btn btn-ghost btn-small" data-action="relogin" data-alias="' + esc(a.alias) + '" title="Sign in again using the saved password">Re-login</button>');
      actions.push('<button type="button" class="btn btn-danger btn-small" data-action="remove" data-alias="' + esc(a.alias) + '" title="Remove account, saved password and session folder">Remove</button>');
      const flash = flashAlias === a.alias ? " flash" : "";
      return '<tr class="' + flash + '" data-row="' + esc(a.alias) + '">' +
        '<td><span class="alias">' + esc(a.alias) + '</span></td>' +
        '<td>' + email + '</td>' +
        '<td><span class="badge-state ' + st.cls + '">' + st.label + '</span></td>' +
        '<td>' + quotaCell(a) + '</td>' +
        '<td>' + activityCell(a) + '</td>' +
        '<td><div class="actions">' + actions.join("") + '</div></td>' +
        '</tr>';
    }).join("");
    if (flashAlias) setTimeout(() => { flashAlias = null; }, 1500);
  }

  async function load(silent) {
    try {
      const data = await api("/api/accounts");
      render(data.snapshot);
    } catch (err) {
      if (!silent) globalMsg(err.message || "Could not load accounts.", "err");
    }
  }

  $("eyeBtn").addEventListener("click", () => {
    const input = $("password");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    $("eyeBtn").textContent = show ? "🙈" : "👁";
    $("eyeBtn").setAttribute("aria-label", show ? "Hide password" : "Show password");
    input.focus();
  });

  $("addForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    const alias = $("alias").value.trim().toLowerCase();
    const email = $("email").value.trim();
    const password = $("password").value;
    const msg = $("formMsg");
    if (!email || !password) { showMsg(msg, "Enter both the e-mail address and password.", "err"); return; }
    showMsg(msg, "Signing in with zlib login…", "info");
    setBusy(true);
    $("addBtn").innerHTML = '<span class="spin"></span> Signing in…';
    try {
      const data = await api("/api/accounts", { method: "POST", body: JSON.stringify({ alias, email, password }) });
      flashAlias = data.account && data.account.alias;
      render(data.snapshot);
      $("addForm").reset();
      $("password").type = "password";
      $("eyeBtn").textContent = "👁";
      showMsg(msg, "Added " + (flashAlias || "account") + " and signed in. Quota will update on the next probe.", "ok");
    } catch (err) {
      if (err.data && err.data.snapshot) render(err.data.snapshot);
      showMsg(msg, err.message || "Could not add the account.", "err");
    } finally {
      setBusy(false);
      $("addBtn").textContent = "Add & sign in";
    }
  });

  $("bulkBtn").addEventListener("click", async () => {
    if (busy) return;
    const raw = $("bulkText").value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const msg = $("bulkMsg");
    if (!raw.length) { showMsg(msg, "Paste at least one e-mail,password line.", "err"); return; }
    const entries = [];
    for (let i = 0; i < raw.length; i++) {
      const line = raw[i];
      const comma = line.indexOf(",");
      if (comma < 1) { showMsg(msg, "Line " + (i + 1) + " needs the format email,password.", "err"); return; }
      const email = line.slice(0, comma).trim();
      const password = line.slice(comma + 1);
      if (!email || !password) { showMsg(msg, "Line " + (i + 1) + " is missing e-mail or password.", "err"); return; }
      entries.push({ email, password });
    }
    setBusy(true);
    $("bulkBtn").innerHTML = '<span class="spin"></span> Adding…';
    let ok = 0; const failures = [];
    for (let i = 0; i < entries.length; i++) {
      showMsg(msg, "Adding " + (i + 1) + " of " + entries.length + "…", "info");
      try {
        const data = await api("/api/accounts", { method: "POST", body: JSON.stringify(entries[i]) });
        ok++;
        if (data.snapshot) render(data.snapshot);
      } catch (err) {
        failures.push((err.message || "failed") + " (" + entries[i].email + ")");
        if (err.data && err.data.snapshot) render(err.data.snapshot);
      }
    }
    setBusy(false);
    $("bulkBtn").textContent = "Add all";
    if (!failures.length) {
      $("bulkText").value = "";
      showMsg(msg, "Added " + ok + " account" + (ok === 1 ? "" : "s") + ".", "ok");
    } else {
      showMsg(msg, "Added " + ok + ", failed " + failures.length + ":\n" + failures.join("\n"), ok ? "info" : "err");
    }
  });

  async function rowAction(action, alias, button) {
    if (busy) return;
    if (action === "remove") {
      if (!window.confirm("Remove " + alias + "?\n\nThis deletes the pool row, saved e-mail/password and the account's isolated zlib session folder.")) return;
    }
    const labels = { probe: "Probing…", reset: "Resetting…", relogin: "Signing in…", remove: "Removing…" };
    const old = button.textContent;
    setBusy(true);
    button.innerHTML = '<span class="spin"></span>';
    try {
      let data;
      if (action === "remove") {
        data = await api("/api/accounts/" + encodeURIComponent(alias) + "?purge=1", { method: "DELETE" });
      } else {
        data = await api("/api/accounts/" + encodeURIComponent(alias) + "/" + action, { method: "POST", body: "{}" });
      }
      if (data.snapshot) render(data.snapshot);
      if (action === "remove") globalMsg("Removed " + alias + ".", "ok");
      else if (action === "relogin") globalMsg(alias + " signed in again.", "ok");
      else if (action === "probe") globalMsg(alias + " probed.", data.notice ? "info" : "ok");
      else if (action === "reset") globalMsg(alias + " reset" + (data.notice ? " · " + data.notice : " and probed."), data.notice ? "info" : "ok");
    } catch (err) {
      if (err.data && err.data.snapshot) render(err.data.snapshot);
      globalMsg(action + " " + alias + ": " + (err.message || "failed"), "err");
    } finally {
      setBusy(false);
      button.textContent = old;
    }
  }

  $("rows").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    rowAction(button.dataset.action, button.dataset.alias, button);
  });

  $("probeAllBtn").addEventListener("click", async () => {
    if (busy) return;
    const old = $("probeAllBtn").textContent;
    setBusy(true); $("probeAllBtn").innerHTML = '<span class="spin"></span> Probing…';
    try {
      const data = await api("/api/probe-all", { method: "POST", body: "{}" });
      render(data.snapshot);
      globalMsg("Probed " + data.snapshot.enabled + " account(s).", "ok");
    } catch (err) { globalMsg(err.message || "Probe failed.", "err"); }
    finally { setBusy(false); $("probeAllBtn").textContent = old; }
  });

  $("resetAllBtn").addEventListener("click", async () => {
    if (busy) return;
    if (!window.confirm("Clear every block and error, then retry all accounts on the next probe?")) return;
    const old = $("resetAllBtn").textContent;
    setBusy(true); $("resetAllBtn").innerHTML = '<span class="spin"></span> Resetting…';
    try {
      const data = await api("/api/reset-all", { method: "POST", body: "{}" });
      render(data.snapshot);
      globalMsg("Cleared blocks and errors for all accounts.", "ok");
    } catch (err) { globalMsg(err.message || "Reset failed.", "err"); }
    finally { setBusy(false); $("resetAllBtn").textContent = old; }
  });

  $("clockPill").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + " local";
  load(false);
  setInterval(() => { if (!busy && document.visibilityState === "visible") load(true); }, 15000);
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
