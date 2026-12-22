# Z-Library multi-account switcher

`zlib_accounts.py` turns the stock `heartleo/zlib` CLI (v0.0.18) into a pool of
independent accounts. Each account has its own absolute `ZLIB_DATA_DIR`; the CLI
stores `session.json` there, so profiles never overwrite each other and the
operator's default `~/.config/zlib` session is untouched.

The Babel / Swarmholler live adapter (`zlib_live.py`) consumes the same pool.
Once the pool contains at least one enabled account, every live download walks
the pool in least-recently-used order and switches account inside the same job
when the CLI reports a server-side limit. No UI or API change is required.

## Files and state

| Path | Purpose |
|---|---|
| `zlib_accounts.py` | Pool library + `add/import/list/probe/reset/remove/pick/download` CLI |
| `test_zlib_accounts.py` | Offline contract tests with a fake `zlib` executable |
| `data/zlib-accounts/account_pool.db` | SQLite pool state (aliases, numeric quota, blocks, errors) |
| `data/zlib-accounts/accounts/<alias>/session.json` | CLI session for that account (secret; never copied into the DB) |
| `data/zlib-accounts/accounts/<alias>/config.json` | Optional per-account CLI settings written by the CLI |
| `zlib_live.db` | Existing metadata/fetch cache, unchanged |

The pool DB never stores passwords, cookies, e-mail addresses or profile names.
Login writes credentials only through the CLI into that account's directory.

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
count. A profile response that lags the download and reports a lower same-day
counter does not raise the cached allowance back up.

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
`00:00`) with a minimum block (default 300 s). If a later probe observes
`daily_amount` lower than the cached value while the account is blocked, the
rollover is accepted immediately. Override the estimate when the real reset
window is known.

## Setup: ten accounts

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

`--domain <host>` overrides the login domain. If `ZLIB_DOMAIN` is set in the
environment it is inherited by the child CLI.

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

No change to `zlib_live.json` flags is needed: `search_enabled` and
`downloads_enabled` still gate the feature. One pool-wide download slot and the
per-client daily cap still apply; rotation changes which account spends quota,
not those limits.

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
| `SWARMHOLLER_ZLIB_RESET_HOUR` | `0` | Local hour of estimated quota reset |
| `SWARMHOLLER_ZLIB_RESET_MINUTE` | `0` | Local minute of estimated quota reset |
| `SWARMHOLLER_ZLIB_MIN_BLOCK` | `300` | Minimum seconds a quota-blocked slot stays blocked |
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
& .\.venv\Scripts\python.exe -m unittest test_zlib_live -v
```

`test_zlib_accounts.py` uses a fake `zlib` executable and never contacts
Z-Library or reads real credentials. It covers isolated logins, path-safe
aliases, failed login cleanup, quota parsing, the 5/10 early-stop block, block
expiry, observed counter rollover, round-robin selection, decrement-to-zero,
in-job rotation, signed-out rotation, non-rotation on generic/network errors,
all-blocked admission failure, and the standalone `download` wrapper.
