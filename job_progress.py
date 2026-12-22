import math
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_reporter = ContextVar("swarmholler_progress", default=None)
_intermediate_reporter = ContextVar("swarmholler_intermediate", default=None)
_SQLITE_INT_MAX = 2**63 - 1


def _count(value):
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, min(number, _SQLITE_INT_MAX))


@contextmanager
def reporting(callback):
    token = _reporter.set(callback)
    try:
        yield
    finally:
        _reporter.reset(token)


def emit(stage, done=0, total=0, message=""):
    callback = _reporter.get()
    if callback is not None:
        callback(stage, _count(done), _count(total), message)


@contextmanager
def tracking_intermediates(callback):
    token = _intermediate_reporter.set(callback)
    try:
        yield
    finally:
        _intermediate_reporter.reset(token)


def register_intermediate(path, size=0):
    callback = _intermediate_reporter.get()
    if callback is not None:
        callback(Path(path), _count(size))
