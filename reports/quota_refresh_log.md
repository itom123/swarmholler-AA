# Quota Refresh Observation Log

## 2026-12-22T18:00:06Z

- **Latest probe sample** (`ts_utc=2026-12-22T18:00:06+00:00`, all `exit=0`, `quota_known=true`):
  - `acct01`: `daily_amount=9`, `daily_allowed=10`, `daily_remaining=1`, `premium=false`
  - `acct02`: `daily_amount=10`, `daily_allowed=10`, `daily_remaining=0`, `premium=true`
  - `acct03`: `daily_amount=1`, `daily_allowed=10`, `daily_remaining=9`, `premium=true`
- **Previous sample** (`ts_utc=2026-12-22T17:57:41+00:00`): `acct01=9`, `acct02=10`, `acct03=1`; daily_amount values were identical to the latest sample.
- **Drop observed:** No account dropped. No drop bracket exists; the no-drop comparison bracket is `2026-12-22T17:57:41Z` to `2026-12-22T18:00:06Z` (2m25s).
- **Account success times** (`data/zlib-accounts/account_pool.db`, `accounts.last_ok_at`):
  - `acct01`: `2026-12-22T01:38:06Z` (16h22m00s before latest sample). Pool state: `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`.
  - `acct02`: `2026-12-22T15:57:08Z` (2h02m58s before latest sample). Pool state: `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`.
  - `acct03`: `2026-12-22T17:52:13Z` (0h07m53s before latest sample). Pool state: `block_reason=NULL`, `blocked_until=1970-01-01T00:00:00Z`.
- **zlive jobs** (`swarmholler-jobs.db`, `mode='zlive'`, all 6 `status='ready'`): `last_downloaded_at` values are `2026-12-21T19:13:25Z`, `2026-12-22T15:33:13Z`, `2026-12-22T15:33:14Z`, `2026-12-22T15:33:17Z`, and `2026-12-22T17:48:25Z`; one job created `2026-12-22T15:32:32Z` has `last_downloaded_at=NULL`. The earliest recorded zlive delivery was 22h46m41s before the latest sample. The jobs table has no account alias column and the job params contain no account alias, so these rows cannot be attributed to acct01/acct02/acct03 from the stored data.
- **Assessment:** Only two samples exist, 2m25s apart, and neither shows a drop. A server-side refresh was not observed, so there is no evidence yet to distinguish (a) a fixed UTC-clock reset from (b) a rolling 24-hour per-account reset. The `blocked_until=2026-12-23T00:00:00Z` values are local pool state, not an observed server reset. Continue hourly probing.

## 2026-12-22T19:00:04Z

- **Latest probe sample** (`ts_utc=2026-12-22T19:00:04+00:00`, all `exit=0`, `quota_known=true`):
  - `acct01`: `daily_amount=9`, `daily_allowed=10`, `daily_remaining=1`, `premium=false`
  - `acct02`: `daily_amount=10`, `daily_allowed=10`, `daily_remaining=0`, `premium=true`
  - `acct03`: `daily_amount=2`, `daily_allowed=10`, `daily_remaining=8`, `premium=true`
- **Previous sample** (`ts_utc=2026-12-22T18:00:06+00:00`): `acct01=9`, `acct02=10`, `acct03=1`.
- **Drop observed:** No account dropped. `acct01` and `acct02` were unchanged; `acct03` increased from 1 to 2 (remaining 9 to 8), consistent with one additional use between samples. No drop bracket exists; the no-drop comparison bracket is `2026-12-22T18:00:06Z` to `2026-12-22T19:00:04Z` (59m58s). An intervening reset followed by consumption cannot be ruled out from snapshots alone.
- **Account success times** (`data/zlib-accounts/account_pool.db`, `accounts.last_ok_at`):
  - `acct01`: `2026-12-22T01:38:06Z` (17h21m58s before latest sample). Pool state unchanged: `daily_used=10`, `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`.
  - `acct02`: `2026-12-22T15:57:08Z` (3h02m56s before latest sample). Pool state unchanged: `daily_used=10`, `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`.
  - `acct03`: `last_ok_at=2026-12-22T18:39:28Z` (20m36s before latest sample), updated from `2026-12-22T17:52:13Z`; `last_used_at=2026-12-22T18:07:24Z`, `daily_used=2`, `block_reason=NULL`, `blocked_until=1970-01-01T00:00:00Z`. `last_ok_at` is overwritten on success and therefore no longer preserves acct03's first success.
- **zlive jobs** (`swarmholler-jobs.db`, `mode='zlive'`, 7 rows all `status='ready'`): six `last_downloaded_at` values are `2026-12-21T19:13:25Z`, `2026-12-22T15:33:13Z`, `2026-12-22T15:33:14Z`, `2026-12-22T15:33:17Z`, `2026-12-22T17:48:25Z`, and `2026-12-22T18:07:24Z`; one row created `2026-12-22T15:32:32Z` and a new row created `2026-12-22T18:07:24Z` both have `last_downloaded_at=NULL`. The earliest recorded zlive delivery is now 23h46m39s before the latest sample (24h elapses at `2026-12-22T19:13:25Z`). Jobs still carry no account alias, so they cannot be attributed to a pool account from the stored fields.
- **Assessment:** No daily_amount decrease was observed in three samples spanning 1h02m23s. The acct03 increase is consumption, not a measured refresh; a reset masked by an intervening use remains possible. The current evidence still cannot distinguish (a) a fixed-time daily reset from (b) a rolling 24-hour per-account reset. Continue hourly probing.

## 2026-12-22T20:00:03Z

- **Latest probe sample** (`ts_utc=2026-12-22T20:00:03+00:00`, all `exit=0`, `quota_known=true`):
  - `acct01`: `daily_amount=9`, `daily_allowed=10`, `daily_remaining=1`, `premium=false`
  - `acct02`: `daily_amount=10`, `daily_allowed=10`, `daily_remaining=0`, `premium=true`
  - `acct03`: `daily_amount=2`, `daily_allowed=10`, `daily_remaining=8`, `premium=true`
- **Previous sample** (`ts_utc=2026-12-22T19:00:04+00:00`): `acct01=9`, `acct02=10`, `acct03=2`.
- **Drop observed:** No account dropped; all three `daily_amount` values were unchanged. No drop bracket exists; the no-drop comparison bracket is `2026-12-22T19:00:04Z` to `2026-12-22T20:00:03Z` (59m59s).
- **Account success times** (`data/zlib-accounts/account_pool.db`, `accounts.last_ok_at`):
  - `acct01`: `2026-12-22T01:38:06Z` (18h21m57s before latest sample), unchanged; `daily_used=10`, `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`.
  - `acct02`: `2026-12-22T15:57:08Z` (4h02m55s before latest sample), unchanged; `daily_used=10`, `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`.
  - `acct03`: `last_ok_at=2026-12-22T19:50:56Z` (0h09m07s before latest sample), updated from `2026-12-22T18:39:28Z`; `last_used_at=2026-12-22T19:50:55Z`, `daily_used=2`, `block_reason=NULL`, `blocked_until=1970-01-01T00:00:00Z`.
- **zlive jobs** (`swarmholler-jobs.db`, `mode='zlive'`, 7 rows): the earliest job changed from `ready` to `expired` at `2026-12-22T19:13:41Z`; its `last_downloaded_at=2026-12-21T19:13:25Z` now precedes the latest sample by 24h46m38s. The other six remain `ready`, with `last_downloaded_at` at `2026-12-22T15:33:13Z`, `15:33:14Z`, `15:33:17Z`, `17:48:25Z`, `18:07:24Z`, plus one `NULL`. No job carries an account alias, so the expired job cannot be assigned to acct01/acct02/acct03 from stored fields.
- **Assessment:** Four samples spanning 2h02m22s show no decrease for any account. Although the earliest recorded zlive delivery is now past 24 hours old, it is unattributed and therefore does not establish which account (if any) should have refreshed; the blocked pool accounts also have different `last_ok_at` times. Neither a fixed-time reset nor a rolling 24-hour per-account reset is established. Continue hourly probing.

### Operator working hypothesis — noted 2026-12-22T20:28:39Z

- Working hypothesis: **rolling/per-use expiry**, not a fixed daily reset. Watch whether `acct01`'s `daily_amount` decreases gradually as individual uses age out, rather than all usage clearing at midnight.
- Latest server profile at `2026-12-22T20:00:03Z` reports `acct01 daily_amount=9`, `daily_allowed=10`, `daily_remaining=1`; the local pool row still reports `daily_used=10`, `daily_remaining=0` as of the same run. Distinguish live server counters from stale local pool state in later entries.
- Discriminating observations: a rolling reset should lower `daily_amount` and raise `daily_remaining` incrementally, at times tied to earlier uses (for `acct01`, `last_ok_at=2026-12-22T01:38:06Z`); a fixed-time reset would clear balances together at the clock boundary (`2026-12-23T00:00:00Z` is the local `blocked_until`, not yet an observed server boundary). This remains a hypothesis until a counter drop is measured.

## 2026-12-22T21:00:04Z

- **Latest probe sample** (`ts_utc=2026-12-22T21:00:04+00:00`, all `exit=0`, `quota_known=true`):
  - `acct01`: `daily_amount=0`, `daily_allowed=10`, `daily_remaining=10`, `premium=false`
  - `acct02`: `daily_amount=0`, `daily_allowed=10`, `daily_remaining=10`, `premium=true`
  - `acct03`: `daily_amount=0`, `daily_allowed=10`, `daily_remaining=10`, `premium=true`
- **Previous sample** (`ts_utc=2026-12-22T20:00:03+00:00`): `acct01=9`, `acct02=10`, `acct03=2`.
- **Drop observed:** All three accounts dropped to `daily_amount=0` and `daily_remaining=10` in the same sample interval. Observed UTC transition bracket: `(2026-12-22T20:00:03Z, 2026-12-22T21:00:04Z]` (60m01s between samples). Each account moved 9→0, 10→0, and 2→0 respectively, with remaining moving 1→10, 0→10, and 8→10.
- **Account state at probe time** (`data/zlib-accounts/account_pool.db`; local pool rows were not rewritten by this read-only probe): `acct01 last_used_at=2026-12-22T20:51:40Z`, `last_ok_at=2026-12-22T20:56:58Z`, local `daily_used=9`, `daily_remaining=1`, `block_reason=NULL`, `blocked_until=1970-01-01T00:00:00Z`; `acct02 last_used_at=2026-12-22T15:57:08Z`, `last_ok_at=2026-12-22T20:27:38Z`, local `daily_used=10`, `daily_remaining=0`, `block_reason=quota_zero`, `blocked_until=2026-12-23T00:00:00Z`; `acct03 last_used_at=2026-12-22T20:51:55Z`, `last_ok_at=2026-12-22T20:56:59Z`, local `daily_used=3`, `daily_remaining=7`, `block_reason=NULL`, `blocked_until=1970-01-01T00:00:00Z`.
- **zlive jobs** (`swarmholler-jobs.db`, `mode='zlive'`, 8 rows: 1 `expired`, 7 `ready`): the previously expired earliest job still has `last_downloaded_at=2026-12-21T19:13:25Z`. Ready jobs have `last_downloaded_at` at `2026-12-22T15:33:13Z`, `15:33:14Z`, `15:33:17Z`, `17:48:25Z`, `18:07:24Z`, and `20:24:44Z`, plus two `NULL` rows created `15:32:32Z` and `20:40:04Z`. No row identifies an account alias.
- **Assessment:** The simultaneous full reset across three accounts with different usage levels and local success times contradicts the rolling per-use hypothesis and supports a fixed clock-aligned daily reset. Writing conclusion and scheduling stop.

## 2026-12-22T22:19:10Z — conclusion withdrawn

- **Ad hoc recheck** (`ts_utc=2026-12-22T22:19:10+00:00`, all `exit=0`, `quota_known=true`): `acct01`, `acct02`, and `acct03` each still report `daily_amount=0`, `daily_allowed=10`, `daily_remaining=10`. A direct raw `zlib profile --json` call for `acct01` returned the same counters.
- **Discrepancy:** The operator reports independent probing shows a different pattern. That conflicting evidence was not available when the fixed-time conclusion was written.
- **Assessment:** The fixed-time conclusion is withdrawn as overconfident. The `21:00:04Z` sample establishes only that these three accounts' `zlib profile` counters read zero at that time; it does not by itself prove the server's reset rule. A clock-aligned reset, delayed rolling expiry, or a counter/cache artifact remain candidates until the operator's measurements and these profile readings are reconciled. `STOP_SCHEDULE` is set to `false`.

## 2026-12-22T22:20:26Z — dashboard discrepancy reconciled; conclusion reinstated

- **Operator evidence:** Dashboard screenshot at about `22:18Z` shows `acct02` 10 left / 0 used, `acct01` 1 left / 9 used, `acct03` 7 left / 3 used; all marked last OK `22:18`, with next reset `2026-12-23T00:00:00Z` labelled a local estimate.
- **Pool database:** `acct01=(used 9, limit 10, remaining 1)`, `acct02=(0,10,10)`, `acct03=(3,10,7)`; `quota_checked_at`/`last_ok_at` were `2026-12-22T22:18:38Z` for acct01 and `2026-12-22T22:18:24Z` for acct02/acct03.
- **Raw profile:** `tools/quota_probe.py` at `2026-12-22T22:19:10Z` again returned `daily_amount=0`, `daily_remaining=10` for all three; a direct raw `zlib profile --json` call for acct01 returned the same.
- **Cause of mismatch:** `zlib_accounts.py:624-633` retains old `daily_used` and `daily_remaining` when a raw counter drops without a recognized rollover (`old.block_reason` absent and same local date). At 22:18 the unblocked acct01/acct03 raw zeroes were therefore discarded and the screenshot displayed their old 9/1 and 3/7 values; acct02 had old `block_reason=quota_zero`, so its 10→0 drop was accepted and it displayed 0/10. `last_ok_at` is updated even when the counters are retained. The `00:00` reset time is a local estimate from configured defaults, not server data.
- **Assessment:** The screenshot is consistent with local counter-retention behavior and does not contradict the raw server readings. The fixed-time daily reset conclusion is reinstated; `STOP_SCHEDULE` is `true` again. Keep the residual caveat that raw profile zeroes could be a cache artifact.
