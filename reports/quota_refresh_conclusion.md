# Quota Refresh Conclusion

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

## Sampling summary

| Sample time (UTC) | acct01 amount / remaining | acct02 amount / remaining | acct03 amount / remaining |
|---|---:|---:|---:|
| 2026-12-22T17:57:41Z | 9 / 1 | 10 / 0 | 1 / 9 |
| 2026-12-22T18:00:06Z | 9 / 1 | 10 / 0 | 1 / 9 |
| 2026-12-22T19:00:04Z | 9 / 1 | 10 / 0 | 2 / 8 |
| 2026-12-22T20:00:03Z | 9 / 1 | 10 / 0 | 2 / 8 |
| 2026-12-22T21:00:04Z | 0 / 10 | 0 / 10 | 0 / 10 |

STOP_SCHEDULE: true
