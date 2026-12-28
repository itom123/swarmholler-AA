from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import server

SHOWN = 4


def tell(heading: str, titles: list[str], advice: str) -> None:
    home = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "SwarmhollerAutoSync" / "notices"
    shown = "\n".join(f"“{title[:70]}”" for title in titles[:SHOWN]) + (f"\nand {len(titles) - SHOWN} more" if len(titles) > SHOWN else "")
    home.mkdir(parents=True, exist_ok=True)
    target = home / f"{hashlib.sha256(f'{time.time()}{shown}'.encode()).hexdigest()[:16]}.json"
    part = target.with_suffix(".new")
    part.write_text(json.dumps({"text": f"{heading}\n{shown}\n{advice}", "createdUTC": server.now_iso()}, ensure_ascii=False), encoding="utf-8")
    os.replace(part, target)
