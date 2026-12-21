# Deployment record — reviewed plan (2026-12-21)

This records the approved post-implementation deployment steps. No claim is made beyond commands actually run and checks actually observed.

## UI deployment

- Command: `python tools\deploy_ui.py`.
- Deployed live dist: `live-ui/dist-live/index.html`, 1,098,607 bytes, SHA-256 `3e8f22c3d3c7b601a2cab3e0d43cc89ada4a18469d6f2acf190ded087a39ebad`.
- Previous root page backed up to `live-ui/releases/index.20261221T104749.057553Z.html`, old SHA-256 `6a7c7a71493fa2c4c2cd145d0f5924f76fc6e07c12cc252e3af41cddc5b6df84`.
- Root `index.html` replaced atomically; `docs/ui-deployments.md` row written.
- Verified through the live service: `GET /` returns 1,098,607 bytes, SHA-256 `3e8f22c3…39ebad`, contains `data-build="live"`, does not contain `Prototype controls`, `Cache-Control: no-cache`, ETag present.
- Rollback command: `python tools\deploy_ui.py --rollback`.

## Remote worker deployment and restricted account

- Command: `python tools\deploy_worker.py --deploy --host sg-01`.
- Deployed worker SHA-256: `f2e0964f810e8c51be6053ead8686c92ddbf40185e2cffb84d1f8db15e5aec36`; previous remote SHA-256 `a7074ab34b40ebfb3b2ac5b966f85e99dbfaffc2d426bbca03260ac2bab6d98d`; `.prev` retained on remote; `docs/worker-deployments.md` row written.
- `--check` then reported local and remote hashes equal.
- End-to-end HTTPS test through `sg-01` returned HTTP 200, 577 bytes, no tunnel error.
- Created dedicated workstation key `~/.ssh/swarmholler_worker_ed25519` and SSH alias `swarmholler-worker` with same host/jump route and known-host alias.
- On remote account `swarmholler` (UID 976):
  - shell changed from `/usr/sbin/nologin` to `/bin/sh` so SSH can execute the forced command;
  - `/var/lib/swarmholler/.ssh` created mode 700, owned `swarmholler:swarmholler`;
  - `authorized_keys` mode 600, owned `swarmholler:swarmholler`, one forced-command line containing `command="/usr/bin/python3 -u /usr/local/lib/swarmholler/sg_worker.py",restrict` and key comment `swarmholler-worker-forced`;
  - worker file remains root-owned, mode 0755.
- Tested `SWARMHOLLER_TUNNEL_HOST=swarmholler-worker SWARMHOLLER_WORKER_FORCED=1` end to end: HTTP 200, 577 bytes, healthy tunnel.
- `sg_tunnel.DEFAULT_HOST` changed to `swarmholler-worker`; direct argv path is automatic for that alias (no remote `runuser`). `sg-01` remains only for explicit deploy/rollback tooling.
- Backup of user's SSH config: `~/.ssh/config.bak.20261221-worker-alias`.

## Service restart

- Pre-check: `swarmholler-jobs.db` read-only showed zero nonterminal jobs (`failed: 1`, `ready: 5`).
- Stopped and started Windows task `Swarmholler Library (loopback 8743)` successfully. Old listener gone; new listener bound `127.0.0.1:8743` (PID 50796 at check).
- Startup log line at 10:48:10: listening on `127.0.0.1:8743`, `tunnel=remote`, `workers=2`, allowed networks loopback plus local `/24`.
- Live checks against new service:
  - `GET /api/info` → 200, no hostname/SSH alias/LAN URLs, includes `"tunnel":"remote"`.
  - `GET /api/health` → 200, tunnel mode remote, no recorded error yet.
  - `GET /api/jobs` without client → 400; with client → 200 with `jobs` and `cursor`.
  - `GET /status` → 200 in 0.016 s from warmed cache (`cache_age_seconds` 23.4).
  - `GET /` → new page hash above, gzip/ETag/cache headers present.
  - Live job-store counts after migration: `failed: 1`, `ready: 5`, no nonterminal rows.
- Scheduled task action could not be replaced with `run-server.cmd` because this session is not elevated and both `Register-ScheduledTask` and `schtasks /Change` were denied. The task therefore still invokes `.venv\Scripts\python.exe swarmholler --serve --host 127.0.0.1 --port 8743` directly and is running the new code. The app now writes rotating logs regardless of task stdout. To activate the below-normal-priority wrapper, run an elevated PowerShell: `ops\windows\install-task.ps1`.

## Mirror restart and cleanup

- No mirror process was running at deployment time; previous pass had ended at 08:45:34 (`22452 verified; 3053 unresolved`).
- Started hardened mirror with `.venv\Scripts\python.exe -u mirror_manifests.py`, detached log `logs/mirror-20261221-restart.log`.
- It used the new WAL/shared-lock code, started with `22470 verified; 0 remaining`, and completed the pass: `22470 verified; 3035 unresolved`. Process exited normally; no duplicate mirror is running.
- `manifests/tmp*` directories: all were modified within the last 24 hours, so none met the reviewed rule for manual deletion while stopped; left untouched. New code uses prefixed build temp cleanup for future runs.
- Root zero-byte `scimag.db` verified 0 bytes and removed.

## Existing deliverables / orphan files

- Service startup ran the new orphan sweep with 24 h retention. The previously noted unreferenced deliverables were still inside the 24-hour window at deployment time, so the retention rule correctly kept them; they become eligible on a later startup/cleanup once older than 24 h. No manual bypass was applied.

## Git

- Branch `review-implementation-20261221` pushed to `origin`; tag `reviewed-20261221` pushed to `origin` and moved to the final deployment-record commit.
- `main` was not changed and no pull request was opened; the pushed branch is the complete reviewed implementation and deployment record.
