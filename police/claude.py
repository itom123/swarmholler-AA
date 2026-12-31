from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

MODEL = "claude-opus-5-6"
FOREIGN = ("CLAUDE", "ANTHROPIC", "NOTION", "SUB2API", "TELEGRAM", "BABEL_", "GH_", "GITHUB_")
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


class Away(RuntimeError):
    pass


class Late(Away):
    pass


@dataclass(frozen=True)
class Answer:
    text: str
    cost: float
    seconds: float
    is_whole: bool


def environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(FOREIGN) and not any(word in name.upper() for word in ("KEY", "SECRET", "TOKEN", "PASSWORD"))} | {"MCP_TOOL_TIMEOUT": "600000"}


def readable(folder: Path) -> str:
    whole = folder.resolve().as_posix()
    return f"Read(//{whole[0].lower()}{whole[2:]}/**)" if whole[1:2] == ":" else f"Read(/{whole}/**)"


def ask(prompt: str, folder: Path, budget: float, minutes: float, *, tools: Sequence[str] = ("Read",), system: str = "", beside: Path | None = None, workbench: Path | None = None, bench_tools: Sequence[str] = ()) -> Answer:
    settings = {"permissions": {"allow": [readable(beside or folder)], "deny": ["Read(.git/**)", "Edit(.git/**)", "Write(.git/**)"]}}
    command = [
        shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude.exe"), "-p", "--model", MODEL, "--max-budget-usd", f"{budget:.2f}", "--output-format", "json",
        "--setting-sources", "project", "--settings", json.dumps(settings), "--strict-mcp-config", "--tools", ",".join(tools), "--no-session-persistence",
    ]
    command += ["--permission-mode", "acceptEdits"] if "Edit" in tools else []
    command += ["--system-prompt", system] if system else []
    command += ["--add-dir", str(beside)] if beside else []
    command += ["--mcp-config", str(workbench), "--allowedTools", *bench_tools] if workbench else []
    began = time.monotonic()
    try:
        done = subprocess.run(command, cwd=folder, env=environment(), input=prompt.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=minutes * 60, check=False, **HIDDEN)
    except subprocess.TimeoutExpired as trouble:
        raise Late("claude did not finish in time") from trouble
    except OSError as trouble:
        raise Away(f"claude: {type(trouble).__name__}") from trouble
    try:
        said = json.loads(done.stdout.decode("utf-8", "replace"))
        last = said[-1] if isinstance(said, list) else said
        cost = float(last.get("total_cost_usd") or 0)
    except (AttributeError, IndexError, TypeError, ValueError) as trouble:
        raise Away("claude did not answer") from trouble
    is_whole = last.get("subtype") == "success" and not last.get("is_error")
    if not is_whole and last.get("subtype") not in ("error_max_budget_usd", "error_max_turns"):
        raise Away(f"claude stopped: {last.get('subtype')}")
    return Answer(str(last.get("result") or ""), cost, time.monotonic() - began, is_whole)


def told(text: str) -> dict:
    found = json.loads(text[text.index("{"):text.rindex("}") + 1])
    if not isinstance(found, dict):
        raise ValueError("no answer in the text")
    return found
