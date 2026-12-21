"""Warm the manifest cache for the SciMag / Sci-Hub release that holds one DOI.

    python tools/prefetch_scihub.py 10.1136/bmj.b5066
    python tools/prefetch_scihub.py --smallest 50      # test batch: smallest manifests first

SciMag pulls are resolved by scimag_fetch._manifest, which only looks in the
cache and then asks Wayback once. This does that ask ahead of time for the
release(s) behind a DOI, using the same verified fetch(), so a later
`swarmholler --scimag DOI` or the browser's Save button finds it instantly.
"""

import argparse
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scimag  # noqa: E402
import scimag_fetch  # noqa: E402
from gather_manifests import CACHE, fetch  # noqa: E402
from releases import ref  # noqa: E402


def fetch_release(name):
    record = ref(name)
    if not record or record["group_name"] != "scihub":
        raise ValueError(f"No unique matching scimag release for {name}")
    target = CACHE / (record["btih"] + ".torrent")
    if target.is_file():
        return target, 0.0
    CACHE.mkdir(exist_ok=True)
    started = time.monotonic()
    fetch({"url": record["url"]}, target, "20261210000000")
    return target, time.monotonic() - started


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("two_dois", nargs="*", metavar="DOI")
    parser.add_argument("--smallest", type=int, help="fetch this many smallest uncached scihub manifests instead")
    parser.add_argument("--interval", type=float, default=4.0)
    args = parser.parse_args()
    if args.smallest:
        import json

        rows = json.loads((ROOT / "aa-index/torrents.json").read_bytes())
        todo = sorted(
            (r for r in rows if r["group_name"] == "scihub" and not (CACHE / (r["btih"] + ".torrent")).is_file()),
            key=lambda r: int(r["torrent_size"]),
        )[: args.smallest]
        done = skipped = 0
        for i, r in enumerate(todo):
            if i:
                time.sleep(args.interval)
            try:
                _, seconds = fetch_release(r["display_name"])
                done += 1
                print(f"{done}/{len(todo)} {r['display_name']} {int(r['torrent_size']) / 1024:.0f} KiB in {seconds:.1f}s", flush=True)
            except HTTPError as exc:
                skipped += 1
                print(f"{r['display_name']} HTTP {exc.code}", flush=True)
                exc.close()
                if exc.code in (403, 429, 503):
                    print("Server asked to slow down; stopping.", flush=True)
                    return
            except (OSError, URLError, ValueError, TimeoutError) as exc:
                skipped += 1
                print(f"{r['display_name']} failed: {exc!r}", flush=True)
                if isinstance(exc, TimeoutError) or isinstance(exc, URLError):
                    print("Network trouble; stopping.", flush=True)
                    return
        print(f"Finished: {done} fetched, {skipped} skipped", flush=True)
        return
    if not args.two_dois:
        parser.error("give a DOI or --smallest N")
    for doi in args.two_dois:
        hits = [h for h in scimag.lookup(doi) if len(h["md5"]) == 32 and h["md5"] != "0" * 32]
        if not hits:
            print(doi, "no SciMag record")
            continue
        names = sorted({h["name"] for h in hits})
        for name in names:
            try:
                target, seconds = fetch_release(name)
                print(f"{doi} -> {name} cached as {target.name} in {seconds:.1f}s", flush=True)
            except HTTPError as exc:
                print(f"{doi} -> {name} HTTP {exc.code}", flush=True)
                exc.close()
            except (OSError, URLError, ValueError, TimeoutError) as exc:
                print(f"{doi} -> {name} failed: {exc!r}", flush=True)


if __name__ == "__main__":
    main()
