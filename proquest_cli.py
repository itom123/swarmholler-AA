from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from proquest_client import DEFAULT_DATA_DIR, ClientError as CliError, ProQuestClient, atomic_json, clean_text, read_json, state_path, storage_path
from proquest_reader import DEFAULT_DPI, DEFAULT_ZOOM_STEPS, capture_reader

VERSION = "0.3.0"
DEFAULT_BASE = "https://ebookcentral.proquest.com/"
RESULT_SELECTOR = ".pub-list-item-description > a, a[href*='detail.action?docID='], a[href*='/#/detail?docID=']"
VIEWPORT = {"width": 1440, "height": 1000}
BROWSER_ARGS = ["--disable-blink-features=AutomationControlled"]
RENEW_SECONDS = 25.0
EXIT_CODES = {"ok": 0, "usage": 2, "signed_out": 3, "network": 4, "upstream": 5, "bad_output": 6, "timeout": 7, "read_only": 8, "verification_failed": 9, "too_large": 10, "rate_limited": 11, "cancelled": 130}


def now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def data_dir(value: str | None) -> Path:
    configured = value or os.environ.get("SWARMHOLLER_PROQUEST_DATA") or str(DEFAULT_DATA_DIR)
    return Path(configured).expanduser().resolve()


def save_storage(context, root: Path) -> None:
    try:
        atomic_json(storage_path(root), context.storage_state())
    except Exception:
        pass


def apply_storage(context, root: Path) -> None:
    path = storage_path(root)
    if not path.is_file():
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    cookies = payload.get("cookies") if isinstance(payload, dict) else None
    if isinstance(cookies, list) and cookies:
        try:
            context.add_cookies(cookies)
        except Exception:
            pass
    origins = payload.get("origins") if isinstance(payload, dict) else None
    if isinstance(origins, list):
        stores = {}
        for origin in origins:
            if not isinstance(origin, dict) or not origin.get("origin"):
                continue
            values = {str(item.get("name")): str(item.get("value") or "") for item in (origin.get("localStorage") or []) if isinstance(item, dict) and item.get("name")}
            if values:
                stores[str(origin["origin"])] = values
        if stores:
            script = "(() => { const stores = " + json.dumps(stores) + "; const values = stores[location.origin]; if (values) { for (const [key, value] of Object.entries(values)) { try { localStorage.setItem(key, value); } catch (error) {} } } })();"
            context.add_init_script(script)


def base_from_url(value: str) -> tuple[str, str]:
    parts = urlsplit(value)
    match = re.search(r"/lib/([^/]+)/", parts.path)
    if not match:
        raise CliError("usage", "The library URL must contain /lib/<library>/.")
    library = match.group(1)
    base = urlunsplit((parts.scheme, parts.netloc, f"/lib/{library}/", "", ""))
    return library, base


def base_for_login(args: argparse.Namespace, root: Path) -> tuple[str, str, str]:
    state = read_json(state_path(root))
    entry_url = str(getattr(args, "entry_url", "") or "").strip()
    start_url = str(getattr(args, "start_url", "") or "").strip()
    if args.library:
        base = urljoin(DEFAULT_BASE, f"lib/{args.library}/")
        chosen = entry_url or start_url
        return args.library, base, chosen or urljoin(base, "home.action")
    if entry_url:
        raise CliError("usage", "Pass --library <slug> with --entry-url.")
    if args.start_url:
        library, base = base_from_url(args.start_url)
        return library, base, args.start_url
    if state.get("base_url"):
        return str(state.get("library") or ""), str(state["base_url"]), str(state.get("start_url") or urljoin(str(state["base_url"]), "home.action"))
    raise CliError("usage", "Pass --library <slug>, or --start-url <reader-or-home URL>.")


def chrome_executable() -> str | None:
    override = str(os.environ.get("SWARMHOLLER_CHROME") or "").strip()
    candidates = [override] if override else []
    if os.name == "nt":
        for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
            if root:
                candidates.append(str(Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        resolved = shutil.which(name)
        if resolved:
            candidates.append(resolved)
    for value in candidates:
        if value and Path(value).is_file():
            return value
    return None


def action_url(base: str, action: str, query: dict | None = None) -> str:
    value = urljoin(base, action)
    if not query:
        return value
    parts = urlsplit(value)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    pairs.extend((str(key), str(item)) for key, item in query.items() if item is not None)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ""))


def is_login_url(value: str) -> bool:
    parts = urlsplit(value)
    host = parts.netloc.lower()
    path = parts.path.lower()
    if parts.netloc.lower() not in ("ebookcentral.proquest.com", "") and host != "ebookcentral.proquest.com":
        if any(marker in host for marker in ("login.microsoftonline.com", "okta.com", "auth0.com", "openathens", "shibboleth", "idp.", "sso.")):
            return True
    if any(marker in path for marker in ("/login", "/signin", "/saml", "/idp", "/sso")):
        return True
    return "samlrequest=" in parts.query.lower()


def page_login_required(page) -> bool:
    if is_login_url(page.url):
        return True
    try:
        password = page.locator("input[type='password']")
        if password.count() > 0 and password.first.is_visible():
            if page.locator(RESULT_SELECTOR).count() == 0:
                return True
    except Exception:
        pass
    return False


def launch_context(playwright, root: Path, headless: bool):
    profile = root / "chrome-profile"
    profile.mkdir(parents=True, exist_ok=True)
    options = {
        "user_data_dir": str(profile),
        "headless": headless,
        "accept_downloads": True,
        "viewport": VIEWPORT,
        "args": BROWSER_ARGS,
    }
    try:
        context = playwright.chromium.launch_persistent_context(channel="chrome", **options)
    except Exception as first:
        try:
            context = playwright.chromium.launch_persistent_context(**options)
        except Exception as second:
            raise CliError("browser", f"Could not launch Chrome or bundled Chromium: {first}; {second}") from second
    apply_storage(context, root)
    return context


def open_session(playwright, root: Path):
    try:
        browser = playwright.chromium.launch(channel="chrome", headless=True, args=BROWSER_ARGS)
    except Exception as first:
        try:
            browser = playwright.chromium.launch(headless=True, args=BROWSER_ARGS)
        except Exception as second:
            raise CliError("browser", f"Could not launch Chrome or bundled Chromium: {first}; {second}") from second
    context = browser.new_context(viewport=VIEWPORT)
    apply_storage(context, root)
    return context


def open_page(context):
    page = context.pages[0] if context.pages else context.new_page()
    page.set_default_timeout(15000)
    return page


def verify_authenticated(context, base: str) -> bool:
    page = context.new_page()
    page.set_default_timeout(15000)
    try:
        page.goto(action_url(base, "search.action", {"query": "the"}), wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1500)
        if page_login_required(page):
            return False
        return urlsplit(page.url).netloc.lower() == urlsplit(base).netloc.lower()
    except Exception:
        return False
    finally:
        page.close()


def command_login(args: argparse.Namespace) -> dict:
    from playwright.sync_api import sync_playwright
    root = data_dir(args.data_dir)
    library, base, start_url = base_for_login(args, root)
    if args.wait_seconds is None:
        chrome = chrome_executable()
        if not chrome:
            raise CliError("browser", "Chrome was not found. Set SWARMHOLLER_CHROME to chrome.exe or install Google Chrome.")
        profile = root / "chrome-profile"
        profile.mkdir(parents=True, exist_ok=True)
        print(
            "Normal Chrome is opening with a dedicated ProQuest profile. Complete the institutional sign-in or library handoff. "
            "When the Ebook Central page is open, close the Chrome window. The CLI will verify the session automatically.",
            file=sys.stderr,
        )
        command = [
            chrome,
            f"--user-data-dir={profile}",
            "--profile-directory=Default",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            start_url,
        ]
        try:
            process = subprocess.Popen(command)
            process.wait()
        except KeyboardInterrupt as exc:
            try:
                process.terminate()
            except Exception:
                pass
            raise CliError("cancelled", "Login was interrupted.") from exc
        with sync_playwright() as playwright:
            context = launch_context(playwright, root, headless=True)
            try:
                if not verify_authenticated(context, base):
                    raise CliError("signed_out", "The Chrome window closed without an Ebook Central session. Run login again and keep the Ebook Central page open before closing Chrome.")
                payload = {
                    "version": VERSION,
                    "library": library,
                    "base_url": base,
                    "start_url": start_url,
                    "logged_in_at": now(),
                    "verified_at": now(),
                }
                atomic_json(state_path(root), payload)
                save_storage(context, root)
                return {"ok": True, "signed_in": True, "library": library, "base_url": base}
            finally:
                context.close()
    with sync_playwright() as playwright:
        context = launch_context(playwright, root, headless=False)
        try:
            page = open_page(context)
            page.goto(start_url, wait_until="domcontentloaded", timeout=45000)
            if args.wait_seconds is None:
                print("Complete the institutional login in the browser, then press Enter here.", file=sys.stderr)
                try:
                    input()
                except EOFError:
                    pass
            else:
                page.wait_for_timeout(int(max(0.0, args.wait_seconds) * 1000))
            if not verify_authenticated(context, base):
                raise CliError("signed_out", "Login was not complete. The profile was not saved as authenticated.")
            payload = {
                "version": VERSION,
                "library": library,
                "base_url": base,
                "start_url": start_url,
                "logged_in_at": now(),
                "verified_at": now(),
            }
            atomic_json(state_path(root), payload)
            save_storage(context, root)
            return {"ok": True, "signed_in": True, "library": library, "base_url": base}
        finally:
            context.close()


def has_session(context, base: str) -> bool:
    try:
        return bool(context.request.get(urljoin(base, "api/session"), timeout=15000).json().get("userID"))
    except Exception:
        return False


def command_renew(args: argparse.Namespace) -> dict:
    root = data_dir(args.data_dir)
    base = str(read_json(state_path(root)).get("base_url") or "")
    if not base:
        raise CliError("signed_out", "No ProQuest login. Run the login command first.")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        context = open_session(playwright, root)
        try:
            page = open_page(context)
            page.goto(action_url(base, "search.action", {"query": "the"}), wait_until="domcontentloaded", timeout=30000)
            until = time.monotonic() + RENEW_SECONDS
            while not has_session(context, base):
                if time.monotonic() > until:
                    raise CliError("signed_out", "The library asks for a new sign-in. Run the login command.")
                page.wait_for_timeout(500)
            save_storage(context, root)
            return {"ok": True, "signed_in": True}
        finally:
            context.close()


def command_status(args: argparse.Namespace) -> dict:
    root = data_dir(args.data_dir)
    state = read_json(state_path(root))
    if not state:
        return {"ok": True, "signed_in": False, "library": None, "base_url": None, "verified": False}
    signed_in = True
    if args.verify:
        signed_in = ProQuestClient(root).signed_in()
        if signed_in:
            atomic_json(state_path(root), {**state, "verified_at": now()})
    return {"ok": True, "signed_in": signed_in, "library": state.get("library"), "base_url": state.get("base_url"), "verified": bool(args.verify)}


def command_search(args: argparse.Namespace) -> dict:
    query = clean_text(args.query, 300)
    if not query:
        raise CliError("usage", "The search query is empty.")
    page = max(1, args.page)
    found = ProQuestClient(data_dir(args.data_dir)).search(query, page, max(1, min(args.limit, 50)), downloadable=args.downloadable)
    return {"ok": True, "query": query, "page": page, **found}


def doc_id_of(value: str) -> str:
    if not re.fullmatch(r"[0-9]{1,12}", value):
        raise CliError("usage", "docID must be a positive integer with at most 12 digits.")
    return value


def command_detail(args: argparse.Namespace) -> dict:
    return {"ok": True, "row": ProQuestClient(data_dir(args.data_dir)).detail(doc_id_of(args.id))}


def command_download(args: argparse.Namespace) -> dict:
    def tell(done: int, total: int) -> None:
        print(f"PROGRESS {done}/{total} bytes", file=sys.stderr)
    return {"ok": True, **ProQuestClient(data_dir(args.data_dir)).download(doc_id_of(args.id), Path(args.out).expanduser().resolve(), progress=tell)}


def command_scrape(args: argparse.Namespace) -> dict:
    from playwright.sync_api import sync_playwright
    root = data_dir(args.data_dir)
    state = read_json(state_path(root))
    if not state.get("base_url"):
        raise CliError("signed_out", "No ProQuest login profile. Run the login command first.")
    base = str(state["base_url"])
    doc_id = doc_id_of(args.id)
    output = Path(args.out).expanduser().resolve()
    if output.exists():
        output.unlink()
    zoom_steps = max(0, min(int(args.zoom_steps), 12))
    dpi = float(args.dpi or DEFAULT_DPI)
    fallback = ""
    try:
        fallback = str(ProQuestClient(root).detail(doc_id).get("title") or "")
    except Exception:
        fallback = ""
    with sync_playwright() as playwright:
        context = open_session(playwright, root)
        try:
            page = open_page(context)
            page.goto(action_url(base, "reader.action", {"docID": doc_id}), wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1200)
            if page_login_required(page):
                raise CliError("signed_out", "The ProQuest session is signed out. Run the login or renew command again.")
            supplied = {
                "title": str(getattr(args, "title", "") or ""),
                "author": str(getattr(args, "author", "") or ""),
                "publisher": str(getattr(args, "publisher", "") or ""),
                "language": str(getattr(args, "language", "") or ""),
                "isbn": str(getattr(args, "isbn", "") or ""),
                "date": str(getattr(args, "date", "") or ""),
            }
            result = capture_reader(context, page, doc_id, output, zoom_steps=zoom_steps, dpi=dpi, title_fallback=fallback, metadata=supplied)
            save_storage(context, root)
            return result
        finally:
            context.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="proquest_cli.py", description="Headless ProQuest Ebook Central CLI for Swarmholler.")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--json", action="store_true", dest="json_always")
    sub = parser.add_subparsers(dest="command", required=True)
    login = sub.add_parser("login")
    login.add_argument("--library", default="")
    login.add_argument("--entry-url", default="")
    login.add_argument("--start-url", default="")
    login.add_argument("--wait-seconds", type=float, default=None)
    login.add_argument("--json", action="store_true")
    status = sub.add_parser("status")
    status.add_argument("--verify", action="store_true")
    status.add_argument("--json", action="store_true")
    renew = sub.add_parser("renew")
    renew.add_argument("--json", action="store_true")
    search = sub.add_parser("search")
    search.add_argument("--query", required=True)
    search.add_argument("--page", type=int, default=1)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--downloadable", action="store_true")
    search.add_argument("--json", action="store_true")
    detail = sub.add_parser("detail")
    detail.add_argument("--id", required=True)
    detail.add_argument("--json", action="store_true")
    download = sub.add_parser("download")
    download.add_argument("--id", required=True)
    download.add_argument("--out", required=True)
    download.add_argument("--json", action="store_true")
    scrape = sub.add_parser("scrape")
    scrape.add_argument("--id", required=True)
    scrape.add_argument("--out", required=True)
    scrape.add_argument("--zoom-steps", type=int, default=DEFAULT_ZOOM_STEPS)
    scrape.add_argument("--dpi", type=float, default=DEFAULT_DPI)
    scrape.add_argument("--title", default="")
    scrape.add_argument("--author", default="")
    scrape.add_argument("--publisher", default="")
    scrape.add_argument("--language", default="")
    scrape.add_argument("--isbn", default="")
    scrape.add_argument("--date", default="")
    scrape.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {"login": command_login, "status": command_status, "renew": command_renew, "search": command_search, "detail": command_detail, "download": command_download, "scrape": command_scrape}
    try:
        payload = handlers[args.command](args)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    except CliError as exc:
        print(json.dumps({"ok": False, "error": {"code": exc.code, "message": exc.message}}, ensure_ascii=False))
        return EXIT_CODES.get(exc.code, 1)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": {"code": "upstream", "message": f"{type(exc).__name__}: {exc}"}}, ensure_ascii=False))
        return EXIT_CODES["upstream"]


if __name__ == "__main__":
    raise SystemExit(main())
