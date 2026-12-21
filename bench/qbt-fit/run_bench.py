#!/usr/bin/env python3
"""Isolated loopback fit benchmark: aria2c production worker vs qBittorrent prototype.

Runs on SG-01 as root, talks only to 127.0.0.1, writes results.json in /var/tmp/qbt-bench.
Synthetic fixtures are generated, seeded by throttled aria2c seeders, and removed by cleanup.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BENCH = Path("/var/tmp/qbt-bench")
FIX = BENCH / "fixtures"
SEEDS = BENCH / "seeds"
ARIA_WORK = BENCH / "aria-work"
QBT_WORK = BENCH / "qbt-work"
PROFILE = BENCH / "profile"
DOWNLOADS = BENCH / "downloads"
OUT = BENCH / "out"
QBT_PORT = 18083
QBT_USER = "admin"
QBT_PASS = None
QBT_PID = None
QBT_PROC = None
SYS_PY = sys.executable

sys.path.insert(0, str(BENCH))
import qbt_worker_proto as qp  # noqa: E402


def bencode(v):
    if isinstance(v, int):
        return b"i" + str(v).encode() + b"e"
    if isinstance(v, bytes):
        return str(len(v)).encode() + b":" + v
    if isinstance(v, str):
        return bencode(v.encode())
    if isinstance(v, list):
        return b"l" + b"".join(bencode(x) for x in v) + b"e"
    if isinstance(v, dict):
        return b"d" + b"".join(bencode(k) + bencode(v[k]) for k in sorted(v)) + b"e"
    raise TypeError(type(v))


class Tracker(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        q = parse_qs(urlsplit(self.path).query, encoding="latin1")
        ih = (q.get("info_hash") or [""])[0]
        try:
            port = int((q.get("port") or ["0"])[0])
        except ValueError:
            port = 0
        left = (q.get("left") or ["1"])[0]
        if left == "0" and port and self.client_address[0] == "127.0.0.1":
            self.server.seeders.setdefault(ih, set()).add(port)
        peers = b"".join(
            socket.inet_aton("127.0.0.1") + struct.pack("!H", p)
            for p in sorted(self.server.seeders.get(ih, set()))
            if p != port
        )
        data = bencode({b"interval": 1, b"min interval": 1, b"peers": peers})
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


TRACKER = None


def make_fixture(name, files_spec, piece_length=256 * 1024):
    """files_spec: list of (relative_path, bytes). Returns fixture dict."""
    root = SEEDS / name
    if root.is_dir():
        shutil.rmtree(root)
    elif root.exists():
        root.unlink()
    metas = []
    allbytes = bytearray()
    if len(files_spec) == 1:
        data = files_spec[0][1]
        root.write_bytes(data)
        os.chmod(root, 0o644)
        metas.append({"index": 1, "rel": name, "size": len(data), "md5": hashlib.md5(data).hexdigest()})
        allbytes.extend(data)
    else:
        root.mkdir(parents=True)
        for rel, data in files_spec:
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            os.chmod(p, 0o644)
            metas.append({"index": len(metas) + 1, "rel": rel, "size": len(data), "md5": hashlib.md5(data).hexdigest()})
            allbytes.extend(data)
    pieces = b"".join(hashlib.sha1(allbytes[i : i + piece_length]).digest() for i in range(0, len(allbytes), piece_length))
    info = {b"name": name.encode(), b"piece length": piece_length, b"pieces": pieces, b"private": 1}
    if len(files_spec) == 1:
        info[b"length"] = len(files_spec[0][1])
    else:
        info[b"files"] = [{b"length": len(d), b"path": [x.encode() for x in rel.split("/")]} for rel, d in files_spec]
    announce = f"http://127.0.0.1:{TRACKER.server_port}/announce".encode()
    blob = bencode({b"announce": announce, b"info": info})
    path = FIX / f"{name}.torrent"
    path.write_bytes(blob)
    ih = hashlib.sha1(bencode(info)).hexdigest()
    return {"name": name, "path": str(path), "blob": blob, "ih": ih, "files": metas, "total": sum(m["size"] for m in metas)}


def start_qbt():
    global QBT_PASS, QBT_PID, QBT_PROC
    for d in (PROFILE, DOWNLOADS, QBT_WORK):
        shutil.rmtree(d, ignore_errors=True)
    for d in (PROFILE, DOWNLOADS, QBT_WORK):
        d.mkdir(parents=True, exist_ok=True)
        os.chown(d, *uidgid())
    log = open(BENCH / "qbt.log", "wb")
    env = os.environ.copy()
    env["HOME"] = str(PROFILE)
    QBT_PROC = subprocess.Popen(
        ["qbittorrent-nox", f"--profile={PROFILE}", f"--webui-port={QBT_PORT}", "--confirm-legal-notice"],
        user="swarmholler", group="swarmholler", cwd=str(PROFILE), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    QBT_PID = QBT_PROC.pid
    t0 = time.monotonic()
    while time.monotonic() - t0 < 20:
        text = (BENCH / "qbt.log").read_text(encoding="utf-8", errors="replace")
        m = re.findall(r"temporary password[^:]*:\s*(\S+)", text)
        if m:
            QBT_PASS = m[-1]
            try:
                q = qp.Qbt(f"http://127.0.0.1:{QBT_PORT}", QBT_USER, QBT_PASS)
                break
            except Exception:
                pass
        time.sleep(0.2)
    else:
        raise RuntimeError("qBittorrent did not start")
    startup_s = time.monotonic() - t0
    prefs = {
        "listen_port": 51500, "random_port": False, "upnp": False, "dht": True, "pex": True, "lsd": False,
        "max_connec": 200, "max_connec_per_torrent": 100, "max_uploads": 20, "max_uploads_per_torrent": 4,
        "enable_multi_connections_from_same_ip": True,
        "dl_limit": 0, "up_limit": 0, "save_path": str(DOWNLOADS), "temp_path_enabled": False,
        "disk_cache": 64, "memory_working_set_limit": 256, "max_active_downloads": 2,
        "max_active_torrents": 5, "max_active_checking_torrents": 2, "queueing_enabled": False,
        "web_ui_address": "127.0.0.1", "web_ui_upnp": False,
    }
    q.post("/api/v2/app/setPreferences", {"json": json.dumps(prefs)})
    applied = q.get("/api/v2/app/preferences")
    listeners = os.popen("ss -ltnpH | grep -E 'qbittorrent-nox' || true").read().strip().splitlines()
    web_exposed = any(f"18083" in l and ("0.0.0.0:18083" in l or "*:18083" in l or "[::]:18083" in l) for l in listeners)
    if web_exposed:
        # web_ui_address needs a daemon restart to rebind
        QBT_PROC.terminate()
        QBT_PROC.wait(8)
        log = open(BENCH / "qbt.log", "ab")
        env = os.environ.copy(); env["HOME"] = str(PROFILE)
        QBT_PROC = subprocess.Popen(
            ["qbittorrent-nox", f"--profile={PROFILE}", f"--webui-port={QBT_PORT}", "--confirm-legal-notice"],
            user="swarmholler", group="swarmholler", cwd=str(PROFILE), env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        QBT_PID = QBT_PROC.pid
        for _ in range(100):
            text = (BENCH / "qbt.log").read_text(encoding="utf-8", errors="replace")
            m = re.findall(r"temporary password[^:]*:\s*(\S+)", text)
            if m:
                QBT_PASS = m[-1]
                try:
                    q = qp.Qbt(f"http://127.0.0.1:{QBT_PORT}", QBT_USER, QBT_PASS)
                    break
                except Exception:
                    pass
            time.sleep(0.2)
        applied = q.get("/api/v2/app/preferences")
        listeners = os.popen("ss -ltnpH | grep -E 'qbittorrent-nox' || true").read().strip().splitlines()
        web_exposed = any(f"18083" in l and ("0.0.0.0:18083" in l or "*:18083" in l or "[::]:18083" in l) for l in listeners)
    info = {
        "startup_s": round(startup_s, 2), "version": q.get_text("/api/v2/app/version").strip(),
        "libtorrent": q.get("/api/v2/app/buildInfo").get("libtorrent"),
        "web_ui_address_pref": applied.get("web_ui_address"), "web_exposed": web_exposed,
        "listeners": listeners,
        "baseline_rss_mib": round(proc_rss_kib(QBT_PID) / 1024, 1),
        "prefs": {k: applied.get(k) for k in ("listen_port", "dht", "pex", "lsd", "max_connec", "max_connec_per_torrent", "enable_multi_connections_from_same_ip", "disk_cache", "memory_working_set_limit", "max_active_downloads", "dl_limit", "up_limit")},
    }
    return q, info


def uidgid():
    import pwd
    u = pwd.getpwnam("swarmholler")
    return u.pw_uid, u.pw_gid


def proc_rss_kib(pid):
    try:
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


def proc_cpu_ticks(pid):
    try:
        stat = open(f"/proc/{pid}/stat").read()
        rest = stat[stat.rindex(")") + 2 :].split()
        return int(rest[11]) + int(rest[12])
    except Exception:
        return 0


def child_aria_pid(worker_pid):
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            stat = open(f"/proc/{p}/stat").read()
            comm = stat[stat.index("(") + 1 : stat.rindex(")")]
            rest = stat[stat.rindex(")") + 2 :].split()
            if comm == "aria2c" and int(rest[1]) == worker_pid:
                return int(p)
        except Exception:
            pass
    return None


def run_worker(kind, fx, index=1, timeout=120, kill_after=None, tag=""):
    global QBT_PASS
    assert QBT_PASS
    outfile = OUT / f"{kind}-{fx['name']}-{tag or uuid.uuid4().hex[:6]}.bin"
    env = os.environ.copy()
    if kind == "aria":
        env.update({"HOME": "/var/lib/swarmholler", "SWARMHOLLER_WORKER_TMP": str(ARIA_WORK)})
        cmd = [SYS_PY, "-u", "/usr/local/lib/swarmholler/sg_worker.py"]
    else:
        env.update({"HOME": str(PROFILE), "QBT_WORK_ROOT": str(QBT_WORK), "QBT_URL": f"http://127.0.0.1:{QBT_PORT}", "QBT_USER": QBT_USER, "QBT_PASS": QBT_PASS})
        cmd = [SYS_PY, "-u", str(BENCH / "qbt_worker_proto.py")]
    proc = subprocess.Popen(
        cmd, user="swarmholler", group="swarmholler", env=env, cwd="/tmp",
        stdin=subprocess.PIPE, stdout=open(outfile, "wb"), stderr=subprocess.PIPE,
    )
    events = {"progress": 0, "complete": None, "error": None}
    lines = []

    def reader():
        for raw in proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            lines.append(line)
            if line.startswith("@@SWARMHOLLER@@ "):
                try:
                    ev = json.loads(line[len("@@SWARMHOLLER@@ ") :])
                except ValueError:
                    continue
                k = ev.get("event")
                if k == "progress":
                    events["progress"] += 1
                    events["last_done"] = ev.get("done")
                elif k == "complete":
                    events["complete"] = ev
                elif k == "error":
                    events["error"] = ev

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    payload = json.dumps({"mode": "torrent", "index": index, "timeout": timeout, "manifest_len": len(fx["blob"])}).encode() + b"\n" + fx["blob"]
    try:
        proc.stdin.write(payload)
        proc.stdin.close()
    except OSError:
        pass
    peak = {"rss": 0, "cpu": 0.0, "py_rss": 0}
    stop = threading.Event()
    cpu0 = proc_cpu_ticks(QBT_PID) if kind == "qbt" else None

    def sample():
        while not stop.is_set():
            if kind == "aria":
                cp = child_aria_pid(proc.pid)
                if cp:
                    peak["rss"] = max(peak["rss"], proc_rss_kib(cp))
                    peak["cpu"] = max(peak["cpu"], proc_cpu_ticks(cp) / os.sysconf("SC_CLK_TCK"))
            else:
                peak["rss"] = max(peak["rss"], proc_rss_kib(QBT_PID))
            peak["py_rss"] = max(peak["py_rss"], proc_rss_kib(proc.pid))
            time.sleep(0.15)

    st = threading.Thread(target=sample, daemon=True)
    st.start()
    t0 = time.monotonic()
    killed = False
    killed_at = None
    while proc.poll() is None:
        if kill_after is not None and not killed and time.monotonic() - t0 >= kill_after:
            proc.terminate()
            killed = True
            killed_at = time.monotonic() - t0
        if time.monotonic() - t0 > timeout + 12:
            proc.kill()
            break
        time.sleep(0.03)
    rc = proc.wait()
    wall = time.monotonic() - t0
    stop.set(); st.join(timeout=1); th.join(timeout=2)
    if kind == "qbt" and cpu0 is not None:
        peak["cpu"] = max(0.0, (proc_cpu_ticks(QBT_PID) - cpu0) / os.sysconf("SC_CLK_TCK"))
    size = outfile.stat().st_size if outfile.exists() else 0
    md5 = hashlib.md5(outfile.read_bytes()).hexdigest() if size and size < 64 * 1024 * 1024 else ""
    outfile.unlink(missing_ok=True)
    expected = fx["files"][index - 1]
    return {
        "kind": kind, "ok": bool(rc == 0 and events["complete"] and size == expected["size"] and md5 == expected["md5"]),
        "rc": rc, "wall_s": round(wall, 2), "killed": killed, "killed_at_s": None if killed_at is None else round(killed_at, 2),
        "size": size, "expected_size": expected["size"], "md5_ok": md5 == expected["md5"],
        "avg_kib_s": round(size / 1024 / wall, 1) if size and wall > 0 else 0.0,
        "rss_peak_mib": round(peak["rss"] / 1024, 1), "worker_rss_peak_mib": round(peak["py_rss"] / 1024, 1),
        "cpu_s": round(peak["cpu"], 2), "progress_events": events["progress"], "complete": events["complete"], "error": events["error"],
        "last_done": events.get("last_done"),
    }


def start_seeders(fx_or_list, rate_kib, base_port=52001):
    """Start one seeder per fixture (or n seeders for one fixture)."""
    procs = []
    items = fx_or_list if isinstance(fx_or_list, list) else [fx_or_list]
    for i, fx in enumerate(items):
        port = base_port + i
        cmd = [
            "aria2c", "--no-conf", f"--dir={SEEDS}", f"--listen-port={port}", "--seed-time=180", "--seed-ratio=0.0",
            "--check-integrity=true", "--enable-dht=false", "--enable-dht6=false", "--enable-peer-exchange=false",
            "--bt-enable-lpd=false", "--disable-ipv6=true", f"--max-overall-upload-limit={rate_kib}K",
            "--bt-max-peers=50", "--interface=127.0.0.1", "--console-log-level=error", "--summary-interval=0", fx["path"],
        ]
        log = open(BENCH / f"seed-{fx['name']}-{port}.log", "wb")
        procs.append(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT))
    return procs


def wait_seeders(fx_list, count, timeout=20):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if all(len(TRACKER.seeders.get(fx["ih"], set())) >= count for fx in fx_list):
            return True
        time.sleep(0.1)
    return False


def stop_procs(procs):
    for p in procs:
        if p.poll() is None:
            p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill(); p.wait()


def clear_dir(path):
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    os.chown(path, *uidgid())


def leftovers(kind):
    root = ARIA_WORK if kind == "aria" else QBT_WORK
    try:
        return sorted(p.name for p in root.iterdir())
    except OSError:
        return []


def reset_swarm(q):
    for t in q.get("/api/v2/torrents/info"):
        q.post("/api/v2/torrents/delete", {"hashes": t["hash"], "deleteFiles": "true"})
    TRACKER.seeders.clear()
    clear_dir(ARIA_WORK); clear_dir(QBT_WORK)


def fresh_sizes():
    return {
        "aria_work_dirs_before": leftovers("aria"), "qbt_work_dirs_before": leftovers("qbt"),
    }


def main():
    global TRACKER
    for d in (FIX, SEEDS, OUT):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o755)
    for d in (ARIA_WORK, QBT_WORK, DOWNLOADS, PROFILE):
        d.mkdir(parents=True, exist_ok=True)
        os.chown(d, *uidgid())
    TRACKER = ThreadingHTTPServer(("127.0.0.1", 0), Tracker)
    TRACKER.seeders = {}
    threading.Thread(target=TRACKER.serve_forever, daemon=True).start()
    q, qbt_info = start_qbt()
    results = {"qbt_info": qbt_info, "scenarios": {}}

    def pair(name, fx, index=1, n_seeds=1, rate=256, timeout=120):
        clear_dir(ARIA_WORK); clear_dir(QBT_WORK)
        TRACKER.seeders.clear()
        seeders = start_seeders([fx] * n_seeds, rate) if n_seeds > 1 else start_seeders(fx, rate)
        ok = wait_seeders([fx], n_seeds)
        time.sleep(0.4)
        a = run_worker("aria", fx, index, timeout=timeout)
        a["leftover_dirs"] = leftovers("aria")
        b = run_worker("qbt", fx, index, timeout=timeout)
        b["leftover_dirs"] = leftovers("qbt")
        stop_procs(seeders)
        results["scenarios"][name] = {"fixture": {"name": fx["name"], "total": fx["total"], "target": fx["files"][index - 1]}, "seeders": n_seeds, "rate_kib_each": rate, "seeders_ready": ok, "aria": a, "qbt": b, "qbt_torrents_after": len(q.get("/api/v2/torrents/info"))}
        print("scenario", name, "aria", a["ok"], a["wall_s"], "qbt", b["ok"], b["wall_s"], flush=True)

    # 1. single seed, single file
    single = make_fixture("single", [("payload.bin", os.urandom(4 * 1024 * 1024))])
    pair("single_seed_4MiB", single, n_seeds=1, rate=256)

    # 2. two seeds aggregate
    two = make_fixture("two", [("payload.bin", os.urandom(6 * 1024 * 1024))])
    pair("two_seeds_6MiB", two, n_seeds=2, rate=192)

    # 3. multi-file selection: middle file only
    multi = make_fixture("multi", [("front.bin", os.urandom(1024 * 1024)), ("book.bin", os.urandom(4 * 1024 * 1024)), ("back.bin", os.urandom(1536 * 1024))])
    pair("multi_file_select_middle_4MiB", multi, index=2, n_seeds=2, rate=192)

    # 4. seed churn: 3 seeds, one leaves at 4 s (fresh seeders per client)
    churn = make_fixture("churn", [("payload.bin", os.urandom(6 * 1024 * 1024))])
    churn_res = {}
    for kind in ("aria", "qbt"):
        clear_dir(ARIA_WORK); clear_dir(QBT_WORK); TRACKER.seeders.clear()
        seeders = start_seeders([churn] * 3, 128)
        wait_seeders([churn], 3); time.sleep(0.4)
        box = {}
        th = threading.Thread(target=lambda: box.update(run_worker(kind, churn, timeout=120)))
        th.start(); time.sleep(4.0)
        seeders[0].terminate()
        th.join()
        box["leftover_dirs"] = leftovers(kind)
        stop_procs(seeders[1:])
        churn_res[kind] = box
    results["scenarios"]["seed_churn_3_seeds_one_leaves_4s"] = {"fixture": {"name": churn["name"], "total": churn["total"], "target": churn["files"][0]}, "killed_seeder_after_s": 4.0, "aria": churn_res["aria"], "qbt": churn_res["qbt"]}

    # 5. resume after worker interruption (SIGTERM at 3 s)
    resume = make_fixture("resume", [("payload.bin", os.urandom(4 * 1024 * 1024))])
    clear_dir(ARIA_WORK); clear_dir(QBT_WORK); TRACKER.seeders.clear()
    seeders = start_seeders([resume] * 1, 256); wait_seeders([resume], 1); time.sleep(0.4)
    a_first = run_worker("aria", resume, timeout=120, kill_after=6.0, tag="r1")
    a_dirs_after_kill = leftovers("aria")
    a_second = run_worker("aria", resume, timeout=120, tag="r2")
    if a_first["killed"]:
        pass
    b_first = run_worker("qbt", resume, timeout=120, kill_after=6.0, tag="r1")
    qfiles = q.get("/api/v2/torrents/files", hash=resume["ih"])
    b_preserved = int(qfiles[0]["size"] * float(qfiles[0]["progress"])) if qfiles else 0
    b_torrents_after_kill = [t["state"] for t in q.get("/api/v2/torrents/info")]
    b_second = run_worker("qbt", resume, timeout=120, tag="r2")
    b_second["preserved_bytes_at_kill"] = b_preserved
    b_second["qbt_state_after_kill"] = b_torrents_after_kill
    a_second["preserved_bytes_at_kill"] = 0
    a_second["temp_dirs_after_kill"] = a_dirs_after_kill
    stop_procs(seeders)
    results["scenarios"]["resume_after_worker_sigterm_3s"] = {"fixture": {"name": resume["name"], "total": resume["total"], "target": resume["files"][0]}, "aria": {"first": a_first, "second": a_second}, "qbt": {"first": b_first, "second": b_second}}

    # 6. two concurrent jobs, one seeder each
    conc1 = make_fixture("conc1", [("payload.bin", os.urandom(4 * 1024 * 1024))])
    conc2 = make_fixture("conc2", [("payload.bin", os.urandom(4 * 1024 * 1024))])
    conc_res = {}
    for kind in ("aria", "qbt"):
        clear_dir(ARIA_WORK); clear_dir(QBT_WORK); TRACKER.seeders.clear(); time.sleep(0.2)
        s1 = start_seeders(conc1, 192, base_port=52011)
        s2 = start_seeders(conc2, 192, base_port=52012)
        wait_seeders([conc1], 1); wait_seeders([conc2], 1); time.sleep(0.4)
        box = {}
        t0 = time.monotonic()
        th1 = threading.Thread(target=lambda: box.update({"one": run_worker(kind, conc1, timeout=120, tag="c1")}))
        th2 = threading.Thread(target=lambda: box.update({"two": run_worker(kind, conc2, timeout=120, tag="c2")}))
        th1.start(); th2.start(); th1.join(); th2.join()
        box["wall_s"] = round(time.monotonic() - t0, 2)
        box["leftover_dirs"] = leftovers(kind)
        stop_procs(s1 + s2)
        conc_res[kind] = box
    results["scenarios"]["two_concurrent_jobs_4MiB_each"] = {"fixtures": [conc1["name"], conc2["name"]], "rate_kib_each": 192, **conc_res}

    # 7. no peers -> timeout + cleanup
    nopeer = make_fixture("nopeer", [("payload.bin", os.urandom(2 * 1024 * 1024))])
    clear_dir(ARIA_WORK); clear_dir(QBT_WORK); TRACKER.seeders.clear()
    a = run_worker("aria", nopeer, timeout=6); a["leftover_dirs"] = leftovers("aria")
    b = run_worker("qbt", nopeer, timeout=6); b["leftover_dirs"] = leftovers("qbt"); b["qbt_torrents_after"] = len(q.get("/api/v2/torrents/info"))
    results["scenarios"]["no_peers_timeout_6s"] = {"fixture": {"name": nopeer["name"], "total": nopeer["total"]}, "aria": a, "qbt": b}

    # baseline daemon RSS after all runs, and final checks
    results["final"] = {
        "qbt_rss_mib_idle_end": round(proc_rss_kib(QBT_PID) / 1024, 1),
        "qbt_torrents": len(q.get("/api/v2/torrents/info")),
        "aria_work_leftovers": leftovers("aria"), "qbt_work_leftovers": leftovers("qbt"),
    }
    (BENCH / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print("RESULTS_WRITTEN", flush=True)


if __name__ == "__main__":
    main()
