from __future__ import annotations

import gzip
import hashlib
import io
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Mapping, NamedTuple

from served_page import accepts_gzip

REGISTRY = "https://registry.npmjs.org/"


class Pack(NamedTuple):
    id: str
    package: str
    version: str
    digest: str
    styles: tuple[str, ...]


PACKS = (
    Pack("song-sc", "@fontsource-variable/noto-serif-sc", "6.0.1", "1e4235e073eab225364112d7b091f58eb4672af6994fa5f358726ab86c3a473d25210edbf0bd8fd6dc420576a5fb509639bda33b79d0ae863149b5e21f639940", ("index.css",)),
    Pack("hei-sc", "@fontsource-variable/noto-sans-sc", "6.0.1", "af4311ccacf7a05e3e3b0735fcf739988e87fe03012ff4d6f2a5a676a86248fb97992d45fade25033e55a6e5c3f72fc5ec13afa808259c320af0963e28eac994", ("index.css",)),
    Pack("song-tc", "@fontsource-variable/noto-serif-tc", "6.0.1", "e8c35ee2afd2ad6ff8b5b4141aff96c6cffbaa45cd4db948e5268891a020a5a11bf678fc71c5610bcdb2e1922020a8fb4b2a5d62bece610657640873aaa00f38", ("index.css",)),
    Pack("hei-tc", "@fontsource-variable/noto-sans-tc", "6.0.1", "a43355edd88ef0fa973512dbe3dad224752387b007a1218b75fa75a055a27149cd9675839cf5f539bf5ba4192bdd214072847bda28084a6dcb64c7f01c303971", ("index.css",)),
    Pack("song-jp", "@fontsource-variable/noto-serif-jp", "6.0.1", "648e8de3b6f1203597c908737495c251053a2ff8acf8e68d626a6bf8691f7364d7eed9a57b4ca2387040f1cd9ffaecc462b29f17c3438315ba91b425681bdd45", ("index.css",)),
    Pack("hei-jp", "@fontsource-variable/noto-sans-jp", "6.0.1", "91bf7be34622c36195985ad54fdc173a00d85b339d77632fa4510221fe10a18edeed2c598b4aded53c5dcf9644490ebeab0e0ed796aec49815d15dadb1d76953", ("index.css",)),
    Pack("song-kr", "@fontsource-variable/noto-serif-kr", "6.0.1", "2c701c174c605136d39c5332aea73ff32d644b1337b1554cd29ab9d2bf91791725f99a2b6101e937715c46e15778cbf865df507c10364081bdd83ca40393cec2", ("index.css",)),
    Pack("hei-kr", "@fontsource-variable/noto-sans-kr", "6.0.1", "dd4de5054785cb7c363f272a44f875bebf52993a502800ea532725be0172a9924363b52de44af54ba43c2a8deeec2f11bc0535ff1bc6b5487d24a039abeb1c05", ("index.css",)),
    Pack("kai", "lxgw-wenkai-webfont", "1.7.0", "9152664f8c4c03238b846eaad30eb7c0991553b44ff14310446a005a3f6d9e9ccbeec5851588841c17544325bd9b2a814056b94907d67dad952d817820904be6", ("lxgwwenkai-regular.css", "lxgwwenkai-bold.css",)),
    Pack("kai-jp", "@fontsource/klee-one", "6.0.1", "9ec13906e7cdef85a79fcb3e80e0bee3e2dfa1519fc33d0d1c91ac2befa78641b107dd3daea1a90c7baac67da001cdea06cac7b36d5ca422ee7139d1bd39ce77", ("400.css", "600.css",)),
    Pack("garamond", "@fontsource-variable/eb-garamond", "6.0.2", "b94bddf2c8fcce13b64e29b394b44dd4069ca12d8c05fd27fc0e1327db7ace96b2e176546b743765aafdeae81e90ceb001c874609d89621c12be1a7d19b52597", ("index.css", "wght-italic.css",)),
    Pack("source", "@fontsource-variable/source-serif-4", "6.0.3", "649bc2f943e7a0ec321ffe01509c0f3142ba9f5fc4ae092dfc1ae92d86c99c7c34a64ece02729c8868237b6990f23cf222f9ddca52d3f6ccc62cc4bc5cefb2f5", ("index.css", "wght-italic.css",)),
    Pack("basker", "@fontsource-variable/libre-baskerville", "6.0.2", "a310701a0cae7f5635c772eab84129896ffa68a9a9e040b36f14b05eb783d1a68ee112ad7592b0c48e43293eca764ab4a45fc4923506f65f36b4101e6f01a11b", ("index.css", "wght-italic.css",)),
    Pack("times", "@fontsource/tinos", "6.0.2", "5cec2ca6c8ebf534cd5f7d970e65d061aad0f394723cc98777adb6e254f2a83613229a470d81154eccd8789147ca5585f3b6d1f07b843f86fc2220c84f25e5d1", ("400.css", "400-italic.css", "700.css", "700-italic.css",)),
    Pack("modern", "@fontsource/old-standard-tt", "6.0.2", "3fa49e752fdbbe01c32a057491dc9002ce02e403408c580d05384afe24200795c646fa21f22855b568f46cbb06819115a94f4f9cb43a60170ff46a3c7b4b6bee", ("400.css", "400-italic.css", "700.css",)),
    Pack("inter", "@fontsource-variable/inter", "6.0.2", "b80963fa22a18496f5502212068684bec52b6571cafe4bb630feb7101f634e43835e273a1eea1bd0f4809178562ee18437b520e65a630ed185fd3e7a92eded34", ("index.css", "wght-italic.css",)),
    Pack("humanist", "@fontsource-variable/source-sans-3", "6.0.2", "8835c1bb806d74ea26cc1a0baa2985e0885fe504b3626c332e73296964a3c1e707d5641b36b061c7c0bd5ac2ac628d126efe4e32aa9c2229a69de6d36ed7fb0b", ("index.css", "wght-italic.css",)),
    Pack("jost", "@fontsource-variable/jost", "6.0.1", "ccec1dd8157116255d928603b4f67c8161ee8c6442ddb61e96d6428acf7559231847ad96eb0a56286bff1d8f0da57cad0c290d71e5573cf70fb5220ab4f28a68", ("index.css", "wght-italic.css",)),
    Pack("courier", "@fontsource/courier-prime", "6.0.1", "9fe1bf590c91b763357c2c39e01f50d2693b34c0717f9533e1ad3b4eb7de963da06769420b52c076acb0dc0bac190ba5cbb22bad396575e29ab9e1d07e3997e7", ("400.css", "400-italic.css", "700.css", "700-italic.css",)),
)
FETCH_SECONDS = 120
RETRY_SECONDS = (60, 300, 1800, 6 * 3600)
SPARE_SECONDS = 14 * 24 * 3600
MOST_BYTES = 60_000_000
KEEP = "private, max-age=31536000, immutable"
RULE = re.compile(r"@font-face\s*\{[^{}]*\}", re.S)
FAMILY = re.compile(r"font-family\s*:\s*[^;]+;")
FILE = re.compile(r"url\(\s*['\"]?\.?/?(files/[\w./\[\]-]+?\.woff2)['\"]?\s*\)")
SOURCE = re.compile(r"src\s*:[^;]+;", re.S)
DISPLAY = re.compile(r"font-display\s*:\s*[^;]+;")
LICENCE = re.compile(r"(?i)(?:licen[cs]e|ofl)(?:\.(?:txt|md))?")
NAME = re.compile(r"([a-z-]+)(?:\.css|/([\w.\[\]-]+\.woff2|LICENSE))")
VERSION = hashlib.sha256(repr(PACKS).encode()).hexdigest()[:12]


class Unavailable(Exception):
    pass


class Answer(NamedTuple):
    status: int
    body: bytes
    headers: dict[str, str]


def family(pack: str) -> str:
    return f"Library {pack}"


def address(pack: Pack) -> str:
    return f"{REGISTRY}{pack.package}/-/{pack.package.rpartition('/')[2]}-{pack.version}.tgz"


def fetch(pack: Pack) -> bytes:
    request = urllib.request.Request(address(pack), headers={"User-Agent": "library-reader"})
    with urllib.request.urlopen(request, timeout=FETCH_SECONDS) as answer:
        data = answer.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise Unavailable(f"{pack.id} is larger than expected")
    return data


def rules_of(styles: str, pack: str) -> tuple[str, set[str]]:
    rules, files = [], set()
    for rule in RULE.findall(styles):
        found = FILE.search(rule)
        if not found:
            continue
        name = found[1].rpartition("/")[2]
        files.add(found[1])
        rule = FAMILY.sub(f"font-family:'{family(pack)}';", DISPLAY.sub("", rule), count=1)
        rule = SOURCE.sub(lambda _: f"src:url({pack}/{name}) format('woff2');", rule, count=1)
        rules.append(re.sub(r"\s+", " ", rule))
    return "\n".join(rules), files


def unpack(data: bytes, pack: Pack, folder: Path) -> None:
    if hashlib.sha512(data).hexdigest() != pack.digest:
        raise Unavailable(f"{pack.id} does not match its checksum")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        members = {member.name.partition("/")[2]: member for member in archive.getmembers() if member.isfile()}
        lost = [name for name in pack.styles if name not in members]
        if lost:
            raise Unavailable(f"{pack.id} has no {', '.join(lost)}")
        styles, files = rules_of("\n".join(archive.extractfile(members[name]).read().decode("utf-8") for name in pack.styles), pack.id)
        if not files or not files <= members.keys():
            raise Unavailable(f"{pack.id} has no typefaces")
        (folder / pack.id).mkdir(parents=True)
        terms = [archive.extractfile(members[name]).read().strip() for name in sorted(members) if LICENCE.fullmatch(name)]
        (folder / pack.id / "LICENSE").write_bytes(b"\n\n".join(terms) + b"\n")
        for name in files:
            (folder / pack.id / name.rpartition("/")[2]).write_bytes(archive.extractfile(members[name]).read())
    (folder / f"{pack.id}.css").write_text(f"/* {pack.package} {pack.version}, SIL Open Font License 1.1: {pack.id}/LICENSE */\n{styles}", encoding="utf-8", newline="\n")


class Typefaces:
    def __init__(self) -> None:
        self.ready: tuple[str, ...] = ()
        self.address = f"/reader/faces/{VERSION}/"
        self._home: Path | None = None

    def start(self, home: Path) -> None:
        if os.environ.get("BABEL_READER", "1") != "0" and os.environ.get("BABEL_TRANSLATION", "1") != "0":
            threading.Thread(target=self._run, args=(home,), name="typefaces", daemon=True).start()

    def _run(self, home: Path) -> None:
        tries = 0
        while not self.install(home):
            time.sleep(RETRY_SECONDS[min(tries, len(RETRY_SECONDS) - 1)])
            tries += 1
        print(f"the typefaces are ready: {len(self.ready)}", flush=True)

    def install(self, home: Path, get: Callable[[Pack], bytes] = fetch) -> bool:
        folder = home / VERSION
        folder.mkdir(parents=True, exist_ok=True)
        self._home = folder
        for pack in PACKS:
            if not (folder / f"{pack.id}.css").is_file():
                try:
                    self._bring(folder, pack, get)
                except Exception as error:
                    print(f"a typeface is not ready: {pack.id}: {type(error).__name__}: {error}", flush=True)
            self.ready = tuple(one.id for one in PACKS if (folder / f"{one.id}.css").is_file())
        for old in home.iterdir():
            if old != folder and time.time() - old.stat().st_mtime > SPARE_SECONDS:
                shutil.rmtree(old, ignore_errors=True)
        return len(self.ready) == len(PACKS)

    @staticmethod
    def _bring(folder: Path, pack: Pack, get: Callable[[Pack], bytes]) -> None:
        with tempfile.TemporaryDirectory(prefix=".incoming-", dir=folder, ignore_cleanup_errors=True) as place:
            unpack(get(pack), pack, Path(place))
            shutil.rmtree(folder / pack.id, ignore_errors=True)
            os.replace(Path(place) / pack.id, folder / pack.id)
            os.replace(Path(place) / f"{pack.id}.css", folder / f"{pack.id}.css")

    def answer(self, name: str, headers: Mapping[str, str]) -> Answer | None:
        version, _, rest = name.partition("/")
        found = NAME.fullmatch(rest)
        if version != VERSION or not self._home or not found or found[1] not in self.ready:
            return None
        path = self._home / rest
        if not path.is_file():
            return None
        shared = {"Cache-Control": KEEP, "ETag": f'"{VERSION}"', "Vary": "Accept-Encoding"}
        if headers.get("If-None-Match"):
            return Answer(304, b"", shared)
        if found[2]:
            return Answer(200, path.read_bytes(), {**shared, "Content-Type": "text/plain; charset=utf-8" if found[2] == "LICENSE" else "font/woff2"})
        body = path.read_bytes()
        shared["Content-Type"] = "text/css; charset=utf-8"
        return Answer(200, gzip.compress(body, 6), {**shared, "Content-Encoding": "gzip"}) if accepts_gzip(headers) else Answer(200, body, shared)
