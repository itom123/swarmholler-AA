"""Windowless Task Scheduler entry point for Swarmholler."""

from pathlib import Path
import os
import runpy
import sys
import traceback


root = Path(__file__).resolve().parent
log_path = root / "logs" / "headless-wrapper.log"
try:
    log_path.parent.mkdir(exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(f"start cwd={Path.cwd()} exe={sys.executable} root={root}\n")
    # pythonw launched by Task Scheduler in a non-interactive session has no
    # console handles, so sys.stdout/sys.stderr are None instead of file objects.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    sys.path.insert(0, str(root))
    runpy.run_path(str(root / "swarmholler"), run_name="__main__")
except SystemExit:
    raise
except BaseException:
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(traceback.format_exc())
    raise
