from __future__ import annotations

import base64
import ipaddress
import json
import logging
import mimetypes
import os
import re
import shutil
import socket
import sqlite3
import sys
import threading
import time
from collections import OrderedDict, defaultdict, deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from data_home import data_root
import federation as fed
import served_page
import site_icons
import scry_lines
import scry_lookup
import sg_tunnel
import web_page
import wide_search
from download_jobs import (
    DEFAULT_RETENTION_SECONDS,
    DEFAULT_SWEEP_INTERVAL,
    JobManager,
    JobLimitExceeded,
    WORKERS,
)
from request_activity import RequestActivity
import zlib_live
import zlib_accounts
import manycopies_live
from manycopies_live import ManyCopiesError
import proquest_live
from proquest_live import ProQuestError

ROOT = data_root()
ACTIVITY = RequestActivity()
MAX_JSON_BODY = 16384
LOCAL_SUFFIXES = (".local", ".lan", ".home", ".internal", ".home.arpa")
DEFAULT_ALL_STATUS_OFFSET = 2000
SINGLE_CATALOG_MAX_OFFSET = 100000
WIDE_ANSWERS, WIDE_SECONDS = 64, 3600
LOG = logging.getLogger(__name__)


def _manycopies_http_status(code):
    return {
        "disabled": 403,
        "invalid_key": 400,
        "confirm_required": 412,
        "not_found": 404,
        "too_large": 413,
        "unsupported_format": 400,
        "rate_limited": 429,
        "busy": 409,
    }.get(code, 503)


def _proquest_http_status(code):
    return {
        "disabled": 403,
        "invalid_id": 400,
        "usage": 400,
        "confirm_required": 412,
        "not_found": 404,
        "too_large": 413,
        "rate_limited": 429,
        "busy": 409,
        "read_only": 403,
        "signed_out": 403,
    }.get(code, 503)


def _host_header(value):
    if not value:
        return None
    try:
        parsed = urlsplit("//" + value)
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            return None
        return parsed.hostname.lower().rstrip(".")
    except ValueError:
        return None


def _origin_authority(value):
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            return None
        return parsed.hostname.lower().rstrip("."), parsed.port or 80
    except ValueError:
        return None


def _host_authority(value):
    try:
        parsed = urlsplit("//" + value)
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            return None
        return parsed.hostname.lower().rstrip("."), parsed.port or 80
    except (TypeError, ValueError):
        return None


def _machine_names():
    names = {"localhost"}
    for raw in (socket.gethostname(), socket.getfqdn()):
        name = (raw or "").strip().lower().rstrip(".")
        if not name:
            continue
        names.add(name)
        short = name.split(".", 1)[0]
        names.add(short)
        for suffix in LOCAL_SUFFIXES:
            names.add(short + suffix)
    return names


def host_allowed(value, extra_names=()):
    name = _host_header(value)
    if not name:
        return False
    allowed = set(extra_names) if extra_names else _machine_names()
    allowed.add("localhost")
    if name in allowed:
        return True
    try:
        address = ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    return (
        address.is_loopback
        or address.is_link_local
        or address.is_private
        or not address.is_global
    )


def _is_lan_ipv4(text):
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return False
    return address.is_private and not address.is_loopback and not address.is_link_local


def _default_route_ipv4():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


def interface_addresses():
    found = []
    preferred = _default_route_ipv4()
    if preferred and _is_lan_ipv4(preferred):
        found.append(preferred)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if _is_lan_ipv4(address) and address not in found:
                found.append(address)
    except OSError:
        pass
    return found


def default_allow_nets():
    nets = [ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128")]
    for address in interface_addresses():
        try:
            nets.append(ipaddress.ip_interface(address + "/24").network)
        except ValueError:
            continue
    return nets


def display_urls(bind_host, port):
    if bind_host in ("0.0.0.0", ""):
        local = f"http://127.0.0.1:{port}/"
        lan = [f"http://{address}:{port}/" for address in interface_addresses()]
        return local, lan
    primary = f"http://{bind_host}:{port}/"
    try:
        loopback = ipaddress.ip_address(bind_host).is_loopback
    except ValueError:
        loopback = bind_host == "localhost"
    return primary, ([] if loopback else [primary])


DEEP_COST = "X-Deep-Index-Cost"
DEEP_ANSWERS = 300


def _how_common():
    import spelling

    return spelling.word_counter()


class Remembered:
    def __init__(self, limit, seconds):
        self.limit, self.seconds = limit, seconds
        self._kept = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            at, value = self._kept.get(key, (None, None))
            if at is None or time.monotonic() - at > self.seconds:
                self._kept.pop(key, None)
                return None
            self._kept.move_to_end(key)
            return value

    def put(self, key, value):
        with self._lock:
            self._kept[key] = (time.monotonic(), value)
            self._kept.move_to_end(key)
            while len(self._kept) > self.limit:
                self._kept.popitem(last=False)


class Application:
    def __init__(
        self,
        search,
        downloads_dir,
        jobs_db,
        bind_host="0.0.0.0",
        timeout=600,
        workers=WORKERS,
        retention_seconds=DEFAULT_RETENTION_SECONDS,
        cleanup_interval=DEFAULT_SWEEP_INTERVAL,
        allow_nets=None,
        status_ttl=600.0,
        live=None,
        manycopies=None,
        proquest=None,
        library=None,
    ):
        self.search = search
        self.downloads = Path(downloads_dir).resolve()
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.bind_host = bind_host
        self.timeout = int(timeout)
        self.workers = int(workers)
        self.live = live or zlib_live.ZlibLive(local_search=search, library=library)
        self.manycopies = manycopies or manycopies_live.ManyCopiesLive(local_search=search, library=library)
        self.proquest = proquest or proquest_live.ProQuestLive(local_search=search, library=library)
        start_auto_probe = getattr(self.live, "start_auto_probe", None)
        if callable(start_auto_probe):
            start_auto_probe()
        self._live_lock = threading.Lock()
        self.live_admin_enabled = True
        self.jobs = JobManager(
            search,
            self.downloads,
            jobs_db,
            timeout=timeout,
            workers=workers,
            retention_seconds=retention_seconds,
            cleanup_interval=cleanup_interval,
            live=self.live,
            manycopies=self.manycopies,
            proquest=self.proquest,
            library=library,
        )
        self.local_url = ""
        self.lan_urls = []
        self.port = 0
        self.allowed_names = _machine_names()
        if allow_nets is None:
            self.allow_nets = default_allow_nets()
        else:
            self.allow_nets = [ipaddress.ip_network(value, strict=False) for value in allow_nets]
        self._status_lock = threading.Lock()
        self._status_cache = None
        self._status_cache_at = 0.0
        self._status_refreshing = False
        self._status_event = None
        self._status_ttl = max(1.0, float(status_ttl))
        self._lookup_lock = threading.Lock()
        self._lookup_calls = defaultdict(deque)
        self.deep = Remembered(DEEP_ANSWERS, scry_lookup.SAME_ANSWER_SECONDS)
        self.wide = Remembered(WIDE_ANSWERS, WIDE_SECONDS)
        self.page = served_page.ServedPage()

    def set_port(self, port):
        self.port = int(port)
        self.local_url, self.lan_urls = display_urls(self.bind_host, self.port)

    def info(self):
        return {
            "name": "Swarmholler",
            "port": self.port,
            "max_concurrent": self.workers,
            "max_transfer_seconds": self.timeout,
            "keep_hours": self.jobs.retention_seconds / 3600.0,
            "tunnel": "remote" if sg_tunnel.enabled() else "local",
        }

    def client_allowed(self, address):
        raw = str(address or "").split("%", 1)[0]
        if raw.startswith("::ffff:"):
            raw = raw[7:]
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return False
        if ip.is_loopback:
            return True
        return any(ip in network for network in self.allow_nets if network.version == ip.version)

    def allow_lookup(self, address):
        now = time.monotonic()
        with self._lookup_lock:
            calls = self._lookup_calls[str(address or "")]
            while calls and now - calls[0] >= 3600.0:
                calls.popleft()
            if calls and now - calls[-1] < 1.0:
                return False
            if len(calls) >= 60:
                return False
            calls.append(now)
            return True

    def status_report(self):
        from inventory import report as inventory_report

        now = time.monotonic()
        with self._status_lock:
            cached = self._status_cache
            age = now - self._status_cache_at if cached is not None else None
            if cached is not None and age is not None and age < self._status_ttl:
                return {**cached, "cache_age_seconds": round(age, 1), "refreshing": False}
            if cached is not None:
                if not self._status_refreshing:
                    self._status_refreshing = True
                    self._status_event = threading.Event()
                    threading.Thread(
                        target=self._refresh_status,
                        args=(self._status_event,),
                        name="swarmholler-status-refresh",
                        daemon=True,
                    ).start()
                return {
                    **cached,
                    "cache_age_seconds": round(age or 0.0, 1),
                    "refreshing": True,
                }
            if self._status_refreshing:
                event = self._status_event
                owner = False
            else:
                self._status_refreshing = True
                self._status_event = threading.Event()
                event = self._status_event
                owner = True
        if not owner:
            if cached is not None:
                return {**cached, "cache_age_seconds": round(age or 0.0, 1), "refreshing": True}
            event.wait(timeout=40.0)
            with self._status_lock:
                cached = self._status_cache
                age = time.monotonic() - self._status_cache_at if cached is not None else None
                return (
                    {**cached, "cache_age_seconds": round(age or 0.0, 1), "refreshing": False}
                    if cached is not None
                    else {"ready": False, "refreshing": self._status_refreshing}
                )
        try:
            fresh = inventory_report()
            with self._status_lock:
                self._status_cache = fresh
                self._status_cache_at = time.monotonic()
            return {**fresh, "cache_age_seconds": 0.0, "refreshing": False}
        finally:
            with self._status_lock:
                self._status_refreshing = False
                event.set()

    def _refresh_status(self, event):
        try:
            from inventory import report as inventory_report

            fresh = inventory_report()
            with self._status_lock:
                self._status_cache = fresh
                self._status_cache_at = time.monotonic()
        except Exception:
            pass
        finally:
            with self._status_lock:
                self._status_refreshing = False
                event.set()

    def warm_status(self):
        threading.Thread(
            target=self.status_report, name="swarmholler-status-warm", daemon=True
        ).start()

    @property
    def page_path(self):
        return Path(os.environ.get("SWARMHOLLER_PAGE") or ROOT / "index.html")

    def shutdown(self):
        stop_auto_probe = getattr(self.live, "stop_auto_probe", None)
        if callable(stop_auto_probe):
            stop_auto_probe()
        self.jobs.shutdown()


class SwarmServer(ThreadingHTTPServer):
    request_queue_size = 200
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        error = sys.exc_info()[1]
        if isinstance(error, (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Swarmholler"
    sys_version = ""
    timeout = 30

    def log_message(self, *args):
        pass

    @property
    def app(self):
        return self.server.app

    def _host_ok(self):
        if not self.app.client_allowed(self.client_address[0]):
            self.send_error(403, "This client address is not allowed")
            return False
        if host_allowed(self.headers.get("Host"), self.app.allowed_names):
            return True
        self.send_error(403, "Use this PC's LAN address or localhost")
        return False

    def _is_loopback_client(self):
        raw = str(self.client_address[0] or "").split("%", 1)[0]
        if raw.startswith("::ffff:"):
            raw = raw[7:]
        try:
            return ipaddress.ip_address(raw).is_loopback
        except ValueError:
            return False

    def _is_on_this_pc(self):
        return self._is_loopback_client() and not any(self.headers.get(h) for h in ("X-Forwarded-For", "Forwarded", "Via", "X-Real-IP"))

    def _is_live_admin_client(self):
        return self._is_on_this_pc() and self.headers.get("X-Swarmholler-Admin") == "1"

    def _same_origin(self):
        site = self.headers.get("Sec-Fetch-Site")
        if site and site.lower() not in ("same-origin", "none"):
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        request_authority = _host_authority(self.headers.get("Host", ""))
        return bool(request_authority and _origin_authority(origin) == request_authority)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid Content-Length") from exc
        if not 0 < length <= MAX_JSON_BODY:
            raise ValueError("Request body is empty or too large")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Incomplete request body")
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must be valid JSON") from exc
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value

    def _send_bytes(
        self,
        body,
        mime,
        status=200,
        headers=None,
        head_only=False,
        cache_control="no-store",
    ):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _json(self, payload, status=200, headers=None):
        body, encoding = served_page.pack(json.dumps(payload, ensure_ascii=False).encode("utf-8"), self.headers)
        try:
            self._send_bytes(body, "application/json; charset=utf-8", status=status, headers={**(headers or {}), **encoding})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json_error(self, status, message):
        self._json({"error": message}, status=status)

    def _send_page(self, head_only=False):
        answer = self.app.page.answer(self.app.page_path, self.headers)
        if answer.status == 304:
            self.send_response(304)
            self.send_header("Cache-Control", "no-cache")
            for key, value in answer.headers.items():
                self.send_header(key, value)
            self.end_headers()
            return
        policy = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        return self._send_bytes(
            answer.body,
            "text/html; charset=utf-8",
            headers={**answer.headers, "Content-Security-Policy": policy},
            head_only=head_only,
            cache_control="no-cache",
        )

    @ACTIVITY.counted
    def do_POST(self):
        if not self._host_ok():
            return
        if not self._same_origin():
            return self.send_error(403, "Cross-origin requests are not allowed")
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip()
        if content_type.lower() != "application/json":
            return self._json_error(415, "Expected application/json")
        path = urlsplit(self.path).path
        if path not in ("/api/jobs", "/archive", "/archive/quotes", "/archive/editions", "/archive/precedent", "/wide", "/page") and not path.startswith("/api/admin/live") and not path.startswith("/api/admin/manycopies") and not path.startswith("/api/admin/proquest"):
            return self._json_error(404, "Not found")
        if path in ("/wide", "/page") and not self._is_on_this_pc():
            return self._json_error(404, "Not found")
        try:
            args = self._read_json()
        except ValueError as exc:
            return self._json_error(400, str(exc))

        if path == "/wide":
            return self._wide(args)
        if path == "/page":
            return self._page(args)
        if path.startswith("/api/admin/manycopies"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if path == "/api/admin/manycopies":
                try:
                    return self._json(self.app.manycopies.config.save_flags(args))
                except (TypeError, ValueError, OSError) as exc:
                    return self._json_error(400, manycopies_live.member_message("bad_output"))
            if path == "/api/admin/manycopies/check":
                return self._json(self.app.manycopies.admin_check())
            if path == "/api/admin/manycopies/clear-cache":
                self.app.manycopies.cache.clear()
                return self._json({"ok": True})
            return self._json_error(404, "Not found")

        if path.startswith("/api/admin/live"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if path == "/api/admin/live/accounts":
                try:
                    return self._json(self.app.live.add_account(args.get("alias"), args.get("email"), args.get("password")))
                except (ValueError, zlib_accounts.AccountPoolError) as exc:
                    return self._json_error(400, zlib_live.redact_text(exc))
            if path == "/api/admin/live/accounts/probe-all":
                try:
                    return self._json(self.app.live.probe_all_accounts())
                except zlib_accounts.AccountPoolError as exc:
                    return self._json_error(400, zlib_live.redact_text(exc))
            if path == "/api/admin/live/accounts/reset-all":
                return self._json(self.app.live.reset_all_accounts())
            account_action = re.fullmatch(r"/api/admin/live/accounts/([a-z0-9][a-z0-9_-]{0,31})/(probe|reset|relogin)", path)
            if account_action:
                alias, action = account_action.group(1), account_action.group(2)
                try:
                    if action == "probe":
                        return self._json(self.app.live.probe_account(alias))
                    if action == "reset":
                        return self._json(self.app.live.reset_account(alias))
                    return self._json(self.app.live.relogin_account(alias))
                except (ValueError, zlib_accounts.AccountPoolError) as exc:
                    return self._json_error(400, zlib_live.redact_text(exc))
            if path == "/api/admin/live":
                try:
                    return self._json(self.app.live.config.save_flags(args))
                except (TypeError, ValueError, OSError) as exc:
                    return self._json_error(400, zlib_live.redact_text(exc))
            if path == "/api/admin/live/check":
                try:
                    return self._json(self.app.live.admin_check())
                except Exception:
                    return self._json(self.app.live.status(admin=True))
            if path == "/api/admin/live/clear-cache":
                self.app.live.cache.clear()
                return self._json({"ok": True})
            return self._json_error(404, "Not found")

        if path.startswith("/api/admin/proquest"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if path == "/api/admin/proquest":
                try:
                    return self._json(self.app.proquest.config.save_flags(args))
                except (TypeError, ValueError, OSError) as exc:
                    return self._json_error(400, proquest_live.member_message("usage"))
            if path == "/api/admin/proquest/check":
                return self._json(self.app.proquest.admin_check())
            if path == "/api/admin/proquest/clear-cache":
                self.app.proquest.cache.clear()
                return self._json({"ok": True})
            return self._json_error(404, "Not found")

        if path == "/api/jobs":
            client = (
                args.pop("client", None)
                or self.headers.get("X-Swarmholler-Client")
                or ""
            )
            try:
                if args.get("mode") == "manycopies":
                    client = args.pop("client", None) or self.headers.get("X-Swarmholler-Client") or ""
                    self.app.manycopies.check_download_admission(args.get("kind"), args.get("key"), confirm=bool(args.get("confirm")))
                if args.get("mode") == "proquest":
                    client = args.pop("client", None) or self.headers.get("X-Swarmholler-Client") or ""
                    self.app.proquest.check_download_admission(args.get("id") or args.get("doc_id"), confirm=bool(args.get("confirm")))
                if args.get("mode") == "zlive":
                    client = args.pop("client", None) or self.headers.get("X-Swarmholler-Client") or ""
                    try:
                        pending = self.app.jobs.live_pending(client) if hasattr(self.app.jobs, "live_pending") else 0
                        admission = self.app.live.check_download_admission(
                            args.get("id"), client, confirm=bool(args.get("confirm")), reserve_slot=False, client_limit=args.get("client_limit"), pending=pending
                        )
                    except zlib_live.LiveError as exc:
                        status = 412 if exc.code == "confirm_required" else 409 if exc.code == "busy" else 429 if exc.code in ("quota_exhausted", "client_cap") else 403 if exc.code == "disabled" else 400 if exc.code in ("invalid_id", "unknown_book") else 503
                        payload = {"error": {"code": exc.code, "message": exc.message}}
                        if exc.retry_after is not None:
                            payload["retry_after"] = exc.retry_after
                        return self._json(payload, status=status)
                    if admission.get("reused"):
                        existing = admission["fetch"]
                        existing_job = existing.get("job_id") if existing else None
                        if existing_job:
                            job = self.app.jobs.get_job(existing_job)
                            if job:
                                return self._json({"job": job, "reused": True}, status=202)
                    job = self.app.jobs.submit(args, client)
                    return self._json({"job": job, "reused": False}, status=202)
                job = self.app.jobs.submit(args, client)
            except JobLimitExceeded as exc:
                return self._json_error(429, str(exc))
            except ManyCopiesError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=_manycopies_http_status(exc.code))
            except ProQuestError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=_proquest_http_status(exc.code))
            except zlib_live.LiveError as exc:
                status = 412 if exc.code == "confirm_required" else 409 if exc.code == "busy" else 429 if exc.code in ("quota_exhausted", "client_cap") else 403 if exc.code == "disabled" else 400 if exc.code in ("invalid_id", "unknown_book") else 503
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=status)
            except ValueError as exc:
                return self._json_error(400, str(exc))
            LOG.info(
                "queue job=%s mode=%s client=%s peer=%s",
                job["id"][:8],
                job["mode"],
                client[:12],
                self.client_address[0],
            )
            return self._json({"job": job}, status=202)

        if path == "/archive/quotes":
            return self._quotes(args)
        if path == "/archive/editions":
            return self._editions(args)
        if path == "/archive/precedent":
            return self._precedent(args)
        return self._deeper(args)

    def _deeper(self, args):
        terms = [" ".join(str(args.get(name) or "").split()) for name in ("q", "title", "author")]
        self._from_deep_index("search", tuple(term.lower() for term in terms), lambda: fed.deeper(self.app.search, *terms, count=_how_common()))

    def _wide(self, args):
        try:
            asked = wide_search.asked_from(args)
        except ValueError as exc:
            return self._json_error(400, str(exc))
        least = args.get("least")
        least = least if isinstance(least, int) and 1 <= least <= 50 else wide_search.READY_SEEDS
        is_local = args.get("is_local") is True
        found = self.app.wide.get((asked, least, is_local))
        if found is None:
            try:
                found = wide_search.wide(self.app.search, None if is_local else self._copies_of(asked), asked, least)
            except wide_search.Busy:
                return self._json_error(429, "The library is searching for others. Try again in a moment.")
            LOG.info("wide search works=%s silent=%s seconds=%s", found["count"], ",".join(found["silent"]), found["seconds"])
            if not found["silent"] and all(work["reason"] != "not_checked" for work in found["works"]):
                self.app.wide.put((asked, least, is_local), found)
        return self._json(found)

    def _page(self, args):
        try:
            address, data = web_page.fetch(args.get("address"))
        except web_page.Refused as told:
            LOG.info("web page refused=%s", told.reason)
            return self._json({"refused": told.reason})
        LOG.info("web page bytes=%s", len(data))
        return self._json({"address": address, "data": base64.b64encode(data).decode("ascii")})

    def _copies_of(self, asked):
        if not self.app.manycopies.config.flags.get("search_enabled"):
            return None
        group = "articles" if asked.kind == "article" else "books"
        client = self.headers.get("X-Swarmholler-Client") or "wide"
        return lambda words: self.app.manycopies.search(words, group, 0, client)["rows"]

    def _quotes(self, args):
        text, title, author = (" ".join(str(args.get(name) or "").split()) for name in ("text", "title", "author"))
        has_papers = args.get("papers") is not False

        def ask():
            rows, cost = scry_lines.quotes(text, title[:300], author[:300], _how_common(), has_papers)
            fed.enrich(rows, self.app.search)
            return rows, cost

        self._from_deep_index("quotes", (text, title, author, has_papers), ask)

    def _editions(self, args):
        wanted = scry_lines.wanted_editions(args.get("wanted"))
        if not wanted:
            return self._json_error(400, "Name the editions.")

        def ask():
            rows, cost = scry_lines.editions(wanted, _how_common())
            fed.enrich(rows, self.app.search)
            return rows, cost

        self._from_deep_index("editions", (json.dumps(wanted, sort_keys=True),), ask)

    def _precedent(self, args):
        wanted = scry_lines.wanted_precedent(args)
        if not wanted:
            return self._json_error(400, "Name the translation and the forms.")
        self._from_deep_index("precedent", (json.dumps(wanted),), lambda: scry_lines.precedent(*wanted))

    def _from_deep_index(self, kind, asked, ask):
        rows = self.app.deep.get((kind, *asked))
        cost = 0
        if rows is None:
            asker = self.headers.get("X-Swarmholler-Client") or self.client_address[0]
            if not self.app.allow_lookup(f"{asker} {kind}"):
                return self._json_error(429, "Too many searches of the Deep Index. Wait a moment.")
            LOG.info("deep index %s peer=%s", kind, self.client_address[0])
            try:
                rows, cost = ask()
            except scry_lookup.ScryError as exc:
                LOG.warning("deep index refused code=%s", exc.code or "none")
                return self._json({"error": str(exc)}, status=exc.status, headers={DEEP_COST: str(exc.spent)})
            except ValueError as exc:
                return self._json_error(400, str(exc))
            except Exception:
                LOG.exception("deep index failed")
                return self._json_error(502, scry_lookup.DOWN[1])
            self.app.deep.put((kind, *asked), rows)
        return self._json(rows, headers={DEEP_COST: str(cost)})

    @ACTIVITY.counted
    def do_DELETE(self):
        if not self._host_ok():
            return
        if not self._same_origin():
            return self.send_error(403, "Cross-origin requests are not allowed")
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        client = query.get("client", [""])[0] or self.headers.get(
            "X-Swarmholler-Client", ""
        )
        if parsed.path.startswith("/api/admin/live"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            account_delete = re.fullmatch(r"/api/admin/live/accounts/([a-z0-9][a-z0-9_-]{0,31})", parsed.path)
            if account_delete:
                purge = query.get("purge", ["1"])[0].lower() not in ("0", "false", "no")
                try:
                    return self._json(self.app.live.remove_account(account_delete.group(1), purge=purge))
                except (ValueError, zlib_accounts.AccountPoolError) as exc:
                    return self._json_error(400, zlib_live.redact_text(exc))
            return self._json_error(404, "Not found")
        if parsed.path == "/api/jobs":
            ids_raw = query.get("ids", [""])[0].strip()
            ids = [value for value in ids_raw.split(",") if value] if ids_raw else None
            try:
                result = self.app.jobs.clear_jobs(client, ids)
            except ValueError as exc:
                return self._json_error(400, str(exc))
            LOG.info(
                "clear jobs client=%s peer=%s cleared=%s files_removed=%s",
                client[:12],
                self.client_address[0],
                result.get("cleared"),
                result.get("files_removed"),
            )
            return self._json(result)
        match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})", parsed.path)
        if match:
            try:
                job = self.app.jobs.cancel(match.group(1), client)
            except PermissionError as exc:
                return self._json_error(403, str(exc))
            except ValueError as exc:
                return self._json_error(400, str(exc))
            if job is None:
                return self._json_error(404, "Download job not found")
            LOG.info(
                "cancel job=%s client=%s peer=%s",
                job["id"][:8],
                client[:12],
                self.client_address[0],
            )
            return self._json({"job": job})
        return self._json_error(404, "Not found")

    @ACTIVITY.counted
    def do_HEAD(self):
        if not self._host_ok():
            return
        path = urlsplit(self.path).path
        match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})/file", path)
        if match:
            return self._send_job_file(match.group(1), head_only=True)
        if path == "/":
            return self._send_page(head_only=True)
        self.send_error(404)

    @ACTIVITY.counted
    def do_GET(self):
        if not self._host_ok():
            return
        parsed = urlsplit(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        def param(key, default=""):
            return params.get(key, [default])[0]

        if path == "/":
            return self._send_page(head_only=False)

        if path == "/api/info":
            return self._json(self.app.info())

        if path == "/api/health":
            return self._json({
                "ok": True,
                "tunnel": sg_tunnel.health(),
                "release": os.environ.get("SWARMHOLLER_RELEASE", ""),
                "active": ACTIVITY.others(),
            })

        if path == "/api/live/manycopies/status":
            return self._json(self.app.manycopies.status())
        if path == "/api/live/manycopies/summary":
            try:
                return self._json(self.app.manycopies.summary(refresh=param("refresh", "0") in ("1", "true", "yes")))
            except ManyCopiesError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=_manycopies_http_status(exc.code))
        if path == "/api/live/manycopies/search":
            try:
                return self._json(
                    self.app.manycopies.search(
                        param("q"),
                        group=param("group", "books") or "books",
                        offset=int(param("offset", "0") or "0"),
                        client=(self.headers.get("X-Swarmholler-Client") or param("client") or self.client_address[0])[:128],
                        refresh=param("refresh", "0") in ("1", "true", "yes"),
                    )
                )
            except ManyCopiesError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=_manycopies_http_status(exc.code))
            except (TypeError, ValueError) as exc:
                return self._json_error(400, str(exc))
        if path == "/api/live/manycopies/book":
            try:
                row = self.app.manycopies.book(param("kind"), param("key"))
            except ManyCopiesError as exc:
                return self._json({"error": {"code": exc.code, "message": exc.message}}, status=_manycopies_http_status(exc.code))
            return self._json(row) if row is not None else self._json_error(404, "Record not found in Many Copies cache")

        if path == "/api/live/proquest/status":
            return self._json(self.app.proquest.status())
        if path == "/api/live/proquest/search":
            try:
                return self._json(
                    self.app.proquest.search(
                        param("q"),
                        page=int(param("page", "1") or "1"),
                        client=(self.headers.get("X-Swarmholler-Client") or param("client") or self.client_address[0])[:128],
                        refresh=param("refresh", "0") in ("1", "true", "yes"),
                        downloadable=param("downloadable", "0") == "1",
                    )
                )
            except ProQuestError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=_proquest_http_status(exc.code))
            except (TypeError, ValueError) as exc:
                return self._json_error(400, str(exc))
        if path == "/api/live/proquest/book":
            try:
                row = self.app.proquest.book(param("id"))
            except ProQuestError as exc:
                return self._json({"error": {"code": exc.code, "message": exc.message}}, status=_proquest_http_status(exc.code))
            return self._json(row) if row is not None else self._json_error(404, "Record not found in ProQuest cache")
        if path == "/api/live/proquest/detail":
            try:
                return self._json(self.app.proquest.detail(param("id")))
            except ProQuestError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=_proquest_http_status(exc.code))

        if path == "/api/live/status":
            live_client = (self.headers.get("X-Swarmholler-Client") or param("client") or "").strip()[:128]
            raw_limit = (self.headers.get("X-Swarmholler-Live-Limit") or "").strip()
            try:
                client_limit = int(raw_limit) if raw_limit else None
            except ValueError:
                client_limit = None
            payload = self.app.live.status(admin=False, client=live_client, client_limit=client_limit)
            payload["admin"] = self._is_live_admin_client()
            if hasattr(self.app.jobs, "live_pending"):
                payload["download_waiting"] = self.app.jobs.live_pending()
            return self._json(payload)
        if path == "/api/live/search":
            try:
                rows = self.app.live.search(
                    param("q"),
                    page=int(param("page", "1") or "1"),
                    extensions=params.get("ext", []),
                    languages=params.get("lang", []),
                    client=self.headers.get("X-Swarmholler-Client", self.client_address[0]),
                    refresh=param("refresh", "0") in ("1", "true", "yes"),
                )
                return self._json({"state": rows["state"], "cached_at": rows.get("cached_at"), "page": rows["page"], "total_pages": rows["total_pages"], "rows": rows["rows"], "notice": rows.get("notice")})
            except zlib_live.LiveError as exc:
                payload = {"error": {"code": exc.code, "message": exc.message}}
                if exc.retry_after is not None:
                    payload["retry_after"] = exc.retry_after
                return self._json(payload, status=429 if exc.code == "rate_limited" else 403 if exc.code == "disabled" else 503)
            except (TypeError, ValueError) as exc:
                return self._json_error(400, str(exc))
        if path == "/api/live/book":
            try:
                book_id = zlib_live.validate_book_id(param("id"))
            except ValueError:
                return self._json_error(400, "invalid_id")
            book = self.app.live.book(book_id)
            return self._json(book) if book is not None else self._json_error(404, "Book not found in live cache")

        if path == "/api/admin/deep-index":
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if not scry_lookup.scry_key():
                return self._json({"has_key": False, "credit": None, "error": None})
            try:
                return self._json({"has_key": True, "credit": scry_lookup.scry_credit(), "error": None})
            except scry_lookup.ScryError as exc:
                return self._json({"has_key": True, "credit": None, "error": str(exc)})

        if path.startswith("/api/admin/manycopies"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if path == "/api/admin/manycopies":
                return self._json(self.app.manycopies.admin_status())
            return self._json_error(404, "Not found")

        if path.startswith("/api/admin/proquest"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if path == "/api/admin/proquest":
                return self._json(self.app.proquest.admin_status())
            return self._json_error(404, "Not found")

        if path.startswith("/api/admin/live"):
            if not self._is_live_admin_client():
                return self._json_error(403, "Admin routes are local-only")
            if path == "/api/admin/live/accounts":
                return self._json(self.app.live.admin_accounts())
            if path == "/api/admin/live":
                return self._json(self.app.live.status(admin=True))
            if path == "/api/admin/live/check":
                try:
                    return self._json(self.app.live.admin_check())
                except Exception:
                    return self._json(self.app.live.status(admin=True))
            if path == "/api/admin/live/clear-cache":
                self.app.live.cache.clear()
                return self._json({"ok": True})
            return self._json_error(404, "Not found")

        if path == "/api/jobs":
            client = param("client") or self.headers.get("X-Swarmholler-Client", "")
            try:
                client = JobManager._client_id(client)
                if not client:
                    raise ValueError("A client identifier is required")
                limit = max(1, min(100, int(param("limit", "25"))))
                since_raw = param("since", "").strip()
                since = float(since_raw) if since_raw else None
                if since is not None and since < 0:
                    raise ValueError("since must not be negative")
            except ValueError as exc:
                return self._json_error(400, str(exc))
            jobs = self.app.jobs.list_jobs(client, limit, since)
            cursor = max(
                [float(job.get("updated_at") or 0.0) for job in jobs] + [since or 0.0]
            )
            return self._json({"jobs": jobs, "cursor": cursor})

        match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})(/file)?", path)
        if match:
            if match.group(2):
                return self._send_job_file(match.group(1), head_only=False)
            job = self.app.jobs.get_job(match.group(1))
            if job is None:
                return self._json_error(404, "Download job not found")
            return self._json({"job": job})

        if path == "/status":
            return self._json(self.app.status_report())

        if path == "/catalogs":
            return self._json(["all", *fed.installed(), *(["archive"] if scry_lookup.scry_key() else [])])

        if path.startswith("/iacr/"):
            return self._send_iacr(path.removeprefix("/iacr/"))

        if path == "/search":
            try:
                catalog = param("catalog", "books") or "books"
                offset_raw = param("offset", "0") or "0"
                offset = int(offset_raw)
                if offset < 0:
                    raise ValueError("offset must not be negative")
                max_offset = (
                    DEFAULT_ALL_STATUS_OFFSET
                    if catalog == "all"
                    else SINGLE_CATALOG_MAX_OFFSET
                )
                if offset > max_offset:
                    raise ValueError("offset is too large for this catalog")
                page = fed.local(
                    self.app.search,
                    catalog,
                    param("q"),
                    param("title"),
                    param("author"),
                    offset,
                    41,
                )
                for row in fed.enrich(page, self.app.search):
                    if row.pop("local_path", None):
                        row["local_url"] = "/iacr/" + row["source_id"].removeprefix(
                            "iacr:"
                        )
            except (ValueError, sqlite3.Error):
                return self._json_error(400, "Try narrower search terms")
            return self._json(page)

        if path == "/api/suggest":
            import spelling

            catalog = param("catalog", "all") or "all"
            if catalog != "all" and catalog not in fed.installed():
                return self._json({"suggestion": None})
            try:
                suggestion = spelling.suggest(
                    param("q")[:256], param("title")[:256], param("author")[:256],
                    spelling.catalogue_counter(catalog),
                )
            except Exception as exc:
                LOG.warning("suggest failed: %s", type(exc).__name__)
                suggestion = None
            return self._json({"suggestion": suggestion})

        icon = site_icons.find(path)
        if icon:
            return self._send_bytes(icon.body, icon.mime, cache_control=site_icons.CACHE)
        return self.send_error(404)

    def _send_iacr(self, key):
        from papers import by_id

        if not re.fullmatch(r"[0-9]{4}/[0-9]{1,4}", key):
            return self.send_error(404)
        row = by_id("iacr:" + key)
        if not row or not row.get("local_path"):
            return self.send_error(404)
        path = Path(row["local_path"])
        if path.is_symlink() or not path.is_file():
            return self.send_error(404)
        name = key.replace("/", "-") + ".pdf"
        try:
            stream = path.open("rb")
        except OSError:
            return self.send_error(404)
        with stream:
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header(
                "Content-Disposition",
                f'inline; filename="{name}"; filename*=UTF-8\'\'{quote(name)}',
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                shutil.copyfileobj(stream, self.wfile)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    @staticmethod
    def _parse_range(value, size):
        if not value or "," in value or not value.startswith("bytes="):
            return None
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", value.strip())
        if not match or (not match.group(1) and not match.group(2)):
            return None
        if size <= 0:
            return None
        if not match.group(1):
            suffix = int(match.group(2))
            if suffix <= 0:
                return None
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else size - 1
            if start >= size or end < start:
                return None
            end = min(end, size - 1)
        return start, end

    def _send_job_file(self, job_id, head_only):
        job, path = self.app.jobs.acquire_file(job_id)
        if path is None:
            existing = self.app.jobs.get_job(job_id)
            if existing is None:
                return self._json_error(404, "Download job not found")
            if existing["status"] == "expired":
                return self._json_error(410, "This file was auto-removed from downloads")
            if existing["status"] in (
                "queued",
                "resolving",
                "downloading",
                "verifying",
                "converting",
            ):
                return self._json_error(409, "The file is not ready yet")
            return self._json_error(410, "The file is no longer in downloads")

        completed = False
        try:
            stat = path.stat()
        except OSError:
            self.app.jobs.release_file(job_id, completed=False)
            return self._json_error(410, "The file is no longer in downloads")
        try:
            size = stat.st_size
            start, end, status = 0, size - 1, 200
            range_header = self.headers.get("Range")
            if range_header:
                parsed_range = self._parse_range(range_header, size)
                if parsed_range is None:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = parsed_range
                status = 206
            length = max(0, end - start + 1)
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.name.lower().endswith(".fb2.zip"):
                mime = "application/zip"
            filename = job["filename"] or path.name
            fallback = "".join(
                char if 32 <= ord(char) < 127 and char not in '"\\' else "_"
                for char in filename
            )
            modified = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if made_from := self.app.jobs.made_from(job_id):
                self.send_header("X-Made-From", made_from)
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header(
                "Last-Modified", modified.strftime("%a, %d %b %Y %H:%M:%S GMT")
            )
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(filename)}',
            )
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if head_only:
                return
            if length == 0:
                completed = status == 200 and size == 0
                return
            try:
                with path.open("rb") as stream:
                    stream.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = stream.read(min(1024 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                completed = remaining == 0 and end == size - 1
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        finally:
            if completed:
                LOG.info(
                    "file delivery job=%s peer=%s bytes=%s",
                    job_id[:8],
                    self.client_address[0],
                    size,
                )
            self.app.jobs.release_file(job_id, completed=completed)


def build_server(
    search,
    *,
    host="0.0.0.0",
    port=8743,
    downloads_dir=None,
    jobs_db=None,
    timeout=600,
    workers=WORKERS,
    retention_seconds=DEFAULT_RETENTION_SECONDS,
    cleanup_interval=DEFAULT_SWEEP_INTERVAL,
    allow_nets=None,
    status_ttl=600.0,
    live=None,
    manycopies=None,
    proquest=None,
    library=None,
):
    downloads = Path(downloads_dir or ROOT / "downloads").resolve()
    db_path = Path(jobs_db or ROOT / "swarmholler-jobs.db").resolve()
    server = SwarmServer((host, int(port)), Handler)
    try:
        app = Application(
            search,
            downloads,
            db_path,
            bind_host=host,
            timeout=timeout,
            workers=workers,
            retention_seconds=retention_seconds,
            cleanup_interval=cleanup_interval,
            allow_nets=allow_nets,
            status_ttl=status_ttl,
            live=live,
            manycopies=manycopies,
            proquest=proquest,
            library=library,
        )
    except BaseException:
        server.server_close()
        raise
    server.app = app
    app.set_port(server.server_port)
    return server
