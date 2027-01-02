from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

import chicago_style
import reading_room
import server
import editions
import vault

DRIVE_API = "https://www.googleapis.com/drive/v3"
DRIVE_TOKEN_URL = os.environ.get("GOOGLE_DRIVE_OAUTH_TOKEN_URL", "https://oauth2.googleapis.com/token")
ROOT_FOLDER_ID = os.environ.get("BABEL_READING_ROOM_DRIVE_ID", "0B-rOYbaelc9xOWFzV1BjRjJiM00")
ROOT_RESOURCE_KEY = os.environ.get("BABEL_READING_ROOM_RESOURCE_KEY", "0-JQeqjd3aIj4mN40z4GXPkw")
MAX_FOLDERS = int(os.environ.get("BABEL_READING_ROOM_MAX_FOLDERS", "5000"))
SCAN_WORKERS = int(os.environ.get("BABEL_READING_ROOM_SCAN_WORKERS", "8"))
MAX_DOWNLOADS = int(os.environ.get("BABEL_READING_ROOM_MAX_DOWNLOADS", "25"))
FILE_FIELDS = "id,name,mimeType,parents,size,md5Checksum,sha256Checksum,modifiedTime,createdTime,version,webViewLink,shortcutDetails,driveId,resourceKey"
QUEUED_STATES = ("pending_download", "download_failed")
FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
NATIVE_EXPORTS = {
    "application/vnd.google-apps.document": ("application/pdf", "pdf"),
    "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    "application/vnd.google-apps.presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"),
    "application/vnd.google-apps.drawing": ("image/png", "png"),
}
_BAD_COMPONENT = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_IGNORE_NAMES = {".ds_store", "thumbs.db", "desktop.ini", ".trashes", ".spotlight-v100", ".fseventsd"}


def should_ignore_remote(name: str, mime_type: str = "") -> bool:
    low = str(name or "").strip().casefold()
    if not low or low in _IGNORE_NAMES:
        return True
    if low.startswith("._") or low.startswith(".~") or low.startswith("~$"):
        return True
    return low.endswith((".icloud", ".crdownload", ".part", ".tmp"))


class DriveError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def long_path(path: Path | str) -> str:
    raw = os.fspath(path)
    if os.name == "nt" and len(raw) >= 240 and not raw.startswith("\\\\?\\"):
        return "\\\\?\\" + raw
    return raw


def atomic_write_json(path: Path, value: Any, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def default_credentials_paths() -> tuple[Path, Path]:
    home = Path.home()
    client = Path(os.environ.get("GOOGLE_DRIVE_CLIENT_FILE") or home / ".dsh" / "credentials" / "google-oauth-client.json")
    token = Path(os.environ.get("GOOGLE_DRIVE_TOKEN_FILE") or home / ".dsh" / "credentials" / "google-drive.json")
    return client, token


class DriveAuth:
    def __init__(self, client_file: Path | str | None = None, token_file: Path | str | None = None) -> None:
        default_client, default_token = default_credentials_paths()
        self.client_file = Path(client_file) if client_file else default_client
        self.token_file = Path(token_file) if token_file else default_token
        self.lock = threading.Lock()
        self.token = json.loads(self.token_file.read_text(encoding="utf-8"))
        client_data = json.loads(self.client_file.read_text(encoding="utf-8"))
        installed = client_data.get("installed") or client_data.get("web") or client_data
        self.client_id = str(installed.get("client_id") or "")
        self.client_secret = str(installed.get("client_secret") or "")
        if not self.client_id or not self.client_secret:
            raise DriveError("Google OAuth client file has no client_id/client_secret.")

    def access_token(self, force: bool = False) -> str:
        with self.lock:
            expiry = int(self.token.get("expiry_date") or 0)
            if not force and self.token.get("access_token") and expiry > int(time.time() * 1000) + 120_000:
                return str(self.token["access_token"])
            refresh = str(self.token.get("refresh_token") or "")
            if not refresh:
                raise DriveError("Google Drive token has no refresh_token; run the connector login again.")
            response = httpx.post(
                DRIVE_TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": refresh,
                    "grant_type": "refresh_token",
                },
                timeout=30.0,
            )
            try:
                payload = response.json()
            except Exception:
                payload = {}
            if response.status_code >= 400 or not payload.get("access_token"):
                raise DriveError(f"Google OAuth refresh failed ({response.status_code}): {payload.get('error_description') or payload.get('error') or 'unknown'}", response.status_code)
            self.token.update({
                "access_token": payload["access_token"],
                "refresh_token": payload.get("refresh_token") or refresh,
                "expiry_date": int(time.time() * 1000) + int(payload.get("expires_in") or 3600) * 1000,
                "scope": payload.get("scope") or self.token.get("scope"),
                "token_type": payload.get("token_type") or "Bearer",
                "obtained_at": server.now_iso(),
            })
            atomic_write_json(self.token_file, self.token)
            return str(self.token["access_token"])


def resource_key_headers(file_id: str, resource_key: str | None) -> dict[str, str]:
    return {"X-Goog-Drive-Resource-Keys": f"{file_id}/{resource_key}"} if resource_key else {}


class DriveClient:
    def __init__(self, client_file: Path | str | None = None, token_file: Path | str | None = None) -> None:
        self.auth = DriveAuth(client_file, token_file)

    def request(self, method: str, url: str, *, params: dict[str, Any] | None = None, timeout: float = 120.0, headers: dict[str, str] | None = None) -> httpx.Response:
        last_error: Exception | None = None
        refreshed = False
        for attempt in range(5):
            token = self.auth.access_token(force=False)
            try:
                with httpx.Client(timeout=httpx.Timeout(timeout, connect=20.0), follow_redirects=True) as client:
                    response = client.request(method, url, params=params, headers={**(headers or {}), "Authorization": f"Bearer {token}", "Accept": "application/json"})
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                time.sleep(min(8.0, 0.8 * (2 ** attempt)))
                continue
            if response.status_code == 401 and not refreshed:
                refreshed = True
                self.auth.access_token(force=True)
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(min(20.0, float(response.headers.get("Retry-After") or (0.8 * (2 ** attempt)))))
                continue
            return response
        raise DriveError(f"Google Drive request failed: {last_error or 'retry limit reached'}")

    def json_request(self, url: str, params: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        response = self.request("GET", url, params=params, headers=headers)
        if response.status_code >= 400:
            raise DriveError(f"Google Drive API {response.status_code}: {response.text[:300]}", response.status_code)
        return response.json()

    def list_children(self, folder_id: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed = false",
                "fields": f"nextPageToken,files({FILE_FIELDS})",
                "pageSize": "1000",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            payload = self.json_request(f"{DRIVE_API}/files", params)
            items.extend(payload.get("files") or [])
            page_token = payload.get("nextPageToken")
            if not page_token:
                break
        return items

    def get_file(self, file_id: str, resource_key: str | None = None) -> dict[str, Any]:
        return self.json_request(f"{DRIVE_API}/files/{file_id}", {"fields": FILE_FIELDS, "supportsAllDrives": "true"}, resource_key_headers(file_id, resource_key))

    def download_to(self, file_id: str, metadata: dict[str, Any], destination: Path) -> dict[str, Any]:
        mime = str(metadata.get("mimeType") or "")
        export_mime = None
        export_ext = None
        if mime in NATIVE_EXPORTS:
            export_mime, export_ext = NATIVE_EXPORTS[mime]
            url = f"{DRIVE_API}/files/{file_id}/export"
            params = {"mimeType": export_mime}
        elif mime.startswith("application/vnd.google-apps."):
            raise DriveError(f"Unsupported Google native type: {mime}")
        else:
            url = f"{DRIVE_API}/files/{file_id}"
            params = {"alt": "media", "supportsAllDrives": "true"}
        key_headers = resource_key_headers(file_id, metadata.get("resourceKey"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_name(f".{destination.name}.{uuid.uuid4().hex[:8]}.part")
        digest_sha = hashlib.sha256()
        digest_md5 = hashlib.md5()
        size = 0
        last_error: Exception | None = None
        for attempt in range(5):
            token = self.auth.access_token(force=False)
            digest_sha = hashlib.sha256()
            digest_md5 = hashlib.md5()
            size = 0
            try:
                with httpx.Client(timeout=httpx.Timeout(connect=20.0, read=300.0, write=60.0, pool=20.0), follow_redirects=True) as client:
                    with client.stream("GET", url, params=params, headers={**key_headers, "Authorization": f"Bearer {token}", "Accept": "*/*"}) as response:
                        if response.status_code == 401 and attempt == 0:
                            self.auth.access_token(force=True)
                            continue
                        if response.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                            time.sleep(min(20.0, float(response.headers.get("Retry-After") or (0.8 * (2 ** attempt)))))
                            continue
                        if response.status_code >= 400:
                            body = response.read().decode("utf-8", "replace")[:300]
                            raise DriveError(f"Google Drive download {response.status_code}: {body}", response.status_code)
                        with open(long_path(temp), "wb") as out:
                            for chunk in response.iter_bytes(1024 * 1024):
                                if not chunk:
                                    continue
                                out.write(chunk)
                                digest_sha.update(chunk)
                                digest_md5.update(chunk)
                                size += len(chunk)
                            out.flush()
                            os.fsync(out.fileno())
                last_error = None
                break
            except DriveError as exc:
                last_error = exc
                if exc.status and exc.status < 500 and exc.status not in (401, 403, 429):
                    break
                if attempt == 4:
                    break
                time.sleep(min(10.0, 0.8 * (2 ** attempt)))
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt == 4:
                    break
                time.sleep(min(10.0, 0.8 * (2 ** attempt)))
        if last_error is not None:
            try:
                os.remove(long_path(temp))
            except OSError:
                pass
            raise last_error
        sha_hex = digest_sha.hexdigest()
        md5_hex = digest_md5.hexdigest()
        remote_md5 = metadata.get("md5Checksum")
        remote_sha = metadata.get("sha256Checksum")
        if export_mime is None:
            if remote_md5 and str(remote_md5).lower() != md5_hex:
                os.remove(long_path(temp))
                raise DriveError(f"Checksum mismatch for {metadata.get('name')}: md5", 409)
            if remote_sha:
                sha_b64 = base64.b64encode(bytes.fromhex(sha_hex)).decode("ascii")
                if str(remote_sha).lower() != sha_hex and str(remote_sha) != sha_b64:
                    os.remove(long_path(temp))
                    raise DriveError(f"Checksum mismatch for {metadata.get('name')}: sha256", 409)
        return {"temp": temp, "sha256": sha_hex, "md5": md5_hex, "bytes": size, "export_mime": export_mime, "export_ext": export_ext}


def normalize_remote_path(value: str) -> str:
    text = str(value or "").replace("\\", "/").strip().strip("/")
    return re.sub(r"\s+", " ", text)


def scan_remote_tree(client: DriveClient, root_id: str, max_folders: int = MAX_FOLDERS, workers: int = SCAN_WORKERS) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    folders_scanned = 0
    visited = {root_id}
    level: list[tuple[str, str]] = [(root_id, "")]
    while level and folders_scanned < max_folders:
        batch = level[: max(0, max_folders - folders_scanned)]
        level = level[len(batch):]
        results: dict[str, list[dict[str, Any]]] = {}
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(batch)))) as pool:
            futures = {pool.submit(client.list_children, folder_id): folder_id for folder_id, _ in batch}
            for future in as_completed(futures):
                folder_id = futures[future]
                try:
                    results[folder_id] = future.result()
                except Exception as exc:
                    errors.append({"folder_id": folder_id, "error": str(exc)[:300]})
                    results[folder_id] = []
        next_level: list[tuple[str, str]] = []
        for folder_id, prefix in batch:
            folders_scanned += 1
            for item in results.get(folder_id, []):
                name = str(item.get("name") or "").strip()
                if not name or should_ignore_remote(name, str(item.get("mimeType") or "")):
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if item.get("mimeType") == FOLDER_MIME:
                    child_id = str(item.get("id") or "")
                    if child_id and child_id not in visited:
                        visited.add(child_id)
                        next_level.append((child_id, rel))
                    continue
                if item.get("mimeType") == SHORTCUT_MIME:
                    target_id = str((item.get("shortcutDetails") or {}).get("targetId") or "")
                    target_mime = (item.get("shortcutDetails") or {}).get("targetMimeType")
                    if target_mime == FOLDER_MIME or not target_id:
                        continue
                files.append({
                    "drive_file_id": str(item.get("id") or ""),
                    "relative_path": rel,
                    "parent_id": folder_id,
                    "name": name,
                    "mime_type": str(item.get("mimeType") or "application/octet-stream"),
                    "size_bytes": int(item.get("size") or 0) or None,
                    "md5": item.get("md5Checksum"),
                    "sha256": item.get("sha256Checksum"),
                    "version": str(item.get("version") or ""),
                    "modified_time": item.get("modifiedTime"),
                    "created_time": item.get("createdTime"),
                    "web_view_link": item.get("webViewLink"),
                    "shortcut_details": item.get("shortcutDetails"),
                    "resource_key": item.get("resourceKey"),
                })
        level.extend(next_level)
    truncated = bool(level)
    return {"files": [f for f in files if f["drive_file_id"]], "folders_scanned": folders_scanned, "errors": errors, "truncated": truncated, "scanned_at": server.now_iso()}


def local_candidates(asset) -> list[str]:
    out: list[str] = []
    source_member = normalize_remote_path(asset["source_member"] or "")
    for prefix in ("The Reading Room /", "The Reading Room/", "/The Reading Room /", "/The Reading Room/"):
        if source_member.startswith(prefix):
            out.append(normalize_remote_path(source_member[len(prefix):]))
    rel = normalize_remote_path(asset["relative_path"] or "")
    prefix = "Academic Library/The Reading Room/"
    if rel.startswith(prefix):
        out.append(rel[len(prefix):])
    return list(dict.fromkeys(p for p in out if p))


def match_local_assets(conn, remote_files: list[dict[str, Any]], allow_size_fallback: bool = True) -> int:
    by_path: dict[str, dict[str, Any]] = {}
    by_name_size: dict[tuple[str, int], list[dict[str, Any]]] = {}
    by_size: dict[int, list[dict[str, Any]]] = {}
    by_sha: dict[str, list[dict[str, Any]]] = {}
    for remote in remote_files:
        rel = normalize_remote_path(remote["relative_path"])
        by_path[rel.casefold()] = remote
        size = int(remote.get("size_bytes") or 0)
        if size:
            by_name_size.setdefault((str(remote.get("name") or "").casefold(), size), []).append(remote)
            by_size.setdefault(size, []).append(remote)
        if remote.get("sha256"):
            by_sha.setdefault(str(remote["sha256"]).lower(), []).append(remote)
    matched = 0
    assets = conn.execute("SELECT * FROM reading_room_assets WHERE drive_file_id IS NULL").fetchall()
    used: set[str] = set()
    for asset in assets:
        candidate = None
        for rel in local_candidates(asset):
            hit = by_path.get(rel.casefold())
            if hit and hit["drive_file_id"] not in used:
                candidate = hit
                break
        if candidate is None:
            size = int(asset["bytes"] or 0)
            names = [str(asset["original_filename"] or ""), Path(str(asset["relative_path"] or "")).name]
            for name in names:
                hits = [r for r in by_name_size.get((name.casefold(), size), []) if r["drive_file_id"] not in used]
                if len(hits) == 1:
                    candidate = hits[0]
                    break
            if candidate is None and asset["sha256"]:
                hits = [r for r in by_sha.get(str(asset["sha256"]).lower(), []) if r["drive_file_id"] not in used]
                if len(hits) == 1:
                    candidate = hits[0]
            if candidate is None and allow_size_fallback:
                hits = [r for r in by_size.get(size, []) if r["drive_file_id"] not in used]
                if len(hits) == 1:
                    candidate = hits[0]
        if candidate is None:
            continue
        used.add(candidate["drive_file_id"])
        matched += 1
        stamp = server.now_iso()
        conn.execute(
            "UPDATE reading_room_assets SET drive_file_id=?, remote_modified_time=?, remote_version=?, updated_at=? WHERE asset_id=?",
            (candidate["drive_file_id"], candidate.get("modified_time"), candidate.get("version"), stamp, asset["asset_id"]),
        )
        conn.execute(
            "UPDATE reading_room_remote_files SET local_asset_id=?, state='indexed', last_synced_at=?, last_error=NULL WHERE drive_file_id=?",
            (asset["asset_id"], stamp, candidate["drive_file_id"]),
        )
    return matched


def _existing_work_keys(conn) -> dict[str, list[tuple[str, str]]]:
    keys: dict[str, list[tuple[str, str]]] = {}
    rows = conn.execute(
        "SELECT a.asset_id,a.relative_path,a.original_filename,a.extension,a.bytes,i.title,i.authors FROM reading_room_assets a JOIN items i ON i.id=a.item_id"
    ).fetchall()
    for row in rows:
        try:
            authors = json.loads(row["authors"] or "[]")
        except Exception:
            authors = []
        record = {
            "working": {"title": row["title"] or "", "authors": authors},
            "relative_path": row["relative_path"],
            "extension": row["extension"],
            "bytes": row["bytes"],
            "asset_id": row["asset_id"],
        }
        by_file = reading_room.analyze_asset(row["relative_path"], "The Reading Room", row["original_filename"], row["extension"])["working"]
        for working in (record["working"], by_file):
            title, surname = reading_room.work_key({**record, "working": working})
            if title and (surname, str(row["asset_id"])) not in keys.setdefault(title, []):
                keys[title].append((surname, str(row["asset_id"])))
    return keys


def _duplicate_asset(keys: dict[str, list[tuple[str, str]]], title: str, surname: str, ignore_asset_id: str | None = None) -> str | None:
    for other_surname, asset_id in keys.get(title, []):
        if asset_id == ignore_asset_id:
            continue
        if not surname or not other_surname or surname == other_surname:
            return asset_id
    return None


def classify_remote_for_index(remote: dict[str, Any], existing_keys: dict[str, list[tuple[str, str]]] | None = None, ignore_asset_id: str | None = None) -> tuple[bool, str]:
    mime = str(remote.get("mime_type") or remote.get("mimeType") or "")
    name = str(remote.get("name") or Path(str(remote.get("relative_path") or "")).name)
    rel = str(remote.get("relative_path") or name)
    if mime.startswith("application/vnd.google-apps."):
        return False, "ignored_non_book_google_type"
    extension = Path(name).suffix.lstrip(".").lower()
    ok, reason = reading_room.is_indexable_asset(rel, name, extension)
    if not ok:
        return False, "ignored_" + reason
    parts = PurePosixPath(rel).parts
    collection = parts[0] if len(parts) > 1 else "The Reading Room"
    analysis = reading_room.analyze_asset(rel, collection, name, extension)
    record = {
        "working": analysis["working"],
        "relative_path": rel,
        "extension": extension,
        "bytes": int(remote.get("size_bytes") or remote.get("size") or 0) or 1,
        "asset_id": "candidate",
    }
    title, surname = reading_room.work_key(record)
    if existing_keys is not None and title:
        duplicate = _duplicate_asset(existing_keys, title, surname, ignore_asset_id=ignore_asset_id)
        if duplicate:
            return False, f"ignored_duplicate_of:{duplicate}"
    return True, ""


def local_copy(conn, file_id: str, local_asset_id: str | None):
    asset = conn.execute("SELECT * FROM reading_room_assets WHERE drive_file_id=?", (file_id,)).fetchone()
    if asset is None and local_asset_id:
        asset = conn.execute("SELECT * FROM reading_room_assets WHERE asset_id=?", (local_asset_id,)).fetchone()
    return asset


def file_md5(path: Path) -> str:
    digest = hashlib.md5()
    with open(long_path(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checksum_before_the_exchange(conn, root: Path, asset, size: int) -> str | None:
    item = conn.execute("SELECT extra FROM items WHERE id=?", (asset["item_id"],)).fetchone()
    try:
        before = json.loads(item["extra"] or "{}").get("replaced_file") or {}
    except (TypeError, ValueError, AttributeError):
        return None
    if not before.get("sha256") or int(before.get("size_bytes") or 0) != size:
        return None
    known = conn.execute("SELECT md5 FROM file_sums WHERE sha256=?", (before["sha256"],)).fetchone()
    if known and known["md5"]:
        return known["md5"]
    places = [folder / str(before["kept_as"]) for folder in (server.DATA_DIR, root) if before.get("kept_as")]
    return next((file_md5(place) for place in places if os.path.isfile(long_path(place))), None)


def store_missing_checksums(conn, remote_files: list[dict[str, Any]], root: Path) -> None:
    for remote in remote_files:
        if not remote.get("md5"):
            continue
        row = conn.execute("SELECT state,version,local_asset_id FROM reading_room_remote_files WHERE drive_file_id=?", (remote["drive_file_id"],)).fetchone()
        if not row or (row["state"] == "indexed" and str(row["version"] or "") == str(remote.get("version") or "")):
            continue
        asset = local_copy(conn, remote["drive_file_id"], row["local_asset_id"])
        if asset is None or asset["md5"]:
            continue
        size = int(remote.get("size_bytes") or 0)
        try:
            if size and size != int(asset["bytes"]):
                md5 = checksum_before_the_exchange(conn, root, asset, size)
            else:
                md5 = file_md5(root / str(asset["relative_path"]))
        except OSError:
            continue
        if not md5:
            continue
        conn.execute("UPDATE reading_room_assets SET md5=? WHERE asset_id=?", (md5, asset["asset_id"]))
        conn.commit()


def same_content(root: Path, asset, remote: dict[str, Any]) -> bool:
    if not os.path.isfile(long_path(root / str(asset["relative_path"]))):
        return False
    checksum = "md5" if remote.get("md5") else "sha256"
    return bool(remote.get(checksum)) and str(remote[checksum]).lower() == str(asset[checksum] or "").lower()


def upsert_remote_files(conn, remote_files: list[dict[str, Any]], baseline: bool, root: Path | None = None) -> dict[str, int]:
    root = root or server.READING_ROOM_ROOT
    store_missing_checksums(conn, remote_files, root)
    stamp = server.now_iso()
    counts = {"new_baseline": 0, "new_pending": 0, "changed_pending": 0, "unchanged": 0, "ignored": 0}
    seen: set[str] = set()
    existing_keys = None if baseline else _existing_work_keys(conn)
    for remote in remote_files:
        file_id = remote["drive_file_id"]
        seen.add(file_id)
        row = conn.execute("SELECT * FROM reading_room_remote_files WHERE drive_file_id=?", (file_id,)).fetchone()
        values = (
            remote["relative_path"], remote.get("parent_id"), remote["name"], remote["mime_type"], remote.get("size_bytes"),
            remote.get("md5"), remote.get("sha256"), remote.get("version"), remote.get("modified_time"), remote.get("created_time"),
            remote.get("web_view_link"), remote.get("resource_key"), stamp,
        )
        if not row:
            state = "baseline" if baseline else "pending_download"
            note = None
            if not baseline:
                allowed, reason = classify_remote_for_index(remote, existing_keys)
                if not allowed:
                    state = "baseline"
                    note = reason
                    counts["ignored"] += 1
            counts["new_baseline" if state == "baseline" else "new_pending"] += 1
            conn.execute(
                "INSERT INTO reading_room_remote_files(drive_file_id,relative_path,parent_id,name,mime_type,size_bytes,md5,sha256,version,modified_time,created_time,web_view_link,resource_key,state,first_seen_at,last_seen_at,last_error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (file_id, *values[:-1], state, stamp, values[-1], note),
            )
            continue
        version_changed = str(row["version"] or "") != str(remote.get("version") or "")
        changed = any([
            int(row["size_bytes"] or 0) != int(remote.get("size_bytes") or 0),
            (row["md5"] or None) != (remote.get("md5") or None),
            (row["sha256"] or None) != (remote.get("sha256") or None),
        ])
        has_checksum = bool(remote.get("md5") or remote.get("sha256"))
        asset = None
        if has_checksum and (row["state"] in (*QUEUED_STATES, "removed") or (row["state"] == "indexed" and (changed or version_changed))):
            asset = local_copy(conn, file_id, row["local_asset_id"])
        if version_changed and (asset is not None or not has_checksum):
            changed = True
        new_state = row["state"]
        note = row["last_error"]
        if asset is not None and same_content(root, asset, remote):
            new_state = "indexed"
            note = None
            counts["unchanged"] += 1
            conn.execute(
                "UPDATE reading_room_assets SET remote_modified_time=?,remote_version=?,updated_at=? WHERE asset_id=?",
                (remote.get("modified_time"), remote.get("version"), stamp, asset["asset_id"]),
            )
        elif row["state"] == "removed":
            new_state = "baseline" if baseline else "pending_download"
            note = None
            counts["new_baseline" if new_state == "baseline" else "new_pending"] += 1
        elif changed and row["state"] != "downloading":
            if row["state"] == "baseline" and (baseline or str(row["last_error"] or "").startswith("ignored_")):
                new_state = "baseline"
            else:
                if row["state"] != "download_failed":
                    new_state = "pending_download"
                    note = None
                counts["changed_pending"] += 1
        else:
            counts["unchanged"] += 1
        conn.execute(
            "UPDATE reading_room_remote_files SET relative_path=?,parent_id=?,name=?,mime_type=?,size_bytes=?,md5=?,sha256=?,version=?,modified_time=?,created_time=?,web_view_link=?,resource_key=?,last_seen_at=?,state=?,last_error=? WHERE drive_file_id=?",
            (*values, new_state, note, file_id),
        )
    removed = 0
    for row in conn.execute("SELECT drive_file_id FROM reading_room_remote_files WHERE state<>'removed'"):
        if row["drive_file_id"] not in seen:
            conn.execute("UPDATE reading_room_remote_files SET state='removed', last_seen_at=? WHERE drive_file_id=?", (stamp, row["drive_file_id"]))
            removed += 1
    counts["removed"] = removed
    return counts


def sanitize_component(name: str) -> str:
    value = unicodedata_normalize(str(name or "untitled"))
    value = _BAD_COMPONENT.sub("_", value).strip(" .")
    if not value:
        value = "untitled"
    if value.casefold() in _RESERVED:
        value = "_" + value
    return value[:150]


def unicodedata_normalize(value: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFC", value).replace("\ufffd", "")


def incoming_relative_path(remote_relative_path: str, extension: str | None = None) -> str:
    parts = [sanitize_component(part) for part in PurePosixPath(remote_relative_path).parts if part not in ("", ".", "..")]
    if not parts:
        parts = ["untitled"]
    if extension:
        current_ext = PurePosixPath(parts[-1]).suffix.lstrip(".").lower()
        if current_ext != extension.lower():
            parts[-1] = reading_room.safe_filename(f"{parts[-1]}.{extension}", 150)
    return str(PurePosixPath("Incoming", *parts))


def unique_relative_path(root: Path, relative_path: str, sha256: str | None = None) -> str:
    candidate = PurePosixPath(relative_path)
    for index in range(1, 1000):
        name = candidate.name if index == 1 else f"{candidate.stem} ({index}){candidate.suffix}"
        rel = str(candidate.with_name(name))
        full = root / rel
        if not os.path.exists(long_path(full)):
            return rel
        if sha256 and os.path.isfile(long_path(full)):
            digest = hashlib.sha256()
            with open(long_path(full), "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() == sha256:
                return rel
    raise DriveError(f"Could not find a unique filename for {relative_path}")


def drive_record_for_new(metadata: dict[str, Any], local_rel: str, remote_rel: str, sha256: str, md5: str, size: int, export_ext: str | None, export_mime: str | None) -> dict[str, Any]:
    original_name = str(metadata.get("name") or Path(remote_rel).name)
    if export_ext and not original_name.lower().endswith("." + export_ext.lower()):
        original_name = f"{original_name}.{export_ext}"
    extension = (export_ext or Path(original_name).suffix.lstrip(".") or "bin").lower()
    collection_parts = PurePosixPath(remote_rel).parts
    collection = collection_parts[0] if len(collection_parts) > 1 else "The Reading Room"
    analysis = reading_room.analyze_asset(remote_rel, collection, original_name, extension)
    working = analysis["working"]
    asset_id = "gd-" + str(metadata["drive_file_id"])
    item_id = reading_room.deterministic_uuid("reading-room-drive", asset_id)
    file_id = reading_room.deterministic_uuid("reading-room-drive-file", asset_id)
    extra = {
        "source": "reading-room",
        "collection_id": "reading-room",
        "asset_id": asset_id,
        "drive_file_id": metadata["drive_file_id"],
        "remote_relative_path": remote_rel,
        "relative_path": local_rel,
        "original_filename": original_name,
        "asset_role": "google_drive",
        "source_container": "google-drive",
        "source_member": remote_rel,
        "web_view_link": metadata.get("web_view_link"),
        "remote_modified_time": metadata.get("modified_time"),
        "naming": analysis["naming"],
    }
    suggestion = analysis["suggestion"]
    return {
        "item_id": item_id,
        "file_id": file_id,
        "asset_id": asset_id,
        "relative_path": local_rel,
        "collection": collection,
        "original_filename": original_name,
        "extension": extension,
        "mime": export_mime or analysis["mime"],
        "kind": analysis["kind"],
        "bytes": size,
        "sha256": sha256,
        "working": working,
        "suggestion": suggestion,
        "extra": extra,
        "asset_role": "google_drive",
        "source_container": "google-drive",
        "source_member": remote_rel,
    }


def process_pending_downloads(conn, client: DriveClient, root: Path, owner_id: int, limit: int = MAX_DOWNLOADS) -> dict[str, Any]:
    stats = {"downloaded": 0, "updated": 0, "failed": 0, "skipped": 0, "bytes": 0}
    rows = conn.execute(
        "SELECT * FROM reading_room_remote_files WHERE state IN ('pending_download','download_failed') "
        "ORDER BY state='download_failed', CASE WHEN state='download_failed' THEN last_synced_at END, first_seen_at, drive_file_id LIMIT ?",
        (max(0, limit),),
    ).fetchall()
    for row in rows:
        file_id = row["drive_file_id"]
        stamp = server.now_iso()
        temp_path: Path | None = None
        try:
            existing = local_copy(conn, file_id, row["local_asset_id"])
            if existing is None:
                allowed, reason = classify_remote_for_index(
                    {"relative_path": row["relative_path"], "name": row["name"], "mime_type": row["mime_type"], "size_bytes": row["size_bytes"]},
                    _existing_work_keys(conn),
                )
                if not allowed:
                    conn.execute(
                        "UPDATE reading_room_remote_files SET state='baseline', last_error=?, last_synced_at=? WHERE drive_file_id=?",
                        (reason, stamp, file_id),
                    )
                    conn.commit()
                    stats["skipped"] += 1
                    continue
            conn.execute("UPDATE reading_room_remote_files SET state='downloading', last_error=NULL WHERE drive_file_id=?", (file_id,))
            conn.commit()
            remote = dict(row)
            metadata = {
                "id": file_id,
                "drive_file_id": file_id,
                "name": row["name"],
                "mimeType": row["mime_type"],
                "size": row["size_bytes"],
                "md5Checksum": row["md5"],
                "sha256Checksum": row["sha256"],
                "modifiedTime": row["modified_time"],
                "version": row["version"],
                "webViewLink": row["web_view_link"],
                "resourceKey": row["resource_key"],
            }
            if row["mime_type"] == SHORTCUT_MIME:
                fetched = client.get_file(file_id, row["resource_key"])
                shortcut = fetched.get("shortcutDetails") or {}
                target_id = str(shortcut.get("targetId") or "")
                if not target_id:
                    raise DriveError("Shortcut has no target")
                target_key = shortcut.get("targetResourceKey")
                metadata = client.get_file(target_id, target_key)
                metadata["drive_file_id"] = metadata["id"]
                metadata["resourceKey"] = target_key or metadata.get("resourceKey")
            export_ext = None
            export_mime = None
            if metadata.get("mimeType") in NATIVE_EXPORTS:
                export_mime, export_ext = NATIVE_EXPORTS[metadata["mimeType"]]
            if existing:
                local_rel = str(existing["relative_path"])
                destination = root / local_rel
            else:
                base_rel = incoming_relative_path(str(row["relative_path"]), export_ext)
                local_rel = base_rel
                destination = root / local_rel
            download = client.download_to(str(metadata["id"]), metadata, destination)
            temp_path = Path(download["temp"])
            if existing:
                editions.make_room_for(server, conn, existing["item_id"], Path(long_path(temp_path)), download["sha256"])
                actual_rel = str(existing["relative_path"])
                final_path = root / actual_rel
            else:
                actual_rel = unique_relative_path(root, local_rel, download["sha256"])
                final_path = root / actual_rel
            if temp_path.resolve() != final_path.resolve():
                final_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(long_path(temp_path), long_path(final_path))
                temp_path = None
            extension = (export_ext or Path(final_path.name).suffix.lstrip(".") or (existing["extension"] if existing else "bin")).lower()
            mime = export_mime or reading_room.mime_for_ext(extension)
            if existing:
                asset_id = existing["asset_id"]
                item_id = existing["item_id"]
                conn.execute(
                    "UPDATE reading_room_assets SET relative_path=?,original_filename=?,extension=?,bytes=?,sha256=?,md5=?,remote_modified_time=?,remote_version=?,updated_at=? WHERE asset_id=?",
                    (actual_rel, existing["original_filename"], extension, download["bytes"], download["sha256"], download["md5"], remote.get("modified_time"), remote.get("version"), stamp, asset_id),
                )
                conn.execute("UPDATE item_files SET storage_key=?,extension=?,mime_type=?,size_bytes=?,sha256=?,page_count=? WHERE item_id=?", (f"reading-room/{actual_rel}", extension, mime, download["bytes"], download["sha256"], editions.page_count(Path(long_path(final_path)), extension), item_id))
                item_row = conn.execute("SELECT extra FROM items WHERE id=?", (item_id,)).fetchone()
                try:
                    extra = json.loads(item_row["extra"] or "{}")
                except Exception:
                    extra = {}
                if isinstance(extra, dict):
                    extra["drive_file_id"] = file_id
                    extra["remote_modified_time"] = remote.get("modified_time")
                    conn.execute("UPDATE items SET extra=?,updated_at=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), stamp, item_id))
                stats["updated"] += 1
            else:
                record = drive_record_for_new({**metadata, "drive_file_id": file_id}, actual_rel, str(row["relative_path"]), download["sha256"], download["md5"], download["bytes"], export_ext, export_mime)
                record["working"] = {**record["working"], "title": server.title_from_filename(record["original_filename"])}
                reading_room.insert_item(conn, record, owner_id, stamp, f"reading-room/{actual_rel}", source="google_drive", drive_file_id=file_id, waits=True)
                asset_id = record["asset_id"]
                conn.execute("UPDATE reading_room_assets SET md5=?,remote_modified_time=?,remote_version=?,updated_at=? WHERE asset_id=?", (download["md5"], remote.get("modified_time"), remote.get("version"), stamp, asset_id))
                stats["downloaded"] += 1
            conn.execute("INSERT OR IGNORE INTO file_sums(sha256,md5) VALUES(?,?)", (download["sha256"], download["md5"]))
            stats["bytes"] += int(download["bytes"])
            conn.execute("UPDATE reading_room_remote_files SET local_asset_id=?,state='indexed',last_synced_at=?,last_error=NULL WHERE drive_file_id=?", (asset_id, stamp, file_id))
            conn.commit()
        except Exception as exc:
            if temp_path is not None:
                try:
                    os.remove(long_path(temp_path))
                except OSError:
                    pass
            stats["failed"] += 1
            conn.rollback()
            conn.execute("UPDATE reading_room_remote_files SET state='download_failed',last_error=?,last_synced_at=? WHERE drive_file_id=?", (str(exc)[:500], server.now_iso(), file_id))
            conn.commit()
    return stats


def export_remote_index(conn, root: Path, folder_id: str) -> str:
    rows = conn.execute(
        "SELECT drive_file_id,relative_path,name,mime_type,size_bytes,md5,sha256,version,modified_time,local_asset_id,state,last_seen_at FROM reading_room_remote_files WHERE state<>'removed' ORDER BY relative_path"
    ).fetchall()
    target = root / "00_Manifests" / "google_drive_index.json"
    payload = {
        "generated_at": server.now_iso(),
        "folder_id": folder_id,
        "file_count": len(rows),
        "files": [dict(row) for row in rows],
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(target, payload, mode=0o644)
    return str(target)


def run_once(*, baseline: bool = False, download: bool = True, limit_downloads: int = MAX_DOWNLOADS, root: Path | str | None = None, folder_id: str | None = None, workers: int = SCAN_WORKERS, client_file: Path | str | None = None, token_file: Path | str | None = None) -> dict[str, Any]:
    root_path = Path(root or server.READING_ROOM_ROOT)
    root_path.mkdir(parents=True, exist_ok=True)
    server.init_db()
    conn = server.db()
    try:
        owner = conn.execute("SELECT id FROM users WHERE role='admin' AND status='active' ORDER BY id LIMIT 1").fetchone()
        if not owner:
            raise RuntimeError("No active admin account exists.")
        owner_id = int(owner["id"])
        client = DriveClient(client_file=client_file, token_file=token_file)
        scan = scan_remote_tree(client, folder_id or ROOT_FOLDER_ID, workers=workers)
        counts = upsert_remote_files(conn, scan["files"], baseline=baseline, root=root_path)
        matched = match_local_assets(conn, scan["files"], allow_size_fallback=baseline)
        if scan["errors"]:
            conn.rollback()
            summary = {"at": server.now_iso(), "baseline": baseline, "scan": {k: scan[k] for k in ("folders_scanned", "truncated", "errors")}, "files_seen": len(scan["files"]), "aborted": "scan_errors", "matched_local": matched, **counts}
            return summary
        conn.commit()
        downloads = {"downloaded": 0, "updated": 0, "failed": 0, "skipped": 0, "bytes": 0}
        if download and not baseline:
            downloads = process_pending_downloads(conn, client, root_path, owner_id, limit=limit_downloads)
        pending = conn.execute("SELECT COUNT(*) FROM reading_room_remote_files WHERE state IN ('pending_download','download_failed')").fetchone()[0]
        remote_index_path = export_remote_index(conn, root_path, folder_id or ROOT_FOLDER_ID)
        summary = {
            "at": server.now_iso(),
            "baseline": baseline,
            "folder_id": folder_id or ROOT_FOLDER_ID,
            "folders_scanned": scan["folders_scanned"],
            "truncated": scan["truncated"],
            "errors": len(scan["errors"]),
            "files_seen": len(scan["files"]),
            "matched_local": matched,
            **counts,
            "downloads": downloads,
            "pending_downloads": int(pending),
            "remote_index": remote_index_path,
        }
        conn.execute(
            "INSERT INTO audit_log(actor_user_id,action,target_type,target_id,detail_json,created_at) VALUES(?,?,?,?,?,?)",
            (owner_id, "database.write", "reading_room", "monitor", json.dumps(summary, ensure_ascii=False), server.now_iso()),
        )
        conn.commit()
        if downloads["downloaded"] or downloads["updated"]:
            vault.tidy(server, conn)
        return summary
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor The Reading Room Google Drive folder and import future uploads.")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--no-download", action="store_true")
    parser.add_argument("--limit-downloads", type=int, default=MAX_DOWNLOADS)
    parser.add_argument("--workers", type=int, default=SCAN_WORKERS)
    parser.add_argument("--folder-id", default=ROOT_FOLDER_ID)
    parser.add_argument("--root", default=None)
    parser.add_argument("--client-file", default=None)
    parser.add_argument("--token-file", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    if not args.quiet:
        from logsetup import setup as setup_logs
        import logging
        logging.getLogger("httpx").setLevel(logging.WARNING)
        log = setup_logs("reading-room-sync")
    else:
        log = None
    server.load_env_file()
    try:
        summary = run_once(baseline=args.baseline, download=not args.no_download, limit_downloads=args.limit_downloads, root=args.root, folder_id=args.folder_id, workers=args.workers, client_file=args.client_file, token_file=args.token_file)
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        if log is not None:
            log.info("reading-room sync %s", json.dumps(summary, ensure_ascii=False))
        else:
            print(text)
        return 0
    except Exception as exc:
        if log is not None:
            log.exception("reading-room sync failed")
        else:
            sys.stderr.write(f"{type(exc).__name__}: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
