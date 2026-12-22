# Release audit — 2026-12-21

Scope: take stock of the working tree, verify the two upstream projects the deployment benefits from, and publish the build that is actually serving traffic to `itom123/swarmholler-AA`.

## What is live (captured before the release commit)

| Endpoint | HTTP | Bytes | SHA-256 of served body | Local source of that exact build |
|---|---|---|---|---|
| `http://127.0.0.1:8743/` (Swarmholler loopback, LAN page) | 200 | 1,168,784 | `a470d5e141d4d5b7d643ac67426ac0ffc84b907a7e90f76f0c8055091e5aa72a` | `index.html` = `live-ui/dist-live/index.html`; tracked as `index.html` |
| `http://127.0.0.1:8750/` (Babel Library Service) | 200 | 2,420,253 | `52ed3dbb86abb6a43f3a5f4b7eb0e3b163860d1ae906dcb6052bbe4f2f707dce` | `babel/frontend/dist-live/index.html`; tracked in this release |
| `https://library.a-v-a-n-t-g-a-r-d-e.com/` (public site) | 200 | 2,420,253 | `52ed3dbb86abb6a43f3a5f4b7eb0e3b163860d1ae906dcb6052bbe4f2f707dce` | Same byte-identical Babel bundle as `:8750` |

Scheduled tasks `Swarmholler Library (loopback 8743)`, `Babel Library Service`, `Babel Enrichment Worker` and `Babel Mail Connector` were all `Running` at audit time. Both published HTML artifacts are single-line/minified bundles; their git blob sizes equal the byte counts above.

## Upstream stocktake

| Upstream | Licence | Mode | Pin before | Upstream at audit | Action taken |
|---|---|---|---|---|---|
| `heartleo/zlib` | MIT | External CLI used by `zlib_live.py`; no source vendored | `v0.0.17` installed via winget | Latest release `v0.0.18` (2026-12-20T11:58:30Z); `main` `fb692d64b1c671bf70df57b83d3e4d9161f798e7` is one unreleased commit further (`feat(search): support article search by DOI`) | Upgraded with winget to `v0.0.18`; release notes reviewed (Kindle EPUB check, search retry on 502/503/504, OPDS/theme site, `zlib serve`/Docker, winget update fix). JSON contract used by the library unchanged. |
| `bilalgursen/liquid-glass` | MIT | Vendored unmodified in two copies | `v3.4.26`, commit `eb79ea775ff7f099145a2731c4468dc756337fbf`, tree `f1b4abf107391be99d7f13779335d2ecc3b1b0ea` | `main` still `eb79ea7` (2026-12-15T21:38:09Z) | No code change needed. Confirmed 40/40 files in `live-ui/src/components/liquid-glass/` and 40/40 in `babel/frontend/src/components/liquid-glass/` match the pinned GitHub tree after LF normalisation; both `liquid-glass.LICENSE` copies match upstream `LICENSE`. Added notices, pins and checker. |

After the CLI upgrade, `POST /api/admin/live/check` returned `version=v0.0.18`, `signed_in=true`, doctor `working=9`; the following `GET /api/admin/live` reported `version=v0.0.18`, `binary_found=true`, `signed_in=true`. The service caches the version string until that check or a restart.

New governance files: [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [upstreams.lock.json](../upstreams.lock.json), [UPSTREAMS.md](UPSTREAMS.md), [check_upstreams.py](../tools/check_upstreams.py). `python tools/check_upstreams.py` exited 0 with both dependencies `CURRENT`.

## Verification

| Check | Result |
|---|---|
| `.venv\Scripts\python.exe -m unittest test_zlib_live` | 21 tests, OK |
| `.venv\Scripts\python.exe -m unittest test_webapp` | 30 tests, OK |
| `.venv\Scripts\python.exe -m unittest test_babel_live` | 14 tests, OK |
| `.venv\Scripts\python.exe -m unittest test_deploy_ui` | 16 tests, OK |
| `node --test test_live_adapter.mjs` | 8 pass, 0 fail |
| `npm run typecheck` in `live-ui` | exit 0 |
| `npm run typecheck` in `babel/frontend` | exit 0 |
| `python tools/check_upstreams.py` | exit 0, zlib v0.0.18 current, Liquid Glass both copies 40/40 + licence ok |
| Live HTTP body hashes | both match the committed artifacts as tabulated above |

## Commit contents

Release branch `review-implementation-20261221` was 8 commits ahead of `main` (`205003e`, README-only). This release commit adds the uncommitted Z-Library live lane and The Library of Babel implementation, the two live HTML artifacts, tests, documentation and upstream governance.

- 135 files changed (47,908 insertions, 62 deletions) on top of `962ff1e`; about 5.77 MB of file content.
- By top-level area: `babel/` 103 files, `live-ui/` 13, `docs/` 7, plus root Python modules, tests, tooling and manifests.
- `index.html` is the updated live build of the Swarmholler page. `babel/frontend/dist-live/index.html` is now tracked (its ignore entry was removed); `live-ui/dist-live/` stays ignored because the tracked root `index.html` is the same artifact.

## Deliberately not published

| Local material | Reason |
|---|---|
| `babel/.env`, `babel/secrets.env`, `babel/data/`, `babel/logs/` | Runtime configuration, API/connector secrets, user library SQLite, vault uploads, backups, mail previews and service logs |
| `zlib_live.json`, `zlib_live.db*`, `swarmholler-jobs.db*`, `*.db`, `downloads/`, `downloads-test/`, `aa-index/`, `logs/`, `.venv*/`, `__pycache__/` | Operator state, catalog indexes, job store, downloaded payloads and virtual environments |
| `babel/frontend/node_modules/`, `live-ui/node_modules/` | Reproducible from lockfiles via `npm ci` |
| `connectors/` | Local DSH GitHub MCP connector, unrelated to the Swarmholler product |
| `incognito-design-handover-20261221/`, `incognito-zlib-handover-20261221/` | Local handover packs (including a 143.5 MB prototype `node_modules` tree); design contracts are already represented in `docs/` and `design-pack/` |
| `recovery_*.txt`, `recovery_*.log`, `tools/recover_supervisor.ps1`, zero-byte `file` | One-off manifest recovery run artefacts |
| `live-ui/dist-proto/`, `live-ui/releases/`, `live-ui/legacy-index.html` rollback copies | Prototype / rollback backups, not live artifacts |

A value-by-value comparison of `babel/.env` and `babel/secrets.env` against all 135 staged blobs found no API key, connector token or other secret value in the staged set; only non-secret values (bind host, public origin, model name) also appear intentionally in source/docs.
