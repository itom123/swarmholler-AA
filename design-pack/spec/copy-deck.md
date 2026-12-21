# Copy Deck — Local Index Find Engine (v2.0)

Every interface string. Bracketed tokens are filled at runtime from the service. Strings this design adds are marked **NEW**. The source of truth in code is `source/src/library/copy.ts`; change both together. Never replace tokens with real source names, collection names, record titles, authors, topics, counts or identifiers.

## 1. Box 01 · Search (B1–B5)

| Slot | Copy | Notes |
|---|---|---|
| Box number | `01` | Mono tag. |
| Eyebrow | `Local index` | Caps by CSS. |
| Eyebrow, D6 | `Remote lookup` | **NEW**. |
| Heading | `Search local records` | |
| Heading, D6 | `Search remote records` | **NEW**. Keeps the layout still when D6 is chosen. |
| Hint | `All words must match. Add * after a stem for prefix search, or paste a full checksum.` | `*` in bold. Hidden for D6. |
| Source control label | `Source` | Tabs (≥ 768 px) and select (phones). |
| Source option | `{sourceLabel}` | `All local`, `D1`…`D5`, `D6 · Remote` (globe icon), optional `D7`. |
| Phone switch | `Title and author` | **NEW**. Adds ` (n)` when n of the two fields hold words. |
| Remote notice title | `Leaves this PC · may use credits` | **NEW**. Amber callout title. |
| Remote notice | `This lookup is not local. Running a search sends the query to a remote service and may use account credits.` | D6 only. |
| Remote select 1 | `Collection` | `All collections`, `Collection A`, `Collection B`, `Collection C`. |
| Remote select 2 | `Format` | `All formats`, `Format A` … `Format G` (8). |
| Query field label | `{sourceLabel}` + `{queryLabel}` | Source label in bold; query label from 768 px. Default query label `Title, author or identifier`. |
| Query placeholder | `{queryPlaceholder}` | `Title, author or identifier` (All local), `Search D1` …, `Search remote lookup`. |
| Title label / placeholder | `Title` / `Any title` | Placeholder **NEW**. |
| Author label / placeholder | `Author` / `Any author` | Placeholder **NEW**. |
| Clear (in fields) | `Clear` | Accessible name of the kit's clear droplet. |

### Search button (**NEW** states)

| State | Label |
|---|---|
| Idle, ready | `Search` |
| Searching | `Searching` |
| Searched | `Searched` (with a tick) |
| Failed | `Try again` |

### Status line (in the frozen bar)

| State | Copy |
|---|---|
| First load, local | `Ready when you are.` |
| First load, D6 | `Remote lookup runs only when you press Search.` |
| Typed, not searched | `Ready. Press Search or Enter.` **NEW** |
| Searching | `Searching…` |
| Page change | `Loading page {n}…` **NEW** |
| Results, local | `Showing {from}–{to} · local results` |
| Results, D6 | `Showing {from}–{to} · remote results` |
| No match | `No matches` |
| Changed after a search | `Changed. Press Search to update; still showing “{q}”` **NEW** |
| Form cleared after a search | `Form cleared; still showing “{q}”` **NEW** |
| Failed | `Search failed` |
| Offline | `Offline` |
| D6 unavailable | `Remote lookup unavailable` **NEW** |
| Empty submit | `Type a word first.` **NEW** |

### Connection (B10, in the frozen bar)

| State | Wide | Phones |
|---|---|---|
| Online | `Local service online` | `Online` **NEW** |
| Offline | `Local service offline` | `Offline` **NEW** |

### Downloads chip (**NEW**, in the frozen bar)

| Slot | Copy |
|---|---|
| Visible text | `{active} · {share}%` while transfers run; `{recent}` with a tick otherwise |
| Accessible name | `Downloads: {a} active, {r} recent. Show Downloads` |

## 2. Box 02 · Downloads (B9)

| Slot | Copy | Notes |
|---|---|---|
| Box number | `02` | |
| Title | `Downloads` | |
| Badge | `{n} active` / `{n} recent` / none | |
| Show all | `Show all {n}` / `Show fewer` | **NEW**. When more than three. |
| Route stops | `This PC`, `Your device` | **NEW**. |
| Intro | `Files download to this PC first. The bar below is live; when it’s full, the same file is sent to your device.` | |
| Empty title | `Nothing queued yet` | **NEW** (the first sentence of the empty copy, as a title). |
| Empty line | `Pick a record and its progress will appear here.` | |
| Tip | `Tip: choose a file-mapped result, then watch the live transfer in Downloads.` | Moved here from B6. |
| Untitled | `Untitled record` | |
| Kind line | `{mode} · {statusLabel}` | Caps by CSS. Modes: `File`, `Alternate`, `Open file`. |
| Save | `Save file` | Ready only. |

### Status labels and details

| Code | Label | Percent | Detail |
|---|---|---|---|
| `queued` | `Queued` | `0%` | `Queued on this PC` |
| `preparing` | `Preparing` | `…` | `Preparing the transfer` |
| `downloading` | `Downloading` | `{n}%` | `{done} MB / {total} MB · {speed} MB/s · ETA {s}s` |
| `verifying` | `Verifying` | `…` | `Verifying the file` |
| `converting` | `Converting` | `…` | `Converting for the device` |
| `ready` | `Ready` | `100%` | `Ready on this PC · auto-clears in {countdown}` (countdown `23h 58m`, `14m`, `40s`); retention off: `Ready on this PC` **NEW** |
| `failed` | `Failed` | last `{n}%` | `{errorMessage}` (red); fallback `Transfer failed` |
| `expired` | `Cleared` | `Removed` | `Removed from this PC` |

A service message, when present, replaces the detail line; an optional stage line goes under it.

### Retention (B9c)

| Setting | Copy |
|---|---|
| 24 hours | `Ready files are served from downloads on this PC and auto-clear 24 hours after the last completed device download. Large files can resume if the connection drops.` |
| Other hours | Same, with `{h} hours`. |
| Off | `Ready files are served from downloads on this PC and stay until you remove them. Large files can resume if the connection drops.` |

## 3. Box 03 · Results (B7–B8)

| Slot | Copy | Notes |
|---|---|---|
| Box number | `03` | |
| Title | `Results` | |
| Counter | `[ {from}–{to} ]`, `[ {from}–{to} · REMOTE ]`, `[ 0 ]`, `[ ·· ]`, `[ × ]`, `[ -- ]` | **NEW**. Mono. |
| Pager | `Previous` (←), `Page {n}`, `Next` (→) | `Page {n}` **NEW**; arrows carry the words as accessible names. |
| Pager group name | `Result pages` | **NEW**. |

### Empty, searching and failure states

| State | Title | Body | Buttons |
|---|---|---|---|
| First load | `Search “{sourceLabel}”` | `{sourceDescription}` | Try terms |
| Searching, local | `Searching…` | `Looking through local indexes…` | |
| Searching, D6 | `Searching…` | `Contacting the remote lookup service…` | |
| No match | `Nothing matched that search.` | `Try fewer words, a different spelling, an author-only search, or a prefix such as sample*.` | `Clear search` **NEW**, Try terms |
| Local failure | `The local search did not answer.` | `Check that the local service is running, then try again.` | `Try again` **NEW** |
| Offline | `The local service is offline.` | `Reconnect to search or transfer files.` | `Try again` |
| D6 failure | `The remote lookup did not answer.` **NEW** | `Local sources still work. Try again, or search All local instead.` **NEW** | `Try again`, `Search All local` **NEW** |
| ASCII art (decorative) | `NO MATCH`, `0 RESULTS` | | **NEW**; hidden from screen readers. |

### Try terms (B6)

| Slot | Copy |
|---|---|
| Prefix | `Try` |
| Terms | `{exampleTerm}`: `sample record`, `placeholder topic`, `demo query` |

### Record card (B8)

| Slot | Copy | Notes |
|---|---|---|
| Title | `{recordTitle}` | Synthetic: `Sample record 01 — short title`, `Remote record 01 — sample result`. |
| Author | `{recordAuthor}` or `Unknown author` | |
| Chips | `{year}`, `{language}`, `{format}`, `{type}`, `{batch}` | `20XX`, `EN/DE/FR`, `Format A–G`, `Type 1–3`, `Batch A–C`. |
| File state | `File mapped` / `No file mapped` | |
| Source chip | `{codes} · Local record` / `D6 · Remote` | Tails **NEW**. `D1 + D3 · Local record` for grouped files. |
| Checksum | `Checksum` + `{checksum}` | Synthetic `checksum-000N`. |
| Copy | `Copy checksum`, then `Copied` | **NEW**. |
| Note | `{note}` | `Alternate copy available in another local record.` |
| Actions | `Download item` (primary), `Alternate copy` (secondary or ghost), `Open copy` (ghost) | |
| Pressed | `Queuing…` | |
| Note, sending | `Sending this download to the PC…` | |
| Note, queued | `Queued. Live progress is in Downloads; the file follows automatically when ready.` | |
| Note, already here | `Already on this PC. Find it in Downloads.` | **NEW**. |
| Note, error | `{errorMessage}` | Red. |
| Links | `Open local file`, `View record ↗` | |

### Toasts (**NEW**)

| Event | Title | Description | Action |
|---|---|---|---|
| Queued | `Queued` (or the already-here note) | `{recordTitle}` | `Show` (scrolls to Downloads) |
| Not queued | `Not queued` | `{errorMessage}` | |
| Transfer ready | `Ready on this PC` | `{recordTitle}` | |
| Transfer failed | `Transfer failed` | `{recordTitle}` | |

## 4. Footer (B11)

| Slot | Copy |
|---|---|
| Left | `Runs locally on this PC. Keep the launcher window open while transfers are active.` |
| Right | `Devices must be on the same local network.` |
| Skip link | `Skip to results` **NEW** |

## 5. Prototype only (never in the live build)

| Slot | Copy |
|---|---|
| Controls summary | `Prototype controls` |
| Note | `Demo switches only. They disappear in the live build. No result on this page is real.` |
| Pack previews | `Default / empty`, `Results`, `No matches`, `Search error`, `Offline`, `Remote D6`, `Active jobs`, `Ready + failed`, `Clear jobs` |
| Added previews | `Searching`, `Changed after search`, `Page 2`, `Title and author open`, `Record queued`, `D6 results`, `D6 unavailable`, `Retention off`, `Frozen bar + chip` |
| Switches | `Show box labels (B1–B11)`, `Enable optional 8th pill (D7)`, `Dark theme` |
| Save file in the prototype | `Prototype: no file is written.` |
| Browser title | `Local Index — Design Prototype` |

## 6. Copy rules for rewrites (unchanged)

- Keep placeholders visibly synthetic (`Sample record 0N`, `Contributor A/B/C`, `checksum-000N`, `20XX`).
- No real source names, collection names, subject terms, record titles, authors, dates, counts, identifiers or external addresses.
- Keep local and remote wording distinct. Remote actions must never read as local.
- Keep error copy actionable and tied to a next step.
- Keep source labels short enough for the tabs (about 9 characters) and the phone select.
