from __future__ import annotations

import http.client
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "https://manycopies.org"
GROUPS = ("books", "gutenberg", "articles")
MAX_QUERY_LENGTH = 180
ALLOWED_GROUPS = frozenset(GROUPS)
CONTENT_RANGE_TOTAL = re.compile(r"/([0-9]{1,15})$")


class ManyCopiesError(RuntimeError):
    def __init__(self, code: str, message: str | None = None, *, retry_after: int | None = None):
        self.code = str(code)
        self.retry_after = retry_after
        self.message = message or member_message(self.code)
        super().__init__(self.message)


def member_message(code: str) -> str:
    return {
        "disabled": "Many Copies is disabled by the operator.",
        "network": "Many Copies could not be reached. Try again later.",
        "upstream": "Many Copies returned an error. Try again later.",
        "timeout": "Many Copies took too long to respond.",
        "bad_output": "Many Copies returned an unreadable response.",
        "rate_limited": "Many Copies search is temporarily limited. Try again later.",
        "circuit_open": "Many Copies is temporarily unavailable. Cached results may still be used.",
        "invalid_key": "That Many Copies reference is not valid.",
        "not_found": "Many Copies does not have a file for this record.",
        "too_large": "That file is larger than the live download limit.",
        "unsupported_format": "Many Copies does not offer a download for this record.",
        "verification_failed": "The downloaded file did not pass verification.",
        "size_mismatch": "The downloaded file size does not match the record.",
        "busy": "A Many Copies download is already in progress for this device.",
        "confirm_required": "Confirm the Many Copies download before continuing.",
        "cancelled": "The Many Copies request was cancelled.",
    }.get(code, "Many Copies could not complete this request.")


class _SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url.rstrip("/")

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        absolute = urllib.parse.urljoin(req.full_url, newurl)
        if not absolute.startswith(self.base_url + "/"):
            raise urllib.error.HTTPError(absolute, code, "Cross-origin redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, absolute)


class DownloadStream:
    def __init__(self, response, base_url: str):
        self._response = response
        self.status = int(getattr(response, "status", 200) or 200)
        self.headers = response.headers
        self.final_url = response.geturl()
        if not self.final_url.startswith(base_url.rstrip("/") + "/"):
            response.close()
            raise ManyCopiesError("upstream", "Many Copies redirected to another host.")
        self.total = _total_bytes(self.headers)

    @property
    def filename(self) -> str:
        value = self.headers.get("Content-Disposition") or ""
        match = re.search(r"filename\*=UTF-8''([^;]+)", value, re.I)
        if match:
            return urllib.parse.unquote(match.group(1).strip().strip('"'))
        match = re.search(r'filename="([^"]+)"', value)
        return match.group(1) if match else ""

    def read(self, size: int = 65536) -> bytes:
        try:
            return self._response.read(size)
        except (TimeoutError, socket.timeout) as exc:
            raise ManyCopiesError("timeout") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise ManyCopiesError("network") from exc

    def close(self) -> None:
        self._response.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _total_bytes(headers) -> int | None:
    content_range = headers.get("Content-Range") or ""
    match = CONTENT_RANGE_TOTAL.search(content_range.strip())
    if match:
        return int(match.group(1))
    length = headers.get("Content-Length")
    try:
        total = int(length)
    except (TypeError, ValueError):
        return None
    return total if total >= 0 else None


class ManyCopiesAPI:
    def __init__(self, base_url: str | None = None, *, timeout: float = 15.0, connect_timeout: float = 5.0, retry_delay: float = 0.2, opener=None):
        self.base_url = str(base_url or os.environ.get("SWARMHOLLER_MANYCOPIES_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = float(timeout)
        self.connect_timeout = float(connect_timeout)
        self.retry_delay = float(retry_delay)
        self.user_agent = "Mozilla/5.0 (compatible; library client)"
        self._opener = opener or urllib.request.build_opener(_SameOriginRedirect(self.base_url))

    def _get(self, path: str, accept: str) -> bytes:
        request = urllib.request.Request(self.base_url + path, headers={"Accept": accept, "User-Agent": self.user_agent})
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.read(4 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            raise _http_error(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise ManyCopiesError("timeout") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise ManyCopiesError("timeout") from exc
            raise ManyCopiesError("network") from exc
        except OSError as exc:
            raise ManyCopiesError("network") from exc

    def _get_json(self, path: str):
        last: ManyCopiesError | None = None
        for attempt in range(2):
            try:
                body = self._get(path, "application/json")
                try:
                    value = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as exc:
                    raise ManyCopiesError("bad_output") from exc
                if not isinstance(value, dict):
                    raise ManyCopiesError("bad_output")
                return value
            except ManyCopiesError as exc:
                last = exc
                if exc.code in {"upstream", "network"} and attempt == 0:
                    time.sleep(self.retry_delay)
                    continue
                raise
        raise last or ManyCopiesError("upstream")

    def summary(self) -> dict:
        return self._get_json("/find?group=summary")

    def search(self, group: str, q: str, offset: int = 0) -> dict:
        if group not in ALLOWED_GROUPS:
            raise ManyCopiesError("invalid_key", "Unknown Many Copies search group.")
        query = str(q or "").strip().lower()[:MAX_QUERY_LENGTH]
        if not query:
            return {"rows": [], "more": False}
        params = urllib.parse.urlencode({"group": group, "q": query, "offset": int(offset)})
        return self._get_json("/find?" + params)

    def open_download(self, key: str) -> DownloadStream:
        path = "/download/" + urllib.parse.quote(str(key), safe="")
        request = urllib.request.Request(
            self.base_url + path,
            headers={"Accept": "*/*", "User-Agent": self.user_agent, "Accept-Encoding": "identity"},
        )
        try:
            response = self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            raise _http_error(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise ManyCopiesError("timeout") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise ManyCopiesError("timeout") from exc
            raise ManyCopiesError("network") from exc
        except OSError as exc:
            raise ManyCopiesError("network") from exc
        if response.status not in (200, 206):
            response.close()
            raise ManyCopiesError("upstream")
        return DownloadStream(response, self.base_url)


def _http_error(exc: urllib.error.HTTPError) -> ManyCopiesError:
    code = int(getattr(exc, "code", 0) or 0)
    try:
        exc.read(4096)
    except Exception:
        pass
    finally:
        try:
            exc.close()
        except Exception:
            pass
    if code == 404:
        return ManyCopiesError("not_found")
    if code in (400, 422):
        return ManyCopiesError("upstream", "Many Copies could not accept this query.")
    if code == 429:
        return ManyCopiesError("rate_limited", retry_after=60)
    if code in (502, 503, 504):
        return ManyCopiesError("upstream")
    return ManyCopiesError("upstream")
