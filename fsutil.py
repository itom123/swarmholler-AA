"""Small filesystem primitives shared by publication and cleanup paths."""

from __future__ import annotations

import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - exercised on Windows
    fcntl = None
    import msvcrt


class ManifestLocked(BlockingIOError):
    """Another manifest writer holds the shared lock."""


def try_lock(stream):
    """Take a non-blocking exclusive lock on an open control file, or raise OSError."""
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
    """Hold the single manifest-writer lock for the lifetime of the block."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="ascii") as stream:
        try:
            try_lock(stream)
        except OSError as exc:
            raise ManifestLocked("Another manifest tool is running.") from exc
        yield stream


def cleanup_stale_temp(parent, prefix=".swarmholler-build-", max_age=86400.0):
    """Remove abandoned build directories under ``parent`` older than ``max_age``."""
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


def publish(staged, target):
    """Publish a complete file without ever overwriting an existing target.

    Hard-linking is the normal path because the staging file and target share a
    filesystem. If the filesystem does not support hard links, an atomic rename
    is used instead. No byte-copy fallback is attempted: a partial copy must
    never become visible under the final name.
    """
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
    """Remove a file, symlink or directory, tolerating transient sharing locks."""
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
    """Flush a finished file to its filesystem before it is linked into place."""
    with Path(path).open("rb+") as stream:
        os.fsync(stream.fileno())


def replace_with_retry(source, target, total_seconds=30.0, interval=0.25):
    """Atomically replace ``target``, retrying transient Windows sharing errors."""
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
