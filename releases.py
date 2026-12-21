"""Resolve deterministic source IDs and native paths against a pinned inventory."""

import re
from functools import lru_cache
from pathlib import Path

import archive_map

ROOT = Path(__file__).resolve().parent
INVENTORY = ROOT / "aa-index/torrents.json"


@lru_cache(maxsize=1)
def _inventory(path, mtime):
    return archive_map.inventory(path)


def inventory():
    return (
        _inventory(INVENTORY, INVENTORY.stat().st_mtime_ns)
        if INVENTORY.is_file()
        else {}
    )


def ref(name):
    entry = inventory().get(name)
    if entry is None:
        return None
    btih, name, group, url = entry
    return dict(btih=btih, name=name, url=url, group_name=group)


def libgen_release(hit):
    match = re.fullmatch(r"libgenrs:(fiction|nonfiction):(\d+)", str(hit["source_id"]))
    if not match:
        return None
    start = int(match[2]) // 1000 * 1000
    name = f"f_{start}.torrent" if match[1] == "fiction" else f"r_{start:03d}.torrent"
    group = "libgen_rs_fic" if match[1] == "fiction" else "libgen_rs_non_fic"
    release = ref((group, name))
    if not release:
        return None
    return dict(hit, **release, match_hash=True)


def native_releases(hit):
    import archive_map
    import byteoffset_index

    length = int(hit.get("filesize") or 0)
    if length > 0:
        located = byteoffset_index.locate(hit["md5"])
        if located:
            meta = archive_map.release_meta(located["btih"]) or {}
            release = ref(located["btih"] + ".torrent") or {}
            yield dict(
                hit,
                btih=located["btih"],
                name=meta.get("display_name") or (located["btih"] + ".torrent"),
                url=release.get("url", ""),
                group_name=meta.get("group_name") or release.get("group_name") or "",
                source_id=f"native:{hit['md5']}:byteoffset",
                index=located["index"],
                size=length,
                byte_start=located["offset"],
                byteoffset=True,
                seeders=int(meta.get("seeders") or 0),
            )
            return
    for i, record in enumerate(hit.get("torrent_paths", [])):
        path = record.get("torrent_path")
        name = Path(path).name if isinstance(path, str) else ""
        if record.get("file_level2"):
            continue
        filename = record.get("file_level1")
        source_id = f"native:{hit['md5']}:{i}"
        if isinstance(filename, str) and filename:
            import aacid_index

            indexed = aacid_index.lookup(Path(filename).name)
            if indexed:
                yield dict(
                    hit,
                    btih=indexed["btih"],
                    name=indexed["torrent_name"],
                    group_name=indexed["group_name"],
                    source_id=source_id,
                    native_file=filename,
                    index=indexed["idx"],
                    size=indexed["size"],
                    archive_index=True,
                    seeders=indexed["seeders"],
                )
                continue
        release = ref(path) or ref(name)
        if not release:
            continue
        if isinstance(filename, str) and filename:
            yield dict(hit, **release, source_id=source_id, native_file=filename)
        elif release["group_name"].startswith(("libgen_li_", "libgen_rs_")):
            # AA often names only a release. Resolve nothing until a unique
            # filename in the verified manifest matches the record MD5.
            yield dict(hit, **release, source_id=source_id, match_hash=True)


def cached_manifest(hit, peers=False):
    from gather_manifests import CACHE, fetch
    from manifests import retrieve

    name = hit["name"]
    btih = hit["btih"]
    target = CACHE / (btih + ".torrent")
    if target.is_file():
        return target
    path = INVENTORY.parent / Path(name).name
    if path.is_file():
        try:
            for _ in archive_map.entries(path, btih):
                pass
        except (OSError, ValueError):
            pass
        else:
            return path
    release = ref(btih + ".torrent")
    if not peers and release and release["btih"] == btih:
        CACHE.mkdir(exist_ok=True)
        import sg_tunnel

        if sg_tunnel.enabled():
            import net

            net.fetch_manifest_tunnel(release["url"], target, btih)
        else:
            fetch(release, target, "20261210000000")
        return target
    return retrieve(btih, CACHE, name, peers)
