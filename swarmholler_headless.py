from pathlib import Path
import os
import runpy
import sys
import traceback


root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))

from data_home import data_root  # noqa: E402

log_path = data_root() / "logs" / "headless-wrapper.log"
try:
    log_path.parent.mkdir(exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(f"start cwd={Path.cwd()} exe={sys.executable} root={root}\n")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    runpy.run_path(str(root / "swarmholler"), run_name="__main__")
except SystemExit:
    raise
except BaseException:
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(traceback.format_exc())
    raise
