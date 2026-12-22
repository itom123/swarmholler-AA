# Quota Refresh Conclusion — fixed-time daily reset

> **Status at 2026-12-22T22:20:26Z: reinstated as the best-supported conclusion.** The earlier withdrawal was based on the operator reporting a conflicting probe. The dashboard screenshot supplied afterward shows local pool values, not a second raw server reading. The discrepancy is explained by the pool's own counter-retention branch: on a raw counter decrease for an unblocked account, it discards the new reading and retains the old `daily_used` / `daily_remaining` while still updating `last_ok_at`. The raw `zlib profile --json` probes at `21:00:04Z` and `22:19:10Z` both returned zero usage for all three accounts.

**Conclusion:** Fixed-time daily reset (option a). The observed quota counters do not support a rolling 24-hour per-account reset (option b).

## Exact observed UTC transition bracket

`(2026-12-22T20:00:03Z, 2026-12-22T21:00:04Z]` — 60m01s between consecutive probe samples.

At `2026-12-22T20:00:03Z`, all accounts still reported used quota. At `2026-12-22T21:00:04Z`, all three reported zero usage and a full daily allowance.

## Evidence

| Account | 2026-12-22T20:00:03Z `daily_amount` / `daily_remaining` | 2026-12-22T21:00:04Z `daily_amount` / `daily_remaining` | Local `last_used_at` | Local `last_ok_at` |
|---|---:|---:|---|---|
| acct01 | 9 / 1 | 0 / 10 | 2026-12-22T20:51:40Z | 2026-12-22T20:56:58Z |
| acct02 | 10 / 0 | 0 / 10 | 2026-12-22T15:57:08Z | 2026-12-22T20:27:38Z |
| acct03 | 2 / 8 | 0 / 10 | 2026-12-22T20:51:55Z | 2026-12-22T20:56:59Z |

- All three accounts dropped to zero in the same hourly sample interval, despite different pre-reset usage levels (9, 10, and 2) and staggered local success times (01:38:06Z/15:57:08Z earlier, then 20:27:38Z, 20:56:58Z, and 20:56:59Z).
- A rolling 24-hour per-use expiry would release quota at different times for these different usage histories and would produce incremental decrements. No decrement occurred in the first four samples (17:57:41Z through 20:00:03Z); all accounts cleared together in the next interval.
- `swarmholler-jobs.db` has eight `zlive` rows (one `expired`, seven `ready`) with delivery timestamps spread from `2026-12-21T19:13:25Z` through `2026-12-22T20:24:44Z`, plus two `ready` rows without `last_downloaded_at`. Because no row carries an account alias, these jobs provide timing context only and cannot independently attribute downloads to pool accounts.
- The reset occurred near the top of the 21:00 UTC hour. The hourly sampling brackets it but cannot identify the exact second; the simultaneous clearing is the discriminator. Local `blocked_until=2026-12-23T00:00:00Z` values are application-side pool state, not the observed server reset instant.

## Reconciliation of the dashboard discrepancy

- The screenshot reports `acct01=9 used / 1 left`, `acct02=0 used / 10 left`, `acct03=3 used / 7 left`, with `last OK` at 22:18 for all three and an estimated next reset at `2026-12-23T00:00:00Z`.
- Those are **retained pool values**, not fresh server-reported nonzero quotas. In `zlib_accounts.py:624-633`, `refresh()` computes `counter_dropped` and `rolled`; when the raw counter drops, the old row is unblocked, and no rollover condition is recognized, it replaces the new values with `used = old.daily_used` and `remaining = old.daily_remaining`. It still writes `last_ok_at=now` at lines 645-647.
- At the 22:18 refresh, raw `daily_amount` was zero for every account. `acct01` (old 9 used, unblocked) and `acct03` (old 3 used, unblocked) therefore had their raw zeroes discarded and the screenshot shows their retained 9/1 and 3/7 values. `acct02` had been marked `quota_zero`; its raw 10→0 drop satisfied `old.block_reason and counter_dropped`, so the new 0/10 values were accepted. This matches the screenshot account-for-account.
- The database read at this review confirms `acct01=(9,10,1)`, `acct02=(0,10,10)`, `acct03=(3,10,7)` with `quota_checked_at`/`last_ok_at` around `22:18Z`; `daily_amount=0` from the independent raw probe at `22:19:10Z` is the current server counter.
- The displayed `2026-12-23T00:00:00Z` is `next_reset_at()` using the configured local `reset_hour`/`reset_minute` defaults (`zlib_accounts.py:214-215,399-408`), labelled "local estimate" in the UI. It is not a server-provided reset timestamp.
- Residual uncertainty: raw profile zeroes could themselves be a caching artifact; the screenshot does not establish that, because its nonzero values are reproducible from local retention logic. The fixed-time conclusion rests on the raw server counters clearing together, not on the dashboard estimate.

## Sampling summary

| Sample time (UTC) | acct01 amount / remaining | acct02 amount / remaining | acct03 amount / remaining |
|---|---:|---:|---:|
| 2026-12-22T17:57:41Z | 9 / 1 | 10 / 0 | 1 / 9 |
| 2026-12-22T18:00:06Z | 9 / 1 | 10 / 0 | 1 / 9 |
| 2026-12-22T19:00:04Z | 9 / 1 | 10 / 0 | 2 / 8 |
| 2026-12-22T20:00:03Z | 9 / 1 | 10 / 0 | 2 / 8 |
| 2026-12-22T21:00:04Z | 0 / 10 | 0 / 10 | 0 / 10 |

STOP_SCHEDULE: true
