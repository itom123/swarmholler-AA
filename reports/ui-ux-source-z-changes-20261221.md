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

## 12. Review — gaps, conflicts and options (2026-12-21, about 23:55 GMT)

Added by a later session after the iPhone detail revision went live (see §13). Nothing below has been changed yet: each item lists the evidence, why it matters and options, so the owner can choose. **R** marks the recommended option. Effort: S = under an hour, M = a few hours, L = a day or more.

### 12.1 "Clear all" / "Clear finished" is missing from Downloads (owner noticed)

- **Evidence.** `babel/frontend/src/ui/Downloads.tsx` has no clear action, and `library/live-adapter.ts` implements only `sources`, `search`, `queue` and `jobs`; its header comment still claims `clearJobs(ids)` and `cancelJob(id)`. The older Swarmholler page (`live-ui/`, port 8743) has them: **Clear all** (reads **Clear finished** while a transfer runs), a confirmation when a ready file was never handed to a device, per-job **Cancel**, the torrent speed notice and stage line, and the `ETA estimating…` wording.
- **Cause.** Lineage, not a regression in Babel itself: the design hand-over was forked from the design pack before those live additions were made to `live-ui/`, and `babel/frontend` was forked from the design. So Babel never had them.
- **Server side is mostly ready.** `server.py` already forwards `DELETE /api/jobs?ids=…` and replaces `client` with the member's own keyed id (`legacy_client_id`), so a member can only clear their own jobs.
- **Options.**
  - **A (R, M):** port the `live-ui` Downloads features into Babel: `clearJobs`/`cancelJob` in the adapter, Clear all/finished with the never-delivered confirmation, the toast with `cleared` / `files_removed` / `remaining`, Cancel on active jobs (after 12.2), torrent notice and ETA wording. Copy already exists in `live-ui/src/library/copy.ts`.
  - **B (S):** Clear finished only (no Cancel), so the 12.2 server change is not needed yet.
  - **C:** leave as is; finished jobs disappear only through the 24-hour retention.

### 12.2 Single-job Cancel would trust a browser-supplied client id (fix before 12.1 Cancel)

- **Evidence.** In `server.py` `handle_legacy`, `is_jobs = path == "/api/jobs"`. `DELETE /api/jobs/<id>` therefore passes the browser's own `client=` through and gets no `X-Swarmholler-Client` header.
- **Risk.** Cancel is not wired in Babel today, so nothing is exposed now. Wiring it naively would let the browser choose whose job to cancel. I have not checked whether the legacy service itself refuses a mismatched client.
- **Option (R, S):** treat `path.startswith("/api/jobs/")` like `/api/jobs`: strip any `client`, append the member's id, send the header; add a test that one member cannot cancel another member's job.

### 12.3 No "recent downloads" for members (owner request: avoid spending limited downloads twice)

- **Evidence.** Profile home (`views/member`) shows uploads only. The Downloads panel reads the legacy job list, which is per member but short-lived: entries go about 24 hours after the last completed device download, or at once when cleared, and the list is capped (`limit` ≤ 100). Babel's own database keeps only audit rows for Source Z jobs (`live.fetch.*`, hashed book reference, no title), so there is no durable per-member history to show.
- **Related.** "Open saved copy" (a cached Source Z file, no allowance used) is only discoverable by searching for the same book again.
- **Options.**
  - **A (S–M):** a "Recent downloads" panel on Profile home that reads the same legacy job list (title, source, state, time, Save/Open). No schema change, but it only covers about the last 24 hours and empties when the member clears Downloads.
  - **B (R, M–L):** a durable Babel table, for example `member_downloads` (user id, job id, mode/source, title, authors, format, size, state, requested/ready times, still-on-host flag). `server.py` writes it where it already sees job responses (`_legacy_audit_live_request` / `_legacy_audit_live_jobs`, extended to all modes). Profile home gets "Recent downloads" with **Open saved copy** while the file is on the host, otherwise **Download again** with "uses one of today's live downloads". Members can remove entries; retention e.g. 90 days (an operator decision); admins see counts, not titles, unless the operator decides otherwise.
  - **C (S, add-on to B):** a duplicate guard. Before a Source Z download, the confirmation sheet says "You downloaded this on <date>" and offers the saved copy first.
- **Privacy decision needed for B/C:** storing titles per member is new personal data. Choose the retention period and whether admins can see it.

### 12.4 The remaining daily allowance is never shown

- **Evidence.** `live-types.ts` status carries `quota: { known, remaining, limit }`, but `LiveZ.tsx` and the confirmation sheet only use generic copy ("Uses one of the library's daily live downloads"). Members cannot see how many are left before they spend one.
- **Option (R, S):** show "N of M live downloads left today" in the Source Z lane header and in the confirmation sheet; "unknown" keeps the existing warning. Show it again in the 12.3 panel if built.

### 12.5 ZIP results spend allowance and then fail verification (§11)

- **Impact.** Same concern as 12.3: a member loses one of the limited downloads and gets an error.
- **Options.** **A (R, S):** until ZIP handling is decided, disable **Download** on `.zip` results with a short reason ("Collections (ZIP) can't be downloaded yet"). **B (M–L):** accept ZIP: unpack, verify each member, list contents.

### 12.6 Conflict with the design rules and the Liquid Glass kit

- **Evidence.** `08-design-system.md` says: "Never fake glass with CSS `backdrop-filter` or override its surface CSS." `live-z.css` uses `backdrop-filter` five times (`blur(3px)` to `blur(26px)` on the lane, cards, drawer and confirmation backdrops) and overrides the Cancel button's surface with `!important` background, colour and box-shadow (§6).
- **Why it matters.** It is a second, CSS-made "glass" beside the kit's WebGL glass (they look different, and blur is costly on phones). The `!important` surface override fights the tinted glass layer, which takes its colour from the button's own CSS background. The owner asked to avoid any bug with the kit (`bilalgursen/liquid-glass`).
- **Options.**
  - **A (R, S–M):** drop `backdrop-filter`. Use plain translucent fills and borders for the lane and cards (as other panels do), and a plain dimmed overlay for modal backdrops. Style Download and Cancel the documented way: `GlassButton material="tinted"` plus an ordinary background class, no `!important`. Keep the blue identity through colour, border and the `Z` badge. Check contrast again after the change.
  - **B:** keep, and record a deliberate exception in the design system.

### 12.7 Touch targets in Source Z and Downloads are under 44 px

- **Evidence.** §7 says touch targets are "standard GlassButton sizes", but `sm` is 32 px and `md` 40 px tall. Got it, Refresh, Open Downloads, the state Retry and Downloads' Show all/fewer use `sm`; Load more and card Download use `md`.
- **Options.** **A (R, S):** `md` minimum for touch-only actions; lane actions become full-width `md` on phones. **B:** keep the sizes and grow only the hit area (the iPhone revision did this for switches and segmented controls via `::after`). Plain GlassButtons are not `position: relative`, so this needs a wrapper; check carefully.

### 12.8 Not yet verified on a device

- **Evidence.** The iPhone revision (§13) covered every design screen and the public signed-out pages. It did not render the signed-in Source Z lane, drawer (phone bottom sheet), confirmation sheet or librarian Source Z tab, because that needs a signed-in session on the live service.
- **Options.** **A (R, S):** the owner signs in on an iPhone and checks those; or **B (M):** a test member account for an automated WebKit pass (the owner creates it; credentials are not stored in the repo); or **C (M):** a synthetic prototype mode for `LiveZ` so it can be audited like the design screens.

### 12.9 Documentation drift

- §10's bundle details are superseded: the served `dist-live/index.html` was replaced at about 23:42 GMT by a build of the same source plus the iPhone revision (see §13).
- The `live-adapter.ts` header lists `clearJobs`/`cancelJob` that do not exist (12.1).
- §7's touch-target claim (12.7).
- **Option (R, S):** correct these together with whichever routes are chosen.

### 12.10 Two member-facing pages with different features

- The older Swarmholler page (port 8743) and the Babel Library (public address) both show Downloads, but only the old one has Clear/Cancel and the torrent notice.
- **Decision needed:** keep `live-ui/` as a maintained page or retire it to a backend-only legacy service. If retired, port its remaining UI features (12.1) and stop maintaining two Downloads panels.

### Suggested order if all recommended routes are taken

1. 12.2 server client-id fix.
2. 12.1 A Downloads parity.
3. 12.4 allowance counter.
4. 12.5 A ZIP guard.
5. 12.3 B durable recent downloads plus 12.3 C duplicate guard (after the privacy decision).
6. 12.6 A glass cleanup and 12.7 A sizes.
7. 12.8 check on a device.
8. 12.9 docs.

## 13. iPhone detail revision — live since about 23:42 GMT

- Ported from the design pack to `babel/frontend/src` (15 files):
  - account button: exact 44 px circle on phones, name pill from 640 px, menu header with name and `@username`;
  - visitor header short label under 400 px;
  - public result covers;
  - uploader overflow, numeric fields;
  - profile card alignment;
  - admin `/admin/users` route bug, tab scrolling, stat alignment, Reject | Approve, phone table cards, members row;
  - studio phone fixes and iOS zoom;
  - 44 px touch hit areas for kit switches and segmented controls;
  - shorter sign-in placeholder.
- The Source Z files (`LiveZ.tsx`, `live-z.css`, `LiveAdmin.tsx`) were not changed by this revision.
- Published by an atomic replace of `babel/frontend/dist-live/index.html` (SHA-256 `52ed3dbb…` → `aa4ec30e…`). The local service and the public address both serve the identical file. Anonymous `/api/v2/me` still returns 401. A WebKit iPhone 16 render of `/`, `/login` and `/waitlist` (light and dark) has no horizontal scroll and no page errors.
- Rollback: restore `dist-live/index.html` from commit `f9a2101`; no restart needed.
- Full record: the design pack's `final/checks/verification-record.md` ("Detail revision") and the Obsidian note "Handover - 6 Library of Babel next version".

## 14. Downloads clear-confirmation spacing fix (2026-12-22 ~00:02 GMT)

- **Finding (owner screenshot):** the red `Remove finished downloads?` confirmation in `02 Downloads` sat flush against the `Library host → Your device` route box below it (computed gap `0px`). On phones the confirmation also used wider `20px` side gutters than the route/job blocks (`14px`).
- **Fix:** `babel/frontend/src/app.css` `.clear-confirm` margin changed from `14px 20px 0` to `14px 14px` on phones and `14px 20px` from `768px` up, matching the route/job blocks' gutter and `14px` vertical rhythm. Top gap stays `14px`; no TSX/behaviour changed.
- **Built and served:** `npm run typecheck` and `npm run build:live` passed; `dist-live/index.html` rewritten at `00:01:52` local (`2,437,400` bytes) and `http://127.0.0.1:8750/` serves the new rules. Hard-refresh to load it.
- **Checked:** computed layout in headless Chromium against the served CSS at `1440`, `1100`, `768`, `640`, `390`, `360`, `320` px wide. Confirm→route gap is `14px` at every width; confirm and route left/right edges align at every width; `scrollWidth <= clientWidth` at every width.

## 14. Implemented from §12 (2026-12-22, about 00:05 GMT) — live since about 00:08 GMT (see §15)

Owner: "go with the suggested order, start with clear all". Done in this order. **Nothing below is published yet**: `dist-live/index.html` and the running services still serve the §13 state.

| §12 item | Status | What changed |
|---|---|---|
| 12.1 Downloads parity | Done | `ui/Downloads.tsx`:<br>• **Clear all** (reads **Clear finished** while a transfer runs);<br>• the "Remove finished downloads?" confirmation when a ready file was never saved to a device;<br>• toast with the service's `cleared` / `files_removed` / `remaining`;<br>• **Cancel** on active jobs;<br>• torrent speed notice and stage line;<br>• `ETA estimating…` instead of a fake `1s`.<br>`live-adapter.ts` now implements `clearJobs(ids)` / `cancelJob(id)` and maps `delivery_count`; `useLibrary` / `App.tsx` are wired. |
| 12.2 Cancel identity + CSRF | Done | `server.py`:<br>• `/api/jobs/<32 hex>` is treated like `/api/jobs`: the browser's `client` is dropped and the member's keyed id is sent as query and header;<br>• every unsafe legacy call (`POST`/`PUT`/`PATCH`/`DELETE` on `/api/*`, `/archive`) now needs the `babel_csrf` cookie and matching `X-CSRF-Token`, like `/api/v2`.<br>The page sends it via `library/csrf.ts` (queue, remote search, Source Z queue, clear, cancel). Every page load issues the cookie. |
| 12.4 Allowance counter | Done | `zlib_live.member_allowance(client)`: own rolling 24-hour cap, never above the shared pool (pool counted only when every account's quota is known); counts only. Member `/api/live/status` returns `allowance {remaining, limit, pool_known}`; the proxy's member header wins over a browser `client` value (`webapp.py`). Lane header shows "N of M live downloads left today"; the confirmation sheet says "This uses one of your N live downloads left today"; 0 left disables Download with the existing limit message. Status refreshes after each live download. |
| 12.5 ZIP guard | Done (UI) | Plain `.zip` rows: Download disabled with "Collections (ZIP) can't be downloaded yet, so no live download is used." (`fb2.zip` unaffected). A server-side refusal before admission is still optional. |
| 12.6 Glass rule | Done | All `backdrop-filter` removed from `live-z.css`. Confirmation sheet and dimmer slightly more opaque instead. Cancel in the sheet uses ordinary tinted-glass colour classes (no `!important`). The Download glow (outer shadow) is kept as the Source Z identity. |
| 12.7 Touch sizes | Done | All `sm` GlassButtons in `LiveZ.tsx` and `Downloads.tsx` are now `md`. |
| 12.3 Recent downloads | Waiting | Needs the owner's privacy/retention decision (titles per member, retention period, admin visibility). |
| 12.8 Device check | Partly | See verification below. A real-iPhone pass of the signed-in live screens is still owed after publishing. |
| 12.9 Docs | Partly | This section; the `live-adapter.ts` header is now true. `docs/ZLIB_LIVE.md` / `babel/README.md` still to update after go-live. |
| 12.10 Two pages | Waiting | Owner decision. |

**Found and fixed while verifying.**
- Inside a job card, the shared translucent `SOFT` button style renders as white glass in dark mode (the kit shows its snapshot of the card behind it), so white "Cancel" text was unreadable. The job Cancel now has an opaque fill (`JOB_CANCEL`).
- Other `SOFT` buttons outside job cards looked right. Watch for the same effect wherever `SOFT` sits on a card.
- Toast grammar: "1 entry remains".

**Verification.**
- Front end: `npm run typecheck` passes, and the live build goes to `dist-staging/` only.
- Tests: `test_babel_live.py` **18/18**. Test 07 now sends CSRF; new tests 15–18 cover: unsafe legacy calls without CSRF refused and not forwarded; clear forwarded with the member's id; cancel forwarded with the member's id even when the browser names another member; two members get distinct ids.
- Also `test_zlib_live.py` **22/22** (new allowance test: rolling window, cap, pool limit, counts-only reply) and `test_webapp.py` **30/30**.
- Signed-in check without touching production: a throwaway Babel server (temporary database, one synthetic member, fake legacy service with sample jobs and Source Z rows, staging page), driven in WebKit with an iPhone 16 profile, light and dark. Results:
  - Clear finished → confirmation → toast "Removed 3 finished entries… 1 ready file deleted… 1 entry remains";
  - Cancel → job stops;
  - torrent notice and `ETA estimating…` shown;
  - lane shows "3 of 5 live downloads left today";
  - ZIP row disabled with its reason;
  - confirmation sheet shows the allowance line and a legible Cancel;
  - no page errors;
  - nothing ran against the live services.

**To go live (needs the owner's go-ahead).**
1. Rebuild and publish `dist-live` (atomic replace).
2. Restart **Babel Library Service** (loads the `server.py` CSRF/cancel change). Do this after step 1, because the old page sends no CSRF token. A member with an old tab open gets "Refresh and try again" on their next queue.
3. Restart **Swarmholler Library (loopback 8743)** (loads `zlib_live.py` / `webapp.py`). No transfers were running at 00:03 GMT; re-check first. Its per-member 24-hour counters are in memory and reset on restart.

**Coordination note.** Another session is editing the same files right now: an "In your library" lane (`ui/UploadedResults.tsx`, `library/user-library.ts`, `.mylib` rules in `live-z.css`, `Results.tsx`, `App.tsx`, `app.css`), plus an "Accept all" fix in `views/member/index.tsx` and `babel/README.md`. All changes from both sessions are intact and the combined source typechecks. But a build now would also publish that lane mid-work, so publishing should wait until it is finished or the owner says to ship both.

## 15. Shipped (2026-12-22, about 00:08 GMT)

Owner: "ship all". This includes the other session's "In your library" lane.

- **Before shipping.**
  - No edits in the shared source for several minutes.
  - Combined source checked: typecheck passes, the live build works, and tests pass (`test_babel_live` 18/18, `test_zlib_live` 22/22, `test_webapp` 30/30).
  - The new lane searches the member's already-loaded uploads and needs no new endpoint.
  - Signed-in smoke test on the throwaway harness (iPhone 16 profile): Clear finished with confirmation, Cancel, allowance counter, ZIP block and confirmation sheet all worked; no page errors.
- **Page.** `dist-live/index.html` was already byte-identical to the combined build (SHA-256 `7d4dcf53…`; the other session had published the same source). The local service and the public address serve it.
- **Babel Library Service** restarted with `Stop-/Start-ScheduledTask` (README procedure); new process listening on 8750 at 00:07:33 and serving member job polls. CSRF on unsafe legacy calls and member-scoped cancel are now in force.
- **Swarmholler Library (loopback 8743)** restarted after the read-only queue check in `docs/OPERATIONS.md` showed no active transfers; listening at 00:07:55. Member `/api/live/status` now returns `allowance {remaining, limit, pool_known}`. Per-member 24-hour counters restarted at 00:07 GMT, as expected.
- **Checks after restart.** Public `/` 200; anonymous `/api/v2/me`, `/api/jobs` and `POST /api/jobs` 401; the older local page on 8743 200.
- **Still open.**
  - The owner checks the signed-in screens on a real iPhone.
  - §12.3 durable recent downloads (privacy/retention decision).
  - `docs/ZLIB_LIVE.md` and `babel/README.md` updates for the new UI.
  - §12.10 keep or retire the old Swarmholler page.

## 16. Result sets aligned to the library index (2026-12-22, about 00:20 GMT) — published about 00:27 GMT

Owner: the three result sets ("In your library", Source Z, the main index) were not aligned vertically; Source Z cards showed only a "Z" instead of a number; keep the main index's standard and use colour only to tell them apart.

- **Cause.** The main index list sits straight in the Results panel with the `.recs` inset (10 px, 16 px from 768 px). The uploads and Source Z lanes each wrapped their cards in an extra tinted box with its own margin and padding (about 32–36 px on phones), gave their cards different phone padding, and used a badge in the number slot (`Z`, or a boxed number). On desktop a later `.mylib` rule also overrode the inset.
- **Change** (`live-z.css`, `LiveZ.tsx`, `Results.tsx`, `App.tsx`, `copy.ts`):
  - The lane boxes are gone, so both groups take exactly the `.recs` inset; the desktop rule now comes last.
  - Cards use the standard `.rec` grid and padding, keeping only their blue / green tint.
  - Numbers use the index style (`01`, `02`…) with digits tinted blue (Source Z) or green (uploads); Source Z cards are numbered again.
  - Group headings share one compact form (26 px icon, 15 px title, meta line). A matching neutral **Library index** heading ("N records on this page · source") appears above the local records whenever uploads or Source Z are shown.
- **Measured** on a throwaway loopback copy of the server with an upload, two Source Z rows and three index rows (WebKit; iPhone 16, iPhone SE, 1440 px; light and dark):
  - first-card left/right edges, number column and title column are identical across all three sets at every size;
  - all three number from `01`;
  - no horizontal scroll and no page errors.
- **Published** about 00:27 GMT (owner: "Publish it"): `dist-live/index.html` atomically replaced (`7d4dcf53…` → `8473c3b5…`), served identically by the local service and the public address. WebKit iPhone 16 render of `/`, `/login` and `/waitlist` (light and dark): no horizontal scroll, no page errors; anonymous `/api/v2/me` 401. Frontend only; no service restart needed. Rollback: restore the previous `dist-live/index.html` from git history.

## 17. Admin Database error and Items layout (2026-12-22, published about 00:55 GMT)

Owner screenshots: Admin → Database showed "The database could not be opened … The prototype could not initialise its local SQLite engine"; Admin → Items had a lopsided filter area, double scrollbars round a one-row table, and a square focus box on the pill-shaped Items tab. Owner: "fix these few obvious ui issues and ugly layout parts and bring them to live; function-wise the database error shall be fixed and checked".

- **Database: cause.** Reproduced on a read-only snapshot copy of the live database (SQLite backup API into a temp folder, served by a throwaway loopback server; production not written; the copy was deleted afterwards). The error was `CHECK constraint failed: action IN (…)`. The studio, an in-browser mirror seeded from the admin's API data, used its own stale copy of the schema (`views/studio/schema.sql`, from the design). That copy lacks the five audit actions the server added (`live.fetch.*`, `live.settings.update`, `live.cache.clear`), so the first real Source Z audit row made the whole load fail.
- **Database: fix.**
  - The studio imports the server's own `babel/schema.sql` (stale copy deleted), so the two cannot drift.
  - Seeding runs row by row: a row the mirror can't hold is skipped with a console warning instead of failing the whole view; the cause is logged.
  - Copy made truthful: no "prototype". The page lead now reads "A read-only view of the member and library database, loaded when you open it. Write mode only changes this view's copy." The write-mode banner and confirmation no longer claim changes reach live data (they never did: the mirror is in the browser). Backups line: "Snapshots of the library database, kept on the library host."
- **Database: checked** on the live-data copy, Chrome and WebKit:
  - the studio opens with no errors and no skipped rows;
  - `SELECT count(*)` matches the real snapshot (users 2, items 1, audit_log 71, waitlist 2);
  - `DELETE FROM items` is refused in read-only mode.
  - Not done: a server-side studio over the real file, as `api-contract-final.md` §8 specifies (writes, exports and authorizer on the host). That remains future work.
- **Items and admin tables.**
  - Filters are one left-aligned row across the panel.
  - The table wrapper gets room for the glass buttons' deliberate ~8 px canvas bleed and no vertical scrolling, so no scrollbars appear round a table that fits. The item column minimum eased (18rem → 13rem; table minimum 780 → 700 px).
  - Below 960 px the admin tables use the labelled card layout (was below 640 px).
  - The studio's structure tables wrap long defaults instead of scrolling sideways.
  - Measured on the live-data copy at 1440 / 1024 / 960 / 959 / 900 / 768 px and on an iPhone 16: no unintended scrollbars on any admin page. Remaining scroll areas are intentional: the phone tab row, the `CREATE` SQL box, and row grids on phones.
- **Focus ring (kit conflict).** The unlayered rule `:where(button, a):focus-visible { border-radius: 8px; outline … }` in `app.css` overrode the Liquid Glass controls' `rounded-full` and added a second outline on keyboard focus. It now skips kit controls (`[data-glass-host]`, `[data-slot]`), which draw their own ring; checked that a focused tab keeps its pill shape with the single kit ring. The same fix went into the design pack (`final/prototype/src/app.css`; `final/index.html` rebuilt; `final/SHA256SUMS.txt` regenerated and verifying).
- **Published** about 00:55 GMT. `dist-live/index.html` `8473c3b5…` → `c7917f16…`; local and public addresses identical; anonymous `/api/v2/me` 401; public pages render with no errors on an iPhone 16 profile. Front end only, no restart. `test_babel_live` 18/18.
- **Concurrent work.** Another session was editing `views/admin/LiveAdmin.tsx` and `views/admin/admin.css` at 00:55, after this build. Those edits are **not** in this publish. This session's `admin.css` changes are intact in the source.

## 18. Admin Overview — Recent activity column alignment fix (2026-12-22 ~01:29 GMT)

- **Finding (owner screenshot):** the `Recent activity` rows on `/admin` did not share column edges. Each row was its own grid ending in an `auto` time track, so rows with `4 minutes ago` / `9 minutes ago` shifted Actor and Target left compared with `just now` rows. Target IDs also overflowed their track between about 768 and 900 px and collided with / wrapped under Actor.
- **Fix (`babel/frontend/src/views/admin/admin.css`, `.librarian-activity` only; no TSX):** deterministic tracks `minmax(10rem, 0.8fr) minmax(0, 2.2fr) minmax(5rem, 0.5fr) 8rem`; every child gets `min-width: 0; overflow-wrap: anywhere`; time is a fixed, right-aligned `8rem` track with `white-space: nowrap`. Phone layout keeps its two-column stack; secondary Target text is `12.5px` on phones so a 32-char `live_job` ID stays on one line at 320 px.
- **Measured against the served CSS in headless Chromium at 1764, 1440, 1280, 1100, 1024, 900, 768, 640, 390, 360 and 320 px:** all six rows compute identical column x-positions at each desktop/tablet width (e.g. 1440 px: `179.5 / 397 / 977.8 / 1117.5`); zero text-box overlaps and zero scrollWidth overflows; no document horizontal overflow.
- **Published:** `npm run typecheck` and `npm run build:live` passed; `dist-live/index.html` rewritten at `01:28:44` local (`2,460,886` bytes). `http://127.0.0.1:8750/` serves the new rules. Hard-refresh the admin page.

## 19. Admin Overview, Worker and Settings — leading-box gap normalised (2026-12-22 ~01:36 GMT)

- **Finding (owner screenshots + follow-up "worker and setting page has exactly the same issue"):** Overview, Worker and Settings open with a grid wrapper instead of a `.panel`, and those grids reset their direct panels' `margin-top: 0`. Their first box therefore sat only `10px` below the tab row. Other admin tabs open with a `.panel`, whose own top margin supplies `28px` desktop / `20px` phone on top of the tabs wrapper's `10px` bottom margin (`38px` / `30px` total).
- **Fix (`babel/frontend/src/views/admin/admin.css`, CSS only):** `.librarian-content > :is(.librarian-stat-grid, .librarian-worker-grid, .librarian-settings-grid, .notice):first-child { margin-top: 20px; }`, rising to `28px` at `min-width: 768px`, mirroring `.panel`. Covers Overview's stat grid, Worker's status grid, Settings' grid, and the leading notice in Worker-offline / mail-off states. A grid that follows a notice is not `:first-child`, so it keeps only the normal content gap; Source Z's nested grids are unaffected.
- **Verified against served CSS in headless Chromium at 1440 / 1100 / 768 / 390 / 320 px:** Overview, Worker, Settings, Worker-offline and the Waiting-list panel reference all now show `38px` at the three wider viewports and `30px` at both phone viewports; offline Worker's following grid keeps computed `margin-top: 0px`; no horizontal overflow.
- **Published:** `npm run typecheck` and `npm run build:live` passed; `dist-live/index.html` rewritten at `01:36:17` local (`2,466,456` bytes) and served by `http://127.0.0.1:8750/`. Hard-refresh `/admin`.

## 20. Live database studio (2026-12-22, live about 02:38 GMT)

Owner: make the Database page a direct view of the live database ("ideally make them perfect, live view … use multiagent sonnet workers"), then bring it live.

- **How it was built.**
  - One shared contract (scratch `studio-contract.md`, following `api-contract-final.md` §8), then two Sonnet workers in parallel on disjoint files.
  - Backend: new `babel/studio_api.py`, a small lazy-load hook in `server.py`, and new `test_babel_studio.py`.
  - Frontend: `views/studio/index.tsx` rewritten on new `library/studio-api.ts`, copy updated, `seed.ts` and the in-browser sql.js copy removed. The single-file page shrank 2.43 MB → 1.46 MB.
  - Coordinated with the other Babel session by message (it confirmed no further edits).
- **What the page does now** (endpoints under `/api/v2/admin/database`, active admin only, CSRF on POST):
  - Structure from the real schema (row counts, columns, keys, indexes, CREATE SQL, file size, journal mode).
  - Browse with server paging, sort, filters and masked secrets (reveal toggle kept in memory).
  - SQL: read-only by default (read-only connection with `query_only` and an allow-list authorizer). Write mode needs the slide confirmation plus server `confirm_write`; a backup is taken before the first write per admin per 30 minutes; writes are audited as `database.write` with a digest, never the SQL.
  - Always refused: ATTACH/DETACH, `load_extension`, schema changes, PRAGMA writes, VACUUM, REINDEX/ANALYZE, transaction control, multiple statements.
  - 3 s read and 5 s write time limits. CSV/JSON export, masked and guarded against CSV formulas. Backups list, create and download (name-checked; path tricks get 404).
- **Review fixes by the lead session.**
  - (1) The worker had the authorizer *ignore* the search index's internal writes to dodge a "database disk image is malformed" error. That would have left search out of step. Replaced: in write mode the `items_fts*` tables are allowed in full (as when the server writes items); in read mode they are refused. FTS5's internal read-only `PRAGMA data_version` is allowed in read mode, so the search table can be queried.
  - (2) The hook passed `sys.modules[__name__]`, which breaks when server.py is loaded under another name. It now passes a small object that reads the module's globals.
- **Root cause found on the way: a schema bug affecting the whole app.**
  - The "malformed" error reproduced in plain SQLite 3.50.4 with the app's own schema, no studio involved. For example, editing a title from "one two" to "one two-three" failed.
  - `items_touch_updated_at` runs a nested `UPDATE items SET updated_at…`. SQLite fires it before `items_fts_after_update`, which then told FTS5 to delete words that were never indexed.
  - Fix: the FTS trigger is now `AFTER UPDATE OF title, subtitle, authors, journal_name, abstract, keywords, subjects, description` (`schema.sql`). `init_db()` replaces the old trigger on existing databases once and rebuilds the index.
  - The live index was intact beforehand (checked on a snapshot), so no data was damaged.
- **Verified.**
  - Suites: `test_babel_studio` 7/7 (including a regression test for title edits and the trigger migration), `test_babel_live` 19/19, `test_zlib_live` 25/25, `test_webapp` 30/30.
  - Stress: 30 consecutive studio writes kept SQLite and FTS5 integrity checks clean.
  - End to end on a read-only snapshot copy of the live database (throwaway loopback server; copies deleted afterwards), Chrome at 1440 px and WebKit iPhone 16:
    - Structure, Browse and SQL (read, and the read-only refusal) all work;
    - write unconfirmed → refused, confirmed → 1 change plus a before-write backup, second write → no new backup;
    - ATTACH refused; search still consistent; audit digest only;
    - CSV export with filename; backup create, list and download; traversal → 404.
- **Go-live** (owner: "bring them live").
  - Activity was quiet: no open uploads, no enrichment jobs.
  - Consistent backup `data/backups/library-20261222-023727-premigration.sqlite3` taken first (integrity ok).
  - Restarted "Babel Library Service" at 02:37:30; the migration applied, the trigger is now column-scoped, and integrity is ok.
  - Then `dist-live/index.html` was atomically replaced (`b5920acf…` → `d8f491fe…`; `b5920acf…` was someone else's publish after §17, and this build includes that source). Local and public addresses are identical.
  - Anonymous studio routes 401 (POST 403, CSRF); public pages render with no errors; live search index consistent (1 item, 1 indexed doc, title search hits).
- **Not checked.** The signed-in studio on the live service itself; that needs the owner's admin sign-in (no session was created in production).
- **Left over.** `sql.js` and `@types/sql.js` can be removed from `babel/frontend/package.json` later; they are no longer imported.

## 21. Auto-sync review (2026-12-22, about 02:55 GMT)

Owner: "check our local github to cloud auto syncing setup".

- **Outage found and fixed.**
  - The task (`Swarmholler AA - local authority sync`, every 5 minutes) had failed every run from 00:48 to 02:38 UTC, so GitHub was two hours behind, including the live builds.
  - Trigger: this session deleted and staged the removal of the stale studio `schema.sql` (§17).
  - Underlying bug: the script could not handle any deleted file.
  - Fixed in `tools/auto_sync.py` (deleted paths are skipped in the size and secret scans, still counted and path-checked) and verified as described in `docs/AUTO_SYNC.md` → Incident log.
  - The next scheduled runs (02:43 scan, 02:48 commit) pushed `074b612` to `main` and `review-implementation-20261221`; the local tree is clean.
- **Working as designed:**
  - identity guard (branch, origin URL, `gh` user);
  - temporary-index scan;
  - forbidden paths (no `.env`, `secrets.env`, databases, logs, `node_modules` or `incognito-*` are tracked: checked with `git ls-files`);
  - size limits;
  - secret patterns plus a search for the actual values in `babel/secrets.env`;
  - 60-second quiet interval;
  - lease-protected push with `autosync-backup/*` branches for any remote-only commits;
  - it never pulls, builds or deploys.
- **Decisions for the owner.**
  1. **Decided 2026-12-22 about 03:00 GMT — owner: "Keep it public".** No change made. Background: **the GitHub repository `itom123/swarmholler-AA` is public**, and auto-sync pushes the whole working tree to it every 5 minutes. No secrets, databases or private IPs/host aliases are tracked. Public files do include the Babel mail Worker address (`…workers.dev/send`, whose Cloudflare account subdomain contains the owner's name; bearer-protected), the site's sender and reply-to addresses, and the full server code and operations docs. These were first pushed at 22:47 on 21 Dec by another session. Options: make the repository private (simplest; history stays but is no longer public), or keep it public and move operational details out of tracked docs (history would still hold them).
  2. **No failure alert.** Options: a Windows notification after two consecutive failures; a line on the Admin → Overview page; or an email through the existing mail connector.

## 22. Admin → Database → Browse — sidebar control spacing (2026-12-22 ~09:58 GMT)

- **Finding (owner screenshot, red circle):** the `Table` select and the `Show sensitive values` switch in the Browse sidebar were flush. Computed gap from select bottom to switch root top was `0px` on desktop/tablet, because `.db-sidebar--browse` was a block box containing an `inline-flex` Switch with no separation.
- **Fix (`babel/frontend/src/views/studio/studio.css`, `.db-sidebar--browse` only; no TSX):** `display: grid; gap: 18px; align-content: start; padding-top: 0;`. `18px` is the studio's existing section rhythm (`.db-workspace`, `.db-main`, `.db-sql-view`, `.db-backups`). The existing phone rule `@media (max-width: 760px) { .db-sidebar--browse { gap: 12px } }` still wins on phones, preserving the compact mobile gap.
- **Measured against served CSS in headless Chromium:** select→switch gap is now `18px` at 1440 / 1100 / 900 / 768 px (was `0px` at all four); phones keep `12px` at 640 / 390 / 320 px; no horizontal overflow; switch root is blockified as a grid item (`display:flex`) with its label/control still centre-aligned.
- **Published:** `npm run typecheck` and `npm run build:live` passed; `dist-live/index.html` rewritten at `09:57:19` local (`1,462,009` bytes) and `http://127.0.0.1:8750/` serves the new rule. Hard-refresh `/admin/database`.

## 23. Live download "busy" lock removed (2026-12-22, page live about 15:31 GMT, service about 15:32 GMT)

A remote member saw "The live catalogue is busy" on every Source Z card after their own 8-second download.
The page had read the status once, mid-download, and never again. Full record:
[live-busy-incident-20261222.md](live-busy-incident-20261222.md).

## 24. Results paging and one Refresh (2026-12-22, published between 15:38 and 15:53 GMT; in auto-sync commit `97dad2e`)

- **Owner's report:**
  - "Load more" belonged to Source Z, but the top arrows paged the library index.
  - `Results [ 41–80 ]` described the library index, which sits far below that header.
  - Refresh should cover everything, and it sat too far right.
  - "zlib should have its own arrow to flip pages".
- **Results header** (`ui/Results.tsx`):
  - The header now holds only `03 Results` and one **Refresh** at its right end, at the header's own inset (27 px from the panel edge, the same as the title's left inset). The old lane button sat at the edge.
  - The top pager is gone. The library index keeps its arrows at the end of its records.
  - When Source Z or member uploads are shown, the record range moves onto the `Library index` heading (`Library index [ 41–80 ]`). With the index alone, the range stays in the header, directly above the records.
- **One Refresh:**
  - `App.onRefreshAll` reloads the library index page on screen (`useLibrary.reload()`: same search and page, cards kept while loading).
  - It also reloads the Source Z page on screen (`refresh=1`) and the live status.
  - The status line now says the page actually being loaded (`View.pagingTo`), not "next page".
- **Source Z paging** (`ui/LiveZ.tsx`, `library/useLiveZ.ts`):
  - "Load more" is replaced by the lane's own blue `← Page 2 of 3 →` pager after its cards.
  - A page replaces the cards instead of appending.
  - The heading shows the page's range (`Source Z live catalogue [ 21–40 ]`) and `Page 2 of 3 · just now`. Card numbers continue across pages (page 2 starts at 21; 20 rows a page, `SEARCH_PAGE_SIZE`).
  - Flipping from the bottom arrows jumps the lane's top to just under the frozen bar. The jump is instant, because the new cards' layout shift cancelled a smooth scroll.
  - The lane no longer has its own Refresh. Its error banner keeps **Try again**.
- **Shared pager:** `Pager` in `Results.tsx` is now generic (label, own aria-label, tint), used by both groups.
- **Verified:**
  - `npm run typecheck` passes.
  - Scratch build against a mock library API (3 live pages, 100 local records): independent paging (Source Z page 2 = 21–40 while the index goes to 41–80); one Refresh reloaded live page 2 with `refresh=1` and the index on 41–80.
  - Bottom-arrow flip lands the lane at 150 px.
  - Phone width: Refresh stays on the title row. No console errors.
- **Published:** `npm run build:live`. SHA-256 `6691719e…` → `cae8447d…`; `http://127.0.0.1:8750/` serves the new hash.

## 25. D6 remote lookup shown as "Under construction" (2026-12-22, published between 15:53 and 16:04 GMT)

- **Owner's request:** "D6 remote feature currently is not available … temporarily make it un-clickable with appropriate UI to make it clear that this is under construction, no need for interface, just basic icon UI".
- **One flag:** `unavailable: true` on the D6 entry in `SOURCE_DEFS` (`library/live-adapter.ts`; new optional `Source.unavailable` in `library/types.ts`). Remove that line to bring D6 back; nothing else needs undoing.
- **Desktop** (`ui/SearchArea.tsx`, `.src-soon` in `app.css`):
  - D6 leaves the source tabs.
  - A dashed, dimmed pill follows the tabs: globe, `D6 · Remote`, and an amber `Under construction` tag with a traffic-cone icon (`ConeIcon`, `ui/icons.tsx`).
  - Hover shows "D6 · Remote is under construction and can’t be selected yet." It has `aria-disabled` and a not-allowed cursor.
  - The kit's `GlassTabs` was not edited (copy-verbatim kit code with no disabled option).
- **Phones:** the source menu lists `D6 · Remote · under construction` as a disabled row.
- **Guard:** `useLibrary.selectSource` refuses any `unavailable` source, so no path (tabs, menu, keyboard, preview script) can switch to D6. The remote options panel (B4) therefore never shows.
- **Verified:**
  - `npm run typecheck` passes.
  - Scratch build against the mock with all 8 sources: tabs `All local, D1–D5, D7` plus the D6 pill.
  - Clicking the pill keeps `All local`, with no remote panel.
  - At phone width the D6 row is disabled, and tapping it keeps `All local`. No console errors.
- **Published:** `npm run build:live`. SHA-256 `cae8447d…` → `4fe254b0…`; `http://127.0.0.1:8750/` serves the new hash.

## 26. Upload a book: drag and drop fixed (2026-12-22, published before 16:04 GMT)

- **Owner's report:**
  - "dragging a book shows no ui and no upload feature … currently i can only use select file".
  - "if we allow bulk upload, then ui should follow being designed, if not, it should be clear too … fix it, allow drag".
- **Causes found:**
  1. The drop box had a highlight style (`.mb-drop[data-active]`), but nothing ever set it, so a drag showed no feedback.
  2. Only the dashed box handled drops. A file dropped anywhere else was handled by the browser, which may open or download it.
  3. **Profile page:** a file chosen or dropped there was handed to the upload page but never uploaded. `UploadPage` pre-filled `file` from the hand-off, and its upload effect only ran when `file` was empty.
- **Decision: one file per upload.** Each upload goes file → details form → save, and `/api/v2/items/upload` takes one file per request. So bulk is refused clearly, not half-supported.
- **Changes:**
  - `library/file-drop.ts` (new):
    - `useFileDrop` makes the whole window the drop target while a drop zone is on screen.
    - `installDropGuard` (called in `main.tsx`) ignores stray file drops on every other page or step, with a "no drop" cursor, so the browser never opens the file and leaves the Library.
    - Text and link drags are untouched.
  - `views/member/index.tsx` `UploadDrop`:
    - A full-window overlay while a file is dragged: "Drop to upload this book / journal", the accepted formats, "One file at a time".
    - The dashed box highlights and has a permanent "One file at a time" chip.
    - Dropping several files shows "Drop one file at a time. You dropped N; each upload gets its own details step." and uploads nothing.
    - The file chooser resets so the same file can be picked again after an error.
  - The profile-page hand-off now always uploads.
  - Copy: `MB.upload.oneAtATime`, `oneAtATimeError`, `dropOverlayBook`, `dropOverlayJournal`; `dropKeyboard` now says one file.
- **Verified:**
  - `npm run typecheck` passes.
  - Scratch build with a mock upload endpoint, using real `DragEvent`s with a `DataTransfer` file:
    - Dropping on the page heading of `/me/upload` showed the overlay, uploaded the file (2,048 bytes) and moved to Details with the title filled in.
    - Three files showed the one-at-a-time message and uploaded nothing.
    - A drop on the profile page went to the upload page and uploaded (4,096 bytes).
    - On the Details step and on the search page, file drops were blocked (`dropEffect: none`) with no navigation or upload. A text drag was not intercepted.
    - The overlay clears on drag leave. No console errors.
  - Not tested: a physical drag from Finder or Explorer on a member's device. Synthetic events cover the same handlers.
- **Published:** `npm run build:live`. SHA-256 `4fe254b0…` → `163d594a…`; `http://127.0.0.1:8750/` serves the new hash.

_Times in §24–§26 were first written as estimates. They were corrected on 22 Dec from the auto-sync commit history: `cae8447d` is first in `97dad2e` (15:53), and §25–§26 went live before a 16:04 clock check._

## 27. Enrichment worker: no more "offline", Chicago-style metadata, roomier Details step (2026-12-22; page 16:14:31 GMT, worker 0.3.1 16:16:37 GMT)

- **Owner's report:**
  - "The worker is offline right now … 5%; worker dies so easily for book detail crawling, make sure it is efficient and powerful enough and does not die so easily".
  - "the worker is not clever enough to give correct title, i want CMOS standard for everything".
  - "the awkward crowded ui in book upload page".
- **Causes found (logs and DB):**
  - **Silent, not dead.** Job 2 (792 pages, 38 MB) ran 15:59:09–16:00:32 with no heartbeat. The server calls the worker offline after 35 s of silence (`server.py` worker health), so members saw "offline" at 5%. `extract_pdf` called `extract_text` on every page even after collecting the 12 it used.
  - **No crashes.** The worker's four restarts in 19 h coincided to the second with restarts of the server and mail connector (logon/boot), and `worker.log` holds no traceback.
  - **Stranded jobs.** A job running during a restart would have stayed "running" forever: nothing reclaimed expired leases.
  - **Bad titles.** The prompt says the JSON Schema is "provided below", but the worker never sent it. When the model returned confidence keyed per field, schema validation rejected the whole answer and the worker fell back to embedded PDF metadata or the file name, with no clean-up. Reproduced live on 22 Dec.
- **Worker changes** (`babel/worker.py`, now `babel-worker 0.3.1`, prompt `metadata-v2`):
  - `Pulse` thread with its own DB connection: heartbeat and job lease every 5 s while a job runs.
  - File reading runs in a child process (`worker.py --extract`) with a 90 s limit (`BABEL_WORKER_EXTRACT_TIMEOUT`). A broken or hostile file can't hang or crash the worker; on timeout the member gets a file-name suggestion (`extract_timeout`).
  - PDFs are read from the front matter only: at most 30 pages scanned, 15 text pages, 60,000 characters.
  - `reclaim_orphans()` at start and every 30 s: a running job whose heartbeat is older than 90 s is requeued, or failed after `max_attempts`.
  - Model call retried twice (3 s, 8 s) on timeout, dropped connection, 429 or 5xx.
  - The JSON Schema is now sent. `repair_model_output()` fixes shape slips (per-field confidence, empty strings, hyphenated ISBN, list lengths) instead of discarding a good answer; doubtful values become null.
  - Junk embedded titles ("Microsoft Word - …", "untitled", "scan0001") are ignored. File-name titles drop download-site tags and "(Author …)" blocks, and a double space becomes the subtitle break.
  - Image-only files get an editable suggestion with `no_extractable_text` instead of failing.
  - Default model input is 30,000 characters (`.env` still sets 60,000; front-matter text is ~19,000 characters on both real books, so either works).
- **Chicago Manual of Style 18** (`babel/chicago_style.py`, applied in `finish_job` to every suggestion; same rules added to `worker-system-prompt.md`):
  - English titles in title case (§8.160), hyphenated compounds (§8.162), subtitle after a colon and starting with a capital (§8.166–§8.167), double titles "…; or, The …" (§8.169).
  - Titles in other languages: sentence case is left to the model (§11.8); only the first letter is ensured. CJK is untouched.
  - Initials "P. D. James" (§10.14); natural name order; life dates and roles removed.
  - Publisher short form without "The", Inc., Ltd., Co., & Co. (§14.33); "&"/"and" kept as printed (§14.34).
  - Applying §14.33 (written for notes and bibliographies) to the catalogue's publisher field is a project choice, made to keep one form everywhere.
- **Upload Details layout** (`views/member/index.tsx`, `member.css`):
  - A labelled "Item type: Book | Journal" row (medium size instead of large).
  - A divider and 22 px before the details.
  - The file name and size under the cover.
- **Verified:**
  - New `test_babel_worker.py`: 14/14 pass. It covers Manual examples, front-matter-only reading of a 400-page PDF, file-name fallback, junk-title filter, extraction time limit, broken file, pulse, orphan reclaim, and repair of the real malformed answer. `test_babel_live` 19/19 and `npm run typecheck` also pass.
  - Real files, read-only: the 792-page book now takes 1.9 s to read plus 1.5 s for the model (83 s before). Result: *The Hitch Hiker's Guide to the Galaxy: A Trilogy in Five Parts*, Douglas Adams, William Heinemann, 1995. The 134-page book: *Representations of the Intellectual: The 1993 Reith Lectures*, Edward W. Said, Vintage Books, 1994.
  - Mock browser: the Details layout as described; no console errors.
- **Published and restarted:**
  - `npm run build:live`. SHA-256 `163d594a…` → `9caa6881…` at 16:14:31; `:8750` serves it.
  - Worker task restarted with no jobs running: 0.3.0 at 16:14:48, then 0.3.1 at 16:16:37 with the schema fix. Heartbeat confirmed.
  - Existing suggestions were not regenerated.

## 28. No-results state redesigned (2026-12-22, published 16:58:08 GMT)

- **Owner's decision:** "completely redesign book (result of search) not found error page, currently it is an ASCII glitch effect that DOES NOT fit our UIUX and general liquid glass interface".
  - This overrides the handover pack's rule that the ASCII glitch plate is the no-results art (`08-design-system.md`, `03-experience-map.md` row "Public search no results").
  - The pack is checksummed (`SHA256SUMS.txt`), so it was not edited; this entry records the departure.
- **New state** (`NoMatches` in `ui/Results.tsx`; `.nomatch*` in `app.css` replaces `.none*`):
  - It is a sibling of the first-load state, not an error plate: a soft 64 px tile with a new magnifier-with-dash icon (`SearchEmptyIcon`), the source code line, "No matches for “…”", one sentence of guidance, glass buttons and the Try chips.
  - **The next steps are buttons worked out from the search:**
    - "Try {query}*": a prefix search, when the last word has at least 3 letters or digits.
    - "Search All local": when a single index was searched.
    - "Clear search".
  - **Compact version** when uploads or Source Z already show results (or are loading): the "Library index" heading with "No matches for “…” · All local" and the same small buttons, left-aligned with the other group headings.
  - The Source Z lane's "No books matched" note now uses the same icon; it used a check mark, which read as success.
- **Bug fixed on the way** (`App.tsx` `pressSearch`):
  - Right after a search the Search button stays in "Searched" and ignores clicks until the form change resets it a render later. A Try chip or suggestion tapped straight away therefore did nothing.
  - It now retries for up to 1 s on a 25 ms timer. `requestAnimationFrame` was not used because it pauses in background tabs.
- **Removed from the member search:** the `AsciiGlitch` import and the `noneArt` copy, plus the `stillGlitch` prop.
  - `ui/AsciiGlitch.tsx` and `copy/access.ts` `noMatchArt` remain, but nothing renders them now (`views/access` only imports the component).
- **Verified in the mock browser:**
  - Full state (local and Source Z both empty).
  - "Try zzzquark*" tapped while the button still said "Searched": it ran and was not offered again.
  - Compact state under 20 Source Z cards, left-aligned (heading at the panel inset).
  - D1 search offers "Search All local", which switches source and searches again; the code line shows "D1" (no "D1 · D1").
  - Dark mode checked; no console errors.
  - `npm run typecheck` passes.
- **Published:** `npm run build:live`. SHA-256 `9caa6881…` → `f5471557…` at 16:58:08; `:8750` serves it.

## 29. "Did you mean …?" for local searches (2026-12-22; page 17:13 GMT, service 17:14:30 GMT)

- **Owner's request:**
  - "when user has a wrong murky input (like they want to type Jane Austen but typed Jan Auste) we need to give do you mean: ____? feature, use industry standard".
  - Then: "many times there is indeed results but not exactly the most clear or accurate … similar to google … it will give you your results; but also give you do you mean ____?".
  - And: "search on github if anyone already has a great high star repo".
- **Prior art checked on GitHub:**
  - SymSpell (wolfgarbe/SymSpell, MIT, 3,505★) is the standard symmetric-delete algorithm and is what `spelling.py` implements.
  - Its Python port symspellpy (877★) was not used: it keeps the dictionary in memory, and the catalogue vocabulary (2.1M terms) would need several GB of RAM in the service.
  - RapidFuzz (4,261★) is not installed and the pure-Python distance is fast enough.
  - pyspellchecker, Hunspell and LanguageTool (natural-language dictionaries), and JamSpell and NeuSpell (trained models), don't know catalogue names and titles.
- **Backend (`spelling.py`, `webapp.py` `/api/suggest`):**
  - **Dictionary.** `suggest.db` is built from each catalogue's FTS5 vocabulary (`fts5vocab`, title+author): alphabetic terms of 3–24 letters in at least 2 records, with frequency. SymSpell delete keys (7-character prefix, one delete) are kept only for terms occurring at least 5 times. Build: about 25 s; 447 MB.
  - **Candidates.** A word is a likely typo when a neighbour is 20× more common; otherwise neighbours are plausible swaps.
    - Edit cost is weighted the way people mistype: a doubled letter costs 0.5, a final letter 0.75, a first letter 1.5.
    - Plural/singular pairs are never offered; all-caps acronyms, prefix searches (`*`) and common short words are left alone.
  - **Collation, checked against the real indexes (FTS counts up to 10,000):**
    1. The best combination of typo fixes.
    2. Real-word swaps on top, which must multiply the results 5× (a search with typos, or one that finds almost nothing).
    3. For a search with no typos, a swap must fit the rest of the search 10× better by association (results per occurrence of the word); that's how "virginia wolf" finds "virginia woolf".
    - A suggestion is offered only when it finds clearly more records than the search as typed.
- **Page:**
  - With results, the line "Did you mean [Jane Austen]" sits under the Results header (`DidYouMean`), with the results kept below it.
  - With no local results, the no-match state reads "Did you mean **…**?" and its primary (ink) button is "Search “…”", ahead of the prefix and Clear search buttons; the compact version shows "Did you mean “…”?".
  - Tapping fills the corrected words back into the fields they came from (q/title/author) and presses Search, so Source Z runs too.
  - The suggestion is fetched alongside each new search, never delays results, and is never the search already on screen.
- **Verified:**
  - On the real catalogues (read-only), out of 57 searches, these were corrected: Jan Auste → Jane Austen, Tolkein → Tolkien, harry poter → harry potter, Edward Siad → Edward Said, machine lerning → machine learning, elliptic curvs → elliptic curves, the great gatsbi → the great gatsby, orwel 1984 → orwell 1984, crime and punishmnet → crime and punishment, shakespear → shakespeare, nietzche → nietzsche, virginia wolf → virginia woolf, agatha christy → agatha christie, jane austin → jane austen, representations of the intellectaul → representations of the intellectual.
  - No suggestion on the 34 correct searches tried (e.g. Paul Auster, war and peace, Umberto Eco, karl marks, tom wolfe, susan sontag).
  - Median 20 ms; slowest about 200 ms.
  - `test_spelling` 7/7 and `test_webapp` 30/30 pass, and `npm run typecheck` passes.
  - Mock browser: the line above results, tap → corrected search, the line gone afterwards, the no-match primary button; no console errors.
- **Not covered:** spellings two or more edits away from a real word in the catalogue ("steven hawking" → "stephen hawking", "karl marks" → "karl marx", "dostoyevski").
- **Published and restarted:**
  - `npm run build:live`. SHA-256 `f5471557…` → `69432119…`; `:8750` serves it.
  - Service restarted with 0 active jobs at 17:14:30. Live: `/api/suggest?q=Jan+Auste` → "Jane Austen" (1 → 5,924 records); `q=Jane+Austen` → null; anonymous via Babel → 401.
  - The `suggest.next.db` swap-in added afterwards loads at the next restart.

## 30. "Did you mean" moved onto symspellpy, the SymSpell port, unmodified (2026-12-22, service 17:28:40 GMT)

- **Owner's request:** "remove your code 注释, check their repo, go to theirs and complement unchangingly use their code and implement into our system for further stability".
- **Upstream checked:**
  - `wolfgarbe/SymSpell` (MIT) lists `mammothb/symspellpy` as its Python port. symspellpy is a port of SymSpell v6.7.2 that runs the original project's unit tests.
  - Installed **unmodified** from PyPI: `symspellpy==6.10.2` (latest release, 7 Nov 2026) with its fast-distance extra `editdistpy==0.5.0` (prebuilt Python 3.14 wheel). Both are MIT, pinned in `requirements.txt` and recorded with their licence texts in `THIRD_PARTY_NOTICES.md`.
- **`spelling.py` rewritten without my comments.**
  - symspellpy now does the dictionary, candidate generation and edit distance: `SymSpell(max_dictionary_edit_distance=2, prefix_length=7, DAMERAU_OSA_FAST)`, `load_dictionary`, `lookup(…, Verbosity.ALL)`.
  - My own SymSpell re-implementation (SQLite delete keys, Damerau-Levenshtein, typo-cost weights) is removed, along with `suggest.db` (447 MB).
  - **Kept as integration code:**
    - the export of catalogue vocabulary to symspellpy's standard `word count` dictionary file;
    - the policy on which candidates to offer (likely typo when 20× more common, plural pairs skipped, acronyms and prefix searches skipped, first-letter change costs 1.5);
    - the collation that checks each suggestion against real FTS result counts.
  - Comments were also removed from the `/api/suggest` route in `webapp.py`.
- **Dictionary:** `suggest_dictionary.txt` (git-ignored), 559,570 words occurring at least 20 times, 7.5 MB.
  - Measured: the ≥20 dictionary takes about 10 s and about 700 MB of RAM; the ≥5 dictionary (1.29M words) would take 21 s and 1.4 GB, for no better suggestions. The PC has 63 GB.
  - The service loads it in the background at start (`spelling.warm()` in the `swarmholler` launcher before `serve_forever`). Until it is ready, `/api/suggest` answers `null`.
- **Results on the real catalogues:**
  - All 17 misspellings in the test set are corrected, including "agatha christy" and "Jan Auste".
  - New: "steven hawking" → "stephen hawking", which the old code could not do.
  - No suggestion on the other 39 correct searches. Median 35 ms; slowest about 380 ms.
- **Tests:** `test_spelling` 9/9 (symspellpy with a synthetic dictionary loaded through its own loader) and `test_webapp` 30/30 pass.
- **Live:** service restarted with 0 active jobs at 17:28:40.
  - The first call during loading returned `null`.
  - Then: "Jan Auste" → "Jane Austen" (1 → 5,924), "agatha christy" → "agatha christie", "steven hawking" → "stephen hawking" (19 → 2,157), "Jane Austen" → `null`.
  - The page needed no change.

## 31. Phone view: glass blobs, blur and scroll glitches (2026-12-22, published 17:38 GMT)

- **Owner's report:** two iPhone screenshots and a 9.6 s screen recording, with "blurry liquid effect that cause UI bug; the glitching of scrolling effect when users scroll, fix all of these".
- **What the recording showed** (frames extracted at 10 fps, top bar cropped):
  - While scrolling, the yellow glass "Searched" button grew dark tendrils towards the "✓ 2" downloads chip and the search field.
  - The frozen bar's glass smeared.
  - In a still screenshot, the first Source Z title stayed underlined and blue.
- **Causes:**
  1. **Pull.** Every kit button has "pull" on by default (`GlassLayer` `pull`, PULL in `engine.ts`): hold the glass and drag, and it stretches after the pointer like gel. On a phone a scroll that starts on the button is such a drag, hence the tendrils.
  2. **Stale refraction.** Glass in the frozen bar sits over content that scrolls beneath it. Its refraction is a picture of the page taken when still, so while scrolling it bends a stale picture, which reads as blur and dark smears.
  3. **Fixed background.** The colour field uses `background-attachment: fixed` on `body` and `.bar`. iOS does not support it; Android repaints the whole page on every scroll frame.
  4. **Sticky hover.** A tapped element keeps `:hover` on touch screens, so `.sz-row__title:hover` stayed underlined.
- **Fixes:**
  - **Kit (`components/liquid-glass/glass-layer.tsx`, two lines at existing decision points; shader and engine untouched):**
    - a layer inside `[data-glass-flat]` keeps the host's CSS look, the kit's own fallback (as `disabled`);
    - `pull` is off on coarse pointers (`(pointer: coarse)`).
  - **`ui/SearchArea.tsx`:** the frozen bar carries `data-glass-flat` on touch screens. The Search button, fields and downloads chip use the CSS look there; glass elsewhere (cards, Download buttons, tabs) keeps rendering.
  - **`app.css` `@media (pointer: coarse)`:** `body` background scrolls with the page, and `.bar` is the plain page colour. A scrolling second copy of the colour field showed as a lighter band.
  - **`live-z.css`:** hover-only underline and colour on `.sz-row__title`, `.sz-details-link` and `.mylib-row__title`, now inside `@media (hover: hover)`.
- **Verified in the mock browser:**
  - Phone emulation (375×812, touch, dark): the bar is flat (0 of 4 glass layers draw), `(hover: hover)` is false, and the body background scrolls. The stuck bar over scrolling cards is solid dark, with a clean "Searched ✓" pill and no blob; the cards' glass buttons still draw.
  - Desktop is unchanged: glass in the bar, fixed colour field.
  - `npm run typecheck` passes; no console errors.
  - Not yet checked on a real iPhone, since emulation cannot reproduce iOS touch scrolling.
- **Published:** `npm run build:live`. SHA-256 `69432119…` → `1ac730f9…` at 17:38; `:8750` serves it. The served bundle has `.sz-row__title:hover` inside `@media (hover:hover)`.

## 32. Glass visuals restored on phones; frozen-bar pixel shift fixed (2026-12-22, published 17:50 GMT)

- **Owner's response to §31:** "i don't want these flat looks, i still want the pull and gel and blur and smears or whatever other visuals". Also: "one other key bug you didn't fix, there is constant pixel shift … of the frozen search bar, when scrolling".
- **Reverted from §31:**
  - The flat CSS look of the bar on touch screens (`data-glass-flat`) and "no pull on touch".
  - `components/liquid-glass/` has no diff against git again.
  - The touch-only scrolling background and solid bar are gone; the colour field is `fixed` again everywhere.
  - Kept: hover-only underline on titles (it removes no visual).
- **Pixel shift, measured:** every frame of the recording (30 fps, 216 frames) was cropped to the top bar, and the yellow button's top edge and the "ALL LOCAL" label's top were tracked.
  - At rest the bar sits at y=189/159; while scrolling both jump together by 1–7 video px (about 1–5 CSS px) frame to frame.
  - So the whole `position: sticky` bar moves, not just its glass.
- **Cause:** `overflow-x: clip` on the bar's ancestors (`html`, `body`, `.page`, added for R4.5 so glass bleed never widens the page).
  - iOS Safari shakes a sticky element while scrolling and toolbar resizing when an ancestor has `overflow-x: clip`.
  - Sources: WebKit bug 247130; the Nomadware write-up "The bug our agents couldn't see", where only removing the clip helped and `translateZ(0)`/`backface-visibility` did not.
- **Fix:**
  - The clip moves to full-width bands beside or inside the bar, never around it: `.page-band` around the header (Shell), the search header and the content after the bar (App), and `.bar__band` inside the bar (SearchArea).
  - Routes without the bar keep a page-level clip (`.route-page`).
  - The bands are full width, so glass is clipped only at the screen edges; vertical overflow (gel pull below the bar) stays visible.
- **Verified in the mock browser:**
  - The bar's ancestors no longer clip (`main` and `body` visible; `html` is the page scroller).
  - No sideways overflow (`scrollWidth === clientWidth`) at 320 px (start, results, scrolled with the bar stuck) and 375 px, on `/me` and `/me/upload` at 320 px, and on desktop at 1,164 px.
  - The bar glass draws again on phones; the bar sticks at top 0; no console errors; `npm run typecheck` passes.
  - **Not verifiable here:** the jitter itself is iOS-only. Confirm by re-recording on the iPhone.
- **Published:** `npm run build:live`. SHA-256 `1ac730f9…` → `3a2c62c0…` at 17:50; `:8750` serves it.

## 33. Refresh drawn over the frozen bar; status line moving at "03 Results" (2026-12-22, published 18:07 GMT)

- **Owner's report (new phone recording):** "the refresh button is as it were one layer above the frozen pane, fix it, this is causing the mixed blur effect mentioned above; the distance between [showing 1-17 ,etc.] and the search bar changes when enters 03 results zone … fix all, no visual design or style change".
- **§32 confirmed on the device:** in the new recording the stuck bar holds its position while scrolling (129/130 video px, ±1). The sticky jitter is gone.
- **Cause 1: glass melting across the frozen bar.**
  - The Liquid Glass engine's cohesion melts button glasses that come within 6 px of each other into one body. It paired them by screen position only.
  - Page buttons scrolling under the bar (Refresh, Download, Save) melted with the bar's "Searched" button and the "✓ N" / "1·0%" downloads chip.
  - The melted body was drawn in the bar's canvases. Refresh comes later in the DOM, so it counted as the upper glass and its top was drawn over the bar edge.
  - Reproduced in WebKit (iPhone 13, dark): the chip grew a dark tail toward Refresh at every offset from 11 to 16 px under the bar.
- **Cause 2: the status row changed height.**
  - `.bar__status` had `min-height: 32px` in border-box, so the 12 px bottom padding sat inside the 32 px.
  - Without the chip the row was 32 px tall (bar 122 px, gap above "Showing …" 10 px). When the Downloads panel scrolls under the bar and the 32 px chip appears, the row was 44 px (bar 134 px, gap 16 px). That happens just before "03 Results".
- **Fix (no visual design change):**
  - `components/liquid-glass/engine.ts`: each melt candidate records the `[data-glass-layer]` it sits in. Glasses on different layers are never neighbours, so they never melt. Glass with no layer is the page itself, so page↔page and bar↔bar melting is unchanged.
  - `ui/SearchArea.tsx`: `form.bar` carries `data-glass-layer`.
  - `app.css`: `.bar__status` is `box-sizing: content-box`. The row is the same height with or without the chip.
  - Effect: the gap under the bar is now always the chip-present value (16 px; bar 134 px). Before, it was 10 px at rest and jumped to 16 px.
- **Verified:**
  - WebKit iPhone 13: no melt tail at offsets 11–16 px, and Refresh passes under the bar edge.
  - Status row: 44/134/16 px with and without the chip (WebKit, and Chromium at 375 px and 1,179 px).
  - No sideways overflow at either width; `npm run typecheck` passes.
- **Published:** `npm run build:live`. SHA-256 `3a2c62c0…` → `09c45558…` at 18:07; `:8750` serves it, and the served bundle contains `data-glass-layer` and the content-box rule.
