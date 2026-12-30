from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import djvu_tools
import fsutil
import job_progress

ROOT = Path(__file__).resolve().parent
CONVERT_TO_EPUB = {"lit", "mobi", "azw", "azw3", "fb2", "fb2.zip"}
CONVERT_TO_PDF = {"djvu", "djv"}
OUR_OWN = {"fb2", "fb2.zip"}
DJVU_SECONDS = 1800
FINISH_SECONDS = 300
CLEAN = (
    "--epub-version", "3", "--flow-size", "0", "--no-default-epub-cover", "--preserve-cover-aspect-ratio", "--disable-font-rescaling",
    "--chapter", "/", "--chapter-mark", "none", "--page-breaks-before", "/", "--max-toc-links", "0", "--toc-threshold", "0",
)
LOCKED = re.compile(r"\bDRM\b|DRMError|has DRM", re.I)


class EbookConversionError(ValueError):
    pass


class ConverterMissing(EbookConversionError):
    pass


def file_extension(path):
    name = Path(path).name.lower()
    for extension in ("fb2.zip", "lit", "mobi", "azw3", "azw", "fb2", "djvu", "djv"):
        if name.endswith("." + extension):
            return extension
    return Path(path).suffix.lower().lstrip(".")


def becomes(extension):
    extension = (extension or "").lower().lstrip(".")
    return "epub" if extension in CONVERT_TO_EPUB else "pdf" if extension in CONVERT_TO_PDF else None


def needs_conversion(path):
    return becomes(file_extension(path)) is not None


def converted_path(source):
    source = Path(source)
    base = source.name.split(".", 1)[0]
    return source.parent / f"{base}.{becomes(file_extension(source))}"


def converter_path():
    configured = os.environ.get("SWARMHOLLER_EBOOK_CONVERT")
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
        return None
    found = shutil.which("ebook-convert")
    if found:
        return found
    candidates = [
        Path(r"C:\Program Files\Calibre2\ebook-convert.exe"),
        Path(r"C:\Program Files\Calibre\ebook-convert.exe"),
        Path(r"C:\Program Files (x86)\Calibre2\ebook-convert.exe"),
        Path("/Applications/calibre.app/Contents/MacOS/ebook-convert"),
        Path("/usr/bin/ebook-convert"),
        Path("/usr/local/bin/ebook-convert"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def validate_epub(path):
    path = Path(path)
    try:
        with ZipFile(path) as archive:
            broken = archive.testzip()
            if broken is not None:
                raise EbookConversionError(f"Converted EPUB has a corrupt member: {broken}")
            names = set(archive.namelist())
            if "mimetype" not in names or archive.read("mimetype").strip() != b"application/epub+zip":
                raise EbookConversionError("Converted file is not an EPUB")
            if "META-INF/container.xml" not in names:
                raise EbookConversionError("Converted EPUB has no container")
            if not any(name.lower().endswith(".opf") for name in names):
                raise EbookConversionError("Converted EPUB has no package document")
            documents = [
                info
                for info in archive.infolist()
                if info.filename.lower().endswith((".xhtml", ".html", ".htm"))
            ]
            if not documents or sum(info.file_size for info in documents) < 256:
                raise EbookConversionError("Converted EPUB contains no book text")
    except EbookConversionError:
        raise
    except (BadZipFile, OSError, KeyError, RuntimeError) as exc:
        raise EbookConversionError("Converted EPUB could not be read") from exc
    return path


def _log_tail(path, limit=500):
    try:
        text = Path(path).read_bytes()[-limit:].decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.replace("\r", "\n").splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def validate_pdf(path):
    path = Path(path)
    try:
        with path.open("rb") as stream:
            start = stream.read(8)
            stream.seek(max(0, path.stat().st_size - 2048))
            if not start.startswith(b"%PDF-") or b"%%EOF" not in stream.read():
                raise EbookConversionError("Converted file is not a PDF")
    except OSError as exc:
        raise EbookConversionError("Converted PDF could not be read") from exc
    return path


def validate(path):
    return validate_pdf(path) if Path(path).suffix.lower() == ".pdf" else validate_epub(path)


def _environment(config):
    environment = os.environ.copy()
    environment.update({"CALIBRE_CONFIG_DIRECTORY": str(config), "PYTHONIOENCODING": "utf-8"})
    return environment


def _python():
    executable = Path(sys.executable)
    console = executable.with_name("python.exe")
    return str(console if executable.name.lower() == "pythonw.exe" and console.is_file() else executable)


def _run(command, work, name, timeout, message):
    log_path = work / f"{name}.log"
    said = []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command, cwd=work, env=_environment(work / "config"), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=log, creationflags=flags,
        )

        def listen():
            for line in process.stdout:
                said.append(line)
                del said[:-40]

        listener = threading.Thread(target=listen, daemon=True)
        listener.start()
        deadline = time.monotonic() + max(1, int(timeout))
        try:
            while process.poll() is None:
                done = _share(said)
                job_progress.emit("converting", done, 100 if done else 0, message)
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(0.25)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            listener.join(5)
            process.stdout.close()
    return process.returncode, b"".join(said), log_path


def _share(said):
    for line in reversed(said[-1:]):
        if line.startswith(b'{"share"'):
            try:
                return max(1, int(100 * json.loads(line)["share"]))
            except (ValueError, KeyError, TypeError):
                return 0
    return 0


def _own(script, words, work, timeout, message):
    command = [_python(), "-I", "-B", str(ROOT / script), *map(str, words)]
    code, said, log = _run(command, work, Path(script).stem, timeout, message)
    try:
        answer = json.loads(said.splitlines()[-1]) if not code else {}
    except (ValueError, IndexError):
        answer = {}
    if "done" in answer or "unreadable" in answer:
        return answer
    raise EbookConversionError(f"Converted file could not be made: {_log_tail(log) or code}")


def _calibre(source, target, work, *, title, authors, timeout, message):
    extension = file_extension(source)
    executable = converter_path()
    if not executable:
        raise ConverterMissing(f"Calibre ebook-convert is required to convert {extension.upper()} to EPUB")
    command = [executable, str(source), str(target), *CLEAN]
    if title:
        command.extend(["--title", str(title)[:300]])
    if authors:
        command.extend(["--authors", str(authors)[:300]])
    code, said, log = _run(command, work, "converter", timeout, message)
    if code:
        detail = _log_tail(log) or said.decode("utf-8", "replace").strip()[-300:]
        if LOCKED.search(log.read_text("utf-8", "replace") + said.decode("utf-8", "replace")):
            raise EbookConversionError(f"Calibre could not convert this {extension.upper()} file: it is locked by its shop")
        raise EbookConversionError(f"Calibre could not convert this {extension.upper()} file" + (f": {detail}" if detail else ""))
    if not target.is_file():
        raise EbookConversionError("Calibre did not produce an EPUB")
    validate_epub(target)


def _to_epub(source, target, work, *, title, authors, timeout, message):
    if file_extension(source) in OUR_OWN:
        try:
            if "done" in _own("fb2_epub.py", (source, target), work, timeout, message):
                return
        except EbookConversionError:
            target.unlink(missing_ok=True)
        if file_extension(source) == "fb2.zip":
            source = _unzipped(source, work)
    rough = work / "rough.epub"
    _calibre(source, rough, work, title=title, authors=authors, timeout=timeout, message=message)
    try:
        _own("epub_finish.py", (rough, target), work, FINISH_SECONDS, message)
        validate_epub(target)
    except (EbookConversionError, subprocess.TimeoutExpired):
        target.unlink(missing_ok=True)
        os.replace(rough, target)


def _unzipped(source, work):
    with ZipFile(source) as archive:
        books = [entry for entry in archive.infolist() if entry.filename.lower().endswith(".fb2")]
        if not books:
            raise EbookConversionError("Calibre could not convert this FB2.ZIP file: it has no book")
        target = work / "book.fb2"
        with archive.open(max(books, key=lambda entry: entry.file_size)) as inner, target.open("wb") as out:
            shutil.copyfileobj(inner, out)
    return target


def page_renderer():
    folders = sorted(djvu_tools.home().parent.glob("ocr/*/pdfium"), key=lambda one: one.stat().st_mtime)
    return folders[-1] if folders else None


def _to_pdf(source, target, work, *, message):
    try:
        library = djvu_tools.install()
    except djvu_tools.Unavailable as exc:
        raise ConverterMissing(str(exc)) from exc
    answer = _own("babel/djvu_pages.py", (library, source, target, *filter(None, [page_renderer()])), work, DJVU_SECONDS, message)
    if "unreadable" in answer:
        raise EbookConversionError(f"Converted file could not be made: {answer['unreadable']}")


def convert(source, target, folder, *, title="", authors="", timeout=600):
    source, target = Path(source).resolve(), Path(target)
    extension = file_extension(source)
    if not source.is_file() or source.is_symlink():
        raise EbookConversionError("Source ebook is missing")
    form = becomes(extension)
    message = f"Converting {extension.upper()} to {form.upper()}"
    with tempfile.TemporaryDirectory(dir=folder, prefix=".swarmholler-epub-", ignore_cleanup_errors=True) as temporary:
        work = Path(temporary).resolve()
        (work / "config").mkdir()
        candidate = work / f"book.{form}"
        if form == "pdf":
            _to_pdf(source, candidate, work, message=message)
        else:
            _to_epub(source, candidate, work, title=title, authors=authors, timeout=timeout, message=message)
        validate(candidate)
        try:
            fsutil.publish(candidate, target)
        except FileExistsError:
            return validate(target)
    return target


def convert_for_reading(source, *, title="", authors="", timeout=180):
    source = Path(source).resolve()
    target = converted_path(source)
    if target.is_symlink():
        raise EbookConversionError("Converted destination is a symlink")
    if target.is_file():
        try:
            return validate(target)
        except EbookConversionError:
            target.unlink(missing_ok=True)
    convert(source, target, source.parent, title=title, authors=authors, timeout=timeout)
    job_progress.emit("finalizing", 0, 0, f"{target.suffix[1:].upper()} ready")
    return target
