from __future__ import annotations

import importlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CHROMES = ("google-chrome-stable", "google-chrome", "chromium", "chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
PORTS = range(20000, 32000)
EASTERN = ("zh-Hans", "zh-Hant", "ja")
THAI = ("โลก", "คำ", "เวลา", "มนุษย์", "ถนน", "หนังสือ", "แม่น้ำ", "เรือ", "ที่", "เงียบ")
GLYPHS = {"zh-Hans": "的一是不了人我在有他这中大来上国", "zh-Hant": "的一是不了人我在有他這中大來上國", "ja": "のにはをたがでとしれさあるい本人", "ko": "이다가는을에하고의지사기로한그리"}
WORDS = {"ru": "мир слово время который человек дорога", "uk": "світ слово час який людина дорога", "el": "κόσμος λόγος χρόνος άνθρωπος δρόμος", "ar": "عالم كلمة وقت إنسان طريق", "he": "עולם מילה זמן אדם דרך", "fa": "جهان واژه زمان انسان راه", "hi": "दुनिया शब्द समय मनुष्य रास्ता"}
HAN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
LONGER = 6


def starts(count: int) -> list[int]:
    found, at = [0], 0
    while found[-1] + 2 + at % 3 < count:
        found.append(found[-1] + 2 + at % 3)
        at += 1
    return found


def pretend(text: str, to: str) -> str:
    letters = sum(letter.isalnum() for letter in text) or 1
    is_eastern = bool(HAN.search(text))
    if to == "ko":
        glyphs, count = GLYPHS[to], max(2, round(letters * (1 if is_eastern else 0.45)))
        return " ".join("".join(glyphs[(3 * at + k) % len(glyphs)] for k in range(min(2 + at % 3, count - done))) for at, done in enumerate(starts(count))) + "."
    if to == "th":
        return "".join(THAI[at % len(THAI)] for at in range(max(1, round(letters / 4))))
    if to in EASTERN:
        glyphs = GLYPHS[to]
        return "".join("，" if k % 17 == 11 else glyphs[k % len(glyphs)] for k in range(max(1, round(letters * (1 if is_eastern else 0.4))))) + "。"
    if to in WORDS or is_eastern:
        said = WORDS.get(to, "harbour lantern orchard meridian tide granite almanac").split()
        long = letters * (3 if is_eastern else 1.2)
        words: list[str] = []
        while sum(map(len, words)) < long:
            words.append(said[len(words) % len(said)])
        return " ".join(words).capitalize() + "."
    words = [re.sub(r"[^\W\d_]+", lambda one: one[0][::-1], word) for word in text.split()]
    return " ".join(f"{word} und" if k % LONGER == LONGER - 1 else word for k, word in enumerate(words))


def answer_for(to: str, said: list[dict[str, str]]) -> str:
    user = json.loads(said[1]["content"])
    return json.dumps({"paragraphs": [{"id": row["id"], "sentences": [[text[:40], pretend(text, to)] for text in row["sentences"]]} for row in user.get("paragraphs", [])], "terms": []})


def translator_of(module: Any) -> Any:
    direction = threading.local()

    class Pretender(module.Translator):
        def translate(self, chunk: Any) -> None:
            direction.to = chunk.book.to
            super().translate(chunk)

    return Pretender(lambda said, _warmth: answer_for(direction.to, said))


def chrome() -> str:
    found = os.environ.get("CHROME_PATH") or next((one for name in CHROMES if (one := shutil.which(name))), None)
    if not found:
        raise SystemExit("Chrome was not found")
    return found


def put(server: Any, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: dict[str, str] = {}
    asked = []
    with server.db() as library:
        for member, page in enumerate(pages, 1):
            library.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(?,?,?,?,'-','member','active')", (member, f"reader{member}", f"reader{member}@example.invalid", "Mira Solberg"))
            sha256 = page["sha256"]
            if sha256 not in items:
                items[sha256] = item = str(uuid.uuid4())
                key = f"uploads/{item}/original.{page['extension']}"
                (server.VAULT / key).parent.mkdir(parents=True)
                shutil.copyfile(page["file"], server.VAULT / key)
                if page["kept"]:
                    shutil.copytree(page["kept"], server.DATA_DIR / "translations" / sha256[:2] / sha256)
                library.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,metadata_state) VALUES(?,1,'book','A book','[]','public','ready')", (item,))
                library.execute(
                    "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), item, key, f"book.{page['extension']}", page["extension"], server.MIME_BY_EXT[page["extension"]], (server.VAULT / key).stat().st_size, sha256))
            asked.append({"item": items[sha256], "session": server.make_session(library, member), **{name: page[name] for name in ("page", "to", "layout", "shape", "out")}})
        library.commit()
    return asked


def serve(server: Any) -> Any:
    for port in random.sample(PORTS, 20):
        try:
            site = server.LibraryServer(("127.0.0.1", port), server.Handler)
        except OSError:
            continue
        site.handle_error = lambda *_: None
        server.Handler.log_message = lambda *_: None
        threading.Thread(target=site.serve_forever, daemon=True).start()
        return site
    raise SystemExit("no free port was found")


def main() -> int:
    job = json.load(sys.stdin)
    tree, home = Path(job["tree"]), Path(job["home"])
    sys.path[0] = str(tree / "babel")
    for folder in ("data", "room"):
        (home / folder).mkdir()
    os.environ.update(
        SWARMHOLLER_DATA_ROOT=str(home), BABEL_DATA_DIR=str(home / "data"), BABEL_READING_ROOM_ROOT=str(home / "room"), BABEL_PAGE=job["page"], BABEL_MAIL_TRANSPORT="console",
        BABEL_LEGACY_ORIGIN="http://127.0.0.1:9", BABEL_PUBLIC_ORIGIN="http://127.0.0.1")
    said, sys.stdout = sys.stdout, sys.stderr
    server, engine, translator, typefaces = (importlib.import_module(name) for name in ("server", "reader_engine", "translator", "typefaces"))
    server.init_db()
    pages = put(server, job["pages"])
    server.READER.load(engine.install(Path(job["engines"])))
    faces = Path(job["faces"]) / typefaces.VERSION
    server.FACES._home = faces
    server.FACES.ready = tuple(pack.id for pack in typefaces.PACKS if (faces / f"{pack.id}.css").is_file())
    translator.is_on = lambda: True
    server.TRANSLATOR = translator_of(translator)
    server.TRANSLATOR.start(server.DATA_DIR / "translations")
    server.XRAYS = importlib.import_module("xray").Xrays(server.TRANSLATOR, read=lambda *_: [])
    server.XRAYS.start(server.DATA_DIR)
    site = serve(server)
    setup = {"base": f"http://127.0.0.1:{site.server_address[1]}", "chrome": chrome(), "profile": str(home / "profile"), "measure": str(HERE.parent / "babel" / "reader" / "measure.js"), "pages": pages}
    done = subprocess.run(["node", "--no-warnings", str(HERE / "darkroom.mjs")], input=json.dumps(setup).encode(), stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    site.shutdown()
    said.write(done.stdout.decode())
    return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())
