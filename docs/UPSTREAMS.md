# Upstream dependencies, pins and sync runbook

Audit date: 2026-12-21 (UTC). Machine-readable state: [upstreams.lock.json](../upstreams.lock.json). Licence texts: [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

| Upstream | Licence | How it is used | Version / pin at audit | Upstream state at audit |
|---|---|---|---|---|
| [heartleo/zlib](https://github.com/heartleo/zlib) | MIT | External CLI, not vendored. `zlib_live.py` runs `zlib version`, `profile --json`, `doctor --json`, `search --json`, `download --json --no-embed`. | Installed `v0.0.18` via winget (`heartleo.zlib`) | Latest release `v0.0.18` (published 2026-12-20T11:58:30Z). `main` at `fb692d64b1c671bf70df57b83d3e4d9161f798e7` (2026-12-21), one unreleased commit ahead: `feat(search): support article search by DOI`. |
| [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) | MIT | Vendored React/WebGL controls, with local changes (see below), in two copies: `live-ui/src/components/liquid-glass/` and `babel/frontend/src/components/liquid-glass/` (44 files each). | Version `4.0.3`, commit `38ed8b9b2792e80cc6878230f395318a9c1d4d61`, directory tree `0e25bc2dc9eabe7d45f521678cee5ca142fcf7ea`. Synced on 2026-12-25. | On 2026-12-25, `main` was `38ed8b9` (2026-12-23T23:02:47Z). All 44 files in both copies match the pinned tree after LF normalisation, except the local change below. Both `liquid-glass.LICENSE` copies are the same as upstream `LICENSE`. |

[proclus381/folio](https://github.com/proclus381/folio) is the engine of the reader. It **has no licence**, so its files are not in this repository. The server downloads the commit that `babel/reader_engine.py` names and compares a checksum. Newer versions [come by themselves](READER.md#newer-versions-of-folio) through a pull request; `tools/check_upstreams.py` does not look at Folio.

[deusyu/translate-book](https://github.com/deusyu/translate-book) (MIT) gives the rules of the [translation](TRANSLATION.md). The fork [itom123/translate-book](https://github.com/itom123/translate-book) and our copy of the rules [follow it by themselves](TRANSLATION.md#newer-versions-of-translate-book); `tools/check_upstreams.py` does not look at it.

[smartscripts-nl/dynamic-xray](https://github.com/smartscripts-nl/dynamic-xray) (GPL-3.0) gives the idea and the rules for names of the [X-ray](XRAY.md). The fork [itom123/dynamic-xray](https://github.com/itom123/dynamic-xray) follows it by itself, and a change of a rule [becomes an issue](XRAY.md#newer-versions-of-dynamic-x-ray) for the fixing agent; `tools/check_upstreams.py` does not look at it.

[jeanxcrj/good-rag](https://github.com/jeanxcrj/good-rag) (MIT) gives [the small words of 25 languages and rules for words that belong together](TRANSLATION.md#what-we-took-from-good-rag) for the line breaks of the translation. The lists are a copy of version 0.4.5, and nothing follows newer versions.

## One command to check drift

```powershell
.venv\Scripts\python.exe tools\check_upstreams.py
```

It queries GitHub for the latest `heartleo/zlib` release and the `main` head of both repositories, reads the locally installed `zlib --version`, and verifies every vendored Liquid Glass file and licence against the pinned GitHub tree. Exit codes: `0` current, `1` update or drift, `2` query failure. `--json` emits the report; `--refresh-lock` records the observed release/head values in `upstreams.lock.json` after a sync. Set `GITHUB_TOKEN` or `GH_TOKEN` if unauthenticated API limits are a problem.

## heartleo/zlib — sync runbook

What changed in the 2026-12-21 upgrade `v0.0.17` → `v0.0.18`: optional Kindle EPUB check, search retries for HTTP 502/503/504, OPDS/metadata/theme-deck site additions, `zlib serve`/Docker support, winget self-update fix. The JSON search/profile/download contract used by `zlib_live.py` did not change.

1. See what is new and read the release notes:

   ```powershell
   winget list --id heartleo.zlib --exact
   .venv\Scripts\python.exe tools\check_upstreams.py
   ```

2. Upgrade the CLI (same Windows user as the scheduled task; this is the only copy the service invokes):

   ```powershell
   winget upgrade --id heartleo.zlib --exact --accept-source-agreements --accept-package-agreements --disable-interactivity
   & "$env:LOCALAPPDATA\Microsoft\WinGet\Links\zlib.exe" --version
   ```

   Expected: `zlib version vX.Y.Z` matching the latest GitHub release.

3. Run the contract tests against the fake CLI shapes:

   ```powershell
   .venv\Scripts\python.exe -m unittest test_zlib_live
   ```

   Expected: `Ran 21 tests ... OK`.

4. Make the running service re-read the binary version. `zlib_live.Runner.version()` caches `_version` per process, so `/api/admin/live` can still show the old version until this check or a service restart:

   ```powershell
   curl.exe -sS -X POST -H "X-Swarmholler-Admin: 1" -H "Content-Type: application/json" -d "{}" http://127.0.0.1:8743/api/admin/live/check
   curl.exe -sS -H "X-Swarmholler-Admin: 1" http://127.0.0.1:8743/api/admin/live
   ```

   Expected in the status reply: `"version":"vX.Y.Z"`, `"binary_found":true`, `"signed_in":true`. The check is loopback-only. It does not run a download; the daily quota is not spent by the check.

5. Record the new pin and what upstream is watching:

   ```powershell
   .venv\Scripts\python.exe tools\check_upstreams.py --refresh-lock
   ```

   Then edit the `installed.version` field in `upstreams.lock.json` to the version verified in step 2 and update the version line in `docs/OPERATIONS.md`, `docs/ZLIB_LIVE.md` and `THIRD_PARTY_NOTICES.md` if it changed.

6. If the new CLI breaks the contract, roll back to the previous release, then refresh `/api/admin/live/check` again:

   ```powershell
   winget install --id heartleo.zlib --version 0.0.17 --exact --accept-source-agreements --accept-package-agreements --disable-interactivity
   ```

   Release archives for every tag are also at `https://github.com/heartleo/zlib/releases`; `v0.0.17` is `zlib_0.0.17_windows_x86_64.zip`.

Do not install an unreleased `main` build on the live host. If `tools/check_upstreams.py` reports `main moved` but `release current`, the change is unreleased: read the commit list and wait for the tagged release, or test a build from a temporary directory first.

## DjVuLibre

`djvu_tools.py` downloads the DjVu decoder to the library PC. The files are not in this repository.

- **Source:** the `ucrt64` packages of MSYS2: DjVuLibre 3.5.30 (GPL-2.0-or-later), libjpeg-turbo, and three runtime libraries of GCC. Their licences go into the folder `licences` beside the DLL files.
- **Pin:** `PARTS` has the name and SHA-256 of each package. A file with another checksum is refused.
- **To change a version:** change the names and checksums in `PARTS`. Then run `python -m unittest test_book_conversion` with `BABEL_DATA_DIR` on a folder that has the new decoder, because the tests with a real page are skipped without it. MSYS2 removes old packages after some time. A PC that has the decoder does not need them.

## bilalgursen/liquid-glass — sync runbook

Both frontends embed the kit. `live-ui/src/components/liquid-glass/` serves the direct page at `http://127.0.0.1:8743/` and `babel/frontend/src/components/liquid-glass/` serves The Library of Babel at `https://library.a-v-a-n-t-g-a-r-d-e.com/`. They must stay identical. The kit directory is a copy of upstream with the local change below. Local styling lives outside it.

### Local changes

Make no other change in the kit directory.

| File | Change | Reason |
| --- | --- | --- |
| `glass-popup.tsx` | For a `stretch` popup, the two canvases meet at the outline of the control's glass, not at its rectangle. The control's canvas draws no shadow while the popup's canvas draws. `morph` and `grow` popups work as upstream wrote them. | With the rectangle, a square box showed around the control while the popup opened or closed, most clearly in the light theme. |

Version 4.0.3 still needs this change. A test without it showed the square box again, when a menu opened and when it closed.

The change is in `docs/patches/liquid-glass-popup-seam.patch`. `upstreams.lock.json` records the blob of the changed file in `local_changes`. `tools/check_upstreams.py` and `test_vendored_kit.py` expect that blob, so they report a copy that lost the change.

### From 3.4.26 to 4.0.3

- Version 4 has three surfaces: `hybrid` (the new default), `liquid` and `frosted`. Our pages use `liquid`, which is the glass of 3.4.26. The other two need a shader program that is too slow on Windows. See [UI.md](UI.md) section 6.
- Dialogs, menus and toasts have a new frame, which needs the same program. `ui/glass-line.ts` changes the frame to the thin line of 3.4.26.
- Clear glass covers more of the page when there is text behind it.
- Switches and checkboxes also show in a browser without WebGL2. In 3.4.26 they were invisible there.
- Glass controls show a focus ring when the reader uses the keyboard.
- `GlassActionButton` and `GlassSlideToConfirm` now use UI SDK. Both pages already had the correct version.

### When upstream corrects the slow program

[Pull request 186](https://github.com/bilalgursen/liquid-glass/pull/186) (version 4.0.4) divides the program into small parts and compiles them in the background. When it is in `main`:

1. Do the sync steps. `test_the_kit_has_only_the_shader_programs_that_we_know` fails, because the kit starts its programs in a different way.
2. Remove `ui/glass-line.ts` and the provider in `ui/GlassStart.tsx`. Find out if `ui/glass-start.ts` is still necessary.
3. Measure a first visit on Windows with a new browser profile. Close the tab during the compile, and make sure that other tabs continue to work.
4. Look at all pages with `hybrid` glass. The fields give their own `optics`, so they stay `liquid` until you remove `CONTROL_SHADOW` from `ui/GlassField.tsx`.

### Sync steps

1. See whether upstream moved:

   ```powershell
   .venv\Scripts\python.exe tools\check_upstreams.py
   ```

2. Inspect the new upstream commits in a scratch clone outside the repository:

   ```powershell
   $scratch = Join-Path $env:TEMP "liquid-glass-sync"
   if (Test-Path $scratch) { Remove-Item -Recurse -Force $scratch }
   git clone --quiet https://github.com/bilalgursen/liquid-glass.git $scratch
   git -C $scratch log --oneline <pinned-commit>..origin/main
   git -C $scratch rev-parse "origin/main:src/components/liquid-glass"
   ```

3. After review, replace the kit and the licence in both applications. The archive keeps LF line endings, and the old folder goes first, so that a file that upstream removed does not stay:

   ```powershell
   $new = (git -C $scratch rev-parse origin/main).Trim()
   $tree = (git -C $scratch rev-parse "origin/main:src/components/liquid-glass").Trim()
   git -C $scratch -c core.autocrlf=false archive --output="$scratch\kit.zip" $new src/components/liquid-glass LICENSE
   Expand-Archive "$scratch\kit.zip" "$scratch\kit"
   foreach ($app in "live-ui", "babel\frontend") {
       $dst = Join-Path $app "src\components\liquid-glass"
       Remove-Item -Recurse -Force $dst
       Copy-Item "$scratch\kit\src\components\liquid-glass" $dst -Recurse
       Copy-Item "$scratch\kit\LICENSE" (Join-Path $app "src\components\liquid-glass.LICENSE") -Force
   }
   Write-Output "new commit=$new tree=$tree"
   ```

   Then apply the local change again:

   ```powershell
   git apply docs\patches\liquid-glass-popup-seam.patch
   git hash-object babel\frontend\src\components\liquid-glass\glass-popup.tsx
   ```

   Put the second result in `local_changes`. If the patch does not apply, upstream changed this code. Open and close a dropdown in the light theme, then make the patch again or remove it. The box shows for less than 0.2 seconds, so compare pictures of single frames.

4. Check the start of the glass. `vite.config.ts` and `ui/glass-start.ts` use `VERTEX`, `FRAGMENT`, `MIX`, `COHESION` and `getGlassEngine` of `engine.ts`. `glass-start.ts` gives the kit the canvas and the large program that are ready, so `createEngine` must ask for these two first. Also look for new shader programs. A program that the page does not compile in the background stops a first visit, also when all names stay the same. Run `python -m unittest test_babel_frontend_controls`. See [UI.md](UI.md) section 6.

5. Check the glass of the reader. `babel/frontend/src/reader-glass/` uses `Switch`, `Checkbox`, `RangeSlider`, `GlassLens` and `GlassLayer`, and `adopt.tsx` stands in for the parts of UI SDK in them. The job `reader` in CI turns these controls in Chrome. See [READER.md](READER.md#the-glass-of-the-controls).

6. Rebuild and verify both pages:

   ```powershell
   Push-Location live-ui; npm run build:live; Pop-Location
   Push-Location babel\frontend; npm run typecheck; npm run build:live; Pop-Location
   ```

   `live-ui` writes `live-ui/dist-live/index.html`; deploy it only with `python tools\deploy_ui.py`. `babel\frontend` writes `babel/frontend/dist-live/index.html`, which `babel/server.py` serves directly on the next request. Do not commit a built page: run `git restore babel/frontend/dist-live` after the check. Then update `pinned_commit`, `pinned_tree`, `version` and `watch.main_commit` in `upstreams.lock.json`, and run `python tools/check_upstreams.py` again. Expected: both vendor copies report all files (`44/44` for 4.0.3), `license=ok`, verdict `CURRENT`.

Regression checks after either upstream changes: `node --test test_live_adapter.mjs test_page_logic.mjs`, `.venv\Scripts\python.exe -m unittest test_zlib_live test_babel_live`, and a browser load of both live URLs.
