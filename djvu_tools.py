from __future__ import annotations

import hashlib
import io
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import NamedTuple

from data_home import data_root

SOURCE = "https://repo.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-"
FETCH_SECONDS = 60
MOST_BYTES = 32 * 1024 ** 2


class Part(NamedTuple):
    name: str
    sha256: str
    wanted: tuple[str, ...]


PARTS = (
    Part("djvulibre-3.5.30-2-any.pkg.tar.zst", "ed51d57f1af30d963a1651ed71faae7ddf8824a3c685acd19203cea73335a641", ("libdjvulibre-21.dll",)),
    Part("libjpeg-turbo-3.2.2-1-any.pkg.tar.zst", "9506260ab33fe5dcee87ae6832d8308f5978863ca968a2fdc6f8c5ceec434953", ("libjpeg-8.dll", "libturbojpeg.dll")),
    Part("libstdc%2B%2B-16.2.0-9-any.pkg.tar.zst", "a5f84e7ef4c3509d92ece3600c8bea4330a4d49ca85050391e51d24205c21005", ("libstdc++-6.dll",)),
    Part("libgcc-16.2.0-9-any.pkg.tar.zst", "26166b44c58f27b1425f58ef7d774dde170716cf1b2e4efd37e827a96e6fe8c7", ("libgcc_s_seh-1.dll",)),
    Part("libwinpthread-14.0.0.r861.g1ab7bf398-1-any.pkg.tar.zst", "4524960985a67245d4c7d2c6f4014e1bf329261edd8a254b7718360c5c779ded", ("libwinpthread-1.dll",)),
)
RELEASE = hashlib.sha256("".join(part.sha256 for part in PARTS).encode()).hexdigest()[:12]


class Unavailable(Exception):
    pass


def is_on() -> bool:
    return sys.platform == "win32" and os.environ.get("BABEL_DJVU", "1") != "0"


def home() -> Path:
    return Path(os.environ.get("BABEL_DATA_DIR") or data_root() / "babel" / "data") / "djvu"


def fetch(part: Part) -> bytes:
    request = urllib.request.Request(SOURCE + part.name, headers={"User-Agent": "library-reader"})
    with urllib.request.urlopen(request, timeout=FETCH_SECONDS) as answer:
        return answer.read(MOST_BYTES)


def unpack(packed: bytes, wanted: tuple[str, ...], folder: Path) -> None:
    from compression import zstd

    with tarfile.open(fileobj=io.BytesIO(zstd.decompress(packed))) as archive:
        for entry in archive:
            name = entry.name.rpartition("/")[2]
            if entry.isfile() and (name in wanted or "/share/licenses/" in entry.name):
                target = folder / name if name in wanted else folder / "licences" / entry.name.split("/share/licenses/")[1]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.extractfile(entry).read())


def install(folder: Path | None = None, get=fetch) -> Path:
    if not is_on():
        raise Unavailable("DjVu needs Windows")
    folder = folder or home()
    ready = folder / RELEASE
    if ready.is_dir():
        return ready
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=".incoming-", dir=folder, ignore_cleanup_errors=True) as staging:
            staged = Path(staging) / "library"
            for part in PARTS:
                packed = get(part)
                if hashlib.sha256(packed).hexdigest() != part.sha256:
                    raise Unavailable(f"{part.name} does not match its checksum")
                unpack(packed, part.wanted, staged)
            missing = [name for part in PARTS for name in part.wanted if not (staged / name).is_file()]
            if missing:
                raise Unavailable(f"{missing[0]} is not in its package")
            try:
                os.replace(staged, ready)
            except OSError:
                if not ready.is_dir():
                    raise
    except (OSError, tarfile.TarError, ImportError, ValueError) as exc:
        raise Unavailable(f"the DjVu reader could not be installed: {type(exc).__name__}") from exc
    for old in folder.iterdir():
        if old.is_dir() and old != ready and not old.name.startswith(".incoming-"):
            shutil.rmtree(old, ignore_errors=True)
    return ready
