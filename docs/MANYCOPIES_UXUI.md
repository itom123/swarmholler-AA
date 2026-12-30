# Many Copies — UX/UI handover

This is the handover for the UX/UI agent. Backend and a functional baseline lane are in the same branch. The lane is not deployed yet. Read [MANYCOPIES.md](MANYCOPIES.md) for the contract and [UI.md](UI.md) section 10 for the design rules.

## What exists now

- `babel/frontend/src/ui/ManyCopies.tsx` is the lane. `tools/shared_ui.py` copies it to `live-ui/src/ui/ManyCopies.tsx`.
- `babel/frontend/src/ui/SearchScreen.tsx` renders it below `LiveZ` inside the existing Source Z section when the Source Z section is on.
- Styles are appended to `babel/frontend/src/ui/parts.css` with the `mc-` prefix and copied to `live-ui`.
- Backend: `GET /api/live/manycopies/status`, `summary`, `search`, `book`; `POST /api/jobs` mode `manycopies`; loopback admin routes.
- Current controls: three text tabs (Books, Gutenberg, Articles), Refresh, Previous/Next, `Open` link and `Get a copy` button per row.
- Current states: disabled (renders nothing), no query, loading first page, error, empty page, rows, previous/next footer.
- Current accessibility: tablist roles, `aria-selected`, `aria-busy`, `role=status`, `role=alert`, focus-visible outlines.
- Widths: rows use a three-column grid on desktop and collapse the actions to a new line below 640 px.

## Gaps to improve, in priority order

1. **One lane, two sources.** The lane lives inside `sec-zlib`. A member cannot turn Many Copies off without turning Z-Library off, and the right rail count (`zlibCount`) counts only Z-Library. Add `sec-manycopies` to `SectionId`, `section-look.tsx`, `SearchScreen.tsx` and the section rail. The control for Many Copies must be independent from Source Z. Keep the query shared. Verify the right rail shows a count for each lane, including `0` and `…` states.
2. **Use the library's own controls.** The current tabs, Refresh and pager are plain bordered pills. Replace them with `LensTabs` (or the existing section pattern) and `GlassButton` / `GlassActionButton`. Rows should use the same card, chip and spacing language as `LiveZ.tsx` and `Results.tsx`. Do not copy Z-Library's blue accent; give Many Copies one restrained tone from `ui/tones.ts` and use it consistently for the kind chip and main action.
3. **Row content.** Show title, author, year, language, format and size using `library/names.ts` for language and type labels. Current code prints raw `row.lang` and uppercase `row.format`. Long authors must collapse to three names and `et al.` Treat the article `author` field as a mixed author/journal/year string; split it or show it as a secondary line without inventing fields.
4. **Actions.** `Open` should be the secondary action and should have a clear accessible name (`Open "<title>" on Many Copies`). `Get a copy` is the primary action and needs a confirmation step consistent with Z-Library (title, format, size, source). If the row already maps to a local `catalogue` result, show that state and point to the local action instead of `Get a copy`. Gutenberg rows need a single `Read on Many Copies` action; do not show a disabled download button.
5. **Queue feedback.** `Get a copy` currently calls `onQueued` directly and relies on the existing job toast and download shelf. Check that the queued state survives a fast `ready` response, that repeated presses do not make duplicate jobs, and that the row shows a busy label. On `not_found` from the job, replace the row action with a recognizable "Not available on Many Copies" state without moving the page.
6. **Loading and empty states.** Use the library's skeleton/quiet loading pattern, not the current text line. The first load should keep the lane's height stable. Distinguish: no query yet (do not show a large empty box), no rows for this tab, rows on another tab, last page (`more:false`), stale cache with `notice`, and upstream error with a `Try again` button. The current text-only footer `Showing N from M` is technical; replace it with the existing pager pattern or a concise count.
7. **Refresh.** Refresh currently only refreshes Many Copies. The page-level Refresh in `Results.tsx` does not touch Many Copies. Either connect it to the lane or give the lane its own clearly scoped refresh. Keep one `aria-live` status per lane.
8. **Mobile.** Test 320–430 px. Current tabs and Refresh wrap; the footer can crowd. Keep one row per card, actions below the meta line, tap targets at least 44 px. Do not put the three tabs in a horizontally scrolling bar; use the existing filter/menu pattern if they do not fit.
9. **Dark mode and contrast.** Check the `mc-kind`, `mc-link`, `mc-error` and primary button colours in both themes. Replace the fallback error colour with a token from `ui/tones.ts`. Verify text contrast and focus rings at 4.5:1 for normal text and 3:1 for large text and UI edges.
10. **Copy.** Remove secondary explanations. Keep one section title (`Many Copies`). Empty and error text should be short and actionable. Match the existing voice in `live-copy.ts`; do not add a second glossary.
11. **State persistence.** When the member switches tabs or pages, preserve the typed query and the chosen Many Copies tab in the address only if the existing search address pattern allows it. Otherwise keep it in component state and reset on a new query. Do not add a second URL scheme.
12. **Admin surface.** The lane has no admin page. Flags are set with `POST /api/admin/manycopies` (loopback with `X-Swarmholler-Admin: 1`) or `manycopies_live.json`. Add an admin section beside the Z-Library settings only if it follows the same loopback rule and shows: search switch, download switch, cache counts, circuit state and the last 20 events. Do not show raw queries.

## Fixed backend behaviour the UI must respect

- Rows have no cover image, no ISBN and no detail endpoint. Use a monogram/tile, never invent a cover call.
- `next_offset` is the only next-page value. `more:false` means stop. Never compute page counts from a total; search responses have none.
- `summary` is separate and cached longer. Do not derive counts from a single page.
- `Get a copy` is valid only for `kind:"book"` and `kind:"article"` with `bytes > 0`. `kind:"pg"` is read-only.
- Confirmation is required before the job is accepted. Current lane sends `confirm:true`; replace its direct call with the same confirm surface used by `LiveZ`.
- All requests are same-origin. Do not call `manycopies.org` from the browser. The only outbound link is the deliberate `Open` link to the Many Copies search page.
- CSRF header and `X-Swarmholler-Client` are required on `POST /api/jobs`; use `csrfHeader()` and `CLIENT_ID`.
- The lane is enabled only when `/api/live/manycopies/status` returns `enabled:true`. With defaults off it must render nothing and make no requests other than the status check.

## Acceptance checklist

- [ ] With flags off: no lane, no search request, no console error.
- [ ] With flags on: a search shows the lane below Z-Library; the three tabs switch without re-running the local search.
- [ ] Every row has title, author (when present), language and format; action labels pass an accessible-name check.
- [ ] `Get a copy` opens a confirmation surface, then creates one job; the download shelf shows `Many Copies`; the ready file uses the existing file flow.
- [ ] Gutenberg rows show no download action and link out correctly.
- [ ] Empty, loading, stale, error, last-page and not-found states each have one visible message and one recovery action where applicable.
- [ ] Keyboard only: tabs, refresh, previous/next and row actions are reachable in order; focus is visible and moves to the panel heading after page change.
- [ ] 320 px, 390 px, 768 px, 1024 px and 1440 px show no horizontal overflow; row actions remain 44 px tap targets.
- [ ] Light and dark themes pass contrast checks; `prefers-reduced-motion` shows no animation.
- [ ] `tools/shared_ui.py` leaves both front ends identical.
- [ ] `npm run typecheck` passes in `live-ui` and `babel/frontend`; a live build succeeds; `git restore babel/frontend/dist-live` restores the served page before commit.
- [ ] `tools/run_tests.py` passes.

## Files to touch

| File | Change |
|---|---|
| `babel/frontend/src/ui/ManyCopies.tsx` | Primary work. |
| `babel/frontend/src/ui/parts.css` | `mc-` styles. Remove or replace rules that the component no longer uses. |
| `babel/frontend/src/ui/SearchScreen.tsx` | New section wiring, shared query, refresh, independent visibility. |
| `babel/frontend/src/library/section-spy.ts`, `ui/section-look.tsx`, `ui/SectionRail.tsx` | New `sec-manycopies` section if it becomes independent. |
| `babel/frontend/src/library/live-copy.ts` | Copy constants for states and errors. `live-ui` receives them through `tools/shared_ui.py`. |
| `babel/frontend/src/ui/tones.ts` | One Many Copies tone if the design needs it. |
| `live-ui/**` | Never edit by hand. Run `python tools/shared_ui.py` after the Babel changes. |

## Local review setup

```powershell
# In the PR worktree root
.\.venv\Scripts\python.exe tools\shared_ui.py
cd babel\frontend; npm run typecheck; npm run build:live; cd ..\..
git restore babel/frontend/dist-live/index.html
cd live-ui; npm run typecheck; npm run build; cd ..

# Optional local server with the source enabled in a copied data root.
# Use temp env paths; do not point tests at the live store.
```

For a browser check, use a test data root and a local server; do not touch the live service or the live folder. The backend contract is stable enough to stub `/api/live/manycopies/*` in the page test. `test_manycopies_live.py` shows the response shapes.
