# Remote worker (SG-01)

The remote node runs one unprivileged, one-shot Python worker per transfer or HTTPS request. The workstation launches it over SSH, writes a JSON request line plus optional raw manifest to stdin, reads prefixed JSON events from stderr, and receives the completed payload on stdout. There is no listening control port.

## Install

- Account: `swarmholler` (unprivileged).
- Program: `/usr/local/lib/swarmholler/sg_worker.py`, owned by root, mode `0755`, not writable by `swarmholler`.
- Dependencies: Python 3, `aria2c`, `curl`, optional `nice` and `ionice`.
- Work root: system temp directory or `SWARMHOLLER_WORKER_TMP`; private per-job directories are removed on every exit path and stale owned directories older than 24 h are swept at startup.
- Production peer listen/DHT range: TCP+UDP `51413-51420` on SG-01, already allowed in UFW. The worker itself listens on no control port.

## Protocol v1

Requests may include `"v":1`. Worker accepts old requests without it. The first event is:

```json
{"event":"hello","v":1,"sha256":"<worker file hash>","free":123456789}
```

Peer requests add `stall_seconds` and optional `expected_size`; the worker refuses to start unless free space covers `expected_size + 512 MiB`, aborts if free space drops under 256 MiB, measures allocated bytes on POSIX, and exits with a `stalled` event when no bytes arrive for the stall window. HTTPS requests validate a public DNS name, resolve it once, reject any non-global answer, pin the address with curl `--resolve`, disable proxies, and never follow redirects inside curl. The local client handles redirects by issuing a new validated request.

At most four workers run at once via non-blocking `flock` slot files. The third and the fourth start only if the host has 192 MiB of free memory (`MemAvailable`), because other services run there too. Without a place, the worker says `busy`, and the vault asks again after some seconds. Three places can go to [orders](AGENT_DESK.md#how-a-book-comes), so one stays for a member who presses a download. On 2 January 2027, four transfers from blocks of 256 MB took 150 MB of memory together, and the host kept more than 400 MB free. Children run below normal CPU/I/O priority when `nice`/`ionice` exist. Peer upload defaults to 1 MiB/s; override with `SWARMHOLLER_ARIA2_MAX_UPLOAD` (empty disables) and optionally `SWARMHOLLER_ARIA2_MAX_DOWNLOAD`.

## One book from a large release

Mode `range` loads one book out of a large file of a release. A release comes in blocks of up to 128 MB.

- The worker asks only for the blocks that hold the book. Before 2 January 2027 it also took blocks from the rest of the file: 46 MB for a book of 0.3 MB.
- The progress counts the bytes that arrive inside a block. Thus a slow block is not silent, and the stall window starts again with each new byte.
- After 30 seconds without a byte, in a transfer that already had some, the worker starts the transfer again. The bytes that arrived stay. With a block of 128 MB, libtorrent can stand still when its disk queue (1 MB by default) is full. The queue has 64 MB now.

## Seed counts

Mode `seeds` takes `count` and then 20 bytes for each release. It asks the public tracker for 70 releases at a time and gives back `{"<release>": [seeders, completed, leechers]}`. It is light, so it does not take one of the places.

`seed_counts.py` in the job service looks twice a day. If the counts are older than 7 days, it asks for all releases again: 25,505 releases took 64 seconds on 2 January 2027. It changes nothing if fewer than half of the releases with seeds still have some, because then the tracker lost its memory. An older worker does not know this mode; the service writes one warning and keeps the old counts.

## Update and verify

Never hand-edit the remote copy. From the workstation:

```powershell
.venv\Scripts\python.exe tools\deploy_worker.py --check --host sg-01
.venv\Scripts\python.exe tools\deploy_worker.py --deploy --host sg-01
.venv\Scripts\python.exe tools\deploy_worker.py --rollback --host sg-01
```

`--deploy` refuses a dirty `sg_worker.py`, saves the previous file as `.prev`, installs atomically, re-checks SHA-256, and appends an audit row to `docs/worker-deployments.md`. `--check` is read-only. Collect worker edits into one reviewed deployment.

## Forced-command account

Configured runtime account: the workstation alias `swarmholler-worker` logs in as the unprivileged `swarmholler` account using its own key. That account's `authorized_keys` entry is restricted to:

```text
command="/usr/bin/python3 -u /usr/local/lib/swarmholler/sg_worker.py",restrict
```

`sg_tunnel.DEFAULT_HOST` is `swarmholler-worker`; `sg_tunnel.worker_argv()` sends only options, `--`, and the validated alias, with no remote `runuser` command. `SWARMHOLLER_WORKER_FORCED=1` remains available for any other alias that uses the same forced command. The worker file stays root-owned and non-writable by that account.

The administrative `sg-01` alias remains only for `tools/deploy_worker.py`; it is not the runtime tunnel. Moving the worker to a dedicated node remains an owner capacity decision.

## Failure map

| Event / message | Meaning |
|---|---|
| SSH process exits 255 without worker events | Authentication, host key, jump host or connectivity failure; shown as an SSH tunnel error, not peer starvation |
| `error kind=worker` | Worker startup/validation/disk failure; message stored on job |
| `error kind=stalled` | No bytes arrived for `stall_seconds`; mapped to a peer-stall message |
| `error kind=timeout` | Worker deadline elapsed |
| `error kind=busy` | Both slot locks held |
| `error kind=limit` / `size` | HTTP response exceeded max bytes or transfer produced wrong size |
| `error kind=disk` | Free-space floor crossed mid-transfer |
