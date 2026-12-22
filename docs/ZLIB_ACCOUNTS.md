# Z-Library multi-account switcher

`zlib_accounts.py` turns the stock `heartleo/zlib` CLI (v0.0.18) into a pool of
independent accounts. Each account has its own absolute `ZLIB_DATA_DIR`; the CLI
stores `session.json` there, so profiles never overwrite each other and the
operator's default `~/.config/zlib` session is untouched.

The Babel / Swarmholler live adapter (`zlib_live.py`) consumes the same pool.
Once the pool contains at least one enabled account, every live download walks
the pool in least-recently-used order and switches account inside the same job
when the CLI reports a server-side limit. No UI or API change is required.
There is no account-count cap: one, two, ten or twenty-five accounts use the
same code path; auto-aliases run `acct01` through `acct999`.

Two front ends sit on this pool:

- **Librarian admin console (built into Babel):** **Admin → Source Z → Account
  pool & downloads left**. Add one or many e-mail/password pairs, see usable
  downloads left for every account, probe/reset/re-login/remove slots, and the
  existing automatic switch runs inside each download job.
- **Standalone Account Desk:** a small loopback-only browser app for working
  without the full Library UI (`AccountDesk.cmd` / `zlib_accounts_ui.py`).

## Files and state

| Path | Purpose |
|---|---|
| `zlib_accounts.py` | Pool library + `add/import/list/probe/reset/remove/pick/download` CLI |
| `zlib_accounts_ui.py` + `AccountDesk.cmd` | Standalone local browser desk (127.0.0.1) |
| `test_zlib_accounts.py` | Offline contract tests with a fake `zlib` executable |
| `test_zlib_accounts_ui.py` | Offline HTTP tests for the desk and legacy admin routes |
| `data/zlib-accounts/account_pool.db` | SQLite pool state (aliases, numeric quota, blocks, errors) |
| `data/zlib-accounts/accounts/<alias>/session.json` | CLI session for that account (secret; never copied into the DB) |
| `data/zlib-accounts/accounts/<alias>/config.json` | Optional per-account CLI settings written by the CLI |
| `zlib_live.db` | Existing metadata/fetch cache, unchanged |

By operator choice, the local pool DB stores the e-mail/password pair in
plaintext in `account_credentials` so the desk can re-login later. Passwords are
never returned by any API or written to the audit log. Cookies, remix keys and
the live CLI session stay only in each account's `session.json`.

## State machine

| State | Meaning | Leaves state when |
|---|---|---|
| `available` | enabled, not blocked, quota unknown or `daily_remaining > 0` | selected for a download; server rejection blocks it |
| `blocked` (`server_limit`) | CLI exited 1 with a quota message, even if `profile` still reports 5/10 | `blocked_until` passes, counter drop is observed, or operator runs `reset` |
| `blocked` (`quota_zero`) | `profile` reported `daily_remaining <= 0` | estimated reset boundary passes or counter drop is observed |
| `exhausted` | known quota with remaining 0 and block already expired | next probe reports remaining > 0 |
| `disabled` | operator disabled the slot | re-enabled in the DB |
| `signed_out` | last CLI result was exit 3 (stored in `last_error_code`, not a block) | next successful probe/login |

Rotation order is least-recently-used (`last_used_at`, then `added_at`). Every
successful download decrements the cached quota by one and increments the used
count. The pool keeps the highest `daily_amount` the server has reported
(`reported_used`). A lagging profile that only trails local download
decrements does not raise the cached allowance back up; once the server reports
a count below that high-water mark, the drop is treated as a rollover and the
raw profile values replace the cache, even for an unblocked account on the same
local date.

## Limit detection

Rotation happens only when the CLI result is definitive and before any bytes
were transferred:

| CLI outcome | Action |
|---|---|
| exit 0 with valid JSON | success; keep account, decrement cached quota |
| exit 1 + quota wording on stderr | `mark_quota_hit` (`server_limit`), try next account in same job |
| exit 3 (signed out / revoked session) | `last_error_code=signed_out`, try next account in same job |
| exit 4 (network) | record error, **do not rotate**, raise `network` |
| timeout / cancelled | **do not rotate**, mark outcome uncertain, raise `timeout`/`cancelled` |
| exit 1 with any other upstream error | **do not rotate**, record error, raise `upstream` |

Quota wording is matched case-insensitively after ANSI stripping. Covered
forms include `Daily download limit reached`, `Daily limit reached`,
`Download limit exceeded`, `You have reached your (daily) download limit`,
`limit of books you can download`, `No more downloads left`, `too many
downloads`, `daily downloads exhausted`, and `limit of N books/downloads`.
The exit code gate prevents a network timeout, auth failure or rate-limit
message from blocking an account.

Z-Library's EAPI profile exposes no reset timestamp. The block boundary is
therefore estimated as the next local `reset_hour:reset_minute` (default
`21:00`, matching the observed UTC reset window) with a minimum block (default
300 s). If a later probe observes a
server-reported `daily_amount` below the previous server high-water mark, the
rollover is accepted immediately, whether or not the account was blocked.
Override the estimate when the real reset window is known.

## Automatic reset-window probe

The legacy live service and the standalone Account Desk start a lightweight
background scheduler with the account pool. Each day it waits for the configured
reset boundary, then force-probes every enabled account using the raw
`zlib profile --json` response. The first probe runs five seconds after the
boundary and retries every ten seconds for sixty seconds, so a reset that lands
slightly after the top of the hour is still picked up. With the server
high-water rollover logic, the fresh raw counters replace the cached values and
the dashboard reflects the restored allowance without a manual **Probe all**
click.

`admin_snapshot()["auto_probe"]` reports `enabled`, `running`, `window_start`,
`window_end`, `interval_seconds`, `last_probe_at` and `last_error`. The scheduler
is process-local and idempotent; service shutdown joins it cleanly. Set
`SWARMHOLLER_ZLIB_AUTO_PROBE=0` to disable it. The window can be tuned with the
delay, window and interval variables below; `reset_hour` and `reset_minute`
describe local time, so use the local equivalent of the observed UTC boundary
on a host outside UTC.

## Setup: any number of accounts (ten-account example)

The pool has no fixed count. Use one, two, ten or twenty-five aliases; the
admin console and standalone desk both accept single adds and bulk paste.

Run from the project root. The interactive form hides the password and never
puts it in shell history:

```powershell
$py = ".\.venv\Scripts\python.exe"

& $py zlib_accounts.py add acct01 --email "acct01@example.com"
& $py zlib_accounts.py add acct02 --email "acct02@example.com"
& $py zlib_accounts.py add acct03 --email "acct03@example.com"
& $py zlib_accounts.py add acct04 --email "acct04@example.com"
& $py zlib_accounts.py add acct05 --email "acct05@example.com"
& $py zlib_accounts.py add acct06 --email "acct06@example.com"
& $py zlib_accounts.py add acct07 --email "acct07@example.com"
& $py zlib_accounts.py add acct08 --email "acct08@example.com"
& $py zlib_accounts.py add acct09 --email "acct09@example.com"
& $py zlib_accounts.py add acct10 --email "acct10@example.com"
```

Each command prompts `Account password (not stored):`, runs
`zlib login --email ... --password ...` with
`ZLIB_DATA_DIR=<root>/accounts/<alias>`, verifies `session.json`, then calls
`zlib profile --json` to cache the quota. Passwords are passed to the CLI as
argv for that one login process (the CLI offers no stdin flag) and are not
written anywhere by this module.

Non-interactive variants:

```powershell
# Password from an environment variable you set in the current process only
$env:ACCT_PASSWORD = "..."
& $py zlib_accounts.py add acct01 --email "acct01@example.com" --password-env ACCT_PASSWORD

# One password line on stdin
Get-Content .\acct01-password.txt | & $py zlib_accounts.py add acct01 --email "acct01@example.com" --password-stdin

# Import an existing Netscape cookie file instead of a password login
& $py zlib_accounts.py add acct01 --cookies C:\secure\acct01-cookies.txt

# Adopt the operator's existing signed-in CLI session without re-login
& $py zlib_accounts.py import acct01 --session-file "$env:USERPROFILE\.config\zlib\session.json"
```

`--domain <url>` overrides the login domain. With no explicit domain the pool
resolves one shared login domain in this order: `SWARMHOLLER_ZLIB_DOMAIN` /
`ZLIB_DOMAIN` environment, saved `pool_settings.domain`, the `domain` field of
an existing pool session, then the operator's default `~/.config/zlib/session.json`.
The resolved value is passed as `--domain https://z-lib.gd` to every `login`
(add and re-login) and saved after a successful login, so new isolated accounts
do not fail with "domain is not configured".

## Verify and operate

```powershell
# Table of all slots: state, used/limit/remaining, blocked-until, last error
& $py zlib_accounts.py list

# Machine-readable summary (same shape exposed to the admin API)
& $py zlib_accounts.py --json list

# Re-read every slot with `zlib profile --json` (forced)
& $py zlib_accounts.py probe

# Re-read only stale/unprobed/expired slots
& $py zlib_accounts.py probe --stale-only

# Show which account the next download will use, without marking it used
& $py zlib_accounts.py pick
& $py zlib_accounts.py --json pick

# Retry a blocked or signed-out account now; or clear every block
& $py zlib_accounts.py reset acct01
& $py zlib_accounts.py reset

# Standalone download wrapper: rotates on quota/signed-out errors and prints
# the CLI's JSON result on stdout
& $py zlib_accounts.py download "97781234:abcdef1234567890" --dir downloads\zlib

# Pass extra zlib download flags after --
& $py zlib_accounts.py download "97781234:abcdef1234567890" --dir downloads\zlib -- --send-to-kindle
```

Expected healthy list output:

```text
acct01       available  0/10 used, 10 remaining
acct02       available  5/10 used, 5 remaining
...
10 enabled, 10 available, 0 blocked, 0 exhausted; 95/100 remaining
```

## Standalone Account Desk (local browser UI)

Double-click `AccountDesk.cmd` (or run the Python command below). It binds
`127.0.0.1:8765` (or the next free port up to 20 higher), opens the browser, and
serves a compact account manager:

```powershell
& .\.venv\Scripts\python.exe zlib_accounts_ui.py
# optional flags: --port 8765 --root data\zlib-accounts --binary <path> --no-browser
```

Features:

- add one account with alias (optional, auto `acctNN`), e-mail, hidden password
  field with show toggle; login runs immediately and populates quota;
- bulk paste `email,password` one per line for as many accounts as wanted;
- table of every slot with e-mail, status, used/limit, **downloads left**,
  block boundary, last error and per-row Probe / Reset / Re-login / Remove;
- Probe all, Reset all, plaintext local credential backup for re-login;
- Add / Probe / Reset / Re-login / Remove never return the password.

Local HTTP routes (loopback only): `GET /api/accounts`, `POST /api/accounts`,
`POST /api/accounts/<alias>/{probe,reset,relogin}`, `DELETE
/api/accounts/<alias>?purge=1`, `POST /api/probe-all`, `POST /api/reset-all`.

## Babel / Swarmholler integration

`zlib_live.Config` gained `accounts_root` (default
`<root>/data/zlib-accounts`, env `SWARMHOLLER_ZLIB_ACCOUNTS`). `ZlibLive`
auto-loads a pool when `account_pool.db` exists and has enabled accounts; it
also hot-loads a pool created after the service started on the next
profile/search/download call. With no pool file the old single-account path is
unchanged.

| Operation | Pool behaviour |
|---|---|
| `profile()` | Probes due slots (`profile_ttl`, unprobed, expired block), aggregates `daily_used/limit/remaining` over usable known slots; blocked slots contribute 0 remaining |
| `check_download_admission()` | Rejects `quota_exhausted` only if no slot is available after one due probe; if every slot is signed out raises `signed_out` |
| `download()` | `_download_with_pool()` selects least-recently-used available slot, runs the CLI with that slot's `ZLIB_DATA_DIR`, rotates inside the same job on quota wording or exit 3, then verifies the downloaded file exactly as before |
| `search()` | Picks an available slot, falls back to any enabled slot when all are quota-blocked (search does not spend quota), rotates on signed-out/quota rejection |
| `status(admin=True)` / `admin_check()` | Adds an `accounts` object: totals plus per-slot public state; `admin_check` force-probes every slot |
| Member `status(admin=False)` | Unchanged five keys; exact quota/account details remain admin-only |

### Librarian admin console

The same account pool is built into **Admin → Source Z** in `LiveAdmin.tsx`
(no separate app needed):

- **Account pool & downloads left** panel: add one e-mail/password (alias
  optional) or paste many `email,password` lines; no account-count limit.
- per-account table: alias, e-mail, status chip, **downloads left** (usable),
  reported used/limit, block boundary/last error, and Probe / Reset / Re-login /
  Remove actions; global Probe all and Reset all.
- top **Total downloads left** stat aggregates usable quota across the pool.
- the same download path rotates automatically on server-limit wording or
  signed-out exit; the admin table updates on the next refresh/probe.

Babel forwards only after its admin-role check, host-locally with the
loopback-admin header; passwords never appear in responses or audit rows.

| Babel admin route (`/api/v2` prefix) | Legacy loopback route | Purpose |
|---|---|---|
| `GET /admin/live/accounts` | `GET /api/admin/live/accounts` | Pool snapshot with e-mail + `has_password` (never password) |
| `POST /admin/live/accounts` | `POST /api/admin/live/accounts` | Add `{alias?,email,password}` and sign in |
| `POST /admin/live/accounts/probe-all` | same legacy path | Probe every slot |
| `POST /admin/live/accounts/reset-all` | same legacy path | Clear all blocks/errors |
| `POST /admin/live/accounts/<alias>/probe` | same legacy path | Re-read quota |
| `POST /admin/live/accounts/<alias>/reset` | same legacy path | Clear block/error and re-probe |
| `POST /admin/live/accounts/<alias>/relogin` | same legacy path | Login again from saved local credentials |
| `DELETE /admin/live/accounts/<alias>?purge=1` | same legacy path | Remove row, saved credentials and session folder |

No change to `zlib_live.json` flags is needed: `search_enabled` and
`downloads_enabled` still gate the feature. One pool-wide download slot and the
per-member rolling-day cap still apply; rotation changes which account spends
quota, not those limits. The default cap is **10 per member per day** (Source Z
admin can change it). Each member can have a personal override in Admin →
Members; the row shows only `Downloads used / limit used` (e.g. `Downloads 0 /
10 used`), with remaining and refresh time in the tooltip/dialog, and the
member menu can set 0–1000 or reset to default. Admin-role users are unlimited:
their row shows `∞` instead of the limit, and the member search shows an `∞`
allowance. The legacy service enforces the override via
`X-Swarmholler-Live-Limit` on status and `client_limit` on zlive jobs; Babel
always overwrites any browser-supplied value.

The per-user allowance is a rolling 24-hour window: it refreshes 24 hours
after that user's first still-active download (`reset_at` in allowance /
`client_usage`), not at a fixed midnight boundary. `client_usage.reset_at` is
exposed to the admin console as the member's `liveResetAt`.

Example admin response fragment:

```json
{
  "signed_in": true,
  "quota": {"known": true, "remaining": 19, "limit": 30},
  "accounts": {
    "total": 3, "enabled": 3, "available": 2, "blocked": 1,
    "exhausted": 0, "disabled": 0, "quota_known": 3, "unknown_quota": 0,
    "remaining": 19, "limit": 30, "used": 11, "can_try": 2, "signed_out": 0,
    "accounts": [
      {"alias": "acct01", "state": "blocked", "used": 5, "limit": 10, "remaining": 5,
       "blocked_until": "2026-12-22T00:00:00+00:00", "block_reason": "server_limit",
       "last_error_code": "quota_exhausted", "last_error": "Error: ... Daily download limit reached"}
    ]
  }
}
```

The per-slot `last_error` is redacted (URLs, e-mail-like values, paths, IPs
and secret assignments are stripped) and truncated to 360 characters.

## Tuning

| Environment variable | Default | Effect |
|---|---|---|
| `SWARMHOLLER_ZLIB_ACCOUNTS` | `<project>/data/zlib-accounts` | Pool root (also `--root`) |
| `SWARMHOLLER_ZLIB_BIN` | PATH / WinGet link | `zlib` executable (also `--binary`) |
| `SWARMHOLLER_ZLIB_RESET_HOUR` | `21` | Local hour of estimated quota reset and auto-probe boundary |
| `SWARMHOLLER_ZLIB_RESET_MINUTE` | `0` | Local minute of estimated quota reset |
| `SWARMHOLLER_ZLIB_MIN_BLOCK` | `300` | Minimum seconds a quota-blocked slot stays blocked |
| `SWARMHOLLER_ZLIB_AUTO_PROBE` | `1` | Force-probe all accounts around the reset window |
| `SWARMHOLLER_ZLIB_AUTO_PROBE_DELAY` | `5` | Seconds after the reset boundary before the first probe |
| `SWARMHOLLER_ZLIB_AUTO_PROBE_WINDOW` | `60` | Seconds to keep retrying after the first probe is due |
| `SWARMHOLLER_ZLIB_AUTO_PROBE_INTERVAL` | `10` | Seconds between probes inside the window |
| `SWARMHOLLER_ZLIB_CACHE` | `<root>/zlib_live.db` | Existing metadata cache path |
| `SWARMHOLLER_ZLIB_STAGE` | `<root>/downloads/.zlive-staging` | Existing download stage |

If the observed reset is e.g. 21:00 UTC and the host runs in UTC, set
`SWARMHOLLER_ZLIB_RESET_HOUR=21`. The setting applies to both the standalone
CLI and the in-process adapter.

## Failure playbook

| Symptom | Check | Action |
|---|---|---|
| `no account with remaining quota` | `zlib_accounts.py --json list` | Wait for `blocked_until`, run `reset <alias>` to force a retry, or add accounts |
| Slot shows `signed_out` | `probe acctNN` | Re-run `add acctNN --email ...` (same alias is rejected while it exists; `remove acctNN` first without `--purge`, or login directly with `ZLIB_DATA_DIR=<dir> zlib login`) |
| Login fails | stderr from `add` (redacted) | Check credentials/domain; failed `add` removes the new directory and inserts no row |
| Pool not used by service | `data/zlib-accounts/account_pool.db` exists with rows; admin `accounts.enabled > 0` | Call admin Check now or restart the live service; hot-load checks on next operation |
| All accounts block at the same `used` count below limit | `last_error` shows the server wording | That is the early-stop case; slots stay blocked until the configured reset boundary or `reset` |
| Download timed out / network failed | Job failed with `timeout`/`network` | Outcome uncertain; not rotated automatically, inspect staging and quota, then retry deliberately |

## Tests

```powershell
& .\.venv\Scripts\python.exe -m unittest test_zlib_accounts -v
& .\.venv\Scripts\python.exe -m unittest test_zlib_accounts_ui -v
& .\.venv\Scripts\python.exe -m unittest test_zlib_live -v
```

`test_zlib_accounts.py` uses a fake `zlib` executable and never contacts
Z-Library or reads real credentials. It covers isolated logins, path-safe
aliases, failed login cleanup, quota parsing, the 5/10 early-stop block, block
expiry, observed counter rollover, round-robin selection, decrement-to-zero,
in-job rotation, signed-out rotation, non-rotation on generic/network errors,
all-blocked admission failure, and the standalone `download` wrapper.
