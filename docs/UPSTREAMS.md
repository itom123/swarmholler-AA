# Upstream dependencies, pins and sync runbook

Audit date: 2026-12-21 (UTC). Machine-readable state: [upstreams.lock.json](../upstreams.lock.json). Licence texts: [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

| Upstream | Licence | How it is used | Version / pin at audit | Upstream state at audit |
|---|---|---|---|---|
| [heartleo/zlib](https://github.com/heartleo/zlib) | MIT | External CLI, not vendored. `zlib_live.py` runs `zlib version`, `profile --json`, `doctor --json`, `search --json`, `download --json --no-embed`. | Installed `v0.0.18` via winget (`heartleo.zlib`) | Latest release `v0.0.18` (published 2026-12-20T11:58:30Z). `main` at `fb692d64b1c671bf70df57b83d3e4d9161f798e7` (2026-12-21), one unreleased commit ahead: `feat(search): support article search by DOI`. |
| [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) | MIT | Vendored React/WebGL controls, with local changes (see below), in two copies: `live-ui/src/components/liquid-glass/` and `babel/frontend/src/components/liquid-glass/` (40 files each). | Version `3.4.26`, commit `eb79ea775ff7f099145a2731c4468dc756337fbf`, directory tree `f1b4abf107391be99d7f13779335d2ecc3b1b0ea` | `main` is still `eb79ea7` (2026-12-15T21:38:09Z). All 40 vendored files in both copies match the pinned tree after LF normalisation; both `liquid-glass.LICENSE` copies are byte-identical to upstream `LICENSE` after LF normalisation. |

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

## bilalgursen/liquid-glass — sync runbook

Both frontends embed the kit. `live-ui/src/components/liquid-glass/` serves the direct page at `http://127.0.0.1:8743/` and `babel/frontend/src/components/liquid-glass/` serves The Library of Babel at `https://library.a-v-a-n-t-g-a-r-d-e.com/`. They must stay identical. The kit directory is a copy of upstream with the local change below. Local styling lives outside it.

### Local changes

Make no other change in the kit directory.

| File | Change | Reason |
| --- | --- | --- |
| `glass-popup.tsx` | For a `stretch` popup, the two canvases meet at the outline of the control's glass, not at its rectangle. The control's canvas draws no shadow while the popup's canvas draws. `morph` and `grow` popups work as upstream wrote them. | With the rectangle, a square box showed around the control while the popup opened or closed, most clearly in the light theme. |

The change is in `docs/patches/liquid-glass-popup-seam.patch`. `upstreams.lock.json` records the blob of the changed file in `local_changes`. `tools/check_upstreams.py` and `test_vendored_kit.py` expect that blob, so they report a copy that lost the change.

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

3. After review, copy the kit and licence into both applications (source files are LF in git; copy content, not CRLF line endings):

   ```powershell
   $new = (git -C $scratch rev-parse origin/main).Trim()
   $tree = (git -C $scratch rev-parse "origin/main:src/components/liquid-glass").Trim()
   git -C $scratch archive $new src/components/liquid-glass LICENSE | tar -x -C $scratch
   foreach ($app in "live-ui", "babel\frontend") {
       $dst = Join-Path $app "src\components\liquid-glass"
       Copy-Item "$scratch\src\components\liquid-glass\*" $dst -Recurse -Force
       Copy-Item "$scratch\LICENSE" (Join-Path $app "src\components\liquid-glass.LICENSE") -Force
   }
   Write-Output "new commit=$new tree=$tree"
   ```

   Then apply the local change again:

   ```powershell
   git apply docs\patches\liquid-glass-popup-seam.patch
   git hash-object babel\frontend\src\components\liquid-glass\glass-popup.tsx
   ```

   Put the second result in `local_changes`. If the patch does not apply, upstream changed this code. Open and close a dropdown in the light theme, then make the patch again or remove it.

4. Check the start of the glass. `vite.config.ts` and `ui/glass-start.ts` use `VERTEX`, `FRAGMENT`, `MIX`, `COHESION` and `getGlassEngine` of `engine.ts`. Run `python -m unittest test_babel_frontend_controls`. See [UI.md](UI.md) section 6.

5. Rebuild and verify both pages:

   ```powershell
   Push-Location live-ui; npm run build:live; Pop-Location
   Push-Location babel\frontend; npm run typecheck; npm run build:live; Pop-Location
   ```

   `live-ui` writes `live-ui/dist-live/index.html`; deploy it only with `python tools\deploy_ui.py`. `babel\frontend` writes `babel/frontend/dist-live/index.html`, which `babel/server.py` serves directly on the next request. Then update `pinned_commit`, `pinned_tree`, `version` and `watch.main_commit` in `upstreams.lock.json`, and run `python tools/check_upstreams.py` again. Expected: both vendor copies report `40/40 files`, `license=ok`, verdict `CURRENT`.

Regression checks after either upstream changes: `node --test test_live_adapter.mjs test_page_logic.mjs`, `.venv\Scripts\python.exe -m unittest test_zlib_live test_babel_live`, and a browser load of both live URLs.
