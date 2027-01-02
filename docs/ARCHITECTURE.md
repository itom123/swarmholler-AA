# Architecture (named companion to the sanitised handover)

The blind-review pack lives in `topology-handover-20261221/`. This page supplies the real names for operators; share only the sanitised pack externally.

## Components

- `swarmholler` — CLI entry point, local search, serve/open, download modes.
- `webapp.py` — `ThreadingHTTPServer`: static single page, JSON API, job routes, file Range delivery, status cache, client allowlist, health.
- `federation.py` — D0–D7 search orchestration, merge, hydration.
- `wide_search.py`, `book_names.py` — one question with several wordings to all local catalogues, for the agents of members: works, ranking, and a tested state for each work. Contract: [AGENT_DESK.md](AGENT_DESK.md).
- `web_page.py` — loads one public web page or PDF for an agent of a member, after the `robots.txt` of its site. Contract: [AGENT_DESK.md](AGENT_DESK.md#web-pages).
- `download_jobs.py` — `JobManager`: SQLite WAL job store, instance lock, thread-local connections, four workers (`WORKERS`) and one for Source Z, two conversions at a time, dedupe subscriptions, retention, cancel, stage timings, startup reconciliation.
- `retrieval.py` — manifest member selection and verified single-file transfer; peer timeout formula.
- `sg_tunnel.py` — per-invocation SSH client; typed errors; health/tunnel worker hash log.
- `seed_counts.py` — fresh seed counts of all releases each week, through the worker ([WORKER.md](WORKER.md#seed-counts)).
- `sg_worker.py` — remote one-shot protocol v1 worker; URL resolution guard, expected-size/disk checks, stall timer, slot locks, nice/ionice.
- `open_papers.py` — DOI → open-access PDF through metadata gateway and HTTPS candidates.
- `doi_form.py` — the one spelling of a DOI. It loads no other module, so Babel can use it without the download side: [going live](GOING_LIVE.md#what-a-run-does) restarts a service for each file that it loads, and waits for manual work if one of them is `sg_worker.py`.
- `scimag_fetch.py` — DOI → SciMag ZIP member extraction; archive never delivered.
- `ebook_convert.py` — makes an EPUB from LIT, MOBI, AZW, AZW3 and FB2, and a PDF from DjVu. `fb2_epub.py`, `epub_finish.py`, `epub_pack.py`, `djvu_tools.py`, `babel/djvu_pages.py` and `babel/format_lane.py` belong to it. Contract: [babel/README.md](../babel/README.md#books-in-other-forms).
- `fsutil.py` — atomic publish (hard link → rename) and retrying removal.
- `instance_lock.py` — per-queue OS lock.
- `zlib_live.py` — Z-Library live lookup: bounded runner around the `heartleo/zlib` CLI, normaliser, cache-first search, quota/sign-in status, reconciliation, verified `zlive` downloads. Contract: [ZLIB_LIVE.md](ZLIB_LIVE.md).
- `babel/ocr_queue.py`, `babel/ocr_engine.py`, `babel/ocr_render.py` — reading of scanned uploads on the local graphics card, with a durable queue. Contract: [babel/README.md](../babel/README.md#scans).
- `babel/cover_search.py`, `babel/cover_find.py`, `babel/weread.py`, `babel/cover_choice.py` — the cover of the same edition for a book whose file has none. Contract: [babel/README.md](../babel/README.md#covers-from-outside).
- `babel/excerpts.py` — moves an excerpt to the trash if the library has the whole book. Contract: [babel/README.md](../babel/README.md#excerpts-of-a-book-that-is-here).
- `babel/doubles.py` — decides which of two copies of one edition stays. Contract: [babel/README.md](../babel/README.md#second-copies-of-a-book-that-is-here).
- `babel/full_text.py`, `babel/text_layer.py` — read every page of a scan and put the words into the file. Contract: [babel/README.md](../babel/README.md#full-text-of-a-scan).
- `babel/remarkable.py`, `babel/published.py`, `babel/book_text.py` — new books from the folder of the reMarkable desktop app, sorted on this computer and compared with the library by their text. Contract: [babel/README.md](../babel/README.md#books-from-a-remarkable).
- `babel/cut_lane.py`, `babel/page_cut.py` — two-page scans become single pages without a change to the image, and each original is kept. Contract: [babel/README.md](../babel/README.md#two-page-sheets).
- `babel/reader_engine.py`, `babel/reading_shelf.py`, `babel/reader/` — the reader: a pinned engine that draws books in the browser, and one record for each member, file and form. Contract: [READER.md](READER.md).
- `babel/translator.py`, `babel/translation_api.py`, `babel/echoes.py`, `babel/precedent.py`, `babel/typefaces.py`, `babel/translate_book/` — the translation in the reader: the sentences of a page go to the language model once and are kept for all members, and the typefaces for the new lines come from this server. Contract: [TRANSLATION.md](TRANSLATION.md).
- `babel/traffic.py` — one control for all background work: four states of the PC and the members, and a ticket for each piece of work. Contract: [TRAFFIC.md](TRAFFIC.md).
- `babel/book_pages.py`, `babel/book_pages_lane.py` — the words on the pages of all books, in one local index that the worker keeps complete. Contract: [BOOK_PAGES.md](BOOK_PAGES.md).
- `babel/desk.py`, `babel/desk_keys.py`, `babel/desk_books.py`, `babel/desk_answers.py`, `babel/printed_numbers.py` — the library as a tool server for the agents of a member, and the answers that they lay on the shelf (tables `agent_keys` and `answers`). `babel/catalogues.py` marks what is here and keeps the works of a search (table `found_works`). `babel/orders.py` brings a work into the vault: it tries one copy after the other (table `orders`) and notes what each place did (table `way_results`). Contract: [AGENT_DESK.md](AGENT_DESK.md).
- `babel/xray.py`, `babel/dynamic_xray/` — the X-ray in the reader: the language model reads a book once and makes an index of its people, places and terms. The marks, the cards and the translator use it. Contract: [XRAY.md](XRAY.md).
- `babel/original_pages.py`, `babel/pages_lane.py`, `babel/epub_source.py`, `babel/epub_print.py`, `babel/closed_browser.py` — the original pages of an EPUB: a lane of the worker that finds the books which lose content in new type, and prints each one once as a PDF. Contract: [babel/README.md](../babel/README.md#original-pages).
- `babel/covers.py`, `babel/cover_lane.py`, `babel/cover_make.py`, `babel/cover_sense.py` with `babel/cover_model.json` — the covers: a lane of the worker that finds the cover of each book in its own file and makes it in four sizes. Contract: [babel/README.md](../babel/README.md#covers).
- `babel/vault.py`, `babel/arrivals.py` — the vault: one function that stores each file of a member, references to public books instead of copies, and the follower that brings found books from the job service into the vault. Contract: [VAULT.md](VAULT.md).
- `babel/reading_room.py` — metadata-only import of the Reading Room manifest into The Library of Babel, with local Chicago-style naming recommendations and no book-body reads.
- `babel/reading_room_sync.py` — scheduled Google Drive folder monitor: recursive metadata scan, baseline reconciliation, native exports, checksum-verified downloads, public item indexing, and local vault placement under `I:\The Reading Room\Incoming`.
- `babel/repository_lane.py`, `babel/repository_sync.py`, `babel/repository_copy.py`, `babel/repository_extras.py`, `babel/repository_commands.py`, `babel/repositories.py`, `babel/beta.py` — the backup of the owner's GitHub repositories: a process of its own under the worker, bare Git copies on another disk, and the rule that only the owner sees it. Contract: [REPOSITORIES.md](REPOSITORIES.md).

## Stores

- `*.db` SQLite catalogs and mappings; `archive_map.db` reverse member index (WAL); `swarmholler-jobs.db` operational queue; `manifests/` cached `.torrent` files; `aa-index/` pinned inputs/raw shards; `downloads/` final and staging media; `zlib_live.db` disposable live-lookup metadata cache (WAL) and `zlib_live.json` runtime flags; `logs/` rotating server log.
- Babel stores `babel/data/user-library.sqlite3` (items, files, enrichment suggestions, `upload_sessions`, `kept_books`, `file_editions`, `file_sums`, `arrivals`, `member_jobs`, `reading_room_assets`, `reading_room_remote_files`, `reading_shelf`, `reading_names`, `original_pages`, `covers`, `agent_keys`, `answers`, `found_works`, `orders`, `way_results`), keeps the printed pages in `babel/data/original-pages/` and the covers in `babel/data/covers/` (derived files), serves the Reading Room snapshot from `I:\The Reading Room`, and places future Drive uploads in `I:\The Reading Room\Incoming`. `00_Manifests/google_drive_index.json` is the monitored remote index; `babel/logs/reading-room-sync.log` is the monitor log.
- The backup of the repositories keeps its list and history in `babel/data/repositories.sqlite3` and the copies in `G:\Repository Backups`.

## Request flow

Browser → HTTP edge (host, origin, client allowlist) → federation search/hydration or `JobManager` → job store → resolver/manifest → SSH tunnel → remote worker (`aria2c` or `curl`) → stdout bytes → staging → verify → publish → ready/retention → ranged file delivery.

## Trust boundaries

1. LAN browser → plaintext HTTP service (no accounts).
2. Workstation → remote worker over SSH (fixed argv, validated alias).
3. Worker → public peer network / HTTPS hosts (untrusted bytes).
4. Provider metadata → URLs validated by syntax, DNS resolution/public-address check, pinned curl resolve.
5. Untrusted manifests/archives/legacy files → fingerprint, fixed output names, digest checks.
6. Same-user maintenance tools → direct store writes and locks.
7. Workstation → `zlib` CLI → Z-Library mirrors (the operator's signed-in account; untrusted JSON and files; members never see account data, hosts or upstream URLs).
8. Workstation → GitHub, only reading commands, with the login of this PC. Repository contents are data: nothing in a copy is checked out or started.
9. EPUB files and the code of the reading engine → a closed Chrome on the workstation (no network, a new profile each time, each request answered or refused by our code).

## Page police

The page police looks at translated pages in the real reader, and repairs the reader through a pull request when a page is damaged. It runs on the PC of the library, one round every ten minutes. [POLICE.md](POLICE.md) explains it.
