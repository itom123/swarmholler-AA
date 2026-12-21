"""Rotating, privacy-safe log files for the Babel services (server, worker, mail connector).

The scheduled tasks start python.exe without any output redirection, so anything written to
stdout/stderr used to vanish. `setup(name)` sends it — plus uncaught exceptions from any thread —
to `babel/logs/<name>.log` (2 MiB x 5 rotations). Every line passes a redaction filter: URL query
strings are dropped (search words, tokens, file names) and bearer/key-like values are masked.
Call it once, at the start of a service's entry point; importing this module does nothing.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
import sys
import threading
from pathlib import Path

LOG_DIR = Path(os.environ.get("BABEL_LOG_DIR") or Path(__file__).resolve().parent / "logs")
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 5

# "/path?anything" up to whitespace or a quote -> "/path?…"
_QUERY = re.compile(r"(/[^\s?\"']*)\?[^\s\"']*")
# Authorization headers, bearer tokens and key=value secrets that might be echoed by a library.
_SECRET = re.compile(
    r"(?i)\b(authorization:\s*(?:bearer|basic|token)\s+|authorization:\s*|bearer\s+|(?:api[_-]?key|token|secret|password|passwd)\s*[=:]\s*)[^\s,;\"']+"
)
# Key-shaped strings wherever they appear (provider keys, GitHub/Slack-style tokens).
_KEYSHAPE = re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{8,}|\bgh[pousr]_[A-Za-z0-9]{16,}|\bxox[abprs]-[A-Za-z0-9-]{10,}")


def redact(text: str) -> str:
    text = _QUERY.sub(r"\1?…", text)
    text = _SECRET.sub(r"\1…", text)
    return _KEYSHAPE.sub("…", text)


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


class _StreamToLog:
    """File-like object that turns writes into log records (one record per completed write)."""

    def __init__(self, logger: logging.Logger, level: int):
        self._logger, self._level, self._buf = logger, level, ""
        self._lock = threading.Lock()

    def write(self, data) -> int:
        if not isinstance(data, str):
            data = str(data)
        with self._lock:
            self._buf += data
            if "\n" not in self._buf:
                return len(data)
            complete, _, self._buf = self._buf.rpartition("\n")
        text = complete.strip("\n")
        if text.strip():
            self._logger.log(self._level, text)
        return len(data)

    def flush(self) -> None:
        with self._lock:
            text, self._buf = self._buf, ""
        if text.strip():
            self._logger.log(self._level, text)

    def isatty(self) -> bool:
        return False

    @property
    def encoding(self) -> str:
        return "utf-8"


def setup(name: str) -> logging.Logger:
    """Configure file logging for one service. Safe to call once per process."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(getattr(h, "_babel_log", False) for h in root.handlers):
        return logging.getLogger(name)
    console = sys.__stderr__ if sys.__stderr__ is not None and getattr(sys.__stderr__, "isatty", lambda: False)() else None

    handler = logging.handlers.RotatingFileHandler(LOG_DIR / f"{name}.log", maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    handler._babel_log = True  # type: ignore[attr-defined]
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(_RedactFilter())
    root.addHandler(handler)
    if console is not None:  # a manual run in a terminal still shows output
        echo = logging.StreamHandler(console)
        echo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        echo.addFilter(_RedactFilter())
        root.addHandler(echo)
    root.setLevel(logging.INFO)

    log = logging.getLogger(name)
    sys.stdout = _StreamToLog(logging.getLogger(f"{name}.stdout"), logging.INFO)  # type: ignore[assignment]
    sys.stderr = _StreamToLog(logging.getLogger(f"{name}.stderr"), logging.WARNING)  # type: ignore[assignment]

    def _excepthook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        log.critical("uncaught exception", exc_info=(exc_type, exc, tb))

    def _thread_excepthook(args):
        if args.exc_type is SystemExit:
            return
        log.critical("uncaught exception in thread %s", getattr(args.thread, "name", "?"), exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    log.info("logging started (pid %s)", os.getpid())
    return log
