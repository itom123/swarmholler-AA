# Note for session-2092cf28-5727-4583-b0d3-61ccd1532038 — Source Z UI/UX changes (2026-12-21)

**Please keep this note with your working context.** It records the member-facing and admin UI/UX decisions and implementation changes made in the Babel next-version Library for the Source Z live lookup feature. Build files are under `babel/frontend/src/`; the deployed single-file bundle is `babel/frontend/dist-live/index.html`, served by the running `Babel Library Service` at `http://127.0.0.1:8750/`. Interface changes are already built into the served bundle; a normal/hard browser refresh is needed to pick them up.

## 1. One Search button — no separate Source Z search action

- The **only** member search action is the existing main **Search** button in the search bar.
- Pressing Search now starts the local lookup and the Source Z live lookup **together**. `App.onSearch` calls `lib.submit()` and, in the real live build, `live.begin()`.
- The former Source Z entry block and its separate buttons (“Search live catalogue” / `Search live for “query”`) were removed completely.
- If the member presses Search before live status has loaded, `useLiveZ` records a pending intent and starts the live query as soon as status confirms live search is enabled.
- If the operator has turned live search off, or live lookup is unavailable/signed out, the live call is a quiet no-op: local search behaviour is unchanged and no extra button/prompt appears.
- Local and live requests run concurrently; live rows/cached results appear in the Results panel as soon as they return. A new Search aborts the previous in-flight live request.

## 2. Source Z is integrated inside the existing Results UI (not a separate opaque panel)

- The initial full-width white Source Z box below Results was removed.
- `Results` now accepts a `liveSlot` prop and renders it **inside the existing `03 Results` panel**, above the local record list.
- Source Z cards use the same native result-card anatomy and CSS as local records: `.recs` list, `.rec` card grid, `.rec__n`, `.rec__body`, `.rec__title`, `.rec__by`, `.chips`, `.rec__side`, `.acts`.
- This gives Source Z the same width, alignment, typography, spacing and responsive breakpoints as local D1–D5/D6 cards.
- The lane header sits inside the Results panel with a blue glass orb, title **Source Z live catalogue**, and a compact meta line: `N result(s) · page X of Y · just now / cached <age> ago / may be stale`.
- Local results remain underneath with their existing neutral card styling.

## 3. Blue liquid-glass Source Z identity

- Source Z cards are visually differentiated with a translucent **blue liquid-glass** skin rather than an opaque white panel:
  - translucent blue gradient lane background, blue border, soft outer blue glow, inset highlight, backdrop blur/saturation; separate light and `[data-theme='dark']` variants;
  - blue glass orb icon in the lane header;
  - blue gradient `Z` badge in the `rec__n` number slot;
  - blue-tinted `.rec--zlib` cards with blue border/glow;
  - primary Download button styled with a bright blue gradient and blue glow (`.sz-btn-glow`).
- The effect is clearly Source Z but still reads as part of the existing Library visual family.

## 4. Chip simplification — keep only ZLIB + globe icon

After a feedback screenshot showed too many repeating “live” signs, the live card chips were reduced:

- Removed **`Live only`** from live-only cards (local-match chip is now rendered only when `row.local.state !== 'none'`, i.e. only for verified / catalogue / possible local relationships).
- The blue source chip is now **only the globe icon + `ZLIB`** (`<GlobeIcon /> ZLIB`). The former suffix `· Live record` was removed.
- Removed the per-card `LIVE` / `LIVE · CACHED` chip entirely. Freshness/cache state remains once in the lane header meta line (`just now`, `cached 2 h ago`, `may be stale`) and in aria labels where relevant.
- Removed the unused copy keys and CSS classes (`badgeLive`, `badgeCached`, `localNone`, `.chip--zlib-live`, `.chip--zlib-cache`, old entry `sz-entry` rules) so the served bundle contains no leftover strings/classes.
- Remaining metadata chips are ordinary local-style chips: year, language, format (`chip--format`), publisher (truncated), size, conditional local-match chip, then the blue `ZLIB` chip.
- Verified local chip now always reads `In your library`; the action slot handles `Open saved copy` / `Open local copy`.

## 5. Download is in front; wording is Download, not Fetch

- Every Source Z card has its primary action on the front, in the same right-hand `.rec__side/.acts` slot used by local cards — no need to open Details first.
- Primary button labels:
  - live-only: **Download** (blue glowing button with download icon);
  - already fetched in Source Z cache: **Open saved copy**;
  - verified local mapping/copy: **Open local copy**;
  - otherwise existing Download button disabled with a readable reason if downloads are off/signed out/quota exhausted/upstream unavailable.
- A secondary `Details →` text link remains for the metadata drawer; the drawer also exposes **Download** as primary.
- All member-facing “Fetch” / “Get from live catalogue” wording was replaced:
  - button: `Download`;
  - confirmation title: `Download this book?`;
  - confirm body: `Download “<title>” (<format>, <size>)?`;
  - confirm action: `Download`;
  - busy label: `Starting download…`.
- The confirmation sheet is still shown before a live download starts so the member sees the title/format/size and the shared daily-allowance notice (and the unknown-allowance warning when quota is unknown). Clicking a card’s Download opens that sheet directly; it no longer requires opening the detail drawer first.

## 6. Confirmation dialog Cancel contrast fix

A screenshot showed Cancel nearly invisible (dark-on-dark). Fixed with a dedicated `.sz-btn-cancel` class on the Cancel `GlassButton`:

- Light theme: solid white pill (`#ffffff`), dark blue text (`#0b3f8f`), 1.5px blue inset border, soft shadow; hover `#eef7ff` with darker text.
- Dark theme (`[data-theme='dark']`): deep blue pill (`#244a78`), white text, bright inset border; hover `#2f5d94`.
- Uses `!important` on background/color/box-shadow to override the tinted glass layer so text contrast is guaranteed.
- Keyboard focus ring remains from `GlassButton`; `Esc` closes the detail drawer; modal actions are normal buttons.

## 7. Result/status/state UX retained and refined

- First-use privacy notice appears automatically before/with first live result: live search sends words to Source Z through library account, no local files uploaded, results cached locally; `Got it` dismissible stored in `localStorage` key `babel.live.privacy.v1`.
- Live panel state indicators:
  - loading skeleton rows (blue shimmer) while first page is fetching;
  - `Refreshing live results…` while cached rows remain visible;
  - empty state `No books matched in the live catalogue.` + suggestion;
  - stale note `Showing saved live results from <age> ago. Refresh to check availability.`;
  - signed-out, unavailable, network failure, busy, circuit/rate-limit, timeout messages each distinct;
  - partial-page failure note keeps earlier results;
  - Load more footer when `page < total_pages`;
  - caveat text `Download availability is confirmed only when you fetch.` remains as explanatory helper (not button wording).
- Queue feedback banners inside lane: success/queued `Added to Downloads.`, already-local copy, `Open Downloads` shortcut; errors (quota exhausted, client cap, signed out, busy, disabled, invalid/unknown) mapped to member-safe copy.
- Detail drawer: same metadata fields (publisher, year, language, format, size, rating, ISBN when present), local-verification explanation, caveat, **Download** primary, provenance badge not duplicated.
- Quota wording: Download button/confirm mentions shared daily allowance; unknown quota adds warning; exhausted/signed-out/disabled gates show reason instead of silently failing.
- Accessibility: live card title button keyboard focusable; Refresh has aria-label; drawer is `role=dialog` labelled, focuses Close, Escape closes; confirmation is `role=alertdialog aria-modal`; badges have descriptive aria labels; non-colour labels remain text; touch targets are standard GlassButton sizes.

## 8. Responsive/layout behaviour

- Desktop: Source Z lane spans the same column width as Results panel content; live cards use native 3-column `.rec` grid (number badge / body / side actions); Download button sits at right.
- Phone (`<=640px`): `.rec--zlib` switches to native stacked card layout; blue lane margins/padding shrink; cards remain readable; detail drawer becomes bottom sheet; confirm dialog stays centered within viewport; all buttons remain reachable.
- The lane appears only after Search starts live lookup; with live disabled, there is no empty gap because the slot renders nothing visible.
- Source Z admin tab is separate (librarian-only) and unchanged by member styling: **Admin → Source Z**, flags/status/check/clear cache.

## 9. Implementation files touched

- `babel/frontend/src/App.tsx` — one-button Search starts local + live; passes LiveZ as `liveSlot`; live queued toast/poll.
- `babel/frontend/src/ui/Results.tsx` — `liveSlot?: ReactNode` rendered inside Results panel before local output.
- `babel/frontend/src/ui/LiveZ.tsx` — blue-glass integrated lane, native `.rec` cards, direct Download button, conditional local chip, single `ZLIB` globe chip, confirmation dialog, drawer, states.
- `babel/frontend/src/library/useLiveZ.ts` — status/search/detail/queue/open-local state, pending Search intent, confirmation/queue error flow.
- `babel/frontend/src/library/live-api.ts`, `live-types.ts`, `live-copy.ts` — API mapping and revised member copy (Download wording; removed unused live-entry/badge strings).
- `babel/frontend/src/live-z.css` — blue liquid-glass lane/cards/buttons/chips, modal Cancel contrast, responsive and dark-theme rules.
- `babel/frontend/src/views/admin/LiveAdmin.tsx`, `babel/frontend/src/views/admin/index.tsx` — admin Source Z tab.
- `babel/frontend/src/library/live-adapter.ts`, `types.ts`, `demo-service.ts` — zlive jobs labelled `Source Z live` in Downloads; prototype demo type kept compiling.
- Docs: `docs/ZLIB_LIVE.md` §10 and `babel/README.md` updated to describe the integrated blue-glass native cards, one-button search, direct Download, and simplified ZLIB chip.

## 10. Verification performed

- `babel/frontend`: `npm run typecheck` passed after each UI revision; `npm run build:live` passed; `dist-live/index.html` updated (latest ~2.42 MB single file).
- Fetched served page from `http://127.0.0.1:8750/`: confirmed old separate-entry strings/styles (`Search live catalogue`, `Search live for`, `.sz-entry`) absent; new `.rec--zlib`, `chip--zlib`, `sz-btn-glow`, `sz-btn-cancel`, `ZLIB`, `Download this book?` present; old `Live only`, `Live record`, `LIVE · CACHED` row strings and old `Get from live catalogue`/`Fetch this book?` gone.
- Backend Source Z integration tests `test_babel_live.py` 14/14 passed earlier; Babel Library Service running.

## 11. Known remaining item (not UI)

- Source Z `.zip` collection results (e.g. a multi-book ZIP bundle) currently fail local verification because `zlib_live.py` allows only `epub/pdf/mobi/azw3/azw/fb2/fb2.zip/djvu/txt`, not plain `.zip`. This surfaces as `The live download failed file verification.` despite upstream success and quota use. Needs a future ZIP handling/product decision; not caused by UI.
