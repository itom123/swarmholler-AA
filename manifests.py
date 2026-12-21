"""Opt-in metadata-only BitTorrent client. No book payloads."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

import fsutil


def verify(path, btih):
    output = subprocess.check_output(
        ["aria2c", "--no-conf", "--show-files=true", str(path.resolve())],
        env={**os.environ, "LC_ALL": "C"},
        timeout=45,
    )
    hashes = re.findall(rb"^Info Hash: ([0-9a-fA-F]{40})\r?$", output, re.M)
    if [h.decode().lower() for h in hashes] != [btih]:
        raise ValueError("Torrent infohash mismatch")

    return output


def _archive_url(name):
    if re.fullmatch(r"pilimi-zlib2?-[0-9]+-[0-9]+[.]torrent", name):
        group = "zlib"
    elif re.fullmatch(
        r"annas_archive_data__aacid__[a-z0-9_T-]+[.]torrent", name
    ):
        group = "annas_archive_data__aacid"
    else:
        raise ValueError("Unknown archive filename")
    return (
        "https://annas-archive.gl/dyn/small_file/torrents/managed_by_aa/"
        + group
        + "/"
        + name
    )


def retrieve(btih, folder, name, peers=False):
    if not re.fullmatch("[a-f0-9]{40}", btih):
        raise ValueError("Invalid infohash")
    folder.mkdir(exist_ok=True)
    result = folder / (btih + ".torrent")
    if result.exists():
        return result
    if not peers:
        url = _archive_url(name)
        import sg_tunnel

        if sg_tunnel.enabled():
            import net

            return net.fetch_manifest_tunnel(url, result, btih)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        if not peers:
            url = "https://web.archive.org/web/20261210000000id_/" + _archive_url(name)
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "-fsSL",
                    "--proto",
                    "=https",
                    "--max-time",
                    "90",
                    "--max-filesize",
                    "134217728",
                    "-o",
                    str(Path(temp) / name),
                    url,
                ],
                check=True,
            )
        else:
            subprocess.run(
                [
                    "aria2c",
                    "--no-conf",
                    "--bt-metadata-only=true",
                    "--bt-save-metadata=true",
                    "--enable-dht=true",
                    "--seed-time=0",
                    "--summary-interval=0",
                    "--console-log-level=warn",
                    "--dir=" + temp,
                    "magnet:?xt=urn:btih:" + btih,
                ],
                check=True,
                timeout=90,
            )
        matches = list(Path(temp).glob("*.torrent"))
        if len(matches) != 1:
            raise ValueError("No unique manifest received")
        verify(matches[0], btih)
        fsutil.fsync_path(matches[0])
        fsutil.replace_with_retry(matches[0], result)
    return result
