from __future__ import annotations

import hashlib
import http.client
import http.cookiejar
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode, urljoin, urlsplit

DEFAULT_DATA_DIR = Path.home() / ".swarmholler" / "proquest"
WAIT_SECONDS = 45.0
BLOCK = 256 * 1024
MAX_ANSWER = 16 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024 * 1024
FORMATS = ("pdf", "epub")
OWN_CATALOGUE = {"bookStatusFilter": "ownedAndSub"}
FREE_FILES = {"unLimitedPrintCopyDownloadFilter": "unLimitedPrintCopyDownload"}
AGENT = {"User-Agent": "Mozilla/5.0"}
JSON = {**AGENT, "Accept": "application/json", "Content-Type": "application/json"}


class ClientError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


def atomic_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + os.urandom(4).hex())
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def state_path(root: Path) -> Path:
    return root / "state.json"


def storage_path(root: Path) -> Path:
    return root / "storage.json"


def clean_text(value: object, limit: int = 2000) -> str:
    text = re.sub(r"(?<=\w)\ufffd(?=\w)", "'", str(value or "")).replace("\ufffd", "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def whole(value: object) -> int | None:
    try:
        number = int(str(value))
    except ValueError:
        return None
    return number if number > 0 else None


@contextmanager
def faults():
    try:
        yield
    except urllib.error.HTTPError as exc:
        with exc:
            raise ClientError({401: "signed_out", 429: "rate_limited"}.get(exc.code, "upstream"), f"ProQuest answered {exc.code}.") from exc
    except TimeoutError as exc:
        raise ClientError("timeout") from exc
    except urllib.error.URLError as exc:
        raise ClientError("timeout" if isinstance(exc.reason, TimeoutError) else "network") from exc
    except (http.client.HTTPException, ConnectionError, ssl.SSLError) as exc:
        raise ClientError("network") from exc


class ProQuestClient:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)
        state = read_json(state_path(self.root))
        self.base = str(state.get("base_url") or "")
        self.library = state.get("library")
        if not self.base:
            raise ClientError("signed_out", "No ProQuest login. Run the login command first.")
        self.jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self._loaded = self._stamp()
        for cookie in read_json(storage_path(self.root)).get("cookies") or []:
            self._keep(cookie)
        self._known = self._cookies()

    def _stamp(self) -> int:
        try:
            return storage_path(self.root).stat().st_mtime_ns
        except OSError:
            return 0

    def is_outdated(self) -> bool:
        return self._stamp() != self._loaded

    def _keep(self, cookie: dict) -> None:
        domain = str(cookie.get("domain") or "")
        wide = domain.startswith(".")
        expires = float(cookie.get("expires") or -1)
        self.jar.set_cookie(http.cookiejar.Cookie(
            0, str(cookie.get("name") or ""), str(cookie.get("value") or ""), None, False, domain, wide, wide,
            str(cookie.get("path") or "/"), True, bool(cookie.get("secure")), int(expires) if expires > 0 else None, expires <= 0, None, None, {},
        ))

    def _cookies(self) -> dict[tuple[str, str, str], tuple[str, float]]:
        return {(kept.name, kept.domain, kept.path): (str(kept.value or ""), float(kept.expires or -1)) for kept in self.jar}

    def save(self) -> None:
        fresh = self._cookies()
        if fresh == self._known or self.is_outdated():
            return
        storage = read_json(storage_path(self.root))
        cookies = [cookie for cookie in storage.get("cookies") or [] if isinstance(cookie, dict)]
        places = {(cookie.get("name"), cookie.get("domain"), cookie.get("path")): cookie for cookie in cookies}
        for place, (value, expires) in fresh.items():
            if place not in places:
                name, domain, path = place
                places[place] = {"name": name, "domain": domain, "path": path, "httpOnly": False, "secure": self.base.startswith("https:"), "sameSite": "Lax"}
                cookies.append(places[place])
            places[place].update(value=value, expires=expires)
        atomic_json(storage_path(self.root), {**storage, "cookies": cookies})
        self._known, self._loaded = fresh, self._stamp()

    def _open(self, path: str, headers: dict[str, str], body: dict | None = None):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        return self._opener.open(urllib.request.Request(urljoin(self.base, path), data=data, headers=headers), timeout=WAIT_SECONDS)

    def ask(self, path: str, body: dict | None = None) -> dict:
        with faults(), self._open(path, JSON, body) as answer:
            raw = answer.read(MAX_ANSWER)
        try:
            said = json.loads(raw)
        except ValueError as exc:
            raise ClientError("signed_out" if "login" in urlsplit(answer.geturl()).path.lower() else "bad_output") from exc
        if not isinstance(said, dict):
            raise ClientError("bad_output")
        if said.get("error"):
            raise ClientError("signed_out" if said["error"] == "UNAUTHORIZED" else "upstream")
        self.save()
        return said

    def signed_in(self) -> bool:
        try:
            return bool(self.ask("api/session").get("userID"))
        except ClientError as exc:
            if exc.code == "signed_out":
                return False
            raise

    def search(self, query: str, page: int = 1, limit: int = 20, downloadable: bool = False) -> dict[str, Any]:
        said = self.ask("api/search", {"query": query, "pageNo": page, "pageSize": limit, "sortBy": "score", **OWN_CATALOGUE, **(FREE_FILES if downloadable else {})})
        found = said.get("searchResults") or {}
        rows = [self._row(item) for item in found.get("items") or []]
        return {"rows": rows, "has_more": (whole((found.get("pagination") or {}).get("lastPage")) or 0) > page}

    def _row(self, item: dict) -> dict[str, Any]:
        doc_id, meta, access = str(item.get("docId") or ""), item.get("metaData") or {}, item.get("docAttributes") or {}
        free = access.get("drmFree") is True and access.get("downloadStatus") == "AVAILABLE"
        offered = [str(name).lower() for name in (meta.get("format") or {}).values()]
        return {
            "doc_id": doc_id,
            "title": clean_text(meta.get("fullTitle"), 500),
            "authors": [clean_text(person.get("name"), 300) for person in (meta.get("contributors") or {}).values()],
            "publisher": clean_text(meta.get("publisher"), 300),
            "year": whole(meta.get("printPublicationYear")),
            "language": clean_text(meta.get("language"), 40),
            "isbns": [clean_text(meta.get(name), 40) for name in ("eIsbn", "pIsbn") if meta.get(name)],
            "abstract": clean_text(meta.get("longDescription"), 4000),
            "format": next((form for form in FORMATS if form in offered), "pdf"),
            "size": whole(meta.get("fileSize")),
            "access": "download" if free else "read" if access.get("readStatus") == "AVAILABLE" else "none",
            "detail_url": self._site("detail.action", doc_id),
            "reader_url": self._site("reader.action", doc_id),
        }

    def _site(self, action: str, doc_id: str) -> str:
        return urljoin(self.base, f"{action}?{urlencode({'docID': doc_id})}")

    def detail(self, doc_id: str) -> dict[str, Any]:
        said = self.ask(f"api/download/document/{doc_id}/status?drmFree=true")
        meta = said.get("docMeta") or {}
        offered = [str(name).lower() for name in meta.get("formats") or []]
        free = said.get("status") == "SUCCESS" and (said.get("accessDetail") or {}).get("drmFree") is True
        return {
            "doc_id": doc_id,
            "title": clean_text(meta.get("fullTitle"), 500),
            "authors": [clean_text(name, 300) for name in meta.get("contributors") or []],
            "pages": whole(meta.get("pages")),
            "size": whole(meta.get("fileSize")),
            "format": next((form for form in FORMATS if form in offered), "pdf"),
            "access": "download" if free else "read",
            "detail_url": self._site("detail.action", doc_id),
            "reader_url": self._site("reader.action", doc_id),
        }

    def download(
        self,
        doc_id: str,
        target: str | os.PathLike[str],
        *,
        progress: Callable[[int, int], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        max_bytes: int = MAX_FILE,
        max_seconds: float = 3600.0,
    ) -> dict[str, Any]:
        book = self.detail(doc_id)
        if book["access"] != "download":
            raise ClientError("read_only", "ProQuest offers no free file of this book.")
        form, expected = book["format"], book["size"] or 0
        if expected > max_bytes:
            raise ClientError("too_large")
        if self.ask(f"api/download/document/{doc_id}/submit", {"format": form, "drmFree": True, "days": 0, "hours": 0}).get("status") != "SUCCESS":
            raise ClientError("upstream")
        target, until = Path(target), time.monotonic() + max_seconds
        target.parent.mkdir(parents=True, exist_ok=True)
        sha256, md5, done = hashlib.sha256(), hashlib.md5(), 0
        query = urlencode({"format": form, "drmFree": "true", "fdDownloadToken": int(time.time() * 1000)})
        with faults(), self._open(f"api/download/document/{doc_id}?{query}", AGENT) as answer, target.open("wb") as file:
            declared = whole(answer.headers.get("Content-Length")) or 0
            while block := answer.read1(BLOCK):
                done += len(block)
                if done > max_bytes:
                    raise ClientError("too_large")
                file.write(block)
                sha256.update(block)
                md5.update(block)
                if progress is not None:
                    progress(done, max(declared or expected, done))
                if should_stop is not None and should_stop():
                    raise ClientError("cancelled")
                if time.monotonic() > until:
                    raise ClientError("timeout")
        if declared and done != declared:
            raise ClientError("network")
        if not is_whole(target, form):
            raise ClientError("verification_failed")
        self.save()
        return {**book, "path": str(target), "extension": form, "size": done, "sha256": sha256.hexdigest(), "md5": md5.hexdigest()}


def is_whole(path: Path, form: str) -> bool:
    if form == "epub":
        return zipfile.is_zipfile(path)
    with path.open("rb") as file:
        if file.read(5) != b"%PDF-":
            return False
        file.seek(max(0, path.stat().st_size - 4096))
        return b"%%EOF" in file.read()
