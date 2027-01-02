# ProQuest results UIUX handover

Status: done on 2 January 2027. The brief below stays as the contract. The rules for later changes are in [UI.md](UI.md#10-design-rules).

## What was made

- **The sign leads the result.** The white pearl is 32 px wide and stands between the number and the title. On a phone it takes the place of the number, as the cover does in Local.
- **One toolbar for each result.** The reference picture shows the actions of a Many Copies result: a main button, then the other actions, then a circle with three dots. It does not show the head of the list. Each ProQuest result now has this form: one black button and the circle, with one width and one right edge in all rows. Below 360 px the toolbar starts at the edge of the card.
- **The head** has the same parts, places and heights as the head of Many Copies. Below 360 px the range goes below the title.
- **The row knows its job.** `placeOfOrder` in `library/proquest.ts` reads the jobs that the page already has. The button turns while the order goes out, then a bar with Cancel takes its place. At the end the row has the file, or the reason and "Try again". A cancelled job is not a fault.
- **No false action.** Without a reader address, the row has only "Open on ProQuest".

**Read** and **Add to vault** are in the picture but not in the rows. `identity` in `babel/arrivals.py` does not know ProQuest, so the vault refuses these books. This is a change of the server and not of the interface.

## Problem

ProQuest results currently sit inside the Copies deep stage but use the old ProQuest card and header layout. The result toolbar does not follow the Many Copies toolbar pattern, and the ProQuest source signpost is not prominent enough beside each result.

The owner supplied a toolbar reference picture with the request. Use that picture as the visual source of truth for toolbar geometry, grouping, spacing, glass treatment and responsive breakpoints. Where the picture is silent, follow the existing Many Copies result lane.

## Required result layout

1. **Use the same scry signpost icon as the existing ProQuest/Copies deep identity.**
   - Reuse `SignpostIcon` from `babel/frontend/src/ui/icons.tsx` and `PROQUEST_ORB` from `babel/frontend/src/ui/section-look.tsx`.
   - Do not create a second signpost glyph or replace it with a globe, download arrow or external-link icon.
   - Show the signpost clearly beside every ProQuest result, next to the title/byline area or the result lead-in. It must be readable as a source mark for that row, not tucked away beside the row number.
   - Match the existing white monochrome glow language from `docs/COPIES_UXUI_HANDOVER.md`: bright white/neutral highlight, no rainbow or multi-hue rim.
   - Keep a text alternative such as `ProQuest library copy`; it is a source marker, not the Download/Capture button.

2. **Match the Many Copies result layout.**
   - Follow the Many Copies lane structure: lane header, source orb and title, result range, optional saved/stale chip, toolbar, records, footer pager.
   - Reuse the existing record spacing, title/byline hierarchy, chips, action alignment and glass surfaces from Many Copies instead of the current ProQuest-only treatment.
   - Result cards must keep title, author/publisher byline, format, year, language and size chips where present.
   - Keep the action area readable on a narrow screen: do not let the signpost or glow overlap the title, chips or action button.

3. **Toolbar.**
   - Rebuild the ProQuest toolbar from the owner's attached picture. It must offer all controls the function currently exposes:
     - Source identity orb/signpost and title.
     - Result range/count, for example `[ 01–10 ]`.
     - `All` and `Downloadable` group switch, using the same segmented glass-strip family as Many Copies. `Downloadable` must remain the list that asks ProQuest for books with a free file.
     - Saved/stale status chip when the page has a `savedAt` time.
     - Empty-state label, loading/skeleton state, error text with Retry, and previous/next pager.
   - The toolbar must keep the All/Downloadable controls usable at 320, 390, 820 and 1440 px. On narrow screens let the toolbar wrap as a unit, as the existing `copies-groups` rules do; do not squeeze the segmented control until labels clip.
   - Use the picture's grouping and ordering. Do not drop a control because it is inconvenient in the new layout.

4. **Actions by book type.**
   - `access: download`: direct file action (`Download`) with format and size, plus the existing Open on ProQuest entry.
   - `access: read`: `Capture` action that queues the headless Chrome reader capture. Keep `Read online` available in the overflow/entries. Show a `Capturing` busy state and a clear retry/error message if capture fails.
   - The `Capture` button uses the same minimum action width as `Download` (148px). The old 196px `Capture PDF`-only minimum is removed; the busy label is `Capturing`.
   - `access: none`: `Read online` only when the reader URL is available; otherwise no capture action.
   - Do not change the backend routes, job confirmation, session renewal or file validation.

## Visual language

- ProQuest is the deep stage of Copies, not a new source chip.
- Use the existing liquid-glass kit and Many Copies tones. The ProQuest signpost and deep Copies chip carry the white monochrome glow; ordinary result actions stay neutral and readable.
- No rainbow sweep, no colored halo, no glow over body text. Keep contrast for title, byline and chips in both light and dark surfaces.
- Preserve focus rings and keyboard order. Reduced-motion settings must remove glow animation or bloom; the source mark must still be visible without motion.
- Keep the ProQuest marks and library/session watermark that the source writes into captured PDFs; UI work must not imply those marks are removed.

## Files and shared UI

Primary files:

- `babel/frontend/src/ui/ProQuest.tsx`
- `babel/frontend/src/ui/section-look.tsx`
- `babel/frontend/src/ui/icons.tsx`
- `babel/frontend/src/library/live-copy.ts`
- `babel/frontend/src/library/proquest.ts`
- `babel/frontend/src/rail.css`
- `babel/frontend/src/results.css`

After changing shared interface files, run `python tools/shared_ui.py` so `live-ui/` receives the same bytes. Run `python tools/shared_ui.py --check` before handoff.

## Acceptance checklist

- [x] Every ProQuest result shows the reused scry signpost icon beside its title/meta area.
- [x] The deep Copies chip and ProQuest result signpost use the same white monochrome glow language.
- [x] The toolbar matches the owner's attached picture and retains source identity, range, All/Downloadable, saved/stale, loading/empty/error, retry and pager controls.
- [x] The toolbar and cards match Many Copies spacing and work at 320, 390, 820 and 1440 px without clipping or overlap.
- [x] Direct-download rows show Download; read-only rows show Capture plus a Read online entry; unavailable rows show no false capture action.
- [x] Busy, captured, failed and retry states are readable and accessible.
- [x] Reduced-motion and keyboard/focus checks pass.
- [x] `npm run typecheck` and a live build pass in `babel/frontend` and `live-ui`; `node --test test_page_logic.mjs test_proquest_client.mjs` passes; `python tools/shared_ui.py --check` reports no differences.
