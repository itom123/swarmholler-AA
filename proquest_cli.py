from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

VERSION = "0.1.0"
DEFAULT_DATA_DIR = Path.home() / ".swarmholler" / "proquest"
DEFAULT_BASE = "https://ebookcentral.proquest.com/"
RESULT_SELECTOR = ".pub-list-item-description > a, a[href*='detail.action?docID='], a[href*='/#/detail?docID=']"
PREV_SELECTOR = "#tool-pager-prev, #prevPage"
NEXT_SELECTOR = "#tool-pager-next, #nextPage"
ZOOM_IN_SELECTOR = "#tool-viewlarger, .ga_reader_toolbar_zoom_in_btn, button[aria-label='Zoom In'], button[title='Zoom In']"
SWITCH_PDF_SELECTOR = "#switchToPdfReaderBtn"
PAGE_CHANGE_TIMEOUT = 3.0
PAGE_STABLE_SECONDS = 0.35
NOOP_RETRIES = 2
MAX_PAGES = 5000
VIEWPORT = {"width": 1440, "height": 1000}
BROWSER_ARGS = ["--disable-blink-features=AutomationControlled"]
DEFAULT_DPI = 262.0
EXIT_CODES = {"ok": 0, "usage": 2, "signed_out": 3, "network": 4, "upstream": 5, "bad_output": 6, "timeout": 7, "cancelled": 130}


class CliError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def data_dir(value: str | None) -> Path:
    configured = value or os.environ.get("SWARMHOLLER_PROQUEST_DATA") or str(DEFAULT_DATA_DIR)
    return Path(configured).expanduser().resolve()


def atomic_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + os.urandom(4).hex())
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def state_path(root: Path) -> Path:
    return root / "state.json"


def storage_path(root: Path) -> Path:
    return root / "storage.json"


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


def read_state(root: Path) -> dict:
    path = state_path(root)
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def base_from_url(value: str) -> tuple[str, str]:
    parts = urlsplit(value)
    match = re.search(r"/lib/([^/]+)/", parts.path)
    if not match:
        raise CliError("usage", "The library URL must contain /lib/<library>/.")
    library = match.group(1)
    base = urlunsplit((parts.scheme, parts.netloc, f"/lib/{library}/", "", ""))
    return library, base


def base_for_login(args: argparse.Namespace, root: Path) -> tuple[str, str, str]:
    state = read_state(root)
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


def clean_text(value: object, limit: int = 2000) -> str:
    text = str(value or "")
    text = re.sub(r"(?<=\w)\ufffd(?=\w)", "'", text)
    text = text.replace("\ufffd", "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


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
    context = browser.new_context(accept_downloads=True, viewport=VIEWPORT)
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


def parse_ris(text: str) -> dict:
    fields: dict[str, list[str]] = {}
    for line in str(text or "").splitlines():
        match = re.match(r"^([A-Z0-9]{2})\s+-\s?(.*)$", line)
        if not match:
            continue
        fields.setdefault(match.group(1), []).append(match.group(2).strip())
    def first(*names: str) -> str:
        for name in names:
            values = fields.get(name) or []
            if values:
                return clean_text(values[0])
        return ""
    year_text = first("PY", "Y1", "DA")
    year_match = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", year_text)
    authors = [clean_text(value) for value in (fields.get("AU") or fields.get("A1") or []) if clean_text(value)]
    return {
        "title": first("TI", "T1", "CT"),
        "authors": authors,
        "year": int(year_match.group(1)) if year_match else None,
        "publisher": first("PB"),
        "language": first("LA"),
        "isbns": [clean_text(value) for value in (fields.get("SN") or []) if clean_text(value)],
        "abstract": clean_text(" ".join(fields.get("AB") or []), 4000),
        "ris": text,
    }


def fetch_ris(context, base: str, doc_id: str) -> dict:
    try:
        response = context.request.get(
            action_url(base, "biblioExport.action", {"docID": doc_id}),
            timeout=20000,
            headers={"Referer": action_url(base, "detail.action", {"docID": doc_id})},
        )
        if not response.ok:
            return {}
        return parse_ris(response.text())
    except Exception:
        return {}


def build_row(base: str, doc_id: str, title: str, ris: dict) -> dict:
    title_value = clean_text(ris.get("title") or title or doc_id, 500)
    authors = list(ris.get("authors") or [])
    return {
        "source": "proquest",
        "doc_id": doc_id,
        "id": doc_id,
        "uid": f"proquest:{doc_id}",
        "title": title_value,
        "authors": authors,
        "author": ", ".join(authors),
        "publisher": clean_text(ris.get("publisher"), 300),
        "year": ris.get("year"),
        "language": clean_text(ris.get("language"), 40),
        "isbns": list(ris.get("isbns") or []),
        "abstract": clean_text(ris.get("abstract"), 4000),
        "format": "pdf",
        "detail_url": action_url(base, "detail.action", {"docID": doc_id}),
        "reader_url": action_url(base, "reader.action", {"docID": doc_id}),
    }


def extract_search_anchors(page) -> tuple[list[dict], bool]:
    result = page.evaluate(
        """() => {
          const seen = new Set();
          const rows = [];
          const anchors = document.querySelectorAll('.pub-list-item-description > a, a[href*="detail.action?docID="], a[href*="/#/detail?docID="]');
          for (const anchor of anchors) {
            const href = anchor.href || '';
            const match = href.match(/[?&]docID=(\\d+)/i);
            if (!match || seen.has(match[1])) continue;
            const title = (anchor.innerText || anchor.textContent || anchor.getAttribute('title') || '').replace(/\\s+/g, ' ').trim();
            if (!title) continue;
            seen.add(match[1]);
            rows.push({ doc_id: match[1], title, detail_url: href });
          }
          const next = document.querySelector("a[rel='next'], a.next, .pagination a.next, .pagination-next, a[aria-label*='Next' i]");
          const nextDisabled = next ? (next.classList.contains('disabled') || next.getAttribute('aria-disabled') === 'true') : true;
          return { rows, has_more: Boolean(next && !nextDisabled) };
        }"""
    )
    return list(result.get("rows") or []), bool(result.get("has_more"))


def advance_search_page(page, target: int) -> int:
    current = 1
    while current < target:
        next_links = page.locator("a[aria-label='Next Page']")
        clicked = False
        before_rows, _ = extract_search_anchors(page)
        before_ids = [row.get("doc_id") for row in before_rows]
        for index in range(next_links.count()):
            link = next_links.nth(index)
            try:
                classes = str(link.get_attribute("class") or "")
                if not link.is_visible() or link.is_disabled() or link.get_attribute("aria-disabled") == "true" or "disabled" in classes.split():
                    continue
                link.click(timeout=4000)
                clicked = True
                break
            except Exception:
                continue
        if not clicked:
            break
        changed = False
        started = time.monotonic()
        while time.monotonic() - started < 8.0:
            page.wait_for_timeout(250)
            after_rows, _ = extract_search_anchors(page)
            after_ids = [row.get("doc_id") for row in after_rows]
            if after_ids and after_ids != before_ids:
                changed = True
                break
        if not changed:
            break
        current += 1
    return current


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


def command_status(args: argparse.Namespace) -> dict:
    root = data_dir(args.data_dir)
    state = read_state(root)
    if not state:
        return {"ok": True, "signed_in": False, "library": None, "base_url": None, "verified": False}
    if args.verify:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            context = open_session(playwright, root)
            try:
                valid = verify_authenticated(context, str(state["base_url"]))
                if valid:
                    save_storage(context, root)
            finally:
                context.close()
        if valid:
            state["verified_at"] = now()
            atomic_json(state_path(root), state)
        return {"ok": True, "signed_in": valid, "library": state.get("library"), "base_url": state.get("base_url"), "verified": True}
    return {"ok": True, "signed_in": True, "library": state.get("library"), "base_url": state.get("base_url"), "verified": False}


def command_search(args: argparse.Namespace) -> dict:
    from playwright.sync_api import sync_playwright
    root = data_dir(args.data_dir)
    state = read_state(root)
    if not state.get("base_url"):
        raise CliError("signed_out", "No ProQuest login profile. Run the login command first.")
    base = str(state["base_url"])
    query = clean_text(args.query, 300)
    if not query:
        raise CliError("usage", "The search query is empty.")
    page_number = max(1, int(args.page or 1))
    limit = max(1, min(int(args.limit or 20), 50))
    with sync_playwright() as playwright:
        context = open_session(playwright, root)
        try:
            page = open_page(context)
            page.goto(action_url(base, "search.action", {"query": query}), wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_selector(RESULT_SELECTOR, timeout=6000)
            except Exception:
                page.wait_for_timeout(1200)
            if page_login_required(page):
                raise CliError("signed_out", "The ProQuest profile is signed out. Run the login command again.")
            reached_page = advance_search_page(page, page_number)
            anchors, has_more = extract_search_anchors(page)
            anchors = anchors[:limit]
            rows = []
            for anchor in anchors:
                ris = fetch_ris(context, base, str(anchor["doc_id"]))
                rows.append(build_row(base, str(anchor["doc_id"]), str(anchor.get("title") or ""), ris))
                page.wait_for_timeout(120)
            save_storage(context, root)
            return {
                "ok": True,
                "source": "proquest",
                "query": query,
                "page": reached_page,
                "rows": rows,
                "has_more": has_more,
                "generated_at": now(),
            }
        finally:
            context.close()


def command_detail(args: argparse.Namespace) -> dict:
    from playwright.sync_api import sync_playwright
    root = data_dir(args.data_dir)
    state = read_state(root)
    if not state.get("base_url"):
        raise CliError("signed_out", "No ProQuest login profile. Run the login command first.")
    base = str(state["base_url"])
    doc_id = validate_doc_id(args.id)
    with sync_playwright() as playwright:
        context = open_session(playwright, root)
        try:
            page = open_page(context)
            page.goto(action_url(base, "detail.action", {"docID": doc_id}), wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(800)
            if page_login_required(page):
                raise CliError("signed_out", "The ProQuest profile is signed out. Run the login command again.")
            title = ""
            for selector in ("h1", ".book-title", "[class*='title']"):
                locator = page.locator(selector).first
                try:
                    if locator.count() > 0:
                        title = clean_text(locator.inner_text(timeout=1500), 500)
                        if title:
                            break
                except Exception:
                    continue
            ris = fetch_ris(context, base, doc_id)
            row = build_row(base, doc_id, title, ris)
            save_storage(context, root)
            return {"ok": True, "row": row}
        finally:
            context.close()


def validate_doc_id(value: object) -> str:
    text = str(value or "").strip()
    if not re.fullmatch(r"[0-9]{1,12}", text):
        raise CliError("usage", "docID must be a positive integer with at most 12 digits.")
    return text


def snapshot(page) -> dict:
    return page.evaluate(
        """() => {
          const hash = (value) => {
            let h = 2166136261 >>> 0;
            for (let i = 0; i < value.length; i += 1) { h ^= value.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
            return h.toString(16).padStart(8, '0');
          };
          const labelElement = document.querySelector('#tool-current-page-loc, .ga_reader_toolbar_page_location_btn');
          const label = labelElement ? String(labelElement.innerText || labelElement.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim() : '';
          const prev = document.querySelector('#tool-pager-prev, #prevPage');
          const next = document.querySelector('#tool-pager-next, #nextPage');
          const disabled = (button) => !button || button.disabled === true || button.getAttribute('aria-disabled') === 'true' || button.hasAttribute('disabled') || button.classList.contains('disabled');
          const images = Array.from(document.querySelectorAll('img')).filter((image) => (image.currentSrc || image.src || '').includes('docImage.action'));
          const visible = images.filter((image) => {
            const rect = image.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth;
          }).slice(0, 4).map((image) => hash(image.currentSrc || image.src || ''));
          const marker = [label, Math.round(scrollX), Math.round(scrollY), visible.join('.')].join('|');
          return {
            marker,
            prevDisabled: disabled(prev),
            nextDisabled: disabled(next),
            images: images.map((image) => {
              const container = image.closest("[id^='mainPageContainer_']");
              return { src: image.currentSrc || image.src || '', container: container ? container.id : '', complete: image.complete === true, width: image.naturalWidth || 0, height: image.naturalHeight || 0 };
            }),
          };
        }"""
    )


def wait_marker_change(page, before: str, timeout: float = PAGE_CHANGE_TIMEOUT) -> tuple[bool, dict]:
    started = time.monotonic()
    current = snapshot(page)
    while time.monotonic() - started < timeout:
        page.wait_for_timeout(100)
        current = snapshot(page)
        if current["marker"] != before:
            return True, current
    return False, current


def wait_marker_stable(page, first: dict) -> dict:
    started = time.monotonic()
    stable_since = time.monotonic()
    previous = str(first.get("marker") or "")
    current = first
    while time.monotonic() - started < 4.0:
        page.wait_for_timeout(80)
        current = snapshot(page)
        marker = str(current.get("marker") or "")
        if marker != previous:
            previous = marker
            stable_since = time.monotonic()
        elif time.monotonic() - stable_since >= PAGE_STABLE_SECONDS:
            return current
    return current


def wait_after_click(page, before: str) -> tuple[bool, dict]:
    changed, current = wait_marker_change(page, before)
    if not changed:
        return False, current
    return True, wait_marker_stable(page, current)


def click_page_button(page, selector: str) -> None:
    locator = page.locator(selector).first
    if locator.count() == 0:
        raise CliError("upstream", f"Page control is missing: {selector}")
    locator.click(timeout=4000)


def image_state(items: list[dict]) -> dict[str, tuple[bool, int, int]]:
    return {str(item.get("src")): (bool(item.get("complete")), int(item.get("width") or 0), int(item.get("height") or 0)) for item in items}


def settle_images(page, before_images: dict[str, tuple[bool, int, int]]) -> dict:
    current = snapshot(page)
    fresh = {str(item["src"]) for item in current["images"] if before_images.get(str(item["src"])) != (bool(item.get("complete")), int(item.get("width") or 0), int(item.get("height") or 0))}
    if not fresh:
        page.wait_for_timeout(150)
        return current
    started = time.monotonic()
    last_signature = ""
    stable_since = time.monotonic()
    while time.monotonic() - started < 8.0:
        page.wait_for_timeout(150)
        current = snapshot(page)
        present = {str(item["src"]): item for item in current["images"] if str(item["src"]) in fresh}
        signature = "|".join(f"{src}:{int(bool(item.get('complete')))}:{int(item.get('width') or 0)}x{int(item.get('height') or 0)}" for src, item in sorted(present.items()))
        ready = bool(present) and all(bool(item.get("complete")) and int(item.get("width") or 0) > 0 for item in present.values())
        if signature != last_signature:
            last_signature = signature
            stable_since = time.monotonic()
        elif ready and time.monotonic() - stable_since >= 0.8:
            return current
        if not present and time.monotonic() - started >= 0.6:
            return current
    return current


def record_images(seen: dict[str, dict], images: list[dict]) -> None:
    for item in images:
        source = str(item.get("src") or "")
        if not source:
            continue
        key = str(item.get("container") or "ungrouped") + "|" + source
        previous = seen.get(key)
        pixels = int(item.get("width") or 0) * int(item.get("height") or 0)
        previous_pixels = int(previous.get("width") or 0) * int(previous.get("height") or 0) if previous else -1
        if previous is None or pixels >= previous_pixels:
            seen[key] = dict(item)


def go_first_page(page) -> tuple[dict, str]:
    current = snapshot(page)
    for _ in range(MAX_PAGES):
        if current.get("prevDisabled"):
            return current, "previous-disabled"
        changed = False
        for _attempt in range(NOOP_RETRIES + 1):
            before = str(current["marker"])
            click_page_button(page, PREV_SELECTOR)
            changed, current = wait_after_click(page, before)
            if changed:
                break
            page.wait_for_timeout(200)
        if not changed:
            return current, "stable-boundary"
    raise CliError("upstream", "Reached the page guard while seeking the first page.")


def go_last_page(page, seen: dict[str, dict]) -> tuple[dict, int, str]:
    current = snapshot(page)
    record_images(seen, current["images"])
    visited = {str(current["marker"])}
    moves = 0
    for _ in range(MAX_PAGES):
        if current.get("nextDisabled"):
            return current, moves, "next-disabled"
        changed = False
        for _attempt in range(NOOP_RETRIES + 1):
            before = str(current["marker"])
            before_images = image_state(current["images"])
            click_page_button(page, NEXT_SELECTOR)
            changed, current = wait_after_click(page, before)
            if changed:
                current = settle_images(page, before_images)
                record_images(seen, current["images"])
                break
            page.wait_for_timeout(200)
        if not changed:
            return current, moves, "stable-boundary"
        marker = str(current["marker"])
        if marker in visited:
            return current, moves, "repeat-position"
        visited.add(marker)
        moves += 1
        if moves % 25 == 0:
            print(f"PROGRESS walked {moves} page turns", file=sys.stderr)
    raise CliError("upstream", "Reached the page guard while moving to the last page.")


def wait_current_images(page) -> dict:
    started = time.monotonic()
    previous = ""
    stable_since = time.monotonic()
    current = snapshot(page)
    while time.monotonic() - started < 60.0:
        current = snapshot(page)
        signature = "|".join(f"{item.get('src')}:{int(bool(item.get('complete')))}:{item.get('width')}x{item.get('height')}" for item in current["images"])
        ready = all(bool(item.get("complete")) and int(item.get("width") or 0) > 0 for item in current["images"]) if current["images"] else False
        if signature != previous:
            previous = signature
            stable_since = time.monotonic()
        elif ready and time.monotonic() - stable_since >= 1.2:
            return current
        page.wait_for_timeout(150)
    return current


def ordered_images(seen: dict[str, dict], current: list[dict]) -> tuple[list[dict], list[str], bool]:
    merged: dict[str, dict] = dict(seen)
    for item in current:
        source = str(item.get("src") or "")
        key = str(item.get("container") or "ungrouped") + "|" + source
        previous = merged.get(key)
        pixels = int(item.get("width") or 0) * int(item.get("height") or 0)
        previous_pixels = int(previous.get("width") or 0) * int(previous.get("height") or 0) if previous else -1
        if previous is None or pixels >= previous_pixels:
            merged[key] = dict(item)
    groups: dict[str, list[dict]] = {}
    ungrouped: list[dict] = []
    for item in merged.values():
        container = str(item.get("container") or "")
        if container.startswith("mainPageContainer_"):
            groups.setdefault(container, []).append(item)
        else:
            ungrouped.append(item)
    def ready_best(items: list[dict]) -> dict | None:
        ready = [item for item in items if item.get("complete") and int(item.get("width") or 0) > 0 and int(item.get("height") or 0) > 0]
        if not ready:
            return None
        return max(ready, key=lambda item: int(item.get("width") or 0) * int(item.get("height") or 0))
    entries = []
    missing = []
    for container, items in groups.items():
        best = ready_best(items)
        match = re.search(r"(\d+)$", container)
        if best is None:
            missing.append(container)
        else:
            entries.append({"container": container, "order": int(match.group(1)) if match else None, "item": best})
    all_grouped = bool(entries or missing) and not ungrouped
    numbered = all_grouped and all(entry["order"] is not None for entry in entries) and len({entry["order"] for entry in entries}) == len(entries)
    ordered: list[dict] = []
    if numbered:
        entries.sort(key=lambda entry: int(entry["order"]))
        ordered = [entry["item"] for entry in entries]
    else:
        for item in merged.values():
            if item in ungrouped and item.get("complete") and int(item.get("width") or 0) > 0:
                ordered.append(item)
    if not numbered and entries:
        for entry in entries:
            ordered.append(entry["item"])
        ordered = [item for item in merged.values() if item in ordered]
    return ordered, missing, all_grouped


def read_image_bytes(context, page, source: str) -> bytes:
    try:
        response = context.request.get(source, timeout=30000, headers={"Referer": page.url})
        if response.ok:
            content_type = str(response.headers.get("content-type") or "").lower()
            body = response.body()
            if body and (not content_type or "image" in content_type or body[:2] == b"\xff\xd8"):
                return body
    except Exception:
        pass
    try:
        encoded = page.evaluate(
            """async (url) => {
              const response = await fetch(url, { credentials: 'include' });
              if (!response.ok) return null;
              const buffer = await response.arrayBuffer();
              const bytes = new Uint8Array(buffer);
              let binary = '';
              const step = 32768;
              for (let i = 0; i < bytes.length; i += step) binary += String.fromCharCode(...bytes.subarray(i, i + step));
              return btoa(binary);
            }""",
            source,
        )
        if encoded:
            return base64.b64decode(encoded)
    except Exception:
        pass
    raise CliError("upstream", "Could not read a page image from the reader.")


def pdf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(images: list[bytes], output: Path, title: str, dpi: float = DEFAULT_DPI) -> list[tuple[int, int]]:
    from PIL import Image
    output.parent.mkdir(parents=True, exist_ok=True)
    objects: list[bytes] = [b""]
    def add(value: bytes) -> int:
        objects.append(value)
        return len(objects) - 1
    catalog_id = add(b"")
    pages_id = add(b"")
    kids: list[int] = []
    sizes: list[tuple[int, int]] = []
    for index, raw in enumerate(images):
        try:
            decoded = Image.open(io.BytesIO(raw))
            decoded.load()
        except Exception as exc:
            raise CliError("bad_output", f"Page image {index + 1} is not a readable image.") from exc
        width, height = int(decoded.width), int(decoded.height)
        if width <= 0 or height <= 0:
            raise CliError("bad_output", f"Page image {index + 1} has invalid dimensions.")
        if str(decoded.format or "").upper() == "JPEG":
            jpeg = raw
        else:
            converted = decoded.convert("RGB")
            sink = io.BytesIO()
            converted.save(sink, format="JPEG", quality=95)
            jpeg = sink.getvalue()
        page_width = width / dpi * 72.0
        page_height = height / dpi * 72.0
        image_object = (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg)} >>\nstream\n"
        ).encode("ascii") + jpeg + b"\nendstream"
        image_id = add(image_object)
        content = f"q\n{page_width:.4f} 0 0 {page_height:.4f} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
        content_object = f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"endstream"
        content_id = add(content_object)
        page_object = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {page_width:.4f} {page_height:.4f}] "
            f"/Resources << /XObject << /Im0 {image_id} 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        kids.append(add(page_object))
        sizes.append((width, height))
    objects[pages_id] = f"<< /Type /Pages /Kids [{' '.join(f'{kid} 0 R' for kid in kids)}] /Count {len(kids)} >>".encode("ascii")
    objects[catalog_id] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    title_hex = (b"\xfe\xff" + title.encode("utf-16-be")).hex().upper()
    info_id = add(f"<< /Title <{title_hex}> /Producer ({pdf_escape('Swarmholler ProQuest CLI ' + VERSION)}) >>".encode("ascii"))
    buffer = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, value in enumerate(objects[1:], 1):
        offsets.append(len(buffer))
        buffer.extend(f"{number} 0 obj\n".encode("ascii"))
        buffer.extend(value)
        buffer.extend(b"\nendobj\n")
    xref = len(buffer)
    buffer.extend(f"xref\n0 {len(objects)}\n".encode("ascii"))
    buffer.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buffer.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    buffer.extend(
        f"trailer\n<< /Size {len(objects)} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    output.write_bytes(buffer)
    return sizes


def command_download(args: argparse.Namespace) -> dict:
    from playwright.sync_api import sync_playwright
    root = data_dir(args.data_dir)
    state = read_state(root)
    if not state.get("base_url"):
        raise CliError("signed_out", "No ProQuest login profile. Run the login command first.")
    base = str(state["base_url"])
    doc_id = validate_doc_id(args.id)
    output = Path(args.out).expanduser().resolve()
    if output.exists():
        output.unlink()
    zoom_steps = max(0, min(int(args.zoom_steps), 12))
    with sync_playwright() as playwright:
        context = open_session(playwright, root)
        try:
            page = open_page(context)
            page.goto(action_url(base, "reader.action", {"docID": doc_id}), wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1200)
            if page_login_required(page):
                raise CliError("signed_out", "The ProQuest profile is signed out. Run the login command again.")
            pdf_button = page.locator(SWITCH_PDF_SELECTOR).first
            if pdf_button.count() > 0:
                try:
                    if pdf_button.is_visible():
                        pdf_button.click(timeout=5000)
                        page.wait_for_timeout(2000)
                        if page.locator(SWITCH_PDF_SELECTOR).count() > 0 and page.locator(SWITCH_PDF_SELECTOR).first.is_visible():
                            raise CliError("upstream", "The reader stayed in EPUB mode after the PDF switch.")
                except CliError:
                    raise
                except Exception:
                    pass
            zoom_in = page.locator(ZOOM_IN_SELECTOR).first
            for _ in range(zoom_steps):
                try:
                    if zoom_in.count() == 0 or not zoom_in.is_visible() or zoom_in.is_disabled():
                        break
                    zoom_in.click(timeout=3000)
                    page.wait_for_timeout(450)
                except Exception:
                    break
            page.wait_for_timeout(1500)
            started = snapshot(page)
            first, first_reason = go_first_page(page)
            print(f"PROGRESS first page reached by {first_reason}", file=sys.stderr)
            current = snapshot(page)
            before_images = image_state(current["images"])
            current = settle_images(page, before_images)
            seen: dict[str, dict] = {}
            final, moves, last_reason = go_last_page(page, seen)
            print(f"PROGRESS walked {moves} page turns and stopped by {last_reason}", file=sys.stderr)
            current = wait_current_images(page)
            ordered, missing, all_grouped = ordered_images(seen, current["images"])
            if all_grouped and missing:
                raise CliError("upstream", f"{len(missing)} page image(s) did not load: {', '.join(missing[:6])}.")
            if not ordered:
                raise CliError("upstream", "No loaded page images were found in the reader.")
            page_bytes: list[bytes] = []
            for index, item in enumerate(ordered):
                page_bytes.append(read_image_bytes(context, page, str(item["src"])))
                if (index + 1) % 25 == 0 or index + 1 == len(ordered):
                    print(f"PROGRESS read {index + 1}/{len(ordered)} page images", file=sys.stderr)
            title = clean_text(page.locator(".book-title").first.inner_text(timeout=1500), 300) if page.locator(".book-title").count() > 0 else ""
            if not title:
                ris = fetch_ris(context, base, doc_id)
                title = clean_text(ris.get("title") or f"proquest_{doc_id}", 300)
            sizes = write_pdf(page_bytes, output, title, dpi=float(args.dpi or DEFAULT_DPI))
            raw = output.read_bytes()
            save_storage(context, root)
            return {
                "ok": True,
                "source": "proquest",
                "doc_id": doc_id,
                "path": str(output),
                "pages": len(page_bytes),
                "image_sizes": [{"width": width, "height": height} for width, height in sizes],
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "title": title,
                "walked_turns": moves,
                "start_reason": first_reason,
                "end_reason": last_reason,
                "zoom_steps": zoom_steps,
            }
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
    search = sub.add_parser("search")
    search.add_argument("--query", required=True)
    search.add_argument("--page", type=int, default=1)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--json", action="store_true")
    detail = sub.add_parser("detail")
    detail.add_argument("--id", required=True)
    detail.add_argument("--json", action="store_true")
    download = sub.add_parser("download")
    download.add_argument("--id", required=True)
    download.add_argument("--out", required=True)
    download.add_argument("--zoom-steps", type=int, default=4)
    download.add_argument("--dpi", type=float, default=DEFAULT_DPI)
    download.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {"login": command_login, "status": command_status, "search": command_search, "detail": command_detail, "download": command_download}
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
