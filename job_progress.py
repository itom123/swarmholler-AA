"""Thread-local progress reporting used by download workers."""

import math
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_reporter = ContextVar("swarmholler_progress", default=None)
_intermediate_reporter = ContextVar("swarmholler_intermediate", default=None)
_SQLITE_INT_MAX = 2**63 - 1


def _count(value):
    """Coerce a progress counter to a non-negative, SQLite-bindable integer."""
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, min(number, _SQLITE_INT_MAX))


@contextmanager
def reporting(callback):
    """Send progress from the current thread to callback until the block exits."""
    token = _reporter.set(callback)
    try:
        yield
    finally:
        _reporter.reset(token)


def emit(stage, done=0, total=0, message=""):
    """Report a stage when a download worker is listening; otherwise do nothing."""
    callback = _reporter.get()
    if callback is not None:
        callback(stage, _count(done), _count(total), message)


@contextmanager
def tracking_intermediates(callback):
    """Let a worker declare large staging files that must not outlive the job."""
    token = _intermediate_reporter.set(callback)
    try:
        yield
    finally:
        _intermediate_reporter.reset(token)


def register_intermediate(path, size=0):
    """Declare a staging file; the job manager deletes it as soon as the job ends."""
    callback = _intermediate_reporter.get()
    if callback is not None:
        callback(Path(path), _count(size))
