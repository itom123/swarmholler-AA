# Design Brief — Local Index Find Engine (v2.0, Liquid Glass)

The written companion to the prototype (`../index.html`) and its source (`../source/`). It describes the finished page after the owner's cut, in the owner's layout, built with the Liquid Glass UI kit. Where this brief and the source disagree, the source wins; tell the owner.

## 1. Scope

**Removed (unchanged):** top bar (wordmark, status pill), hero block, share card. Nothing renders above box 01.

**Kept and re-ordered (owner's sketch, `layout-sketch.jpg`):** one column at every width.

1. **01 Search** (`B1`–`B5`): heading, hint, sources, D6 options, then the frozen form bar.
2. **02 Downloads** (`B9`).
3. **03 Results** (`B7`, `B8`).
4. Footer notes (`B11`).

**Relocated:** `B10` connection into the frozen bar; `B6` Try terms into the result empty states, the tip into the Downloads empty state.

## 2. Source model (anonymous, unchanged)

| Code | Label | Behaviour |
|---|---|---|
| `D0` | All local | Default. Aggregate over enabled local indexes; identical files (same checksum) grouped into one card whose source chip lists every index (`D1 + D3 · Local record`). |
| `D1`–`D5` | D1 … D5 | One local index each. |
| `D6` | D6 · Remote | The only network-backed source. Globe icon. Runs only when Search is pressed. Shows the notice and the Collection (4) and Format (8) selects; hides the hint and Try terms; amber accents. |
| `D7` | D7 | Optional local index; present only when the service enables it (`&d7=1` in the prototype). |

Labels and descriptions are injected per source by the service (`live-adapter.ts`). Tabs hold labels up to about 9 characters each; the phone select holds any length.

## 3. Glass rules (from the kit; non-negotiable)

- The kit's components are copied byte for byte into `source/src/components/liquid-glass/`. Never edit them, never re-implement them, never imitate glass with `backdrop-filter` or a canvas of your own.
- **Glass on the controls, plain panels for the boxes.** Glass: source tabs and select, query/title/author fields, Search, Try terms, record actions, pager, Show all, Save file, the downloads chip, toasts, the Title and author switch. Plain: the three box panels, record cards, job cards, chips, meters, callouts, the ASCII plate.
- **Clear glass needs something to bend.** Controls on the colour field (box 01 and the frozen bar) are `clear`. Controls inside the flat panels are `tinted` with a `bg-*` class: ink (`#1D1D1F`; `#F5F5F7` on dark) for main actions, soft (`black/6%`; `white/10%` on dark) for secondary ones, ghost (`white/60%`; `white/4%` on dark) for quiet ones, Save file `#0A6CFF`.
- **One height per row.** The frozen bar is a 48 px row (`size="lg"`); everything else is 40 px (`md`) or 32 px (`sm`). Glass buttons stand at least 8 px apart (closer, they melt into one body).
- **One action button per screen:** Search (`GlassActionButton`).

## 4. Box map

### B0 · Page frame

- Column `min(100% − 2 × gutter, 1120px)`, centred. Gutter 16 px, 24 px from 640 px, 32 px from 1024 px.
- Background: the colour field, a real fixed background on `<body>` (the glass reads backgrounds): base `--page` plus four soft radial accents (teal top left, purple top right, orange right, coral bottom left). Fixed to the viewport.
- Theme follows the device (`prefers-color-scheme`) through `<html data-theme>`, set before first paint.
- Type: Geist (sans) and Geist Mono, bundled (SIL OFL). Fallbacks: SF Pro, Segoe UI, system stacks; PingFang SC and Microsoft YaHei for CJK.

### B1 · Box 01 · Search (top part, scrolls away)

- Sits straight on the colour field (no panel). Top padding 28 px, 40 px from 640 px.
- Contains B2, B3, the phones' `Title and author` switch, and B4.

### B2 · Header

- Eyebrow: box number `01` (mono tag) + `LOCAL INDEX` (mono 11 px, tracking 0.14em, `--ink-3`); `REMOTE LOOKUP` while D6 is selected.
- Heading: `Search local records` (`Search remote records` for D6), Geist 600, 36 px phone / 56 px from 768 px, tracking −0.03em, line height 1.02.
- Hint (hidden for D6): 13 px `--ink-3`, `*` in bold ink; right-aligned beside the heading from 768 px, under it on phones.

### B3 · Source

- From 768 px: the kit's `GlassTabs` (`md`, 40 px), one option per source, the selection travelling as a glass lens; D6 carries a globe icon.
- Below 768 px: the kit's `GlassSelect` (48 px, full width) labelled `Source`.
- Switching resets results and pagination, updates the field label, placeholder, empty state, Try terms and status line; with words in the form and a local source, the search re-runs through the Search button.

### B4 · Remote options (D6 only)

- An amber callout (`--warn-soft` fill, `--warn-line` border, 22 px radius) with a globe, the title `Leaves this PC · may use credits` and the notice sentence.
- Beside it from 768 px (stacked on phones): two `GlassSelect`s, `Collection` (4) and `Format` (8), full width of their cells.

### B5 · Frozen search bar

- `position: sticky; top: 0`, full width, background = the same fixed colour field. Once stuck: 1 px hairline and a soft shadow underneath (`data-stuck`).
- Row (48 px): query `GlassInput` (search icon; the clear droplet from 768 px only, so phone words keep their room) · Search. From 768 px: query 2.1fr · Title 1fr · Author 1fr · Search. Phones: Title and Author form a second row when the switch is on.
- Field labels sit on the field tops (mono 10.5 px caps, `--ink-3`): the source label in bold ink (amber for D6) then the query label from 768 px (`ALL LOCAL  TITLE, AUTHOR OR IDENTIFIER`); `TITLE`; `AUTHOR`.
- Search button: see § 6.
- Status row (32 px): status glyph + line (B7 status, § 7) · downloads chip (when Downloads has scrolled under the bar) · connection (B10).

### B6 · Try terms and tip (moved)

- Try: `TRY` (mono caps) + up to three example terms as small soft glass buttons (mono). In B7a (first load) and B7b (no match). A press resets title and author, fills the query and searches.
- Tip: in B9a, under the empty text.

### B7 · Box 03 · Results panel

- Plain panel: `--panel` fill, 1 px `--panel-rim`, 28 px radius, layered soft shadow. 20 px top margin (28 px from 768 px).
- Head: `03` tag + `Results` (Geist 600, 20 px) + counter in mono (`[ 01–40 ]`, `[ 0 ]`, `[ ·· ]` while searching, `[ × ]` on failure, `[ 01–24 · REMOTE ]`) + pager (from 768 px). The pager repeats under the list.
- Pager: one soft glass group `← · Page N · →` (`md`). Hidden before the first search, for D6, and when there is a single page. Previous disabled on page 1; Next disabled when the service says there is no more.

#### B7a · First load and searching

- First load: a 64 px tile (books icon; globe on amber for D6), the source code, `Search “{label}”` (20 px, 600), the source description (14 px, `--ink-2`, max 60ch), then Try terms. Min height 260 px.
- Searching: spinner, `Searching…` and the copy deck's local or remote line, over three shimmering placeholder cards.

#### B7b · No match and failures

- No match: the ASCII glitch plate (§ 8), `Nothing matched that search.`, the guidance line, `Clear search` (soft glass), then Try terms.
- Local failure: red callout, × icon, the copy deck's title and line, `Try again` (ink glass).
- Offline: red callout, no-signal icon, offline title and line, `Try again`; the connection mark turns offline.
- Remote failure: amber callout, globe, `The remote lookup did not answer.`, `Try again` and `Search All local`.

### B8 · Record card

- Plain card: `--card` fill, 1 px `--card-line`, 22 px radius, 10 px between cards. Columns: number · body (phones: actions and links below the body); from 1024 px number · body · actions column.
- Number: mono 11 px `--ink-3`, absolute position (`41` on page 2).
- Title: Geist 600, 16 px (17 px from 1024 px), up to 3 lines, wraps anywhere. Search words marked in Signal Yellow (`#FFD400`, ink text, 4 px radius).
- Author: 14 px `--ink-2`; `Unknown author` in `--ink-3`.
- Chips (24 px pills, 12 px): year, language, format (blue tint, mono), type, batch, file state (`✓ File mapped` green tint, or `– No file mapped` dashed), source (`D1 · Local record`; amber `D6 · Remote` with globe).
- Checksum: `CHECKSUM` tag + mono value in a soft pill (selectable as one) + copy button (tick and `Copied` for 1.4 s).
- Note: 13 px `--ink-2` with a 2 px left rule.

#### B8a · Actions

- One glass button per supported action, 40 px, 8 px apart: primary ink, secondary soft, ghost quiet; queue actions carry a download icon, links (open) an outward arrow.
- Press: the button shows a spinner and `Queuing…` and is disabled; the live note reads `Sending this download to the PC…`. Then the label returns, a green queued ring (2 px, offset 3 px) stays, and the note reads queued / already on this PC / the service's error (red). A toast confirms with a `Show` action that scrolls to Downloads.

#### B8b · Links

- Under a hairline: `Open local file`, `View record ↗` (13 px, blue ink, underline on hover). Only links the record has.

### B9 · Box 02 · Downloads panel

- Plain panel as B7. Head: `02` tag + `Downloads` + badge (`3 active` blue with a breathing dot, or `2 recent` grey; none when empty) + `Show all N` (soft glass, when more than three).
- Route strip: `This PC ⇢ Your device` drawn as two stops and a dashed arrow, with the intro sentence.
- Jobs: one column on phones, two from 768 px, three from 1100 px.

#### B9a · Empty

- 56 px tray tile, `Nothing queued yet`, the line, and the tip.

#### B9b · Job card

- Plain card (20 px radius). Row: 32 px status disc (icon per status) · two-line title + `MODE · STATUS` in mono caps · percentage (mono, right).
- Meter: 6 px capsule on `--track`. Fill: blue gradient while downloading; 38% segment sliding while preparing, verifying or converting; green gradient when ready; red at the last share when failed; empty when queued or cleared.
- Detail line (12 px): the copy deck's per-status text (`3.9 MB / 31.6 MB · 3.2 MB/s · ETA 9s`, `Ready on this PC · auto-clears in 23h 58m`, errors in red). Optional stage line. `Save file` (blue glass, 32 px) when ready.

#### B9c · Retention

- Inside the panel's foot: info icon + the retention sentence (24 h, other hours, or kept until removed).

### B10 · Connection

- In the frozen bar's status row, right. Online: 8 px green dot with a soft ring + `Local service online` (`Online` on phones). Offline: hollow amber ring + `Local service offline` (`Offline`). `role="status"`.

### B11 · Footer

- Two notes, 12 px `--ink-3`, space-between, top hairline, 32 px above.

## 5. Visual system

All tokens are at the top of `source/src/app.css`.

| Token | Light | Dark | Role |
|---|---|---|---|
| `--page` | `#EEF0F3` | `#0B0C0F` | Page base under the colour field |
| `--aurora-a` | teal `rgba(42,157,143,.30)` | `rgba(42,157,143,.34)` | Field accent, top left |
| `--aurora-b` | purple `rgba(106,76,147,.24)` | `rgba(138,108,187,.32)` | Field accent, top right |
| `--aurora-c` | orange `rgba(249,160,63,.28)` | `rgba(220,130,39,.22)` | Field accent, right |
| `--aurora-d` | coral `rgba(232,74,95,.18)` | `rgba(232,74,95,.22)` | Field accent, bottom left |
| `--ink` | `#1D1D1F` | `#F5F5F7` | Text |
| `--ink-2` | `#48484E` | `#C7C7CC` | Secondary text (8.0:1 / 11.6:1 on the page) |
| `--ink-3` | `#64646B` | `#8D8D95` | Tertiary text (5.1:1 / 5.9:1) |
| `--panel` | `rgba(255,255,255,.74)` | `rgba(24,25,29,.72)` | Box panels |
| `--card` | `rgba(255,255,255,.78)` | `rgba(255,255,255,.045)` | Record and job cards |
| `--chip` | `rgba(29,29,31,.055)` | `rgba(255,255,255,.08)` | Chips, tracks of soft elements |
| `--accent` | `#0A6CFF` | `#3291FF` | Progress, links, Save file |
| `--signal` | `#FFD400` | `#FFD400` | Searched and search hits only |
| `--good` | `#1E9E4A` | `#3CC46A` | Online, file mapped, ready |
| `--warn` | `#C97704` | `#F9A03F` | D6, offline mark |
| `--crit` | `#D0263D` | `#E84A5F` | Failures |
| `--plate` | `#0F1013` | `#050506` | ASCII plate (dark in both themes) |

- Radii: panels 28 px, cards and callouts 22 px, job cards 20 px, chips and glass controls fully round.
- Shadows only on plain panels (layered, soft); the glass draws its own.
- Icons: 24-unit line icons, 1.75 stroke, round caps (`source/src/ui/icons.tsx`).

## 6. Search button

| State | When | Look | Label |
|---|---|---|---|
| Idle | Form empty | Clear glass, disabled | `Search` + detached search droplet |
| Ready | Words typed, or the form changed since the last search | Clear glass | `Search` |
| Searching | Request in flight | Clear glass, spinner droplet merged | `Searching` |
| Searched | Results on screen match the form exactly | Tinted: light `#1D1D1F` fill, `#FFD400` text (14.7:1 against the page, 11.8:1 text); dark `#FFD400` fill, `#1D1D1F` text (13.7:1, 11.8:1) | `Searched ✓` |
| Failed | The search failed | Clear glass | `Try again` |

The rule: lit only while the results came from exactly the current source, words, title, author (and D6's collection and format). Page turns keep it lit. Implemented by the kit's `resetKey` (`useLibrary.ts`, `SearchArea.tsx`).

## 7. State model

### Search

| State | Status line | Results area |
|---|---|---|
| First load | `Ready when you are.` / D6: `Remote lookup runs only when you press Search.` (amber) | B7a |
| Typed | `Ready. Press Search or Enter.` | unchanged |
| Searching | `Searching…` | B7a searching |
| Results | `Showing 1–40 · local results` / `· remote results` (yellow ■ glyph) | B8 cards |
| Page change | `Loading page N…` | cards dim to 45% |
| No match | `No matches` | B7b no match |
| Changed after search | `Changed. Press Search to update; still showing “…”` (amber !) | previous results stay |
| Form cleared | `Form cleared; still showing “…”` | previous results stay |
| Failed | `Search failed` (red ×) | B7b local failure |
| Offline | `Offline` (red ○) | B7b offline |
| Remote down | `Remote lookup unavailable` (amber !) | B7b remote |

### Transfers

| Status | Percent | Meter | Detail |
|---|---|---|---|
| Queued | `0%` | empty | `Queued on this PC` |
| Preparing | `…` | sliding segment | `Preparing the transfer` (+ stage line) |
| Downloading | `N%` | blue fill | `{done} MB / {total} MB · {speed} MB/s · ETA {s}s` |
| Verifying | `…` | sliding segment | `Verifying the file` |
| Converting | `…` | sliding segment | `Converting for the device` |
| Ready | `100%` | green | `Ready on this PC · auto-clears in {countdown}` + Save file |
| Failed | last `N%` | red at last share | error in red (+ stage line) |
| Cleared | `Removed` | empty | `Removed from this PC` |

### Connection

Online until a poll or request fails; any later success restores it.

## 8. Motion

- The kit's own motion (press swell, lens travel, droplet merge, select stretch, toast arrival) at the kit's tempo. Reduced motion freezes the glass (the kit does this).
- ASCII glitch: decode 8 frames × 60 ms; rest flicker every 140 ms; a burst every 1.6–3.2 s of slice 70, invert 50, ascii 70 ×3, slice back 70, ascii 60, slice 60 ms; ghosts teal `#2A9D8F` and coral `#E84A5F` shifted 2 px, `screen` blend. Signs `~!@#$%^`. Still under reduced motion, paused when hidden or off screen.
- Meter: width eases over 450 ms; the indeterminate segment slides in 1.5 s.
- Skeleton shimmer 1.3 s; busy glyph breathes 1.2 s; the active badge dot 1.4 s.
- Reduced motion stops the shimmer, breathing, spinner and slide.

## 9. Flow

1. First load: All local, no jobs, B7a with Try terms; focus in the query on devices with a fine pointer.
2. Source switch: results reset; D6 reveals its notice and selects and never runs on its own.
3. Search (Enter, the button or a Try term): the button plays Searching → Searched; results fill page 1; phones scroll the results under the frozen bar.
4. Queue an action: `Queuing…`, inline note, queued ring, toast; the job appears at the top of Downloads.
5. Transfer: Queued → Preparing → Downloading → Verifying → Converting (when needed) → Ready (Save file; the device copy follows automatically) or Failed.
6. Scrolled away from Downloads: the chip in the frozen bar keeps the transfer in view.

## 10. Responsive rules

| Width | Behaviour |
|---|---|
| < 640 px | 16 px gutters. Source select; Title and author behind the switch; Search beside the query; connection says `Online`; records one column with actions under the body; jobs one column. |
| ≥ 640 px | 24 px gutters. |
| ≥ 768 px | Source tabs; query, title, author and Search in one row; field labels show the query label; full connection words; heading 56 px; jobs two columns; pager in the results head too. |
| ≥ 1024 px | 32 px gutters; record actions in a right-hand column. |
| ≥ 1100 px | Jobs three columns. |

## 11. Accessibility

- Every glass control is a real button, input, select or link (UI SDK underneath): keyboard, focus and ARIA come with the kit.
- Source tabs and select are labelled `Source`; fields have visible labels on their tops; the pager is a labelled toolbar.
- Live regions: the status line, each record's action note, the jobs list, the connection mark; toasts announce themselves.
- Progress bars: `role="progressbar"` with value when determinate and a label (`title, status`).
- Contrast: body text 8.0:1 or more; tertiary text 5.1:1 or more; Searched 11.8:1; search hits 11.8:1.
- Status never by colour alone: glyphs (■ ! × ○ ›), icons and words go with every colour.
- `/` focuses the query; skip link to the results.
- Touch targets: 48 px in the bar, 40 px for actions, 32 px minimum elsewhere (the kit extends hit areas).

## 12. Decisions on the first pack's open questions

1. **Cold start:** strong. A large heading, then B7a with an icon tile, the source's description and Try terms.
2. **B10 placement:** the frozen bar's status row, always in view.
3. **D6:** a globe on its tab, amber accents (field label code, notice, status, chips), `Search remote records`, and its own failure panel. It never looks disabled.
4. **Mobile order:** the owner's sketch on every width (Search → Downloads → Results), with results scrolled into view after a search and the downloads chip in the frozen bar.
5. **Source density on phones:** one glass select instead of a scrolling strip.
6. **Footer:** stays at the bottom; its two notes are unchanged.
