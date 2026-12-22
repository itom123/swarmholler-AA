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
