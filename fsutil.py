from __future__ import annotations

import os
import secrets
import shutil
import time
from contextlib import contextmanager, suppress
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - exercised on Windows
    fcntl = None
    import msvcrt


class ManifestLocked(BlockingIOError):
    pass


def try_lock(stream):
    if fcntl is not None:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return
    stream.seek(0, os.SEEK_END)
    if stream.tell() == 0:
        stream.write("\n")
        stream.flush()
    stream.seek(0)
    try:
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        raise ManifestLocked("Another manifest tool is running.") from exc


@contextmanager
def manifest_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="ascii") as stream:
        try:
            try_lock(stream)
        except OSError as exc:
            raise ManifestLocked("Another manifest tool is running.") from exc
        yield stream


def cleanup_stale_temp(parent, prefix=".swarmholler-build-", max_age=86400.0):
    parent = Path(parent)
    if not parent.is_dir():
        return 0
    cutoff = time.time() - max(0.0, float(max_age))
    removed = 0
    try:
        children = list(parent.iterdir())
    except OSError:
        return 0
    for child in children:
        if not child.name.startswith(prefix):
            continue
        try:
            if not child.is_dir() or child.stat().st_mtime > cutoff:
                continue
            remove_with_retry(child, total_seconds=2.0)
            removed += 1
        except OSError:
            continue
    return removed


def new_staging(parent, prefix):
    place = Path(parent).resolve() / f"{prefix}{secrets.token_hex(6)}"
    place.mkdir()
    return place


@contextmanager
def staging(parent, prefix):
    place = new_staging(parent, prefix)
    try:
        yield place
    finally:
        with suppress(OSError):
            remove_with_retry(place, total_seconds=5.0)


def publish(staged, target):
    staged = Path(staged)
    target = Path(target)
    if target.exists() or target.is_symlink():
        raise FileExistsError(str(target))
    try:
        os.link(staged, target)
        return target
    except OSError as link_error:
        if target.exists() or target.is_symlink():
            raise FileExistsError(str(target)) from link_error
        try:
            os.rename(staged, target)
        except OSError as rename_error:
            raise rename_error from link_error
        return target


def remove_with_retry(path, total_seconds=30.0, interval=0.25):
    path = Path(path)
    deadline = time.monotonic() + max(0.0, float(total_seconds))
    last_error = None
    while True:
        try:
            if path.is_symlink() or path.is_file():
                path.unlink(missing_ok=True)
            elif path.exists():
                shutil.rmtree(path)
            return True
        except OSError as exc:
            last_error = exc
            if not path.exists() and not path.is_symlink():
                return True
            if time.monotonic() >= deadline:
                break
            time.sleep(min(max(0.01, float(interval)), max(0.01, deadline - time.monotonic())))
    if last_error is not None:
        raise last_error
    return False


def fsync_path(path):
    with Path(path).open("rb+") as stream:
        os.fsync(stream.fileno())


def replace_with_retry(source, target, total_seconds=30.0, interval=0.25):
    source = Path(source)
    target = Path(target)
    deadline = time.monotonic() + max(0.0, float(total_seconds))
    last_error = None
    while True:
        try:
            os.replace(source, target)
            return target
        except OSError as exc:
            last_error = exc
            if time.monotonic() >= deadline:
                raise
            time.sleep(min(max(0.01, float(interval)), max(0.01, deadline - time.monotonic())))
