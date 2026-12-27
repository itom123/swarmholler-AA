from __future__ import annotations

import contextlib

ENCODINGS = ("utf-8-sig", "gb18030", "latin-1")


def text_of(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        with contextlib.suppress(UnicodeDecodeError):
            return data.decode("utf-16")
    if b"\0" in data[:8000]:
        return None
    for encoding in ENCODINGS:
        with contextlib.suppress(UnicodeDecodeError):
            return data.decode(encoding)
    return None
