import functools
import threading


class RequestActivity:
    def __init__(self):
        self._lock = threading.Lock()
        self._running = 0

    def _change(self, amount):
        with self._lock:
            self._running += amount

    def counted(self, method):
        @functools.wraps(method)
        def wrapper(*args, **kwargs):
            self._change(1)
            try:
                return method(*args, **kwargs)
            finally:
                self._change(-1)

        return wrapper

    def others(self):
        with self._lock:
            return max(0, self._running - 1)
