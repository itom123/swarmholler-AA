from __future__ import annotations

import base64
import io
import json
import os
import time
import urllib.request
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from . import ledger

ROOT = Path(__file__).resolve().parent.parent
FAULTS = ("overlap", "giant", "tiny", "cut", "mixed", "none")
WIDEST, AT_ONCE, TRIES = 900, 6, 3
BOTH = "On this page the reader shows both on purpose: the old words stay, and the translation stands under each line of them. Old words between the new lines are right here."
PRICE_IN, PRICE_OUT, PEAK = 0.15e-6, 0.60e-6, 2
PEAK_HOURS = (1, 2, 3, 6, 7, 8, 9)
NO_PICTURE = {"broken": False, "harm": 0, "fault": "none", "where": "", "seen": "no picture"}


class Away(RuntimeError):
    pass


def settings() -> dict[str, str]:
    known = {name: value for name, value in os.environ.items() if name.startswith("BABEL_LLM_") and value}
    for path in (ROOT / "babel" / "secrets.env", ROOT / "babel" / "library.env"):
        for line in path.read_text("utf-8", "replace").splitlines() if path.is_file() else ():
            name, is_set, value = line.partition("=")
            if is_set and name.strip().startswith("BABEL_LLM_"):
                known.setdefault(name.strip(), value.strip().strip("'\""))
    return known


def smaller(picture: bytes) -> bytes:
    try:
        from PIL import Image
    except ImportError:
        return picture
    with Image.open(io.BytesIO(picture)) as image:
        shown = image.convert("RGB")
    shown.thumbnail((WIDEST, 4 * WIDEST), Image.Resampling.LANCZOS)
    held = io.BytesIO()
    shown.save(held, "JPEG", quality=80)
    return held.getvalue()


def packed(picture: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(smaller(picture.read_bytes())).decode()


def verdict_of(said: dict[str, Any]) -> dict[str, Any]:
    if type(said) is not dict or type(said.get("harm")) is not int:
        raise ValueError("bad eye answer")
    harm = min(3, max(0, int(said["harm"])))
    fault = said.get("fault") if said.get("fault") in FAULTS else "none"
    is_broken = harm >= 2
    return {
        "broken": is_broken, "harm": harm, "fault": ("mixed" if fault == "none" else fault) if is_broken else "none",
        "where": str(said.get("where") or "")[:200], "seen": str(said.get("seen") or "")[:200],
    }


def cost_of(usage: dict[str, Any]) -> float:
    at = ledger.now()
    dear = PEAK if at.weekday() < 5 and at.hour in PEAK_HOURS else 1
    return dear * (int(usage.get("prompt_tokens") or 0) * PRICE_IN + int(usage.get("completion_tokens") or 0) * PRICE_OUT)


def look(picture: Path, prompt: str | None = None, layout: str = "place") -> dict[str, Any]:
    known, began, cost, trouble = settings(), time.monotonic(), 0.0, "no address"
    body = {
        "model": known.get("BABEL_LLM_MODEL") or "deepseek-flash", "temperature": 0, "max_tokens": 500, "response_format": {"type": "json_object"}, "thinking": {"type": "disabled"},
        "messages": [{"role": "system", "content": prompt or ledger.text("eye")}, {"role": "user", "content": [*([{"type": "text", "text": BOTH}] if layout == "both" else []), {"type": "image_url", "image_url": {"url": packed(picture)}}]}],
    }
    for turn in range(TRIES if known.get("BABEL_LLM_BASE_URL") else 0):
        try:
            asked = urllib.request.Request(known["BABEL_LLM_BASE_URL"].rstrip("/") + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + known.get("BABEL_LLM_API_KEY", "")})
            with urllib.request.urlopen(asked, timeout=90) as answer:
                said = json.loads(answer.read())
            cost += cost_of(said.get("usage") or {})
            verdict = verdict_of(json.loads(said["choices"][0]["message"]["content"]))
            ledger.log("eye", cost=cost, seconds=time.monotonic() - began, broken=verdict["broken"])
            return verdict
        except (KeyError, IndexError, OSError, TypeError, ValueError) as error:
            trouble = type(error).__name__
            time.sleep(turn)
    ledger.log("eye", ok=False, cost=cost, seconds=time.monotonic() - began, trouble=trouble)
    raise Away(trouble)


def try_look(prompt: str | None, picture: Path, layout: str) -> dict[str, Any] | None:
    try:
        return look(picture, prompt, layout)
    except Away:
        return None
    except OSError:
        return dict(NO_PICTURE)


def look_all(pictures: Sequence[Path], layouts: Sequence[str], prompt: str | None = None) -> list[dict[str, Any] | None]:
    with ThreadPoolExecutor(AT_ONCE) as crew:
        return list(crew.map(partial(try_look, prompt), pictures, layouts))
