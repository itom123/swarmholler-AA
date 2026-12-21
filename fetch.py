import concurrent.futures
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import fsutil

meta = json.loads(Path("source.json").read_text())
files = [f for f in meta["siblings"] if f["rfilename"].endswith(".parquet")]


def fetch(f):
    name = f["rfilename"]
    path = Path(name)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".part")
    if not path.exists():
        if shutil.disk_usage(".").free < 6 * 1024**3:
            raise RuntimeError("Low disk space")
        url = f"https://huggingface.co/datasets/P1ayer-1/annas-archive-index/resolve/{meta['sha']}/{name}"
        subprocess.run(
            [
                "curl",
                "-q",
                "-fsSL",
                "--retry",
                "3",
                "-C",
                "-",
                "--speed-limit",
                "1024",
                "--speed-time",
                "60",
                "--connect-timeout",
                "30",
                "-o",
                str(tmp),
                url,
            ],
            check=True,
        )
    source = path if path.exists() else tmp
    with source.open("rb") as stream:
        mismatch = hashlib.file_digest(stream, "sha256").hexdigest() != f["lfs"]["sha256"]
    if mismatch:
        if source == tmp:
            tmp.unlink(missing_ok=True)
        raise ValueError(name)
    if not path.exists():
        fsutil.fsync_path(tmp)
        fsutil.replace_with_retry(tmp, path)
    print("verified", name, flush=True)


if __name__ == "__main__":
    pg = Path("gutenberg.csv.gz")
    if not pg.exists():
        subprocess.run(
            [
                "curl",
                "-q",
                "-fsSL",
                "--retry",
                "3",
                "-C",
                "-",
                "--speed-limit",
                "1024",
                "--speed-time",
                "60",
                "--connect-timeout",
                "30",
                "-o",
                "gutenberg.part",
                "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz",
            ],
            check=True,
        )
        fsutil.fsync_path("gutenberg.part")
        fsutil.replace_with_retry("gutenberg.part", pg)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, files))
