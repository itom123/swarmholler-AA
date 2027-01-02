# Security model

## Exposure

The service is a plaintext HTTP LAN/local service with no user accounts. The scheduled task on this PC binds it to loopback. Running `Swarmholler.cmd` without `--host` historically bound all interfaces; prefer `--host <LAN address>` or `--host 127.0.0.1`.

By default, non-loopback clients are accepted only from a local `/24`; `--allow-net CIDR` replaces that LAN default. The `Host` header must be local, a private/non-global IP literal, or an explicitly allowed machine name. POST/DELETE require JSON and same-origin `Origin`/`Sec-Fetch-Site` evidence when the browser sends it.

## What a reachable allowed client can do

- Search local catalogs and call the Deep Index (`POST /archive`), subject to a rate limit for each client (one start per second, 60/hour). The Deep Index spends the operator's upstream credit. Through Babel, each member also has a daily budget ([DEEP_INDEX.md](DEEP_INDEX.md)).
- Queue jobs; queueing does not require a client token, but `GET /api/jobs` and `DELETE /api/jobs` require a nonblank client identifier.
- Read `GET /api/jobs/<id>` and fetch `GET /api/jobs/<id>/file` if it knows the 122-bit job ID. These are capability links and are not client-token checked. Job IDs are not enumerable through the list route without a client token.
- Read `/api/info`, `/api/health`, `/status`, `/catalogs`, and `/search`.

There is no TLS and no authentication. Do not expose the port to an untrusted network. A reverse proxy with TLS and authentication can be added outside this service if the LAN assumption changes.

## Host vs user checks

`Host` allowlisting mitigates DNS rebinding. Same-origin checks stop an unrelated public website from driving the queue through a browser on the LAN. Neither is an authentication layer, and neither stops a non-browser client that can route to the port. Client allowlisting is the network boundary.

## Secrets

- `SCRY_API_KEY` (the environment, or the Windows user settings) or `~/.scry-key` is read by the workstation process for explicit remote lookup. The launcher removes the variable from each service, so that no program that a service starts gets it. It is sent as a Bearer token only to the fixed HTTPS upstream gateway. It is not placed in logs or job rows.
- The worker node holds no application API token. The workstation holds the SSH credentials through the existing alias/agent.
- The converter receives a copy of the service environment. Do not run untrusted conversions in an environment containing unrelated secrets; a future hardening step should pass a minimal environment and a Windows Job Object memory cap.

## Data integrity

- Catalogued peer files are verified by expected size and MD5 before hard-link publication.
- Alternate archives are fingerprint-checked, opened without using member paths, scanned for one digest-matched PDF, and the archive is removed before ready.
- Open-file jobs have no catalog digest; validation is structural (PDF header, EOF in last 4 kB, optional `pdfinfo`). A structurally valid wrong file is possible by design.
- Digest equality is catalog consistency, not proof of safety or authorship.

## Known residual risks

- Same-user maintenance scripts can write stores and media directly.
- Archive/converter parsers are complex C/Python surfaces; only the archive parser is tightly constrained by a pinned release.
- Job-store cleanup and remote worker lifecycle are designed for one trusted operator, not hostile local users.
- Runtime payload jobs use the unprivileged `swarmholler-worker` forced-command key. The administrative `sg-01` alias still exists for explicit deploy/rollback operations and its credential should remain tightly controlled.

## Scans in the Library of Babel

- The OCR engine, the model and the PDF renderer are downloads with a fixed version and SHA-256. A file that does not match is deleted and never started.
- PDF files from members are opened by the renderer in a separate process with a time limit. That process and the engine do not receive the settings or keys of the worker.
- The engine listens on the loopback address only, on a random port, with a new random key at each start.
- The model reads text from a file that a member supplied. This text is marked as untrusted for the model service, like all other document text.

## Books in other forms in the Library of Babel

[How it works](../babel/README.md#books-in-other-forms).

- A book file is untrusted. Calibre, the DjVu decoder and the two EPUB programs each run in a process of their own, with a time limit and low priority. They get a copy in a temporary folder. They are not in a sandbox: they have the rights of the worker.
- The decoder comes from one fixed address with a fixed SHA-256 for each package. The address gets no data about the library.
- The [reader](#the-reader-in-the-library-of-babel) opens the new EPUB with the same rules as any other EPUB.
- A link in a DjVu file is kept only if it goes to a page of the file, or if it is a web or mail address.

## The reader in the Library of Babel

- The engine is a download with a fixed commit and one checksum over all files. If a file does not match, nothing is installed.
- Its content policy lets it talk to the library only, so it cannot send a book elsewhere. It answers only to a signed-in member.
- A newer version comes in by itself after a day, a comparison with its commit, a check of what its code asks for, and a test in Chrome. The check finds plain requests for more power, not hidden ones. [READER.md](READER.md#newer-versions-of-folio) has the limits.
- Books, places and notes are in the browser, in databases with the account number in their name. Signing out removes them when the account has everything.
- Each request for the shelf names its account. The server refuses it if another member is signed in.
- The database shows which books a member reads. [READER.md](READER.md) has the details.

The page police watches public books and the private books of an administrator. Of a private book of another member it keeps nothing: no picture, no number.

The server accepts a report only from a member who can read the book. It checks each number, writes each picture anew, and stops at 300 pages and 40 pictures for each member a day. A report never says who read the page. Reports, pictures and cases stay on the PC. The gate refuses a repair that has words, titles or names of a book in it.

The agents of the police get an environment without keys and tokens. The repair agent has no shell and no network: it can read and change its own copy of the repository, run the tests of the reader, and photograph the pages of its case.

## Translation and X-ray in the Library of Babel

- **What leaves the computer:** if a member translates a book, the words of the pages in view, of two turns ahead and one back, and the title and the author go to the language model. The name of the member and the file do not.
- **A line that a member looks for beyond the book** goes to Scry, with no name of the member. For the other editions, the line, the title, the author and the language also go to the language model. This occurs only after a press on the glowing loupe, or with a search while Index glows. Scry can keep the words that it was asked. A private item without an ISBN, a DOI and a publisher has no glow, and the server refuses its words. Handwriting and tablet notes are never asked for.
- **The [books of a name](XRAY.md#names-that-lead-to-books)** come from this computer: the library and the local indexes. A member sees only their own books and the public ones. The title and the family name of the author go to Scry only after a press on the glowing loupe, and never for a name in a private paper.
- **The names of a [published translation](TRANSLATION.md#names-as-published)** are counted in the books of this library first. Scry gets the titles of the published translation, the name of the author and up to 600 forms of names only after a press on the glowing loupe. It gets no sentence, and no name of the member. The server refuses this for a private paper. The language model gets the title, the author, and the names with one line about each.
- **A book that [recognises itself](DEEP_INDEX.md#a-book-that-recognises-itself)** sends two or three sentences of the file to Scry, with no title, no file name and no name of the member. This occurs only after a press on the glowing loupe in "Edit details". An item of the kind "book" can do this also before it has details, because a scan without a name is the reason for the function. A private item of a different kind without an ISBN, a DOI and a publisher cannot. The plain loupe sends the title and the author to Open Library, the Library of Congress and Crossref, the same as the worker does.
- **An [agent](AGENT_DESK.md)** gets words of books only if a member connected it. These words then go to the service that runs the agent, which the member selected. The key opens one address, `/api/v2/mcp`, and no other. It can read and lay an answer on the shelf, and add books only with the switch below. The library keeps only the SHA-256 of a key and never writes a key in a log. An agent sees the books that its member can see, without personal papers, theses, handwriting and notebooks. Words in a book can be an instruction from a stranger: the library tells the agent not to follow them, and its tools can do no damage if it does. Limits: 90 questions in one minute for a key, 600,000 letters in one day for a member, eight keys.
- **The [search of all catalogues](AGENT_DESK.md#the-search-of-all-catalogues)** sends the wordings of the agent to Copies if it is on, and to Scry if the member switched on the Deep Index for this agent. It sends no words of a book and no name of the member. The address `/wide` of the catalogue service answers only this computer, and refuses a request that a proxy forwarded. The agent gets no file sum, no place and no name of a release. A private book or a personal paper is never named, also if a catalogue has a book with the same title.
- **An agent can [add books](AGENT_DESK.md#how-a-book-comes)** only if the member switched on **Add to vault** for it. The server looks at this switch for each call. The agent gives the id of a work that the library found for the same member in the last 14 days, and never an address, a file sum or a file. So an instruction in a book can, at most, add books from the catalogues to this vault: 20 in one day, each with the checks of an upload. They are on the page Reading and in the log of changes (`order.added`, with the agent). Nothing is deleted or replaced. The page of the member can add a work without the switch, with the session and the CSRF token as for each other change.
- **The [suggestions](AGENT_DESK.md#the-library-suggests-by-itself)** come from the bibliographies of the books that a member read or marked, and from the wordings that their agents searched in the last 90 days. The library looks only in its own catalogues, so nothing leaves this computer. Only this member sees them. An administrator has no page for them.
- **An agent can [keep a web page](AGENT_DESK.md#web-pages)** only with the same switch. It names an address, and the library loads it through the worker abroad, so that the site sees neither the member nor this home. Only `https` with a public name and the usual port is possible: no number as a host, no name inside a house, no user name, no other port. The tunnel does its usual test of the host for the address, for each redirect and for `robots.txt`. A load has at most 5 MB and 15 seconds, two run at the same time, and a member has 20 a day. The address `/page` of the catalogue service answers only this computer. The page becomes plain words in an EPUB: no script, no style, no form, no picture and no link of the page stays. A kept page is always private: the server refuses each request to publish it, and a trigger in the database ignores each other way.
- **The [search in the pages of all books](BOOK_PAGES.md)** stays on this computer. It sends nothing. A member finds only their own books and the public ones, and an administrator finds no more than that.
- **The index of a book needs its whole text.** If a member translates a book or switches on its [X-ray](XRAY.md), the text of the book goes to the language model once, in parts. If the member took the X-ray off, this waits until more than a few pages are translated. The index stays on this computer for all members who can read the book. A book that nobody translates or looks into sends nothing.
- A member gets a translation or an index only for a book that they can read, and a translation only in a language that they selected for it. Each request names its account, like the shelf.
- The words of a book are data. The prompt says so, and the answer can only become plain letters in a picture of the page: it has no tags, no links and no code. The server refuses an answer that is much longer than its sentence, or that begins with other words.
- New rules from translate-book cannot have an address or hidden letters, and pass CI first. The API key stays on the server.
- Nothing of the plugin Dynamic X-ray runs here. A change of its rules becomes an issue with the difference, and our own code changes in a pull request.
- A name in the index must stand in the book, and a name with an address or a sign of code is dropped. The card shows it as text, never as HTML.
- The typefaces are downloads with a fixed version and SHA-512. The reader takes them from this server only.
- Each member has a limit of new letters for each day, and three changes of the language for each book.

## Original pages in the Library of Babel

An EPUB is a set of web pages from a stranger. The server draws them to print the [original pages](READER.md#original-pages) of a book. It also lets the reading engine set the book, to compare the text. Both occur only in a closed Chrome (`babel/closed_browser.py`):

- **It reaches nothing.** Our code answers each request from the one book or from the files of the engine, or refuses it. Chrome cannot find the address of any server. WebRTC does not ask our code. Thus it is removed from each page that runs scripts, and the profile forbids its direct connections. No port is open, because a pipe controls Chrome. `test_babel_pages.py` prints a made-up book that asks a server on the same PC for pictures, styles, fonts and frames. A script also tries to call a port on the same PC. The test fails if one request or one packet arrives.
- **It knows nothing.** Each start has a new profile, which is deleted at the end. The process does not receive the settings or keys of the worker.
- **Scripts of a book do not run.** They are switched off, and the content policy allows only the pictures, styles and fonts of the book.
- **The engine's code runs on the server only here,** never in Node or in a process of the library. It can load only its own files and the one book. It returns only text: the words and the names of the pictures. If this answer is wrong, a book is printed without need or stays a text. Before each book, the engine must set a small made-up book. If it cannot, nothing is decided and all books wait.
- **Limits:** 50,000 files and 4 GB for one book, 64 MB for one of its files, 16 MB for one of its pages, 70 MB for one answer. No file is read beyond the size that it states. The parts of a print may use 100 MB and 4 times the size of the EPUB. On Windows, the process and its Chrome may use 4 GB of memory. The comparison ends after 5 minutes, the print after 20 minutes. One book at a time, with low priority, in a process that ends with the worker. XML entities are not followed. A locked (DRM) book is refused.
- **The PDF** has the access rule of its item. Its links lead to pages of the book, or to `http`, `https` and `mailto` addresses.
- **Members with the same file share one print.** A member who adds a file can thus learn that the library already had it. Nothing tells who has it.
- **The risk that stays** is a flaw in Chrome itself. Its sandbox is on. It is the browser that is installed on the PC, so keep that one up to date.

## Covers in the Library of Babel

The picture of a [cover](../babel/README.md#covers) comes from the file of a stranger. The worker finds it in a child process with the same limits for memory and time as a print.

- **The closed Chrome draws it.** Our page can load only this one picture. The server stores and sends only the new WebP pictures, never the picture from the file. SVG pictures are refused.
- **A cover has the access rule of its file.** The server checks it on each request. A browser that got a cover can keep it, but no cache between the browser and the server can (`private`). The address has no secret: without a session it gives nothing.
- **Little is asked outside.** For a book without a cover in its file, the worker asks Open Library, the Internet Archive and the picture address of a bookshop for [the cover of the edition](../babel/README.md#covers-from-outside). It sends an ISBN, or a title and an author, and nothing about members. The pictures are data of strangers: only the closed browser opens them.

## The vault in the Library of Babel

[VAULT.md](VAULT.md) describes the parts.

- Each new item is private. Only its owner or an administrator can make it public.
- A member reads and changes only their own arrivals. For an arrival of another member, the answer is the same as for one that does not exist.
- A member does not learn that another member has a private file. If two members have the same file, each one has an item of their own, and the answers have no hint of the other one. The server takes a book from another member only if that item is public.
- The browser gives the name of a result, never an address or a path. The server compares the name with fixed patterns and gets the file only from the job service on this PC.
- The title, the authors and the other details of a found book come from the browser. The server keeps them as text without control characters and with a limit for the length. The path of a stored file has only the id of the item and the file type.
- Each file has the same checks as an upload: type, size and space. The checks for the space and the new item are in one transaction, so two files at the same time cannot go over the limit.
- The daily limit of the member also applies here. A member can have 100 books on their way at most.
- A copy of an uploaded book is a hard link, so two items share the same bytes. No code writes into a stored file. To delete one item removes only its own name of the file.
- The log has the id of an arrival, not its title. The database shows which books a member asked for.

## The backup of the GitHub repositories

[REPOSITORIES.md](REPOSITORIES.md) describes the parts.

- **Only the owner has access,** not each administrator. The owner is the account that `admin_cli.py` made first. All other persons get 404, also for addresses that exist.
- **It cannot change anything on GitHub.** One module starts all commands and accepts only reading ones.
- **The login** goes only to the `git` and `gh` commands that talk to GitHub, in their environment.
- **Nothing from a repository runs.** The copies have no working files, hooks are off, and only HTTPS to `github.com` is allowed. Submodules are not followed.
- **The copies are not encrypted.** The folder is open only to the Windows account of the owner and the system. A person who takes the disk can read it, also the private repositories.

## Z-Library live lookup

- The CLI runs with fixed argument arrays (`shell=False`, no stdin); queries starting with `-` and malformed book ids are refused before any process starts.
- Members receive normalised rows only: upstream `url`, `cover` and `download_url`, profile identity fields, mirror domains, paths and raw errors are dropped or redacted server-side. Admin routes are loopback-only.
- Downloads land in a private staging folder; the path must resolve inside it, the size must match, the extension must be on the allowlist with matching magic bytes, and SHA-256 is recorded before atomic publish.
- No raw query text is logged; live events keep a query hash, result count, duration and exit class.
