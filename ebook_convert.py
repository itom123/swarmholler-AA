"""Convert legacy e-reader formats into an iPhone-friendly EPUB on this PC."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import fsutil
import job_progress

# Formats that Apple Books / iPhone Files do not open as a book. The original
# verified file stays in downloads; this derived EPUB is what devices receive.
CONVERT_TO_EPUB = {"lit", "mobi", "azw", "azw3", "fb2", "fb2.zip"}


class EbookConversionError(ValueError):
    pass


def file_extension(path):
    name = Path(path).name.lower()
    for extension in ("fb2.zip", "lit", "mobi", "azw3", "azw", "fb2"):
        if name.endswith("." + extension):
            return extension
    return Path(path).suffix.lower().lstrip(".")


def needs_epub(path):
    return file_extension(path) in CONVERT_TO_EPUB


def converted_path(source):
    source = Path(source)
    base = source.name.split(".", 1)[0]
    return source.parent / (base + ".epub")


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
    """Raise unless path is a readable EPUB with actual book content."""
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


def convert_to_epub(source, *, title="", authors="", timeout=180):
    """Convert source to <id>.epub beside it and return the validated result."""
    source = Path(source).resolve()
    if not source.is_file() or source.is_symlink():
        raise EbookConversionError("Source ebook is missing")
    extension = file_extension(source)
    target = converted_path(source)
    if target.is_symlink():
        raise EbookConversionError("Converted EPUB destination is a symlink")
    if target.is_file():
        try:
            return validate_epub(target)
        except EbookConversionError:
            target.unlink(missing_ok=True)

    executable = converter_path()
    if not executable:
        raise EbookConversionError(
            f"Calibre ebook-convert is required to convert {extension.upper()} to EPUB"
        )
    source.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=source.parent, prefix=".swarmholler-epub-", ignore_cleanup_errors=True
    ) as temporary:
        work = Path(temporary).resolve()
        config = work / "config"
        config.mkdir()
        candidate = work / target.name
        command = [executable, str(source), str(candidate)]
        if title:
            command.extend(["--title", str(title)[:300]])
        if authors:
            command.extend(["--authors", str(authors)[:300]])
        environment = os.environ.copy()
        environment["CALIBRE_CONFIG_DIRECTORY"] = str(config)
        log_path = work / "converter.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
            )
            deadline = time.monotonic() + max(1, int(timeout))
            try:
                while process.poll() is None:
                    job_progress.emit(
                        "converting",
                        0,
                        0,
                        f"Converting {extension.upper()} to EPUB for iPhone/iPad",
                    )
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(command, timeout)
                    time.sleep(0.25)
                if process.returncode:
                    detail = _log_tail(log_path)
                    raise EbookConversionError(
                        f"Calibre could not convert this {extension.upper()} file"
                        + (f": {detail}" if detail else "")
                    )
            except BaseException:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                raise

        if not candidate.is_file():
            raise EbookConversionError("Calibre did not produce an EPUB")
        validate_epub(candidate)
        try:
            fsutil.publish(candidate, target)
        except FileExistsError:
            return validate_epub(target)
        job_progress.emit("finalizing", 0, 0, "EPUB ready for iPhone/iPad")
    return target
