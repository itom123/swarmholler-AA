from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASES = ROOT.parent / "swarmholler-release"
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def live_commit() -> str:
    try:
        return str(json.loads((RELEASES / "pin.json").read_text("utf-8"))["commit"])
    except (KeyError, OSError, TypeError, ValueError):
        return ""


def live_tree() -> Path:
    commit = live_commit()
    root = (RELEASES / "releases").resolve()
    folder = (root / commit).resolve()
    return folder if commit and folder != root and folder.is_relative_to(root) and folder.is_dir() else ROOT


def is_live(commit: str) -> bool:
    live = live_commit()
    if not commit or not live:
        return False
    done = subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", commit, live], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=60, **HIDDEN)
    return done.returncode == 0


def reader_of(tree: Path) -> str:
    known = hashlib.sha256()
    for file in sorted((tree / "babel" / "reader").glob("*.js")):
        known.update(file.name.encode() + b"\0" + file.read_bytes().replace(b"\r\n", b"\n"))
    return known.hexdigest()[:12]
