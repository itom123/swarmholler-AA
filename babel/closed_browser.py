from __future__ import annotations

import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

START_SECONDS = 20
STARTS = 3
ANSWER_SECONDS = 60
END_SECONDS = 10
PIPE_BYTES = 1024 * 1024
LARGEST_ANSWER = 70 * 1024 ** 2
HANDS = 6
FLAGS = (
    "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-gpu",
    "--disable-sync", "--disable-default-apps", "--disable-component-update", "--disable-background-networking", "--disable-domain-reliability",
    "--disable-client-side-phishing-detection", "--metrics-recording-only", "--no-pings", "--mute-audio", "--hide-scrollbars",
    "--host-resolver-rules=MAP * ~NOTFOUND",
)
SETTINGS = {"webrtc": {"ip_handling_policy": "disable_non_proxied_udp"}}
NO_CALLS = "for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection']) delete globalThis[name]"
WINDOWS_PLACES = ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
WINDOWS_PROGRAMS = (r"Google\Chrome\Application\chrome.exe", r"Chromium\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe")
PROGRAMS = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
MAC_PROGRAM = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class Trouble(Exception):
    pass


class NoBrowser(Trouble):
    pass


class Answer(NamedTuple):
    kind: str
    data: bytes
    rules: str = "default-src 'none'"


def program() -> str | None:
    chosen = os.environ.get("BABEL_CHROME")
    if chosen:
        return chosen if Path(chosen).is_file() else None
    for name in WINDOWS_PROGRAMS if sys.platform == "win32" else ():
        for place in WINDOWS_PLACES:
            path = Path(os.environ.get(place, "?"), name)
            if path.is_file():
                return str(path)
    if Path(MAC_PROGRAM).is_file():
        return MAC_PROGRAM
    return next((found for name in PROGRAMS if (found := shutil.which(name))), None)


class Tab:
    def __init__(self, browser: Browser, session: str, answer: Callable[[str], Answer | None]):
        self.browser = browser
        self.session = session
        self.answer = answer
        self.loaded = threading.Event()
        self.asked = 0

    def ask(self, method: str, seconds: float = ANSWER_SECONDS, **params) -> dict:
        return self.browser.ask(method, params, self.session, seconds)

    def hear(self, method: str, params: dict) -> None:
        if method == "Page.loadEventFired":
            self.loaded.set()
        elif method == "Fetch.requestPaused":
            self.asked += 1
            self.browser.hands.submit(self.serve, params)
        elif method == "Inspector.targetCrashed":
            self.browser.fail(Trouble("a page has crashed"))

    def serve(self, params: dict) -> None:
        try:
            answer = self.answer(params["request"]["url"])
            if answer is None or len(answer.data) > LARGEST_ANSWER:
                self.ask("Fetch.failRequest", requestId=params["requestId"], errorReason="BlockedByClient")
                return
            headers = {"Content-Type": answer.kind, "Content-Security-Policy": answer.rules, "X-Content-Type-Options": "nosniff"}
            self.ask(
                "Fetch.fulfillRequest", requestId=params["requestId"], responseCode=200, body=base64.b64encode(answer.data).decode("ascii"),
                responseHeaders=[{"name": name, "value": value} for name, value in headers.items()])
        except Trouble:
            pass
        except Exception as problem:
            self.browser.fail(Trouble(f"{type(problem).__name__}: {problem}"))
        finally:
            self.asked -= 1

    def visit(self, address: str, seconds: float) -> bool:
        self.loaded.clear()
        self.ask("Page.navigate", url=address)
        return self.loaded.wait(seconds)

    def run(self, source: str, *values, seconds: float = ANSWER_SECONDS):
        call = f"({source})({','.join(json.dumps(value) for value in values)})"
        said = self.ask("Runtime.evaluate", seconds, expression=call, returnByValue=True, awaitPromise=True)
        if said.get("exceptionDetails"):
            details = said["exceptionDetails"]
            raise Trouble((details.get("exception") or {}).get("description") or details.get("text") or "the page failed")
        return said["result"].get("value")


class Browser:
    def __init__(self, path: str):
        self.path = path
        self.process: subprocess.Popen | None = None
        self.waiting: dict[int, Future] = {}
        self.tabs: dict[str, Tab] = {}
        self.count = 0
        self.guard = threading.Lock()
        self.pen = threading.Lock()
        self.hands = ThreadPoolExecutor(HANDS, thread_name_prefix="answer")
        self.trouble: BaseException | None = None

    def __enter__(self) -> Browser:
        for attempt in range(1, STARTS + 1):
            try:
                self.start()
                self.ask("Browser.getVersion", {}, None, START_SECONDS)
                return self
            except (Trouble, OSError) as problem:
                self.stop(0)
                if attempt == STARTS:
                    raise NoBrowser("the browser did not start") from problem
        raise AssertionError

    def __exit__(self, *_) -> None:
        patience = 0
        with contextlib.suppress(Trouble):
            self.ask("Browser.close", {}, None, END_SECONDS)
            patience = END_SECONDS
        self.stop(patience)
        self.hands.shutdown(wait=False, cancel_futures=True)

    def start(self) -> None:
        self.trouble = None
        self.profile = Path(tempfile.mkdtemp(prefix="closed-browser-"))
        (self.profile / "Default").mkdir()
        (self.profile / "Default/Preferences").write_text(json.dumps(SETTINGS), encoding="utf-8")
        their_in, self.out = os.pipe()
        self.back, their_out = os.pipe()
        command = [self.path, *FLAGS, f"--user-data-dir={self.profile}"]
        how: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            import msvcrt

            handles = [msvcrt.get_osfhandle(end) for end in (their_in, their_out)]
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            command.append(f"--remote-debugging-io-pipes={handles[0]},{handles[1]}")
            how |= {"startupinfo": subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles})}
        else:
            how |= {"pass_fds": (3, 4), "preexec_fn": lambda: (os.dup2(their_in, 3), os.dup2(their_out, 4))}
        try:
            self.process = subprocess.Popen([*command, "about:blank"], **how)
        finally:
            os.close(their_in)
            os.close(their_out)
        threading.Thread(target=self.listen, args=(self.back,), name="browser", daemon=True).start()

    def stop(self, patience: float) -> None:
        self.fail(Trouble("the browser has ended"))
        if self.process:
            try:
                self.process.wait(patience)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(END_SECONDS)
            self.process = None
        for end in (self.out, self.back):
            with contextlib.suppress(OSError):
                os.close(end)
        shutil.rmtree(self.profile, ignore_errors=True)

    def fail(self, problem: BaseException) -> None:
        with self.guard:
            self.trouble = self.trouble or problem
            waiting, self.waiting = list(self.waiting.values()), {}
        for future in waiting:
            if not future.done():
                future.set_exception(Trouble(str(problem)))

    def listen(self, back: int) -> None:
        rest = bytearray()
        with contextlib.suppress(OSError):
            while part := os.read(back, PIPE_BYTES):
                start = len(rest)
                rest += part
                while (end := rest.find(b"\0", start)) >= 0:
                    self.take(json.loads(bytes(rest[:end])))
                    del rest[:end + 1]
                    start = 0
        self.fail(Trouble("the browser has ended"))

    def take(self, said: dict) -> None:
        if "id" not in said:
            tab = self.tabs.get(said.get("sessionId", ""))
            if tab:
                tab.hear(said["method"], said.get("params") or {})
            return
        with self.guard:
            future = self.waiting.pop(said["id"], None)
        if future is None or future.done():
            return
        if "error" in said:
            future.set_exception(Trouble(said["error"].get("message") or "the browser refused"))
        else:
            future.set_result(said.get("result") or {})

    def ask(self, method: str, params: dict, session: str | None, seconds: float) -> dict:
        future: Future = Future()
        with self.guard:
            if self.trouble:
                raise Trouble(str(self.trouble))
            self.count += 1
            number = self.count
            self.waiting[number] = future
        message = {"id": number, "method": method, "params": params, **({"sessionId": session} if session else {})}
        data = memoryview(json.dumps(message).encode("utf-8") + b"\0")
        try:
            with self.pen:
                while data:
                    data = data[os.write(self.out, data[:PIPE_BYTES]):]
            return future.result(seconds)
        except TimeoutError:
            raise Trouble(f"{method} took longer than {seconds:.0f} s") from None
        except OSError as problem:
            raise Trouble("the browser has ended") from problem
        finally:
            with self.guard:
                self.waiting.pop(number, None)

    def tab(self, answer: Callable[[str], Answer | None], scripts: bool = False) -> Tab:
        target = self.ask("Target.createTarget", {"url": "about:blank"}, None, ANSWER_SECONDS)["targetId"]
        session = self.ask("Target.attachToTarget", {"targetId": target, "flatten": True}, None, ANSWER_SECONDS)["sessionId"]
        tab = Tab(self, session, answer)
        self.tabs[session] = tab
        tab.ask("Page.enable")
        tab.ask("Fetch.enable", patterns=[{"urlPattern": "*"}])
        if scripts:
            tab.ask("Page.addScriptToEvaluateOnNewDocument", source=NO_CALLS)
        else:
            tab.ask("Emulation.setScriptExecutionDisabled", value=True)
        return tab
