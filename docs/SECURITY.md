# Security model

## Exposure

The service is a plaintext HTTP LAN/local service with no user accounts. The scheduled task on this PC binds it to loopback. Running `Swarmholler.cmd` without `--host` historically bound all interfaces; prefer `--host <LAN address>` or `--host 127.0.0.1`.

By default, non-loopback clients are accepted only from a local `/24`; `--allow-net CIDR` replaces that LAN default. The `Host` header must be local, a private/non-global IP literal, or an explicitly allowed machine name. POST/DELETE require JSON and same-origin `Origin`/`Sec-Fetch-Site` evidence when the browser sends it.

## What a reachable allowed client can do

- Search local catalogs and call remote lookup (`POST /archive`), subject to a per-IP rate limit (one start per 2 s, 60/hour). Remote lookup can spend the operator's upstream credit.
- Queue jobs; queueing does not require a client token, but `GET /api/jobs` and `DELETE /api/jobs` require a nonblank client identifier.
- Read `GET /api/jobs/<id>` and fetch `GET /api/jobs/<id>/file` if it knows the 122-bit job ID. These are capability links and are not client-token checked. Job IDs are not enumerable through the list route without a client token.
- Read `/api/info`, `/api/health`, `/status`, `/catalogs`, and `/search`.

There is no TLS and no authentication. Do not expose the port to an untrusted network. A reverse proxy with TLS and authentication can be added outside this service if the LAN assumption changes.

## Host vs user checks

`Host` allowlisting mitigates DNS rebinding. Same-origin checks stop an unrelated public website from driving the queue through a browser on the LAN. Neither is an authentication layer, and neither stops a non-browser client that can route to the port. Client allowlisting is the network boundary.

## Secrets

- `SCRY_API_KEY` or `~/.scry-key` is read by the workstation process for explicit remote lookup. It is sent as a Bearer token only to the fixed HTTPS upstream gateway. It is not placed in logs or job rows.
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

## The reader in the Library of Babel

- The engine is a download with a fixed commit and one checksum over all files. If a file does not match, nothing is installed.
- Its content policy lets it talk to the library only, so it cannot send a book elsewhere. It answers only to a signed-in member.
- A newer version comes in by itself after a day, a comparison with its commit, a check of what its code asks for, and a test in Chrome. The check finds plain requests for more power, not hidden ones. [READER.md](READER.md#newer-versions-of-folio) has the limits.
- Books, places and notes are in the browser, in databases with the account number in their name. Signing out removes them when the account has everything.
- Each request for the shelf names its account. The server refuses it if another member is signed in.
- The database shows which books a member reads. [READER.md](READER.md) has the details.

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

## Z-Library live lookup

- The CLI runs with fixed argument arrays (`shell=False`, no stdin); queries starting with `-` and malformed book ids are refused before any process starts.
- Members receive normalised rows only: upstream `url`, `cover` and `download_url`, profile identity fields, mirror domains, paths and raw errors are dropped or redacted server-side. Admin routes are loopback-only.
- Downloads land in a private staging folder; the path must resolve inside it, the size must match, the extension must be on the allowlist with matching magic bytes, and SHA-256 is recorded before atomic publish.
- No raw query text is logged; live events keep a query hash, result count, duration and exit class.
