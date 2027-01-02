# Copies UXUI handover

Status: done on 1 January 2027. The brief below stays as the contract. The rules for later changes are in [UI.md](UI.md#10-design-rules).

## What was made

- **One sign.** A white pearl with a signpost (`SignpostIcon`, tone `proquest` in `ui/SourceOrb.tsx`). It stands in the chip, in the rail, at the head of the ProQuest results and, since 2 January 2027, at the left of the title of each result ([PROQUEST_RESULTS_UIUX_HANDOVER.md](PROQUEST_RESULTS_UIUX_HANDOVER.md)). The chip changes its sign as well as its light, so the stage does not depend on the glow.
- **One light.** The tokens `--white-*` in `rail.css` hold the glow for light and dark pages. It is steady at rest and breathes only while a search runs.
- **The cards** (`rec--proquest`) are white and grey. Their main button is black on a light page and white on a dark page. Many Copies keeps its colour.
- **Words.** They are in `PQ` in `library/live-copy.ts` and `copiesStage` in `library/copy.ts`. The chip is named "Copies with library results" in the deep stage, and a hidden status tells each stage after a press.

Faults of the functional version that the checklist found, and that are corrected:

- The chip was disabled when Copies was the only source, so it could not go to `deep`.
- If the status of ProQuest came before the status of Many Copies, a search from the address never asked Many Copies.
- Copies asked Many Copies twice when it came back from `off`.
- A press through `deep` to `off` started a ProQuest search.
- The reason "busy" of a refused download had no text of its own.
- On a phone, the long button pushed the three dots over the edge of the card.

## Product intent

Copies becomes a three-stage liquid-glass source in the same family as Index:

1. **off** — no Copies source is shown or queried.
2. **on** — existing Copies results from Many Copies.
3. **deep** — Copies stays present and adds library-account results the reader can fetch through ProQuest Ebook Central.

The stage is persisted in local storage and must survive refresh. The functional state names are `off`, `on` and `deep`; do not invent a fourth state.

## Functional differences by stage

| Stage | Copies query | ProQuest query | Visible lane | Toggle state |
|---|---|---|---|---|
| `off` | no | no | none | `aria-pressed=false` |
| `on` | yes | no | Many Copies section only | `aria-pressed=true` |
| `deep` | yes | yes, when ProQuest search is enabled | Copies section with Many Copies and ProQuest results | `aria-pressed=true`, deep state exposed |

`deep` is offered only when ProQuest search is enabled by the adapter. If ProQuest is off or not configured, the control cycles between `on` and `off` like Index without a deepen path. When Copies is the only remaining visible source, `off` is forbidden: the cycle is `on -> deep -> on` with ProQuest enabled, or `on -> on` without it.

## Existing functional hooks

- `babel/frontend/src/library/section-filter.ts`
  - `CopiesMode = 'off' | 'on' | 'deep'`
  - `nextCopies(mode, canDeepen, isLast)`
  - `readCopiesMode(store)` and `saveCopiesMode(store, mode)`
  - local-storage key: `swarmholler.copiesMode`
- `babel/frontend/src/library/useSections.ts`
  - `useCopiesMode()` returns `{ copiesMode, setCopiesMode }`.
- `babel/frontend/src/ui/SearchScreen.tsx`
  - `copiesReady` = Many Copies search enabled.
  - `proquestReady` = ProQuest search enabled.
  - `hasCopies` = Copies is one of the visible sections.
  - `copiesDeep` = Copies is visible, mode is `deep`, and ProQuest is enabled.
  - The Copies wrapper has `className="copies-stage"` and `data-copies-stage="on|deep"`.
  - ProQuest starts only for `deep`, and resets for `on` and `off`.
- `babel/frontend/src/ui/SectionFilter.tsx`
  - Receives `isCopiesDeep` and `copiesDeepen` (ProQuest search is enabled).
  - The Copies chip receives `data-copies-deep="true"` in the deep stage.
- `babel/frontend/src/ui/Results.tsx`
  - Renders one `#sec-copies` region. There is no separate `#sec-proquest` source chip.
- `babel/frontend/src/ui/ManyCopies.tsx`
  - Existing Copies card surface.
- `babel/frontend/src/ui/ProQuest.tsx`
  - ProQuest cards use `rec rec--proquest`, `data-source="PROQUEST"`, and a heading titled `ProQuest Ebook Central`.

Do not change API routes, job modes, storage keys or privacy rules while doing the visual pass.

## Interaction brief

### Copies chip

- Match the existing Index chip's geometry and three-stage click cycle.
- All stages use the liquid-glass treatment already used by section chips.
- `on` keeps the existing Copies appearance.
- `deep` changes the Copies orb/chip to a **bright whitish glow**. It is monochrome white: no rainbow sweep, no multi-hue rim, no colored hue shift.
- Use layered white/neutral glow and an inner highlight; preserve enough contrast for the label and the small icon. Do not rely on glow alone to communicate state; keep the label/title and accessible state.
- Suggested tokens are white and neutral translucency, for example a bright white core, one soft white halo, and a restrained neutral rim. Tune to the existing glass lighting; no blue/purple/pink/green cast.
- The first click from `on` enters `deep`; the next click from `deep` returns to `off` unless Copies is the only visible source. Follow `nextCopies` rather than implementing a separate cycle.

### ProQuest results inside Copies

- Deep results appear under the same Copies section, after the existing Many Copies results or in a clearly grouped second block inside it.
- Each ProQuest result needs a very clear **scry-like signpost icon** near the title/meta row. It must read as a directional signpost/scry mark, not a generic download arrow or a colored brand badge.
- The signpost icon uses the same **bright white monochrome glow** as the deep Copies chip. It should sit beside every ProQuest result, not only the first card.
- Keep the card title, byline, format/year/language chips and the existing Download/Open actions readable. Do not let the glow wash out text or the action button.
- Use a text alternative such as `ProQuest library copy` for the signpost icon; it is a source/availability signifier, not the download control.
- The ordinary Many Copies cards keep their existing tone. Do not apply the white scry treatment to them.
- Loading, stale, signed-out, empty and error states should remain legible inside the deep block. Do not hide ProQuest errors behind the glow.

### Three-stage state communication

- `aria-pressed` remains the binary on/off state; expose the deep state with the existing `data-copies-deep` hook or a clearly announced label/title.
- A visually hidden status or the button label/title should name the stage when it changes. Example states: `Copies`, `Copies — library results`, `Copies off`.
- Keyboard activation must advance the same cycle. Respect reduced-motion preferences for glow transitions and filter bloom.
- Preserve the single-source rule: if Copies is the only visible source, do not let the user switch it off.

## Visual QA checklist

- [x] Off: no Copies region, no ProQuest query, chip unlit.
- [x] On: Copies region shows Many Copies only; ProQuest block absent; no whitish deep glow.
- [x] Deep: Copies region shows Many Copies and ProQuest; chip/orb has bright white monochrome glow; no rainbow color.
- [x] Every ProQuest result has the scry/signpost icon near its title/meta row.
- [x] Glow is monochrome, readable and accessible in light and dark themes and at phone width.
- [x] Click cycle follows `on -> deep -> off -> on` when other sources are visible and ProQuest is enabled.
- [x] When ProQuest search is disabled, the cycle is `on -> off -> on` and no dead deep state is exposed.
- [x] When Copies is the last source, it stays on and cycles `on <-> deep` with ProQuest enabled.
- [x] Loading, signed-out, stale and error states are readable; the glow does not mask them.
- [x] Reduced motion turns off any animated bloom; keyboard/focus order is unchanged.
- [x] No institution slug, personal data, cookies or user paths appear in UI copy or fixtures.

## Files the UXUI agent is expected to touch

- Copies section/chip styling and tokens: `babel/frontend/src/ui/SectionFilter.tsx`, the Copies/ProQuest visual components and their CSS/tonal files.
- The functional state comes from `SearchScreen.tsx`; do not duplicate or rename it.
- The scry/signpost icon can be added to the project icon set and used in both the deep chip and each ProQuest result.
- Keep the existing functional tests green. Add visual/DOM assertions for `data-copies-stage`, `data-copies-deep`, the signpost icon, and the three-stage labels.

## Non-goals for this UXUI pass

- No changes to ProQuest CLI login, search, pagination or download.
- No change to job confirmation or vault semantics.
- No new source chip for ProQuest. ProQuest is a deep stage of Copies, not its own section.
- No change to Index stages or Deep Index pricing.
