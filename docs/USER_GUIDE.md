# Swarmholler user guide

Swarmholler is a local search engine for books and papers. It builds SQLite indexes from Anna’s Archive database dumps and other catalogs. You can search them offline from a browser or terminal.

When you pick a file, Swarmholler can look up which torrent contains it, fetch the pieces it needs, and check the result against the catalog hash. For papers with a DOI, it can also look for an open-access PDF via OpenAlex.

## Run the home Wi-Fi library (Windows)

Double-click **`Swarmholler.cmd`** (or run it from a Command Prompt). With no arguments it starts the listener on `0.0.0.0:8743`, opens the local page on this PC, and prints the addresses to share. If the registered loopback task (`Swarmholler Library (loopback 8743)`) is already answering, the launcher opens that existing page instead. The task is the PC's boot-time loopback service; the launcher is the manual LAN option.

```text
http://127.0.0.1:8743/
LAN: http://<LAN-IP>:8743/
Files: <repository>\downloads
Keep this window open. Press Ctrl+C to stop.
```

The `LAN` line is this PC's Wi-Fi IPv4 address. Keep the Command Prompt window open while people are using the library. Devices on an allowed client network open that `http://…:8743/` link in a phone, tablet, or laptop browser — no domain, account, or app is needed. If the address changes after a reboot, run `ipconfig | findstr /i "IPv4"` or read the new `LAN:` line printed by the launcher. The local machine uses loopback `127.0.0.1`; real LAN and worker addresses belong in the untracked `docs/local/deployment-notes.md`.

When launched with `--serve` or `--open`, the service writes rotating logs to `logs\swarmholler-server.log` and `GET /api/health` reports tunnel availability and its last error. Use `--allow-net CIDR` if the LAN is not a local `/24`.

How a download works:

1. Search a local catalog on the web page.
2. Choose **Download book** (or **Download open PDF**). The job is queued on this PC; up to two transfers run at once.
3. The **Downloads** panel polls the server and shows the live bar, bytes, speed, and ETA. Torrent transfers show a percentage and ETA once the file size is known; open-PDF links use a moving bar until the response size is known. While a torrent job is active the panel notes that speed follows seed availability and that ETA is only an estimate; each active torrent card repeats the short version. A client can cancel its own queued or active job with `DELETE /api/jobs/<id>` and its client token.
4. The payload transfer runs on **SG-01** by default. For BitTorrent, the `.torrent` manifest, the selected file index, live progress, and the finished file bytes all travel through one dedicated SSH tunnel per job. SG-01 runs `aria2c` as the unprivileged `swarmholler` account inside a private temporary directory; the household connection never contacts a tracker, DHT node, or peer. Open-access PDF lookups and fetches use the same tunnel with `curl` on SG-01. The verified bytes are streamed back over the tunnel and written/hash-checked into `downloads\` on this PC.
5. If a catalog only offers `LIT`, `MOBI`, `AZW`, `AZW3` or `FB2`, the PC makes an EPUB from the verified book. It makes a PDF from a `DjVu` file. The original, hash-verified file stays in `downloads\`. The new file is the one that each device gets, so it opens in Apple Books on iPhone. [How it is made](../babel/README.md#books-in-other-forms).
6. **Alternate copy** is PC-side only until it becomes a paper. The PC downloads the large SciMag ZIP into a private `downloads\.swarmholler-*\` staging directory, checks its size, scans the ZIP members in place, and extracts only the PDF whose MD5 matches the catalog. The ZIP is deleted immediately after extraction, before the job is marked ready, and that staging file is never exposed at `/api/jobs/<id>/file`. The device receives only the small `<md5>.pdf`. The same immediate-delete rule runs on failure or when `--keep-hours 0` disables the normal retention window.
7. When the job is ready, the browser that queued it automatically receives that final device-ready file from `downloads\`. If a phone blocks the automatic handoff, tap **Save file** in Downloads; the same URL serves the same final file. The endpoint supports HTTP range requests, so interrupted transfers can resume.

The converter is found automatically at `C:\Program Files\Calibre2\ebook-convert.exe` (or anywhere on `PATH`; set `SWARMHOLLER_EBOOK_CONVERT` to override it). If Calibre is missing or conversion fails, the job reports an error instead of handing the phone the unusable legacy file.

The queue survives page reloads in the same browser and is stored in `swarmholler-jobs.db`. Jobs that had not started yet are requeued after a restart; jobs that were already running are marked failed on the next launch. Asking for the same mapped book while its file is still in `downloads\` reuses the existing device-ready file instead of downloading it twice. Older queued `.lit` results are retired on startup so requesting the book again runs the EPUB conversion. Each browser gets its own client token, and `GET /api/jobs` requires that token or a client header, so other people's queues do not appear in your Downloads panel. On Windows the listener takes an exclusive port binding, and a second process on the same queue database is refused before it can touch live jobs.

Two cleanup rules apply:

- **Immediate staging cleanup (alternate copies):** the large source ZIP is an intermediate file. It is removed as soon as extraction finishes, before the PDF becomes available, and also on transfer/extraction failure, server restart, or when retention is disabled. `intermediate_bytes` and `intermediate_cleared` in the job API record how large the archive was and that it is gone. This rule never waits for the 24-hour timer.
- **Delivered-file retention (all ready files):** a background sweeper runs every 60 seconds and removes a final file once its `expires_at` time passes: by default **24 hours after it became ready**, or **24 hours after the last completed download to a phone, tablet, or laptop**, whichever is later. Only a response that reaches the final byte of the file resets the 24-hour clock; a partial range or probe does not. For alternate copies this timer applies only to the extracted PDF, never to the deleted ZIP. The original `.lit`/legacy source for a converted EPUB is removed together with the delivered `.epub`.

Active HTTP responses hold a lease, so cleanup skips a final file while it is still being sent. The job row is kept with status `expired` (the API returns `410` for its file URL and the UI shows it as **Cleaned up**); requesting the same book again creates a fresh job and downloads it again. Expiry is persisted, so files that became due while the server was stopped are swept on the next launch.

## Dedicated SG-01 download tunnel

All payload transfers use the unprivileged `swarmholler-worker` SSH alias by default. The remote `authorized_keys` entry forces the worker program, so the local side invokes only:

```text
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 -- swarmholler-worker
```

The SG-01 side is installed at `/usr/local/lib/swarmholler/sg_worker.py` and needs `aria2c` and `curl`. The worker creates private per-job directories under the system temp root, removes them after each job (and sweeps stale ones at startup), and exposes no control port. Each aria2c run uses `--bt-max-peers=128 --bt-max-open-files=256 --bt-request-peer-speed-limit=10M --bt-tracker-interval=30` to seek more peers when the swarm is slow, and the worker terminates its aria2c child on every exit path (including a dropped SSH channel) so a timed-out job cannot leave an orphan downloader behind. For peer availability, `aria2c` listens on SG-01 TCP/UDP `51413-51420`; those are the only ports added to SG-01's UFW rules for this worker. It uses SG-01's normal outbound network, so all tracker, DHT, peer, OpenAlex, and publisher traffic for a job originates from SG-01, not the household IP. The local `downloads\` file, Calibre conversion, phone delivery, and 24-hour cleanup stay on this PC. See `docs/WORKER.md` for deployment, protocol, limits, and rollback.

Configuration:

- `--tunnel-host swarmholler-worker` (default) selects the unprivileged forced-command SSH alias used for the dedicated per-job tunnel. The `sg-01` root alias is retained only for the explicit deploy/rollback tool.
- `--tunnel-host local` (or `SWARMHOLLER_TUNNEL_HOST=local`) bypasses the tunnel for local testing.
- `SWARMHOLLER_TUNNEL_HOST` is the environment equivalent for processes started outside the launcher.
- `SWARMHOLLER_SSH` overrides the SSH executable if needed.

Scope: the tunnel covers job payload egress for web downloads and the `--get`, `--doi`, `--scimag` CLI modes. Local catalog searches, already-cached manifests, and the separate bulk `aa_sync.py` / `mirror_manifests.py` index-maintenance tools keep their existing network paths. An uncached manifest fetched on demand by `releases.cached_manifest()` also uses the existing metadata path; pre-fetch manifests before starting a download if metadata egress must be SG-01-only too.

Useful launcher variants:

```bat
Swarmholler.cmd --serve --port 8743
Swarmholler.cmd --serve --output-dir "D:\Books"
Swarmholler.cmd --serve --timeout 1800
Swarmholler.cmd --serve --keep-hours 48
Swarmholler.cmd --serve --tunnel-host swarmholler-worker
Swarmholler.cmd --serve --host 127.0.0.1
```

- `--host 127.0.0.1` disables LAN access and makes the page local-only.
- `--output-dir` changes where the PC stores downloaded books; it defaults to `downloads\` beside the program.
- `--timeout` is the base per-transfer limit in seconds (default `600`) for mapped files, alternate archives, and open-file jobs. Peer transfers also get a seed-friendly budget of `min(6 h, max(--timeout, 300 + 60 × size in MiB))` seconds (a 22 MiB book gets 1,620 s); set `SWARMHOLLER_MAX_TRANSFER_SECONDS` to change the cap. See `retrieval.torrent_timeout()`.
- `--keep-hours` sets the final-file auto-clean window in hours (default `24`). A completed device download restarts the window. Use `0` to keep ready files until you remove them manually. It does not postpone the immediate deletion of alternate-copy source archives.
- `--tunnel-host` selects the dedicated download server SSH alias (default `swarmholler-worker`). Use `local` only for local testing.
- `--jobs-db` points the queue at a different SQLite file.

The page validates the `Host` and same-origin `Origin` headers so a random public website cannot drive the local download queue. Clients must be on loopback or one of the local `/24` networks by default; use `--allow-net CIDR` to permit another LAN. It does not add user accounts. Job listings and cancellation require the browser's client token, while job-by-ID and file URLs remain capability links.

If the phone cannot open the link, confirm both devices are on the same Wi-Fi network, the Wi-Fi profile is **Private**, and Python is allowed through Windows Firewall on Private networks:

```powershell
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -match 'python' } |
  Get-NetFirewallRule | Select-Object DisplayName,Enabled,Direction,Action,Profile
```

A router with client/AP isolation blocks phone-to-PC traffic even when the firewall is open. Autostart is the Windows scheduled task, not a Startup-folder shortcut. Install or replace it with `ops\windows\install-task.ps1` (see `docs/OPERATIONS.md`). Running both the task and a second server can conflict on the queue or port; the service now refuses a second owner instead of damaging live jobs.

## Read and keep books in The Library of Babel

The Library of Babel is for members. Each book that you find has these actions. On a small screen, some of them are behind the three dots.

| Action | Result |
|---|---|
| **Read** | The cover shows at once, and the book opens when its file is there. From then on it is in your vault. |
| **Add to vault** | The book goes into your vault. You can close the page. |
| **Download** | The file goes to your device. The page then offers "Add to vault". If you do not use this offer, nothing goes into your vault. |

Your **vault** is on your profile page. It holds the books that you added and the files that you uploaded.

- **Private and public.** Each book starts as private: only you and the administrators can see it. The switch in its row makes it public for all members, or private again, at any time. The menu and the page of the book can also do this.
- **Public books of other members.** You can read or download them at once. "Add to vault" keeps the book in your vault without using your space. Corrections in the library, such as a better title or a better file, reach your book by themselves. If you change the details, only you see your changes. If the other member removes the book, you keep your own private copy, with your place and your notes.
- **Covers.** A book shows the cover from its own file. If the file has none, the library designs one. A new book gets its cover a short time after it arrives.
- **Details.** In "Edit details", press the loupe in the field of the title. It shows the editions of the book; what your file prints has a yellow mark. Press an edition to fill in the year, the publisher and the ISBN. If the file has a wrong name or none, press the loupe while it glows: the book is then found by its own words. [How it works](DEEP_INDEX.md#a-book-that-recognises-itself).
- **Books on their way** are at the top of the vault. If a book does not arrive, it stays there with the reason and "Try again".
- **Formats.** The reader opens PDF, EPUB and text. MOBI, AZW, AZW3, LIT and FB2 become EPUB, and DjVu becomes PDF. This also happens to your own uploads, without a click. You can download other formats, but not read them here.
- **Devices.** Your place and your notes are the same on all your devices.
- **Read in your language.** In a book, press 文A and select a language: the translation then stands in the lines of the page. Press it again for the original. Hold a sentence to see its original words. Right-click 文A, or hold it on a touch screen, for the settings: the language, the typeface, the size and the original between the lines. You can change the language of each book three times. If a published translation is in the library, the names follow it, and its cover stands in the settings. If not, press the glowing loupe there to look for one.
- **A word in all your books.** The search finds the words on the pages of your books too. On the search page these books stand under **Local**, after the titles, each with its line. In the reader they stand under the finds of the open book. If this book has many finds, press the covers at the lower edge. [How it works](BOOK_PAGES.md).
- **Ask an agent.** Connect Claude or a different agent in **Agents** on your profile page. It searches and reads your books, and lays its answer on the page Reading: books, each with a reason and a line. If your library has little about a topic, the agent also searches the catalogues outside, and shows you which books can come: they stand below the answer as pale covers. Press a cover to add the book to your vault. With the switch **Add to vault**, your agent does this itself. It can then also keep pages of museums and magazines as private articles in your vault, for topics that are too new for books. [How it works](AGENT_DESK.md).
- **X-ray.** Press the sign beside 文A: the people, places, groups, works and terms of the book get a fine line. Tap a name to see who it is, what the book said until now, and where else it stands. It tells nothing that comes later. A work or an author has its books in the card: tap a cover to read it, or the plus to add a book that you do not have. Right-click or hold the sign for the settings and the list of all names. With a translation, it speaks the same language, and it goes on by itself when you translate a book for the first time. If you switch it off, it stays off, also for the next books.
- **Look at what the library suggests.** Once a week, the page Reading can show books that the books you read cite, or new books on a topic that your agent searched. Press a cover to add the book. If you add nothing, the library suggests less often. To take a suggestion away, select **Remove** in its menu.
- **Stylus or Apple Pencil.** Touch the page and write; you do not have to choose a tool first. The line follows your pressure. The eraser end or the button on the side erases. Swipe with a finger to turn the page.
- **Mouse.** Choose a tool; the pointer is then that tool, and the line starts at its tip. When the mouse rests, only a small mark stays, so that you can read. Hold the right button to erase, with any tool or none. Hold Shift for a straight line.
- **Sticky strips.** Take the strips in the bar and tap a line: a coloured tab then stands out of the book beside it. Drag over words or a paragraph for a long strip. Tap a strip again to take it off. Hold the tool to choose the colour, and Short or Long. The end of a strip leads back to its page. On a phone, the ends are small tabs at the edges of the screen: tap one to go there, or slide along them to read what they mark.
- **On a phone.** Swipe quickly to turn the page. Drag slowly to look at the edge of the book with your strips, or pull down for your bookmarks. Android phones read in full screen. On an iPhone, add the library to the Home Screen for this.
- **Shapes.** A rough circle or oval and an almost straight line become even when you lift the pen. For a wave, a triangle or a box, hold the pen still at the end; you can then pull the shape larger. Undo brings back what you drew.

## Prerequisites

| Platform | Needed |
|---|---|
| Windows workstation (primary) | Python 3.11+ (measured on 3.14.7), `aria2c` on `PATH`, Windows OpenSSH plus the configured `swarmholler-worker` alias for remote payloads, Calibre `ebook-convert` for legacy formats, optional `pdfinfo` for stricter open-file validation, free disk for staging/finals |
| macOS/Linux developer CLI | Python 3.11+ with SQLite FTS5, curl; `aria2c` for manifest inspection and peer transfers; optional DuckDB, `orjson`, `isal` from `requirements.txt` |
| Remote worker node | Python 3, `aria2c`, `curl`; unprivileged account; TCP+UDP worker listen range allowed; optional `nice`/`ionice`; see `docs/WORKER.md` |

Operator documentation: [operations](OPERATIONS.md), [worker](WORKER.md), [security model](SECURITY.md), [architecture](ARCHITECTURE.md), [toolchain](TOOLCHAIN.md), and the UI guide in `docs/UI.md`. The sanitised blind-review topology is in `topology-handover-20261221/`.

## Try it

On macOS or Linux you’ll need Python 3.11+ with SQLite FTS5 and curl. You can fetch an open-access paper before building any indexes.

```sh
git clone https://github.com/itom123/swarmholler-AA.git
cd swarmholler-AA
./swarmholler --doi 10.21105/joss.00024
```

That asks OpenAlex where to find the [corner.py paper](https://doi.org/10.21105/joss.00024) and saves a PDF in `downloads/`.

To try offline search, build the starter catalog. Our first build put 11.86 million records in a 1.71 GiB SQLite file. Allow about 11 GiB free during the build, including 4.5 GB of metadata downloaded over HTTPS.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install duckdb==2.0.1
.venv/bin/python fetch.py
.venv/bin/python build.py
./swarmholler --author 'Le Guin' --title darkness
./swarmholler --open
```

At this point you can unplug the network and keep searching. The starter catalog combines a [Z-Library snapshot through August 2022](https://huggingface.co/datasets/P1ayer-1/annas-archive-index) with Project Gutenberg. DuckDB reads the Parquet files during import. SQLite FTS5 handles search.

## Glossary

| UI / README term | API / code term | Meaning |
|---|---|---|
| Download book | `file` | One file selected from a mapped torrent release |
| Alternate copy | `scimag` | Large SciMag ZIP downloaded on the PC; matching PDF extracted, archive deleted |
| Download open PDF | `open` | DOI resolved through OpenAlex and fetched from an open HTTPS location |
| All local / D0 | `catalog=all` | Aggregate local search; D1–D5 and optional D7 are individual catalogs |
| Alternate copy source | `intermediate_*` fields | PC-only archive staged, verified, then removed before ready |
| SG-01 | `swarmholler-worker` / deploy `sg-01` | Remote worker node; runtime uses the forced-command unprivileged alias, deploy tool uses admin alias |

## Why does a 200 kB paper need a 639 MB download?

Take [this BMJ paper about swallowed coins](https://doi.org/10.1136/bmj.b5066). The [SciMag index](../GUIDE.md#other-indexes) maps its DOI to record 44,768,452 and an MD5. The PDF is 200,751 bytes. It lives in `libgen.scimag44768000-44768999.zip`, a 639,239,745-byte ZIP inside a torrent covering 100,000 paper IDs.

Swarmholler checks the torrent manifest against the archived infohash, requests the one ZIP, then checks the PDFs inside against the expected MD5. It keeps the matching PDF and discards the ZIP. That’s a lot of bandwidth for a paper that fits on a floppy.

Other collections have one file per book. Some use a hash as the filename. Others use a numeric ID. The two LibGen fiction collections share 945 torrent filenames. Each of those names refers to two different torrents. That’s why the [resolver](../releases.py) cares which collection a record came from.

A catalog hit can outlive every seed. The hash tells you whether you got the expected bytes. It can’t make somebody come online.

## How much should I download?

| What you want | Where to start |
|---|---|
| Search Anna’s February 2026 snapshot without building an index | [Optional online search via Scry](../GUIDE.md#search-the-hosted-snapshot). Requires a key and sends your query to Scry. |
| Add LibGen, Sci-Hub DOI lookups and book-to-torrent mappings | [Selected tables from Anna’s export](../GUIDE.md#import-annas-archive-metadata), about 1.73 GiB compressed |
| Search the original book and journal indexes locally | [Import one shard at a time](../GUIDE.md#expand-the-local-search-index). The 24 compressed shards take about 260 GB. Leave room for the SQLite indexes too. |
| Add arXiv, IACR ePrint or SciMag | [Other indexes](../GUIDE.md#other-indexes) |
| Inspect a manifest or retrieve a file | [Download commands and privacy notes](../GUIDE.md#save-a-file) |

Open **Local index coverage** in the browser or run `python3 inventory.py` to see what’s actually on your machine. The collections overlap. Adding up their row counts will give you an impressively wrong answer.

## Credits and upstreams

Swarmholler is a fork of [emberian/swarmholler](https://github.com/emberian/swarmholler), maintained here at [itom123/swarmholler-AA](https://github.com/itom123/swarmholler-AA).

- **[heartleo/zlib](https://github.com/heartleo/zlib)** (MIT) — the Z-Library command-line tool behind the Source Z live search and download lane. It is an external CLI dependency, not vendored code; [zlib_live.py](../zlib_live.py) calls its JSON interface. This deployment ships `v0.0.18`.
- **[bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass)** (MIT, © 2026 Bilal Abdullah Gürşen) — the React/WebGL glass controls used by the live search page and by The Library of Babel. Version `4.0.3`, vendored at commit `38ed8b9b2792e80cc6878230f395318a9c1d4d61` with [one local change](UPSTREAMS.md#local-changes) in `live-ui/src/components/liquid-glass/` and `babel/frontend/src/components/liquid-glass/`.
- **[deusyu/translate-book](https://github.com/deusyu/translate-book)** (MIT) — the rules for a faithful translation and the form of the glossary, for the [translation in the reader](TRANSLATION.md). It comes through the fork [itom123/translate-book](https://github.com/itom123/translate-book), which follows its parent by itself.
- **[smartscripts-nl/dynamic-xray](https://github.com/smartscripts-nl/dynamic-xray)** (GPL-3.0) — the idea and the rules for names of the [X-ray](XRAY.md), a plugin for KOReader. We follow it through the fork [itom123/dynamic-xray](https://github.com/itom123/dynamic-xray).

Licence texts and attribution: [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). Machine-readable pins: [upstreams.lock.json](../upstreams.lock.json). Update procedure and drift check: [docs/UPSTREAMS.md](UPSTREAMS.md) and `python tools/check_upstreams.py`.

Swarmholler is an independent project unaffiliated with Anna’s Archive.
