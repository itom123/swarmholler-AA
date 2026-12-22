import os
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parent
VARIABLE = "SWARMHOLLER_DATA_ROOT"
RELEASE_MARKER = "RELEASE.json"


def data_root() -> Path:
    configured = os.environ.get(VARIABLE, "").strip()
    if configured:
        return Path(configured).resolve()
    if (CODE_ROOT / RELEASE_MARKER).exists():
        raise RuntimeError("This is a release copy without data. Start it through launch_service.py.")
    return CODE_ROOT
