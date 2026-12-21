# Designer Changelog

Pack v2.0 · 21 December 2026 · Liquid Glass design. The first pack (vanilla HTML, CSS and JavaScript) was replaced in place; its files are retired, not edited. Everything in it that the brief asked to keep is still here: the cut, the box map, the copy, the D-code model, the state vocabulary and the synthetic data.

## Changed

- **Look.** Rebuilt on the Liquid Glass UI kit (`bilalgursen/liquid-glass`, MIT, copied verbatim into `source/src/components/liquid-glass/`). Glass is on the controls only, as the kit prescribes: source tabs and select, query, title and author fields, the Search button, Try terms, actions, pager, Save file, toasts. Boxes are plain translucent panels over a fixed colour field (four soft accents on a paper base; ink base in dark). The warm paper, dark green, serif and rounded-outline look is retired.
- **Layout (owner's sketch, `spec/layout-sketch.jpg`).** One column at every width, in the order 01 Search → 02 Downloads → 03 Results. The two-column workspace and the 340 px sticky aside are retired. The bracket in the sketch is the screen, phone or web alike.
- **Frozen search.** The search form (query, title, author, Search) and the status line stay pinned to the top while the page scrolls (`position: sticky`); the heading, hint, sources and D6 options above it scroll away. The bar repeats the page's fixed colour field, so nothing behind it shows through and the glass still has colour to bend. Once stuck it gains a hairline and a soft shadow.
- **Search button states (owner's request).** The kit's action button: `Search` (clear glass, disabled while the form is empty) → `Searching` → `Searched ✓`, lit with a high-contrast fill: ink `#1D1D1F` with Signal Yellow `#FFD400` text on the light theme (14.7:1 against the page, 11.8:1 text), Signal Yellow with ink text on the dark theme (13.7:1 against the page, 11.8:1 text). It stays lit only while the results on screen came from exactly what the form holds (source, words, title, author, and for D6 collection and format); any change drops it back to `Search`. Turning pages keeps it lit. A failure shows `Try again`.
- **No result (owner's request).** An ASCII glitch plate (a small dark terminal) above the copy deck's no-match text: the art types itself in, flickers, and every 1.6–3.2 s plays a burst (bands slip sideways with teal and coral ghosts, one invert, characters turn into `~!@#$%^`). Still under reduced motion, paused off screen.
- **B10 connection** moved from the Downloads header into the frozen bar, so it is always in view in the one-column layout. Online: filled green dot. Offline: hollow amber ring. Full words from 768 px, one word on phones.
- **B6 split.** Try terms now live in the first-load state (B7a) and the no-match state (B7b); the tip lives in the Downloads empty state (B9a). This keeps the frozen bar to two rows.
- **B3 on phones.** One glass select (`Source`) replaces the scrolling pill strip; from 768 px the kit's travelling-lens tabs hold all 7 (or 8) sources.
- **Title and author on phones** sit behind a `Title and author` switch; open, they join the frozen bar as a second row. From 768 px they are always in the bar's row.
- **D6 heading.** The header stays while D6 is selected (no layout jump); the eyebrow reads `Remote lookup` and the heading `Search remote records`. The brief hid B2 entirely for D6.
- **Pager** without assumed totals: `Previous · Page N · Next`, Next enabled while the service says there is more. The counter reads `[ 41–80 ]`.
- **Results scroll into view** on phones after a search, under the frozen bar.
- **Downloads chip.** When Downloads has scrolled under the bar, a small glass chip in the bar shows active transfers and their share (`2 · 54%`), or a tick and the count of recent ones; it scrolls back to Downloads.
- **Toasts** (the kit's): `Queued` with a `Show` action, `Ready on this PC`, `Transfer failed`, `Not queued`.
- **Queued ring.** A green second rim around a glass action whose job is queued.
- **Micrographic marks** kept from the AG_> design voice: box numbers `01 02 03`, monospaced counters, mono micro-labels on the field tops.

## States / interactions added or changed

- Added: `busy`, `stale` (words changed after a search), `page2`, `fields`, `queued`, `remote-results`, `remote-down`, `keep` (retention off), `scrolled`. All have `?preview=` links (README).
- Remote failure has its own panel (amber, globe) with `Try again` and `Search All local`.
- Searching shows the copy deck's `Searching…` title and line above three placeholder cards.
- `/` focuses the query field. `Escape` in a field clears it (the kit's input).
- Every search a person starts (Enter, a Try term, a source switch with words) goes through the Search button, so it always plays its states.
- A Try term resets title and author, fills the query and searches (as before).
- Prototype controls: the pack's eight previews and Clear jobs, plus the new previews, box labels, D7 and a dark-theme switch. Deep links: `?preview=`, `&boxes=1`, `&d7=1`, `&theme=dark`.

## Copy changes (keep placeholders synthetic)

- New strings are marked NEW in `spec/copy-deck.md` and `source/src/library/copy.ts`: the button's four labels, `Search remote records`, `Remote lookup` eyebrow, `Leaves this PC · may use credits`, `Title and author`, `Any title`, `Any author`, the stale and cleared status lines, `Remote lookup unavailable`, the remote failure panel, `Clear search`, `Search All local`, `Page N`, `Local record` and `Remote` chip tails, `Copy checksum`, `Already on this PC. Find it in Downloads.`, the toast titles, `Online` and `Offline` (phones), `Show all N` and `Show fewer`, `Ready on this PC` (retention off).
- The no-match art carries `NO MATCH` and `0 RESULTS` (decorative; the copy deck's text says it in words).
- Synthetic records follow the first pack's pattern, extended to 64 local records and up to 60 remote ones.

## Open questions for the owner

1. Real source labels: keep `D1`–`D5` in the live build, or have the service send display labels? Tabs fit labels up to about 9 characters each; the phone select takes any length.
2. Retention: the copy says 24 hours; confirm whether the live service can be set to keep files (the `retention_hours: 0` state is designed).
3. Default theme: the page follows the device's light or dark setting. Pin one theme instead?
4. Toasts for finished transfers: keep (they help when Downloads has scrolled away), or rely on the chip alone?

## Engineer notes

- The design is complete. Bringing it online is one file: `source/src/library/live-adapter.ts` (four calls; the mapping is written in its header), then `npm run build:live` and serve `source/dist-live/index.html` where the old page was. Checklist: `spec/handoff-checklist.md` § 3.
- The live build contains no prototype code: no synthetic data, previews, box labels or Prototype controls (checked by searching the built file).
- Do not edit `source/src/components/liquid-glass/`; customise through the kit's props and `className` only. Do not imitate glass with `backdrop-filter`.
- The kit needs WebGL2 for the glass; without it every control falls back to its plain CSS look on its own. Do not add a fallback or a reduced-motion guard around the kit's components.
- Polling: 700 ms while a transfer is active, 5 s otherwise; a failed poll turns the connection mark offline.
- Responsive breakpoints are 640 px (gutters), 768 px (tabs, inline fields, full connection words, job grid) and 1024 px (record actions move to a right-hand column; 32 px gutters).
