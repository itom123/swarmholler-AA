from __future__ import annotations

import base64
import contextlib
import ctypes
import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import NamedTuple

import httpx

import ocr_render
from imprint import imprint

ROOT = Path(__file__).resolve().parent
RENDERER = ROOT / "ocr_render.py"
PAGES = 8
BACK_PAGES = 3
PAGE_BREAK = "\n\f\n"
ENOUGH_CHARS = 20000
RENDER_SECONDS = 120
START_SECONDS = 60
STARTS = 3
PAGE_SECONDS = 90
PAGE_TOKENS = 3000
MOST_HALVINGS = 2
CONTEXT_TOKENS = 8192
FREE_GPU_MIB = 5300
FREE_DISK_BYTES = 8 * 1024 ** 3
BLOCK = "<|det|>"
_PLACE = re.compile(r"\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\](?=\s*<\|/det\|>)")
_HEADER = re.compile(r"<\|det\|>\s*(\w+)?[^<\n]*<\|/det\|>")
_TOKEN = re.compile(r"<[|｜][^<>]*[|｜]>")
_MARKUP = re.compile(r"</?(?:table|tr|td|th|thead|tbody|br|b|i|u|sup|sub|center)\b[^>]*>", re.I)
_INVENTED = re.compile(r"[^\n<]*关于使用部分(?:闲置|置闲)募集资金进行现金管理[^\n<]*")
_UNREADABLE = re.compile(r"\[(?:unreadable|no text[^\]]*)\]", re.I)


class Part(NamedTuple):
    name: str
    url: str
    sha256: str
    folder: str = ""
    wanted: str = ""


LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13710/"
MODEL = "https://huggingface.co/sabafallah/Unlimited-OCR-GGUF/resolve/af78953c7c3a754b23e3a4675c9a0eee32e8469f/"
PARTS = (
    Part("llama-b13710-bin-win-cuda-13.5-x64.zip", LLAMA + "llama-b13710-bin-win-cuda-13.5-x64.zip",
         "51e30389b85f3083927a469807a6956231b98caad567899dc2a7bc5ff87fc1c7", "engine", r"llama-server\.exe|[\w.-]+\.dll|LICENSE[\w.-]*"),
    Part("cudart-llama-bin-win-cuda-13.5-x64.zip", LLAMA + "cudart-llama-bin-win-cuda-13.5-x64.zip",
         "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba", "engine", r"[\w.-]+\.dll"),
    Part("pypdfium2-5.16.0-py3-none-win_amd64.whl",
         "https://files.pythonhosted.org/packages/9d/52/65bdecbc4f7114ec841e10d919226f2e159aee0437ca8f0453d3292389ab/pypdfium2-5.16.0-py3-none-win_amd64.whl",
         "20b6c37a2e88c2f8a446f4c64fa782fb55851202026bff743583be7ea7be47dc", "pdfium", r"pypdfium2[\w.-]*/.+"),
    Part("unlimited-ocr-Q4_K_M.gguf", MODEL + "unlimited-ocr-Q4_K_M.gguf", "9953a7b064f3bec4edb7b8934db7d27b854774471a60c350067f11c4e58189fe"),
    Part("mmproj-unlimited-ocr-bf16.gguf", MODEL + "mmproj-unlimited-ocr-bf16.gguf", "2bd6b27e24f76bce79099c21c4985bf3d69dc18accbf58ca055d4147ef6c3cd2"),
)
RELEASE = hashlib.sha256("".join(part.sha256 for part in PARTS).encode()).hexdigest()[:12]


class Unavailable(Exception):
    pass


def hidden() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def bare_environment() -> dict[str, str]:
    kept = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "TEMP", "TMP", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS")
    return {name: os.environ[name] for name in kept if name in os.environ}


def free_gpu_mib() -> int | None:
    try:
        answer = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20, creationflags=hidden())
        return int(answer.stdout.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def supported() -> bool:
    return os.environ.get("BABEL_OCR", "1") != "0" and sys.platform == "win32" and free_gpu_mib() is not None


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(part: Part, target: Path, beat=lambda: None) -> None:
    if target.is_file() and digest(target) == part.sha256:
        return
    arriving = target.with_name(target.name + ".part")
    with httpx.stream("GET", part.url, follow_redirects=True, timeout=httpx.Timeout(60, connect=20)) as answer:
        answer.raise_for_status()
        with arriving.open("wb") as out:
            for block in answer.iter_bytes(1024 * 1024):
                out.write(block)
                beat()
    if digest(arriving) != part.sha256:
        arriving.unlink()
        raise Unavailable(f"{part.name} does not match its checksum")
    os.replace(arriving, target)


def unpack(archive: Path, folder: Path, wanted: str) -> None:
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            if not entry.is_dir() and re.fullmatch(wanted, entry.filename):
                source.extract(entry, folder)


def install(home: Path, beat=lambda: None) -> Path:
    ready = home / RELEASE
    if ready.is_dir():
        return ready
    staging = home / f"{RELEASE}.incoming"
    try:
        staging.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(staging).free < FREE_DISK_BYTES:
            raise Unavailable("not enough free disk space")
        for part in PARTS:
            fetch(part, staging / part.name, beat)
        for part in PARTS:
            if part.folder:
                unpack(staging / part.name, staging / part.folder, part.wanted)
                beat()
        for part in PARTS:
            if part.folder:
                (staging / part.name).unlink()
        os.replace(staging, ready)
    except (OSError, httpx.HTTPError, zipfile.BadZipFile) as exc:
        raise Unavailable(f"installation stopped: {type(exc).__name__}") from exc
    return ready


class _BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", ctypes.c_uint32),
                ("least_memory", ctypes.c_size_t), ("most_memory", ctypes.c_size_t), ("processes", ctypes.c_uint32),
                ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32), ("scheduling", ctypes.c_uint32)]


class _Limits(ctypes.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


EXTENDED_LIMITS = 9
KILL_ON_CLOSE = 0x2000
ONE_PRIORITY = 0x20
JOB_MEMORY = 0x200
BELOW_NORMAL = 0x4000
MOST_MEMORY = 4 * 1024 ** 3


def end_with_this_process(child: subprocess.Popen, stay_low: bool = False) -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = kernel.CreateJobObjectW(None, None)
    limits = _Limits()
    limits.basic.flags = KILL_ON_CLOSE | (ONE_PRIORITY | JOB_MEMORY if stay_low else 0)
    limits.basic.priority = BELOW_NORMAL if stay_low else 0
    limits.job_memory = MOST_MEMORY if stay_low else 0
    if not (job and kernel.SetInformationJobObject(job, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, int(child._handle))):
        child.kill()
        raise OSError(ctypes.get_last_error(), "the engine could not be tied to the worker")
    return job


IO_PRIORITY, PAGE_PRIORITY = 33, 39
NORMAL_IO, NORMAL_PAGE = 2, 5


def give_normal_disk_access(child: subprocess.Popen) -> None:
    system = ctypes.WinDLL("ntdll")
    system.NtSetInformationProcess.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    for kind, level in ((IO_PRIORITY, NORMAL_IO), (PAGE_PRIORITY, NORMAL_PAGE)):
        value = ctypes.c_uint32(level)
        system.NtSetInformationProcess(int(child._handle), kind, ctypes.byref(value), ctypes.sizeof(value))


def close_job(job: int) -> None:
    kernel = ctypes.WinDLL("kernel32")
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle(job)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def plain_text(answer: str) -> str:
    text = _HEADER.sub("\n", answer).split(BLOCK)[0]
    text = _MARKUP.sub(" ", _TOKEN.sub(" ", _UNREADABLE.sub(" ", _INVENTED.sub(" ", text))))
    lines: list[str] = []
    for line in (re.sub(r"\s+", " ", raw).strip() for raw in text.splitlines()):
        if line and lines[-3:] != [line] * 3:
            lines.append(line)
    return "\n".join(lines)


def moved(answer: str, top: float, bottom: float) -> str:
    def place(found: re.Match) -> str:
        left, high, right, low = map(int, found.groups())
        return f"[{left}, {round(1000 * top + high * (bottom - top))}, {right}, {round(1000 * top + low * (bottom - top))}]"

    return _PLACE.sub(place, answer)


class Engine:
    def __init__(self, home: Path):
        self.home = home
        self.beat = lambda: None
        self.repaired = False
        self.process: subprocess.Popen | None = None
        self.job = 0
        self.client: httpx.Client | None = None
        self.marker = ""
        self.last_used = 0.0

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self) -> None:
        for _ in range(STARTS):
            if self.running or self.become_ready():
                return
        self.repair()
        raise Unavailable("the engine did not become ready")

    def repair(self) -> None:
        ready = self.home / RELEASE
        if self.repaired or not ready.is_dir():
            return
        self.repaired = True
        damaged = [part.name for part in PARTS if not part.folder and digest(ready / part.name) != part.sha256]
        self.beat()
        if damaged:
            print("the engine files are damaged and are downloaded again: " + ", ".join(damaged), flush=True)
            shutil.rmtree(ready)

    def interrupt(self) -> None:
        if process := self.process:
            process.kill()

    def become_ready(self) -> bool:
        self.stop()
        place = install(self.home, self.beat)
        free = free_gpu_mib()
        if free is None or free < FREE_GPU_MIB:
            raise Unavailable("the graphics card is in use")
        port, key = free_port(), secrets.token_urlsafe(24)
        command = [str(place / "engine" / "llama-server.exe"), "-m", str(place / "unlimited-ocr-Q4_K_M.gguf"),
                   "--mmproj", str(place / "mmproj-unlimited-ocr-bf16.gguf"), "--host", "127.0.0.1", "--port", str(port),
                   "-ngl", "99", "-c", str(CONTEXT_TOKENS), "-np", "1", "-t", "2", "--no-warmup", "--no-ui", "--special"]
        started = time.monotonic()
        try:
            with (self.home / "engine.log").open("wb") as log:
                self.process = subprocess.Popen(command, cwd=place, env={**bare_environment(), "LLAMA_API_KEY": key}, stdin=subprocess.DEVNULL,
                                                stdout=log, stderr=log, creationflags=hidden())
            self.job = end_with_this_process(self.process)
            give_normal_disk_access(self.process)
        except OSError as exc:
            self.stop()
            raise Unavailable(f"the engine did not start: {type(exc).__name__}") from exc
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {key}"}, timeout=PAGE_SECONDS, trust_env=False)
        deadline = time.monotonic() + START_SECONDS
        while self.running and time.monotonic() < deadline:
            self.beat()
            try:
                answer = self.client.get("/props", timeout=5)
                if answer.status_code == 200:
                    self.marker = answer.json()["media_marker"]
                    return True
            except httpx.TransportError:
                pass
            time.sleep(1)
        exit_code = self.process.poll()
        self.stop()
        with contextlib.suppress(OSError):
            shutil.copyfile(self.home / "engine.log", self.home / "engine-failed.log")
        print(f"the engine was not ready after {time.monotonic() - started:.0f}s: exit {exit_code}, {free_gpu_mib()} MiB free", flush=True)
        return False

    def stop(self) -> None:
        if self.client:
            self.client.close()
            self.client = None
        if self.job:
            close_job(self.job)
            self.job = 0
        if self.process:
            self.process.kill()
            self.process.wait(timeout=20)
            self.process = None

    def read_page(self, image: bytes) -> str:
        return plain_text(self.answer(image)[0])

    def answer(self, image: bytes, tokens: int = PAGE_TOKENS) -> tuple[str, bool]:
        body = {
            "prompt": {"prompt_string": f"{self.marker}document parsing.{BLOCK}", "multimodal_data": [base64.b64encode(image).decode("ascii")]},
            "temperature": 0, "n_predict": tokens, "cache_prompt": False,
            "dry_multiplier": 0.8, "dry_base": 1.75, "dry_allowed_length": 35, "dry_penalty_last_n": 128,
        }
        self.beat()
        answer = self.client.post("/completion", json=body)
        self.beat()
        answer.raise_for_status()
        said = answer.json()
        return BLOCK + said["content"], said.get("stop_type") != "limit"

    def whole_answer(self, image: bytes, halvings: int = 0) -> str:
        said, is_whole = self.answer(image, PAGE_TOKENS // (halvings + 1))
        if is_whole or halvings == MOST_HALVINGS:
            return said
        upper, lower, share = ocr_render.halves(image)
        return moved(self.whole_answer(upper, halvings + 1), 0, share) + "\n" + moved(self.whole_answer(lower, halvings + 1), share, 1)

    def render(self, path: Path, folder: str, chosen: list[int] | None = None) -> None:
        exe = Path(sys.executable)
        console = exe.with_name("python.exe")
        subprocess.run([str(console if console.is_file() else exe), "-I", str(RENDERER), str(self.home / RELEASE / "pdfium"), str(path), folder, str(PAGES), str(BACK_PAGES), *([",".join(map(str, chosen))] if chosen else [])],
                       env=bare_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       timeout=RENDER_SECONDS, check=True, creationflags=hidden())

    def answers(self, path: Path, chosen: list[int]):
        self.start()
        with tempfile.TemporaryDirectory(prefix="babel-ocr-") as folder:
            self.render(path, folder, chosen)
            for number in chosen:
                image = Path(folder) / f"page-{number + 1:06d}.png"
                yield number, self.whole_answer(image.read_bytes()) if image.is_file() else ""
                self.last_used = time.monotonic()

    def read(self, path: Path) -> str:
        self.start()
        with tempfile.TemporaryDirectory(prefix="babel-ocr-") as folder:
            self.render(path, folder)
            pages: list[str] = []
            for image in sorted(Path(folder).glob("page-*.png")):
                at_back = int(image.stem.removeprefix("page-")) > PAGES
                if at_back and imprint(pages) or not at_back and sum(map(len, pages)) >= ENOUGH_CHARS:
                    continue
                pages.append(self.read_page(image.read_bytes()))
        self.last_used = time.monotonic()
        return PAGE_BREAK.join(page for page in pages if page)
