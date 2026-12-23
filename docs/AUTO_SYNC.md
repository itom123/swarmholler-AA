# Sync, CI and issue automation

How to work with this as an agent: [README.md](../README.md).

```
live checkout ──commit, push──▶ review-implementation-20261221 ──CI green──▶ main
      ▲                                                                       │ ▲
      └──────────────── merge when CI is green on main ◀──────────────────────┘ │
                                                                                │
you ─▶ issue-reporter ─▶ GitHub issue (agent-fix) ─▶ fixing agent ─▶ PR ─▶ CI ──┘ auto-merge
```

`main` only moves to commits whose `ci` and `owner-approval` checks passed. A ruleset enforces that on GitHub and blocks force pushes and deletion.

## Sync

Scheduled task `Swarmholler AA - local authority sync` runs `tools\auto_sync.py` at logon and every 2 minutes. Install or change it with `ops\windows\install_autosync_task.ps1` (`-Remove`, `-IntervalMinutes N`). State and log are in `%LOCALAPPDATA%\SwarmhollerAutoSync\`.

Each run:

1. **Guard.** Expected origin, branch and GitHub account, and no git operation in progress.
2. **Commit.** Scans the edits, waits 60 seconds, scans again, and commits only if both scans match. Refuses secrets, databases, logs, keys, runtime folders and files over 16 MiB. A refused **new** file is left out: it stays on the PC, everything else goes on, and you get one card. A refused change to a **tracked** file, more than 300 files or a total over 64 MiB stops the commit. **Books are refused everywhere:** book and archive formats, the root folders `vault`, `vaults` and `books`, and any binary content that is not an image or font, so a renamed book is caught too. Git ignores the usual book formats. A book saved as plain text or HTML outside those folders cannot be recognised.
3. **Take in `main`.** When a merged pull request is on `main` and its CI passed, merges it into the live checkout. Uncommitted edits are never overwritten: the merge waits. On a conflict the live files stay as they are and you get an alert.
4. **Push** the live branch. Unknown commits on it are saved to `autosync-backup/*` first.
5. **Promote.** Fast-forwards `main` to the newest live commit with a green `ci` check.

If CI gives no result within an hour, that counts as a problem. The same problem on three runs in a row raises one desktop card through agent-autoloop, even while an older problem is still open.

```powershell
.venv\Scripts\python.exe tools\auto_sync.py --status
```

| Result | Meaning |
|---|---|
| `Current` | live, GitHub and `main` are identical |
| `WAITING: …` | normal: edits in progress or CI running |
| `REVIEW: …` | a refused file, a conflict or red CI. The fixing agent repairs red CI; the rest needs a person |

The sync does not restart services or deploy pages. [GOING_LIVE.md](GOING_LIVE.md) describes the tool that does, once the owner has switched it on.

**Resolving a conflict:** edit the live file so it contains both changes, let it commit, then run `git merge origin/main` in the live checkout and resolve what is left.

## CI

`.github/workflows/ci.yml` runs on the live branch, on `main` and on pull requests: forbidden files and secrets, the Python suite in four Windows shards, both frontends, and the live adapter tests. The `ci` job passes only if all of them pass. It holds no secrets and has read-only access.

## Owner approval

`.github/workflows/owner-approval.yml` adds the second required check, `owner-approval`. For a pull request it runs `tools/owner_only.py`, which looks for two things: paths on the `OWNER_ONLY` list, and changed database definitions in `.sql` files or in SQL strings in Python (tests excluded). If it finds neither, the check passes in seconds. Otherwise it comments on the pull request and waits for an approval.

- **Agents approve, not the owner.** The owner decided this on 23 December 2026, because there were too many approvals to do by hand. `python tools\issues.py approve <number>` approves with the GitHub login of this PC. It refuses drafts, forks, other accounts, other base branches and pull requests with the label `needs-owner`. The fixing agent approves a pull request that still waits after CI passes. A new commit needs a new approval and cancels the old request.
- **To stop a merge,** convert the pull request to a draft.
- **The rules come from `main`**, so a pull request cannot shorten the list for itself. The workflow file does come from the pull request: GitHub blocks `pull_request_target`, which would avoid that, in public repositories. Look closely at any pull request that changes `owner-approval.yml`.
- **The live folder is not held.** The check always passes on the live branch, because edits there are already in use.
- **Limit:** the check does not stop a bad change from an agent. It records which changes are sensitive, and [going live](GOING_LIVE.md#what-waits-for-the-owner) needs that record. Agents use the owner's GitHub login, so GitHub shows each approval as the owner's.

## Pull requests that repair themselves

The agent-autoloop rule `swarmholler issues` runs `tools\issues.py work` every 5 minutes. Each run takes one step, in this order:

1. **Red `main` or live branch.** Repeats the failed jobs once. If CI fails again and nobody commits for 15 minutes, it fixes the cause in a pull request from `agent/repair-main` or `agent/repair-live`. While `main` is red, other repairs and new issues wait, because they would fail for the same reason.
2. **Open pull requests** from the owner's account into `main`, whichever agent opened them:

| State | What happens |
|---|---|
| CI failed | Repeats the failed jobs once, then commits a repair to the same branch |
| Conflicts with `main` | Merges `main` into the branch and resolves the conflict |
| CI passed, but it waits for an approval or is not set to merge | Approves it and turns on auto-merge |

3. **Queued issues**, described below.

- Another agent's branch is left alone until 15 minutes pass without a new commit. The fixing agent only adds commits. If the author pushes meanwhile, its repair is dropped.
- **Draft pull requests are ignored.** Use a draft for work that is not ready.
- Up to 3 rounds per pull request and up to 5 USD per round. After that it gets the label `needs-owner` and a desktop card. Remove the label for another 3 rounds.
- Every repair goes through the same `ci` and `owner-approval` checks.

## Issues that fix themselves

**File one:** tell the `issue-reporter` agent, run `tools\issues.py new`, or open an "Agent task" on GitHub. The tool refuses text that contains credentials, email addresses or IP addresses, because the repository is public. The go-live tool also files one when a tested version [fails to go live](GOING_LIVE.md#what-a-run-does).

**What happens:** the same rule also runs at once after a new issue. It takes the oldest issue that has the label `agent-fix` **and** was opened by the owner. Issues, comments and pull requests from anyone else are ignored.

| Label | Meaning |
|---|---|
| `agent-fix` | queued |
| `agent-working` | being fixed |
| `agent-pr` | pull request open |
| `needs-owner` | stopped; the comment and the desktop card say why |

Limits:

- The agent works in its own clone. It can read and edit there, but cannot run commands or read other files. Its code runs first on GitHub's runners.
- Up to 3 rounds per issue, counting repairs. Up to 5 USD per round.
- A change that needs an approval merges like any other. The agent approves it after CI passes.

**Retry a stopped issue:** remove `needs-owner`.

**Pause:** `agent-autoloop pause "swarmholler issues"`. Resume with `agent-autoloop resume "swarmholler issues"`.
