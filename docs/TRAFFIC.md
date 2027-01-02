# One control for the background work

The worker has 17 kinds of background work and the details of new books. Each kind asks `babel/traffic.py` for a ticket before each piece of work: one book, 12 pages of a scan, one cover. It gives the ticket back after the piece. Thus work stops only at clean points, and nothing starts again from the beginning.

## The four states

Every 10 seconds the control looks at the PC and at the members.

| State | When | What can run | Heavy | Light |
| --- | --- | --- | --- | --- |
| `quiet` | No member for 10 minutes, load below 50 %, and it is the quiet time or nobody came for one hour | everything | 3 | 8 |
| `normal` | All other cases | ranks 1 to 3 | 2 | 4 |
| `busy` | Two or more members, or one member in the usual busy time, or load above 65 % | ranks 1 and 2 | 1 | 2 |
| `protect` | Less than 8 GB of free memory, less than 16 GB of virtual memory, load above 85 % for one minute, less than 50 GB on the drive of the library or 20 GB on the system drive | rank 1, light work only | 0 | 2 |

A stricter state starts at once. A calmer state starts only after 5 minutes without the reason, and then the control takes the strictest state that it saw in these minutes.

The control learns the quiet and the busy hours each day from the last 28 days (`traffic_hours`). Before there are 14 days, the quiet time is 05:00 to 11:00, and the busy time is 15:00 to 19:00 and 21:00 to 02:00.

## Who comes first

| Rank | Work |
| --- | --- |
| 1 `WAITED_FOR` | The book that a member has open, and original pages that a member asked for |
| 2 `ORDERED` | New books of a member from the last day, up to 40. A larger upload, an import and files from Google Drive have rank 3 |
| 3 `BETTER` | Details, covers, text of scans, conversions, full text, jackets |
| 4 `GROWS` | The search for covers and for the works that books mention, old gaps in the details, [suggestions](AGENT_DESK.md#the-library-suggests-by-itself) |

- `wanted_books` has the ranks 1 and 2. The control writes it, and each lane takes these books first.
- Lanes with the same rank take turns: who waits longest goes first.
- Work of rank 3 or 4 goes up by one rank for each 6 hours that it waits, but not above rank 2. The waiting times survive a restart.
- Heavy work that failed once runs alone.
- Reading, pages, searches and agents never need a ticket.

The backup of the repositories and the page police are programs of their own. They ask `traffic.may_run`. They wait in the states `busy` and `protect`. A backup that is late by 24 hours waits only in `protect`.

## The threads

The worker and all its children run on 8 of 24 threads: one third, from the second half of the list. `BABEL_WORK_THREADS` names other threads, for example `12-19` or `2,3,8-11`. With fewer than 8 threads there is no limit.

## Who is here

`presence` has one row for each member: the time of the last request and the last book that was opened. Requests that a page sends by itself, such as `client-state`, do not count. The server writes at most once a minute, and a locked database never stops a page.

## The first three days

After the first start the control only watches: all work gets its ticket, and `traffic_hours` counts what would have waited. After three days it begins by itself. `BABEL_TRAFFIC=on` starts it at once, `watch` keeps it watching, `off` stops it.

## For the admin

**Admin → Worker** shows the state with its reason and the work that waits. **Run everything now** opens all ranks for one hour, except in the state `protect`.

If the worker is silent for 2 minutes, all programs act as in the state `normal`.

Tests: `test_babel_traffic.py`.
