# Handoff Checklist (v2.0)

Use this before the pack leaves the designer, and again when the engineer brings the page online.

## 1. What the designer returns

The pack, edited in place:

1. `index.html` — the prototype page, rebuilt with `npm run build` in `source/` (never edited by hand).
2. `source/` — the page's source, without `node_modules` and `dist-live`.
3. `spec/design-brief.md`, `spec/copy-deck.md`, this checklist, `spec/layout-sketch.jpg`.
4. `CHANGELOG.md` — what changed, states added, open questions.

The prototype must keep working offline: double-click `index.html`, no server, no network.

## 2. Privacy gate — run before anything leaves the designer

Allowed vocabulary:

- Source codes `D0`–`D7`, `All local`, `remote lookup`, `local index`.
- Interface nouns: record, item, file, transfer, result, source, collection, format, checksum, title, author, identifier.
- Synthetic placeholders: `Sample record 0N`, `Remote record 0N`, `Contributor A/B/C`, `20XX`, `Format A–G`, `Type 1–3`, `Batch A–C`, `checksum-000N`, `Collection A–C`.
- Tooling names that are not data: React, Vite, Tailwind, Liquid Glass UI, UI SDK, Geist (the bundled typeface).

Reject any addition containing real source, service, collection or organisation names; real record titles, authors, subjects, dates, counts, sizes or availability; real identifiers or checksums; IP addresses, hostnames, URLs, paths or filenames from the working app; cookies, tokens, keys, logs or exports; screenshots of the live page.

### Scan (PowerShell, from the `design-pack` folder)

Leave out `source/node_modules` and `source/dist-live`:

```powershell
$files = Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '\\node_modules\\|\\dist-live\\|\\liquid-glass\\' -and $_.Name -ne 'package-lock.json' }
```

The scan skips the kit (`source/src/components/liquid-glass/`, copied byte for byte from a public MIT repository and never edited) and `package-lock.json` (public registry metadata).

URLs, paths and LAN-looking addresses:

```powershell
$files | Select-String -Pattern 'https?://|www\.|C:\\|\b(?:10|172|192)\.\d+\.\d+\.\d+\b' | Where-Object { $_.Line -notmatch 'www\.w3\.org|github\.com/bilalgursen/liquid-glass|liquidglass\.onemorethink\.dev|reactjs\.org|react\.dev|ui\.shadcn\.com|opensource\.org' }
```

Long hex strings (must return nothing):

```powershell
$files | Select-String -Pattern '\b[0-9a-fA-F]{24,}\b'
```

Known harmless hits, already reviewed: in `index.html`, the SVG and XHTML namespace URIs (`www.w3.org`) and React's reference links (`react.dev`) from the bundled libraries; in this file, the scan pattern itself. Anything else is a stop.

Manual checks:

1. Open `index.html`, click every Prototype control and every preview link in the README; every card, job and status must read as synthetic.
2. No capitalised word or phrase outside the allowed vocabulary and normal sentence starts.
3. Keep the owner's internal keyword list out of the pack.

## 3. Bringing it online (the engineer's one job)

The design is finished. Do not restyle, re-lay-out or re-word anything; if something cannot be done as designed, ask the owner. Work in the **private build**, never in this pack.

### Steps

1. **Copy** `source/` (without `node_modules`) into the private build.
2. **Wire** `src/library/live-adapter.ts`: four calls, `sources`, `search`, `queue`, `jobs`, using the requests the current page already makes. The file's header gives the field mapping; `src/library/types.ts` gives the shapes. Nothing else in `src/` changes.
3. **Labels:** the service may send real display labels in `sources()` in the private build only. Keep tab labels to about 9 characters.
4. **Check:** `npm install`, `npm run typecheck`.
5. **Build:** `npm run build:live` writes `dist-live/index.html`, one self-contained file (scripts, styles and fonts inside; no other assets, no network requests of its own).
6. **Serve** that file where the old page was served (same route). It needs no other static files.
7. **Confirm** the live file contains no prototype code: search it for `Sample record`, `Contributor A`, `checksum-00` and `Prototype controls`; each must be absent.
8. **Run** the regression QA below on a phone and a desktop browser, light and dark.

### What is automatic

- Prototype code (synthetic service, previews, box labels, Prototype controls) is excluded from the live build; nothing has to be deleted by hand.
- Polling (700 ms while a transfer is active, 5 s otherwise) and the online/offline mark come from `jobs()`.
- Glass falls back to plain CSS without WebGL2, and freezes under reduced motion (the kit does both).

### Mapping

| Design element | Production responsibility |
|---|---|
| Source tabs and select (`SearchArea.tsx`) | `sources()`: the enabled sources in the service's order; D7 only when enabled; D6 is `kind: 'remote'`. |
| D6 notice, Collection and Format | `sources().remote_options` (4 and 8 values); the screen shows them for the remote source only. |
| Search button and status line | `search()`; the screen calls it only on a person's action, and D6 only on Search. |
| Pager | `search()` returns 40 per local page and `has_more`; D6 returns up to 60 and `has_more: false`. |
| Record actions and notes | `queue()`; resolve `already: true` when the file is on this PC; reject with the service's message. |
| Downloads, chip, toasts | `jobs()`: status codes mapped to the eight statuses, bytes, speed, ETA, `clears_at`, `file_url`. |
| Connection mark | A failed `jobs()` poll or an `OFFLINE` search marks the service offline; any later success restores it. |
| Retention line | `retention_hours` from `sources()` and `jobs()` (0 keeps files). |

### Do not

- Edit anything in `src/components/liquid-glass/` (copied verbatim; customise only through props and `className`).
- Imitate glass with `backdrop-filter`, or add fallbacks or reduced-motion guards around the kit.
- Put endpoints, real labels or addresses into the design pack.

### Regression QA after bringing it online

- [ ] The page opens on box 01; nothing above `LOCAL INDEX`.
- [ ] One column on every width: Search, Downloads, Results, footer.
- [ ] Scrolling: the search bar stays pinned with its hairline and shadow; the heading and sources scroll away.
- [ ] All local is selected first; 7 sources show (8 when D7 is enabled); tabs from 768 px, a select on phones.
- [ ] D6 shows the amber notice and both selects, hides the hint and Try terms, and searches only when Search is pressed.
- [ ] Search plays Search → Searching → Searched ✓, lit ink and yellow (yellow on dark); editing any field drops it back to Search; turning a page keeps it lit.
- [ ] Results: 40 per page, Previous and Next at the bounds, `Showing 41–80 · local results`; search words marked in yellow.
- [ ] No match shows the ASCII glitch plate (still with reduced motion) and the no-match copy.
- [ ] Local failure, offline and D6 failure each show their own panel; offline also turns the connection mark amber.
- [ ] Record actions: Queuing… → queued ring and note → toast; a job appears at the top of Downloads.
- [ ] Transfers run through their states; Ready shows Save file; failed shows red; cleared shows Removed; the badge reads active or recent.
- [ ] Scrolling past Downloads shows the chip in the bar; it scrolls back to Downloads.
- [ ] Keyboard: every control reachable, focus visible, `/` focuses the query; screen readers hear the status, action notes and connection.
- [ ] Light and dark both follow the device setting.
- [ ] The live file contains no prototype strings (step 7).

## 4. Sign-off

| Role | Name | Date | Notes |
|---|---|---|---|
| Owner |  |  |  |
| Designer |  | 2026-12-21 | Liquid Glass design, pack v2.0 |
| Engineer |  |  |  |
