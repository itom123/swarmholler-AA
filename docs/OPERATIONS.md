# Operations

This is the operator runbook for the Windows workstation service and the remote one-shot worker.

## Start and install

- Manual LAN test: `Swarmholler.cmd --serve --host 0.0.0.0 --port 8743` (or `--host 127.0.0.1` for local-only).
- Registered task: `ops\windows\install-task.ps1` registers `Swarmholler Library (loopback 8743)` using `ops\windows\run-server.cmd`. Run it from an elevated PowerShell; replacing an existing boot task requires administrator rights. Use `-Lan` for wildcard bind or pass `-BindHost 0.0.0.0`; add `-AllowNet <LAN-CIDR>` for a non-default LAN. The existing task can still be stopped/started by its owner without elevation.
- The task starts at boot, runs at below-normal priority through the wrapper, restarts after failure, ignores duplicate launches, and writes the rotating server log.
- Default direct client networks are loopback plus each local `/24`. `--allow-net CIDR` is repeatable and replaces that LAN default for non-loopback clients.

## Logs and health

- Log: `logs\swarmholler-server.log` (2 MiB × 5 rotations). The console launched with `--serve`/`--open` receives the same records.
- Health: `GET /api/health` returns tunnel mode, last successful tunnel time and last tunnel/worker error.
- Job rows contain `error`, `fail_stage`, `resolve_seconds`, `transfer_seconds`, and `postprocess_seconds`.
- Access logging is intentionally limited to mutations and file deliveries; search text is not logged at INFO.

## Before restarting the service

**With the go-live tool installed**, a restart by hand starts the pinned release, not the live folder, and new code goes live through [GOING_LIVE.md](GOING_LIVE.md). The steps below are for a restart by hand.

Python changes load only when the process restarts. A restart fails jobs that were already running; queued jobs that never started are requeued.

Check the live queue read-only before a restart (do not rely on one browser's `GET /api/jobs`):

```powershell
@'
import sqlite3
db = sqlite3.connect('file:swarmholler-jobs.db?mode=ro', uri=True)
print(db.execute("select id,mode,status from jobs where status in ('queued','resolving','downloading','verifying','converting')").fetchall())
'@ | .venv\Scripts\python.exe -
```

Wait until no `downloading`, `verifying`, `converting`, or `resolving` rows remain. Then restart the scheduled task:

```powershell
Stop-ScheduledTask -TaskName 'Swarmholler Library (loopback 8743)'
Start-Sleep 5
Start-ScheduledTask -TaskName 'Swarmholler Library (loopback 8743)'
Get-ScheduledTask -TaskName 'Swarmholler Library (loopback 8743)' | Select-Object State
```

Keep the pause. A new process that starts before the old one has let go of its port exits, and Task Scheduler does not try again. The go-live tool starts it again within 2 minutes, unless its task is disabled or the tool is off.

If another program still holds the jobs database, the service tries again for 60 seconds. SQLite then often says `disk I/O error`, although the disk is good: on Windows it cannot shorten `swarmholler-jobs.db-shm` while a program has that file in memory. `logs\swarmholler-server.log` has the exact SQLite error name.

This works from the owner's normal account, without an administrator window. The service is back within a few seconds; confirm with `http://127.0.0.1:8743/api/info`.

A book on its way into a vault survives a restart of each service. Only a Z-Library download that was running shows "Try again" ([VAULT.md](VAULT.md#what-is-asked-again-and-what-is-not)).

A second server on the same queue database is refused by the instance lock before it can touch jobs. A second process on the same port also fails at bind before constructing `JobManager`.

## Worker deployment and rollback

The worker is a one-shot Python program at `/usr/local/lib/swarmholler/sg_worker.py`, owned by root and executed as the unprivileged worker account. Local protocol v1 expects the worker to emit a `hello` event and honour `stall_seconds`, `expected_size`, URL resolution checks, and slot limits.

```powershell
.venv\Scripts\python.exe tools\deploy_worker.py --check --host sg-01
```

`--check` is read-only and exits non-zero on hash mismatch. `--deploy` refuses a dirty `sg_worker.py`, stores the current file as `.prev`, atomically installs the new copy, re-checks the SHA-256, and appends to `docs/worker-deployments.md`. `--rollback` restores `.prev` and verifies its hash.

Runtime jobs default to the unprivileged `swarmholler-worker` forced-command alias; `worker_argv()` sends only the validated alias and no remote `runuser`. `SWARMHOLLER_WORKER_FORCED=1` applies the same direct argv to another forced-command alias. The administrative `sg-01` alias is used only by `tools/deploy_worker.py` for check/deploy/rollback.

## Manifest mirror and importer caution

- The manifest mirror may be a long-running process. Do not start a second mirror, importer, helper, or lock/journal migration writer against the real stores while it is running.
- Edits to mirror/importer modules take effect only at their next start.
- Never run one-time importers against production paths in tests. Use temporary patched paths.
- Stop and restart the mirror only after checking its log, backoff state, and coverage; rerun the same command to resume.

## UI build and deployment

- Build: `cd live-ui; npm ci; npm run build` writes `live-ui\dist-live\index.html`.
- Never restore `index.html` from git history.
- Deploy with `tools\deploy_ui.py` (gate, backup, atomic replace, rollback) once the tool is present.
- Phone/desktop browser checks after UI deploy: light/dark, programmatic Try/source-switch search, Next-page scroll on phone, clipboard fallback over plain HTTP, in-flight polling, Clear confirmation, and automatic handoff after reload.

## Common troubleshooting

| Symptom | Check first |
|---|---|
| `Download failed` with SSH text | `/api/health`, SSH alias, jump host, worker node reachability, public-key permissions |
| Worker reports busy | All four places are taken, or two are taken and the host has less than 192 MiB of free memory. The arrivals ask again by themselves. If it stays, look for stuck children |
| Peer job stalls | `stall_seconds` / `--timeout`, peer count, firewall TCP+UDP worker listen range, seed availability |
| Peer job times out | Expected-size/timeout budget in job row, `SWARMHOLLER_MAX_TRANSFER_SECONDS`, worker temp disk |
| Open-file job times out | Base `--timeout`, publisher response, allowed URL/host, TLS certificate, redirect limit |
| Alternate archive is locked on Windows | Allow the 30 s cleanup retry; check antivirus/indexer and `intermediate_cleared` |
| Job list 400 | Client token/header is missing on `GET /api/jobs` |
| Client 403 | Client address is outside loopback/local `/24`; add `--allow-net` or use `--host 127.0.0.1` |
| A found book does not come into the vault | [VAULT.md](VAULT.md#if-something-is-wrong) |
| `/status` first call slow | Inventory scan populates a 10-minute cache; subsequent calls are fast |

## Sync, CI and issue automation

Edits in this checkout are committed and published automatically, `main` follows when CI passes, and merged pull requests come back into this checkout. Restarts and page deploys follow through the go-live tool once it is switched on. Details: [AUTO_SYNC.md](AUTO_SYNC.md) and [GOING_LIVE.md](GOING_LIVE.md).

## "Did you mean" spelling suggestions

- **What:** `GET /api/suggest?catalog=&q=&title=&author=` returns `{"suggestion": {q,title,author,text,hits,original_hits} | null}` for a local search (`spelling.py`). The Babel page shows it in the search bar next to the result status ("No matches"), so it stays in view above the uploaded and Z-Library results. When nothing at all matched, it is also the main action of the empty state. Members only, through the Babel forwarder; no model, nothing leaves the PC.
- **Engine:** [symspellpy](https://github.com/mammothb/symspellpy) 6.10.2 with editdistpy 0.5.0 (MIT, pinned in `requirements.txt`, unmodified). It's the Python port of SymSpell listed in SymSpell's README. `spelling.py` adds only the dictionary export and the check of each suggestion against the catalogue indexes.
- **Dictionary:** `suggest_dictionary.txt` (git-ignored, about 7.5 MB), symspellpy's standard `word count` format: every title/author word of the installed catalogues that occurs at least 20 times (about 560,000 words). The service loads it in the background at start: about 10 s and about 700 MB of RAM. Until it is loaded, `/api/suggest` answers `null`.
- **Rebuild after a catalogue import or sync, then restart the service** ("Before restarting the service" above):

  ```powershell
  .venv\Scripts\python.exe spelling.py build
  ```

- **Tests:** `test_spelling` (symspellpy with a synthetic dictionary).

## Z-Library live lookup

Contract and design: [ZLIB_LIVE.md](ZLIB_LIVE.md). Enabled on 2026-12-21 (search and downloads) with the operator's approval.

- **CLI:** `heartleo/zlib` (MIT, external dependency, not vendored), installed with `winget install --id heartleo.zlib --exact` (**v0.0.18** since 2026-12-21). Update with `winget upgrade --id heartleo.zlib --exact`; after an upgrade run `.venv\Scripts\python.exe -m unittest test_zlib_live`, `POST /api/admin/live/check` so the cached version refreshes, and confirm `/api/admin/live` reports the new version. Pin, drift check and rollback: [UPSTREAMS.md](UPSTREAMS.md), `python tools/check_upstreams.py`.
- **Sign-in:** the operator runs `zlib login` in a terminal as the same Windows user as the scheduled task. The service never sees the password. If members see "sign-in is needed", sign in again; nothing in the service needs restarting.
- **Admin page:** **Admin → Sources** in the library, or the gear of the direct page on this PC (`http://127.0.0.1:8743/`). LAN clients cannot reach `/api/admin/live*` (403).
- **Flags:** `zlib_live.json` (git-ignored) — `search_enabled`, `downloads_enabled`, `per_client_daily_downloads` (5). Kill switch: turn both off on the admin page (takes effect at once). Editing the file by hand takes effect at the next service start; an unreadable file fails closed (feature off).
- **Cache:** `zlib_live.db` is disposable metadata (search results only). "Clear cache" on the admin page empties it and keeps the record of verified fetches; deleting the file is also safe when the service is stopped.
- **Quota:** one shared daily allowance on the operator's account. Re-downloading a book the account already downloaded the same day did not use another download (observed 2026-12-21). Uncertain outcomes are never retried automatically; check `/api/admin/live` before retrying by hand.
- **Restart rule:** as for every Python change — follow "Before restarting the service" above.
