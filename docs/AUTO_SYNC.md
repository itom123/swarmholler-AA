# Local-authority auto-sync (local → GitHub)

The live checkout on this PC is the single source of truth. A Windows scheduled task mirrors it to `https://github.com/itom123/swarmholler-AA` automatically. Nothing is ever pulled, merged, rebuilt or deployed by the sync.

## Installed task

| Field | Value |
|---|---|
| Task name | `Swarmholler AA - local authority sync` |
| Runs | at logon, then every **5 minutes**; ignored if the previous run is still active |
| Command | `C:\Python314\pythonw.exe -I -B "E:\Documents E\swarmholler-AA\tools\auto_sync.py"` |
| Working directory | `E:\Documents E\swarmholler-AA` |
| Principal | current interactive user (`KUSCHONINK-UK\X`), limited token |
| State / lock / log | `%LOCALAPPDATA%\SwarmhollerAutoSync\state.json`, `sync.lock`, `sync.log` (rotates at 512 KiB) |
| Installer | `ops\windows\install_autosync_task.ps1` (`-Remove` to uninstall, `-IntervalMinutes N` to change cadence) |

Check it manually:

```powershell
Get-ScheduledTask -TaskName 'Swarmholler AA - local authority sync' | Get-ScheduledTaskInfo
Get-Content "$env:LOCALAPPDATA\SwarmhollerAutoSync\state.json"
Get-Content "$env:LOCALAPPDATA\SwarmhollerAutoSync\sync.log" -Tail 10
.venv\Scripts\python.exe tools\auto_sync.py --status
```

## What each run does

1. **Identity guard.** Requires the checked-out branch to be `review-implementation-20261221`, origin push/fetch URL exactly `https://github.com/itom123/swarmholler-AA.git`, no merge/rebase/cherry-pick in progress, and `gh api user` = `itom123`. Otherwise it pauses without changing anything.
2. **Candidate scan in a temporary index.** Stages the whole worktree into a throw-away index (`GIT_INDEX_FILE`), leaving the real index untouched. Ignored files never enter.
3. **Safety gates.**
   - Paths: refuses environment/secret files (`*.env`, `secrets.env`), databases, logs, keys, `node_modules`, runtime folders, `connectors/`, `incognito-*`, recovery files, `incognito-*` handovers, `live-ui/dist-proto`, `live-ui/releases`.
   - Size: at most **300** changed files, **16 MiB** per file, **64 MiB** total per run.
   - Secrets: scans added lines for private keys, GitHub tokens/PATs, `sk-…` tokens, AWS access key IDs, Slack tokens and explicit bearer headers. It also searches every staged blob for the actual values of `*KEY|TOKEN|SECRET|PASSWORD` entries in the local (ignored) `babel/secrets.env` and `babel/.env`. Minified live bundles are exempt from the generic regexes (their WASM base64 produces false positives) but not from the actual-secret-value search.
4. **Quiet interval.** The first scan records `pending.tree` in `state.json` and pauses. The edit set must be byte-identical on a later run at least **60 seconds** after the first; a changed tree restarts the timer. This prevents committing half-written edits. With a 5-minute cadence, a new edit is normally committed on the following cycle.
5. **Checkpoint commit.** Re-stages for real, confirms the real index tree equals the approved tree, then commits `Auto-sync live workspace YYYY-MM-DD HH:MM UTC`. Any file changed between scan and commit aborts the run and resets the index.
6. **Mirror to GitHub.** Fetches `main` and `review-implementation-20261221`, then for each branch:
   - remote already equals local HEAD → nothing to push;
   - remote is an ancestor of local HEAD → normal fast-forward push with an exact `--force-with-lease` expectation;
   - remote has commits the local checkout does not → **local wins.** The remote tip is first pushed to `refs/heads/autosync-backup/<branch>-<UTC time>` so no remote-only commit is lost, then the branch is replaced by the local tree with `--force-with-lease`. If remote moved after the fetch, the lease fails and the run retries on the next cycle rather than overwriting unseen work.
7. **Readback.** Each pushed branch is checked with `git ls-remote`; the local `main` ref is fast-forwarded to the same HEAD when possible. State records `head`, `pushed`, `backups` and SHA-256/byte length of both live artifacts.

## Authority rules

- **The live files are never overwritten by the cloud.** The script contains no `pull`, `merge`, `reset --hard`, `checkout`, build or deploy command. Remote commits can only be saved to a backup branch and replaced by the local tree.
- **The live artifacts are ordinary tracked files.** `index.html` is what `:8743` serves; `babel/frontend/dist-live/index.html` is what `:8750` and the public domain serve. When a deploy changes either file, the next stable scan checkpoints and pushes that exact byte content. `babel/frontend/dist-staging/` is build staging and is ignored until promoted to `dist-live`.
- **GitHub is the mirror, not a deployment trigger.** There is no workflow that deploys on push; publishing a commit does not restart services or change live files.
- **Do not run two writers.** The lock file serializes sync runs. Other deploy/session work may edit the checkout; the quiet-interval rule waits for it to settle, and each run only commits a consistent scanned tree.
- **Manual recovery.** If a run reports `PAUSED: Review: …`, fix or ignore the named local file, then wait for the next cycle. If a wrong commit reached GitHub, the previous local commit is still in local reflog; revert only deliberately. Tags are never pushed or moved by auto-sync.
- **pinning upstreams remains separate.** `tools/check_upstreams.py` stays a read-only drift report; auto-sync does not upgrade or re-vendor anything.

## Incident log

- **2026-12-22, 00:48–02:43 UTC: no sync for two hours.**
  - Cause: every run stopped with `git cat-file failed … does not exist` after a tracked file was deleted (`babel/frontend/src/views/studio/schema.sql`, removed by a session that also staged the deletion). `validate_candidate()` listed deleted paths and then asked git for their size and content, which deleted paths do not have.
  - Fix in `tools/auto_sync.py`: deleted paths are still counted and path-checked, but are skipped in the size and secret scans (they add no content). Tested in a throwaway repository: the old code failed on a deletion; the new code passed it and still flagged a planted token. A dry run on the live checkout passed.
  - The 02:48 UTC run committed `90788a7` and pushed both branches.
  - Failures are only visible in `sync.log` / `state.json`; nothing alerted anyone during the outage.
