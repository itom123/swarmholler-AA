# UI — build, deploy, rollback and checks

> **With the go-live tool installed**, the service serves `swarmholler-release/pages/library/index.html` and page deploys are automatic. `tools\deploy_ui.py` then changes only the tracked page of a fresh clone. See [GOING_LIVE.md](GOING_LIVE.md).

The page the service serves is `<repo>/index.html`. The server re-checks the file on every `GET /`
(`served_page.py` caches it by time and size, and serves it with an ETag and gzip), so an atomic replace changes the key and takes effect at once; no restart is
needed. Its source is `live-ui/`. This document is the operator procedure for getting a build from
`live-ui/` to that file, and for getting back.

> **Rollback warning.** Never roll back with `git checkout -- index.html`, `git stash`, `git restore` or
> `git clean`: HEAD holds an obsolete 16,937-byte page that predates the job queue, and those commands
> would put it live instantly (or delete the only copy of the UI source). Roll back only with
> `python tools\deploy_ui.py --rollback`, which restores the newest saved release from
> `live-ui/releases/`.

## 1. Layout

| Path | Role | In git |
|---|---|---|
| `live-ui/src/**`, `live-ui/index.html`, `live-ui/vite.config.ts`, `live-ui/package*.json` | page source and build config | untracked (ignored: `node_modules`, `dist-live`) |
| `live-ui/dist-live/index.html` | live build, single self-contained page; the only file the deploy gate accepts | ignored |
| `live-ui/releases/index.<UTC time>.html` | backups written by `tools/deploy_ui.py` (newest 10 kept) | ignored (`live-ui/releases/` in root `.gitignore`) |
| `live-ui/legacy-index.html` | pre-Liquid-Glass page; manual last resort, never used automatically | untracked |
| `index.html` (root) | the live page; replaced only by `tools/deploy_ui.py` | tracked |

`live-ui/index.html` carries `data-build="%MODE%"` on its `<html>` element. Vite substitutes the build
mode, so the live build has `data-build="live"`. The deploy gate refuses anything else.

## 2. Build

From `live-ui/` (Node ≥ 22.12, npm ≥ 10; local Node is v26):

```powershell
npm ci                 # reproducible install from package-lock.json (not npm install)
npm run build:live     # runs `npm run typecheck` first, then `vite build --mode live`
```

| Script | What it does | Writes |
|---|---|---|
| `npm run typecheck` | `tsc --noEmit -p tsconfig.json` | nothing |
| `npm run build:live` | typecheck, then live build | `dist-live/index.html` only |
| `npm run build` | live build without the typecheck step (same output) | `dist-live/index.html` only |

No build writes outside `live-ui/`. The root `index.html` changes only through the deploy script.

## 3. Gate

The gate is the same whether run alone or as the first step of a deploy:

```powershell
python tools\deploy_ui.py --check
```

It reads `live-ui/dist-live/index.html` and refuses unless **all** of these hold:

- the `<html>` element in the first 4,096 characters carries `data-build="live"`;
- the bundle contains `/api/jobs`;
- the bundle contains `swarmholler.client`;
- the bundle contains none of `Sample record`, `Contributor A`, `checksum-00`, `Prototype controls`.

`--check` prints `gate ok  <sha256>  <path>` and exits 0, or prints `REFUSED` with every reason and exits 2.
It changes nothing.

## 4. Deploy

From the repository root:

```powershell
python tools\deploy_ui.py
```

What the script does, in order:

1. **Gate** the build (section 3). A refusal exits 2 before anything is touched.
2. **Back up** the current root `index.html` to `live-ui/releases/index.<YYYYMMDDTHHMMSS.ffffffZ>.html`
   (UTC, microsecond, sortable), fsync it, and verify its SHA-256. Only the newest 10 releases are kept;
   older ones are deleted after a successful swap.
3. **Swap atomically**: write `index.html.new` beside the root file, fsync, then `os.replace()` it over
   `index.html` (one rename on the same volume; on Windows a short retry covers a reader holding the
   file). A request arriving during the swap gets either the whole old page or the whole new one, never
   a truncated file. If the replace still fails, the old page is untouched and `index.html.new` is
   removed; the backup remains in `releases/`.
4. **Verify** the root file's SHA-256 equals the build's.
5. **Record**: print the old and new SHA-256 and append one row to `docs/ui-deployments.md`
   (`| UTC time | Action | SHA-256 before | SHA-256 after | Release backup |`).

Expected output:

```text
deployed <repo>\live-ui\dist-live\index.html (1098607 bytes)
backup   index.20261221T110000.123456Z.html
old  <sha256 of the previous root page>
new  <sha256 of the build>
page <repo>\index.html
```

Exit codes: 0 success; 2 gate refusal (nothing changed); 1 any later failure (message says what state the
files are in). `--dist`, `--target`, `--releases` and `--log` override the default paths (used by
`test_deploy_ui.py`; not needed in normal operation).

After a deploy, confirm what is being served (read-only; does not restart or change anything):

```powershell
(Get-FileHash index.html -Algorithm SHA256).Hash
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8743/ -Headers @{Host='127.0.0.1:8743'}).Content | Out-Null
```

The served page's bytes equal the root file's; compare the root hash with the `new` line printed above.

## 5. Rollback

```powershell
python tools\deploy_ui.py --rollback
```

- Restores the **newest** file in `live-ui/releases/` (highest name in time order) over the root
  `index.html` using the same staging + `os.replace()` + hash verification.
- The release file is kept, so a repeated `--rollback` restores the same page (idempotent). To go further
  back, restore an older `releases/index.*.html` by hand with the same replace-by-rename rule, or redeploy
  a known-good build.
- Refuses (exit 1, nothing changed) when `releases/` is empty or the candidate is not an HTML page or
  contains prototype markers.
- Every rollback appends a `rollback` row to `docs/ui-deployments.md` with before/after hashes and the
  release file used.

`live-ui/legacy-index.html` is the manual last resort if `releases/` is empty. It has no `data-build`
marker and predates the job queue; it is not used by the script.

## 6. The two pages and what they share

The Library of Babel (`babel/frontend/`) and the direct page (`live-ui/`) use the same search screen.
`babel/frontend/` holds the source. `live-ui/` holds a copy.

- `tools/shared_ui.py` lists the shared files. After you change one, run `python tools\shared_ui.py`.
- `test_babel_frontend_controls.py` fails if a copy is different.
- Only the library has `App.tsx`, `app/Shell.tsx`, `views/`, `proto/` and the reader. Only the direct page has `HostSettings.tsx`.

| Area | Behaviour | Where |
|---|---|---|
| Matches while you type | The library shows its own matches at once. The index and ZLIB start only when the reader presses Search. Results of an older search are dimmed. | `ui/SearchScreen.tsx`, `library/user-library.ts` |
| Filter | The chips at the right of the title switch each section of the results on or off. A section that is off is not in the rail and is not asked: no request goes to the index, to ZLIB or to GitHub. To switch it on after a search asks only that section. The browser remembers the choice (`swarmholler.sections`). GitHub is off at first. One section always stays on. On a phone, the filter button shows the chips. | `library/section-filter.ts`, `ui/SectionFilter.tsx` |
| GitHub | The owner's own section for the [copies of the repositories](REPOSITORIES.md#search). The page passes it to the shared search screen, so the direct page does not have it. | `App.tsx`, `ui/RepositoryResults.tsx`, `library/useRepositorySearch.ts` |
| Address | Each search has an address: `/?q=…&title=…&author=…&in=D2`. Back, Forward and a shared link run the search again. | `library/search-address.ts` |
| Pages of the index | One answer brings 41 records. The first 16 records of the next page show at once, and the rest follow. Pages that were read before come from memory. | `library/useLibrary.ts`, `library/page-cache.ts` |
| Section rail | A click moves the lens to that section, also when it has no results. The lens stays there until the reader scrolls. | `library/section-spy.ts`, `ui/SectionRail.tsx` |
| Tabs | Search, Profile and Admin keep their state when the reader moves between them. | `app/Shell.tsx` |
| Reading | `/read` is [the shelf](READER.md#the-shelf): the books that the member opened. `/read/<item>` opens one at its last page. Back, Forward, a reload and a shared link work. Only the library has it. | `views/reading/`, `ui/Reader.tsx` |
| A book on its way | `/read/<arrival>` shows the cover at once, and the book opens when its file is there. A reload goes on. One bar shows the way to the library (the first 80%) and the way into the reader. It never goes back. If the member already had the file, the address changes to that item, and Back does not return to the old address. | `library/reader.ts`, `library/journey.ts`, `ui/Reader.tsx` |
| One file, one entry | The library can hold the same file more than once. Lists and the search show it once (`isEntry`), and each old address leads to the entry (`bookAt`). The reader and its notes know a file by its reading name (`readingName`). Thus an open book stays open when its entry changes, and only the address follows. | `library/user-library.ts`, `library/reader.ts` |
| Repositories | `/admin/repositories` and `/admin/repositories/<number>`, only for the owner. The address has the version, the file and the line, so Back, a reload and a shared link work. | `views/admin/repositories/`, [REPOSITORIES.md](REPOSITORIES.md) |
| Vault | The panel on the profile page with all books of the member. Books on their way are first. `/me?focus=vault` and `/me#vault` lead to it, and the old `uploads` addresses also. | `views/member/index.tsx` |
| Keyboard | `/` and `Ctrl K` go to the search field. The arrow keys move between rows. `Esc` empties the search field, or else ends a selection. | `app/keys.ts`, `ui/FileActions.tsx` |
| Job polling | One request at a time: 0.7 s while a job runs, 5 s when none runs. A failure waits longer each time, up to 15 s. Every tenth poll, and each return to the tab, reads the full list. A hidden tab polls only while a job runs. | `library/jobs.ts` |
| Saved by itself | A download saves itself when it is ready, in the browser that asked for it, also after a reload. Several files go one second apart. `localStorage["swarmholler.pending"]` holds the ids. | `library/useHandoff.ts` |
| Failed page turn | The page stays, and a message says why. | `library/useLibrary.ts` |
| Refused search | For an answer in the 4xx range, the message of the service shows. "Try again" does not show for 400. | `ui/Results.tsx` |
| No answer | If the library service does not start to answer in 30 seconds, the request ends and the page says that the service is offline. Administration, copies and uploads have no limit, because they can take minutes. | `proto/store.ts` |
| Read a found book | The book opens only if the member did nothing after the click. If not, it goes into the vault and the notice offers "Read". | `library/useVault.tsx` |
| Last download of the day | The page asks before it, also for "Try again". Books of Z-Library that wait count as used. | `library/found.ts`, `ui/LiveZ.tsx`, `ui/useRetry.tsx` |
| Double click | A row changes its buttons under the pointer. Thus the second click does nothing if it comes in less than half a second, at the same place, on a different button. | `library/echo.ts` |
| Notices | One download has one notice, and its text changes. After a sign-out, only "Signed out." stays. | `ui/SearchScreen.tsx`, `library/useVault.tsx`, `app/Shell.tsx` |
| Source list | If it does not load, the page tries again after 1 s, 2 s, 4 s, and then up to 15 s. | `library/useLibrary.ts` |
| Clear | It asks first only when a ready file was never saved. | `ui/Downloads.tsx` |

### The Admin pages

Each switch is on the page of the thing that it changes. The page **Settings** holds only the rules for people and for storage.

| Page | Holds |
|---|---|
| Overview | Figures, new requests, and "Needs you": a worker that is offline, mail that did not go out, a source that does not answer, and books that need a person. |
| People | Members and the waiting list, with Invite. |
| Items | The library and its trash. |
| Sources | Source Z and Many Copies, each with its own switches, check and saved searches. The accounts of Source Z. The Deep Index: credit, switch, budget for each member, and the members who used it today. One list of activity for the three. |
| Worker | Work in progress, model calls, jobs at the same time, and the backlog. |
| Mail | The way that mail goes out, and each message. A failed message can be sent again. A message that waits can be cancelled. |
| Settings | Access (registration, invitations, waiting time, password reset) and Storage (upload size, storage per member, trash). |

- A switch acts at once. A number is saved when the reader leaves the field or presses Enter, and Escape brings the saved number back. There is no Save button.
- `babel/admin_settings.py` holds the names and the limits. A value outside its limits changes nothing (400).
- The audit log gets one row for each setting, with its name and its new value.
- 0 days for the trash means never. 0 days for rejected applicants means at once.
- The old addresses `/admin/sourcez` and `/admin/waitlist` still open their page.
- The key of the model and the way that mail goes out come from `.env`, thus the pages only show them.

### The first visit

The glass kit compiles a large graphics program when the page starts. On Windows, a browser that has not seen
the page before needs about 5 seconds for this, and the page cannot answer during that time.
`ui/glass-start.ts` compiles the same program first, in the background. Until it is ready, the kit draws its
plain look. Then `ui/GlassStart.tsx` changes to full glass, and typed text and focus stay.

- The kit files do not change. `vite.config.ts` sends the kit's `./engine` import to `ui/glass-start.ts`, and makes three constants of `engine.ts` readable.
- **The kit gets the finished program.** Chrome compiles a program one time for all drawing contexts of a page. Safari compiles it again for each context, and the page then stopped for 2 seconds. Thus `glass-start.ts` compiles in the canvas that the kit will use. When the kit starts, it asks for its first canvas and its first program, and gets the ones that are ready. After that one call, all functions of the browser are as before.
- `test_reader_glass.mjs` tests this. If a new version of the kit renames the constants, moves the import or starts in another order, `test_babel_frontend_controls.py` fails.

### The slow shader program of version 4

Version 4 of the kit has a second, larger program (`FACE` in `engine.ts`). The `hybrid` and `frosted` surfaces use it,
and also the frame of each dialog, menu and toast. On a fast Windows PC, Chrome needed 28 to 47 seconds to compile it.
After a restart of the browser, Chrome compiled it again (20 seconds). If the reader closes the tab during this time,
WebGL in other tabs stops until the compile ends (44 seconds in a test). Thus our pages do not use this program:

- `ui/GlassStart.tsx` sets `<GlassSurfaceProvider surface="liquid">` for the full page. Do not give a control its own `surface`. Do not use `GlassTabBar`.
- `ui/glass-line.ts` changes the frame to a thin line at the edge. `ui/glass-start.ts` does this for each glass that a page adds.
- `test_babel_frontend_controls.py` fails if a page asks for the program, or if the kit gets one more program.

[UPSTREAMS.md](UPSTREAMS.md) says what to do when upstream corrects this.

## 7. Automated checks

Run from the repository root unless noted:

```powershell
# UI source
cd live-ui; npm run typecheck; npm run build:live; cd ..

# deploy tool: gate, backup, atomic swap, log, pruning, rollback, failure paths (temp dirs only)
.\.venv\Scripts\python.exe -m unittest test_deploy_ui -v

# service calls, and the page logic (Node ≥ 22.18 runs the .ts source directly)
node --no-warnings --test test_live_adapter.mjs test_page_logic.mjs

# design rules and shared files
.\.venv\Scripts\python.exe -m unittest test_babel_frontend_controls -v

# gate on the real build (read-only)
.\.venv\Scripts\python.exe tools\deploy_ui.py --check
```

`test_deploy_ui.py` never reads or writes the real root `index.html`; every test uses a temporary
directory. `test_live_adapter.mjs` stubs `fetch`; it opens no sockets. Neither test touches the running
service or the worker node.

## 8. Manual browser and device checks (not run by the build)

These need a real browser on a PC and a phone on the LAN address serving the deployed page.

PC (Chrome or Edge, `http://127.0.0.1:8743/`):

1. Search, then choose another source. A new search starts.
2. Stop the service and search. The page says that the service is offline. Start it, and press "Try again".
3. Go to page 2 of the index. The new rows show at once, below the frozen bar.
4. Queue a small item and press Cancel. Queue one more, and wait. The file saves itself once.
5. Reload while a job runs. The file still saves itself, once.
6. Clear a ready file that was never saved. The page asks first.
7. Hide the tab with no job. No job requests go out. Show the tab. One full request goes out.
8. Open the page while the service is stopped, then start it. The source tabs appear without a reload.

Phone, over `http://<LAN address>:8743/` (plain HTTP):

1. Copy a checksum from the three dots. The message says "Checksum copied."
2. Let two files become ready together. Check that the browser accepts both.
3. Scroll while a job runs. Check that the page stays smooth.

## 9. Server-side notes

- The page relies on `GET /api/jobs?client=…&limit=14[&since=<cursor>]` returning `{jobs, cursor}`,
  `DELETE /api/jobs?client=…&ids=a,b,c` returning `{cleared, remaining, files_removed}`, and
  `DELETE /api/jobs/<id>?client=…` for cancel. These are in `webapp.py` / `download_jobs.py`.
- `webapp.py` serves `ROOT / "index.html"` through `served_page.py` (ETag, gzip). `babel/server.py` uses the
  same module for its page. Both servers also compress JSON answers over 1 KB. `test_webapp.py` does not reference the deployed page,
  so tests do not depend on it. `tools/deploy_ui.py` always targets the root file unless `--target` is
  given for a temporary test directory.

## 10. Design rules

**AVOID UNNECESSARY SECONDARY LABELS AND DESCRIPTIONS. LET THE LAYOUT DO THE EXPLAINING.** This is the owner's hard rule.
The [Apple Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/layout) are the authority for details.

- **Text.** A page has a title. A section has a title. Do not add a line that repeats or explains them. Do not add a hint for something that the reader can see. Put a rule for a field in its placeholder.
- **Keep a warning only if the reader can lose something or must agree to something.** Examples: write mode, stored passwords, permanent deletion.
- **Order.** Put the most important content first. Hide a section that has nothing in it, for example Downloads without jobs.
- **Rows.** The label is at the left and the value or control is at the right. Do not write a label for a value that explains itself.
- **Spacing of rows and buttons.** The buttons in one column have one width and one right edge, also if their words differ. Keep 8 px between two buttons of a row and 12 px between two rows of controls. Rows of a list have one height; reasons and chips stand on one line, and only on a phone below the title. Measure this in the browser at 1440, 820 and 390 px before you send a page.
- **A list of open work shows only open work.** Each row says in two or three words what is wrong. Its button does the thing that helps: "Edit" if a person must add something, "Retry" only if another try can change the result. Select all takes all results, not only the page.
- **More actions.** Show one main button. Put all other actions behind three dots (`ui/MoreMenu.tsx`), on each page. Do not write "More actions".
- **Fields.** Use `GlassField`, `SearchField` or `InlineField` from `ui/GlassField.tsx`. They have one shared, soft shadow. Do not import `GlassInput` elsewhere. A search field has one clear button. A form field has none, so all fields of a form have the same width.
- **Lists.** A list filters while the reader types. It has no Search button.
- **Confirm only what cannot be undone.** "Move to trash" happens at once and offers Undo. If the server cannot undo something, do it when the notice goes away: "Remove from Reading".
- **Navigation.** The tab bar shows on each screen size, with an icon and a word. A lens shows the current place. It moves when the reader clicks, also when the section is empty. An item page keeps the tab that the reader came from.
- **Lists of files.** Each row is a box, a cover, the text and three dots. On a phone, the details go below the title. A selection changes the bar above the list, and the list does not move.
- **Page actions.** Put an action or a view switch for the full page at the right of the page title, for example "Invite" and "Library | Trash".
- **Covers.** A book has one cover, and it is the same in Search, on its page, in the vault, in Reading and on the 3D book. The server takes it from the file first, then looks for the [same edition](../babel/README.md#covers-from-outside). Do not make a second search in the browser. Always use `Cover` or `Thumb` from `ui/Cover.tsx`:
  - **The cover keeps its own shape.** Never stretch it, crop it or put it on a tile. In a row, the covers have one height or one width, and stand on one line.
  - **It has a hinge, an edge and a shadow,** drawn with CSS on top of the picture. Do not put a border or a badge on a cover. The only control on it is **Read**, and only while the pointer is there.
  - **Give `sizes` the true width on the page.** The browser then takes a picture that is sharp on its screen and not larger than necessary. Only covers at the top of a page are `eager`.
  - **The main colour shows until the picture is there.** The place has its final size from the start, so nothing moves.
  - **A book without a cover gets a jacket of its own.** `library/cloth.ts` takes the subject family from the catalogue, including worker suggestions for empty fields. If no subject matches, it tries the keywords. Unknown labels still get a stable colour. With no labels, the file sets the colour. Keywords choose a light or dark shade in the family. Order, case, repeated terms and the `excerpt` marker do not change it.
  - **Only type on plain cloth.** No illustration, pattern, border or mark. `library/jacket.ts` sets the title and author for the shape of the book. A single glyph can fill the cover. Short words can stack. Use the ink bounds to align the type, not the width of the text box. Give the second part of a title after a colon its own scale if both parts fit. Read upright Chinese and Japanese columns from right to left. Leave space between upright Korean syllables, but keep phrases with spaces horizontal. A separate Latin and East Asian title can use both axes. Do not invent a translation. A book on the Reading shelf then gets a [designed jacket](../babel/README.md#jackets). It is a picture, and `artOf` in `library/covers.ts` treats it like a real cover. The drawing of the browser shows until it is there. `library/lettering.ts` keeps graphemes together. The full text stays in the page even if the jacket has to shorten it. Thumbnails use initials or the opening characters. Papers without a design keep a printed sheet. Do not save the drawing as a cover.
  - **The title stands below a cover** as text, because a reader cannot read each cover at a small size.
- **Read.** "Read" is the main action of each file that the reader can open. It is one click, on each page that shows the file. Use `ui/ReadLink.tsx`, or `openBook` in a menu.
- **Vault.** The list of a member's own books is the "vault" on each page. The button to put a book into it is "Add to vault". It does not show if the member has the file (`canAdd`).
- **A download does not wait.** It starts at the click. The notice then has one button, "Add to vault" (`offerVault`). Ask before a download only if it uses the last one of the day.
- **Progress.** One wait has one bar, and the bar never goes back. If the length is not known, the bar moves but shows no part. Use `library/journey.ts` for a wait with two parts.
- **Errors.** An error takes the place of the progress, with "Try again" next to it. The row or the page keeps its size, so nothing below it moves. Only a reason of more than 28 characters gets its own line above the buttons when the window is narrower than 1200 px.
- **The reader looks like the library.** `babel/reader/skin.css` gives the engine our type, glass, colours and column, and always wins over the engine's styles. `babel/reader/parts.js` lists the controls that we show; a new control of the engine stays hidden until it is on that list. The switches, sliders, choices and bars there are the library's own glass ([READER.md](READER.md#the-glass-of-the-controls)). Do not change the files of the engine.
- **The light of the reader falls on our glass.** A lamp, a weather, a wall or dark pages never get their own colours in our controls. One file gives the light, and each colour takes it ([READER.md](READER.md#the-light-of-the-room)). The look without a lamp is the reference: do not change it.
- **The shelf is only the books.** The covers stand in rows on the wall, in line with the edges of the page, and the light of the room falls on them. It has no drawn ledges, boards or panels: the rows are sufficient. Its controls are the same glass as on all other pages.
- **Things in the book are things.** A ribbon, a strip or a page has a material, a fold and a shadow, takes the light of the room, and lies on the paper below it. Its settings and its labels are glass, like all controls. On a phone, a member reaches the edges of the book with the finger ([READER.md](READER.md#a-look-at-the-edges)); do not add a bar for them.
- **A book that can come is its own cover, pale.** On the page Reading, the whole cover is the button, and a small glass circle on it has the sign: plus, again, or the menu. When the book is ordered, the plus becomes a ring, as in the App Store: empty while the book waits, turning while the library connects, then filling with the file. The colour of the cover comes with the ring. One line in the place of the year says the stage in a word, or the time that is left: a picture alone does not tell if a download is stuck. Do not put a light on the edge of a cover.
- **Glass is for controls.** Panels are plain. Keep 8 px or more between glass buttons. Do not put glass on glass. Use one `ui/ActionButton.tsx` for the main action of a screen. It is one piece of glass in each state, and it has the width of its longest word from the start, so nothing beside it moves. Do not use the `GlassActionButton` of the kit: it splits its icon off as a second button and takes that width from the search field.
- **A control with only an icon is a circle,** at each width and also while the lens moves. No control is higher than it is wide. If there is no room for a true pill, leave out the word and keep the circle. A finger gets 44 px, also around a smaller circle (`parts.css`, `pointer: coarse`).
- **One distance between icon and word.** `app.css` has the tokens: `--icon-gap` (6 px, small and medium), `--icon-gap-lg` (8 px, large) and `--icon-gap-under` (6 px, word below the icon). Icon and word are centred as one group. A word with `text-box: trim-both cap alphabetic` is centred by its capital letters and not by its line.
- **Tabs lie on glass.** The track of `GlassTabs` is flat on our surface; only its lens is glass. Thus use `ui/GlassStrip.tsx`, which puts a glass layer below it, as in the header. A container that scrolls needs 16 px of padding around it, or it cuts the edge of the glass.
- **One bar chooses the sources.** `ui/SectionFilter.tsx` is at the right of the title "Search". Each source has one colour, which its orb, its rail tab, its section head and its main button share. A plus in a dashed ring is a source that is off. A ring that turns is a source that still searches. On a phone, the bar has the full width, with the word below the orb. Do not add a second bar for the local indexes: a search always uses all of them.
- **Signs in one row have one middle.** The arrow of an answer and the button beside it stand on one line, open and closed. Give a row the same space above and below its text in both states, and move what follows instead.
- **Index has three states.** A press goes from on to glowing to off. Glowing adds the Deep Index ([DEEP_INDEX.md](DEEP_INDEX.md)). The orb becomes a pearl of four lights, drawn in its one SVG, and its light falls on the chip and on the edge of the bar. The light comes on with one sweep, then it is steady. It breathes only while a search runs: a light that always moves inside the glass keeps the page busy. The same pearl stands in the rail and at the head of the section, and the new finds have its tint. Do not add a button or a label for it.
- **Copies has three states too.** A press goes from on to white to off. White adds the books of the library account at ProQuest ([PROQUEST_LIVE.md](PROQUEST_LIVE.md)). The orb becomes a white pearl with a signpost, and its light falls on the chip and on the edge of the bar. All of it is black, white or grey: no hue. The same pearl stands in the rail, at the head of the ProQuest results and at the left of the title of each of them. Many Copies keeps its colour. On a light page, a soft shade around the light makes the white visible. If ProQuest is off, Copies is only on or off.
- **Light on the edge of the bar follows the glass.** The glass grows 4 px up and down under the pointer. `rail.css` moves the light with it.
- **The search row paints the ground of the page only while it is held at the top.** At its place in the page it has no ground and cuts nothing, so that the shadow and the light of the source bar end softly.
- **The page and its held header show one ground.** Safari on iOS ignores `background-attachment: fixed` and then fits the colours to each box, which shows as bands. Thus `app.css` draws the ground on a fixed layer (`body::before`), and the search row and the rail draw it at the size of the screen. The rail moves it up by the height of the search row. The fixed background of `body` stays below that layer, because the glass kit reads it and does not read `::before`.
- **Never two bars of sources on the screen.** Below 1024 px, `ui/SectionRail.tsx` is a row of the fixed search header. It shows only if there are results and the source bar is out of view. It lies on the ground of the header, so no row shows through it, and it does not move the page. From 1024 px it stands beside the results.
- **An orb is one drawing.** `ui/SourceOrb.tsx` draws the ground, the rim and the sign of a source in one SVG with its own colours. The lens of the kit copies an SVG when it moves, but it does not copy a CSS gradient. The seven signs in `ui/icons.tsx` have one grid of 24, one line width and their ink in the centre.
- **A filter bar never scrolls,** not up and down and not to the side. If its choices do not fit the width, show the menu in its place (`finder.css`). Only the sections of the admin pages can move to the side, and only to the side: `overflow: auto hidden`. With `overflow-x: auto` alone, a browser also lets the bar move up and down.
- **One kind of glass.** All controls use the `liquid` surface. Section 6 gives the reason.
- **Focus.** A focus ring has the shape of its control. Do not set `border-radius` in a `:focus-visible` rule. If the control that has the focus goes away, the focus goes to the control that takes its place (`useKeptFocus`).
- **Colour.** Take button colours from `ui/tones.ts`.
- **Source words.** Show titles, authors, types and languages through `library/names.ts`. The sources write "en", "book_unknown" and `<i>`. The reader sees "English", no type, and a clean title. A long author list shows three names, the name that was asked for, and "et al."

The vendored kit stays identical to upstream, so both front ends also follow these rules in their own code.

- **Paint see-through fills behind glass as a layer.** The kit takes the first ancestor with a `background-color` as the surface under the glass and ignores its alpha. A 4% blue row hover reads as solid blue, so the button turns dark and stays dark until something makes it redraw. On any box that holds a glass control, write `background: linear-gradient(var(--chip), var(--chip))`, not `background: var(--chip)`. The kit skips gradients when it picks the surface and still draws them behind the glass.
- **Give tinted glass a colour.** `material="tinted"` takes its colour from the button's own background. Without one, no glass is drawn and only the label shows. Use the default clear material, or add a `bg-…` class.
- **Do not wrap a glass button in a menu trigger.** `GlassDropdownMenuTrigger` draws its own glass and starts the menu. If it wraps a `GlassButton` with `asChild`, the menu opens but you cannot see it. Use `asChild` only for a `GlassButtonGroupItem` in a `GlassButtonGroup`.
- **Give the page container no focus outline.** A click focuses `main`, and the next key press then draws a box around the whole page.

- **Buttons do not merge.** `ui/glass-start.ts` turns `COHESION` off. If it is on, a button that passes under the frozen bar melts into the Search button.

`test_babel_frontend_controls.py` checks these rules.

## 11. Time display and file actions

Pages show time in a short flight style, so that it does not wrap.
The Babel functions are in `babel/frontend/src/library/time.ts`. Do not write a new date format.

| Value | Format | Example |
| --- | --- | --- |
| Date and time, this year | `DDMMM HH:MM`, 24-hour, local time | `23DEC 00:22` |
| Date and time, other year | `DDMMMYY`, no time | `23DEC25` |
| Date only | `DDMMMYY` | `23DEC26` |
| Month | `MMMYY` | `DEC26` |
| Age | `now`, `5m`, `3h`, `2d` | `3h ago` |

- In Babel, use `<Stamp at={…}>` for a time. The tooltip gives the full date.
- Each list of files uses one three-dots menu, `useFileActions` in `ui/FileActions.tsx`. Add a new action there, not in one view.
- A right-click on an item opens the menu. The F2 key renames the file. The Delete key moves the item to the trash.
- Shift and click selects all rows between two rows.
- "Copy citation" gives a Chicago (18th edition) bibliography entry. The title is in italics when the reader pastes it into a document.
- "Make public" and "Make private" work from the first second of a file, also while the server still reads its details.
- The user can undo "Move to trash". "Delete permanently" is available only in the trash, and it asks first.
- A member cannot restore or delete an item that an administrator removed.
- "Delete permanently" never removes a file that belongs to the reading room.
