from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from . import claude, ledger
from .eye import BOTH, FAULTS

BUDGET, MINUTES = 0.50, 5


def confirm(picture: Path, layout: str, case: str = "") -> dict[str, Any]:
    system = Path(__file__).with_name("judge.md").read_text("utf-8")
    with tempfile.TemporaryDirectory(prefix="judge-", ignore_cleanup_errors=True) as name:
        shutil.copyfile(picture, Path(name) / "page.jpg")
        try:
            answer = claude.ask("Open page.jpg in this folder and judge it." + (f" {BOTH}" if layout == "both" else ""), Path(name), BUDGET, MINUTES, system=system)
        except claude.Away as trouble:
            ledger.log("judge", case, ok=False, trouble=str(trouble))
            raise
    try:
        said = claude.told(answer.text)
        if not answer.is_whole or type(said.get("broken")) is not bool:
            raise ValueError
        is_broken = said["broken"]
    except (KeyError, ValueError) as trouble:
        ledger.log("judge", case, ok=False, cost=answer.cost, seconds=answer.seconds, trouble="no verdict")
        raise claude.Away("the judge gave no verdict") from trouble
    fault = said.get("fault") if said.get("fault") in FAULTS else "none"
    ledger.log("judge", case, cost=answer.cost, seconds=answer.seconds, broken=is_broken)
    return {"broken": is_broken, "fault": ("mixed" if fault == "none" else fault) if is_broken else "none", "why": str(said.get("why") or "")[:600]}
