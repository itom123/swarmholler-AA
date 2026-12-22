from __future__ import annotations

import os
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - exercised on Windows
    fcntl = None
    import msvcrt


class InstanceRunning(OSError):
    def __init__(self, pid=None, path=None):
        self.pid = pid
        self.path = Path(path) if path is not None else None
        where = f" (PID {pid})" if pid else ""
        super().__init__(f"another job manager is already running{where}")


def _read_pid(stream):
    try:
        stream.seek(0)
        text = stream.read(64).strip()
        return int(text) if text else None
    except (OSError, ValueError):
        return None


def acquire(lock_path):
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+", encoding="ascii")
    try:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write("\n")
            stream.flush()
        stream.seek(0)
        if fcntl is not None:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:  # pragma: no cover - exercised on Windows
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        pid = _read_pid(stream)
        stream.close()
        raise InstanceRunning(pid, path) from exc
    try:
        stream.seek(0)
        stream.truncate()
        stream.write(str(os.getpid()))
        stream.flush()
    except OSError:
        release(stream)
        raise
    return stream


def release(stream):
    if stream is None:
        return
    try:
        stream.seek(0)
        if fcntl is not None:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        else:  # pragma: no cover - exercised on Windows
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    finally:
        stream.close()
