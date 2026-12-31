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

Scheduled task `Swarmholler AA - local authority sync` runs `tools\auto_sync.py` when Windows starts and every 2 minutes. Install or change it with `ops\windows\install_autosync_task.ps1` (`-Remove`, `-IntervalMinutes N`). State and log are in `%LOCALAPPDATA%\SwarmhollerAutoSync\`.

Each run:

1. **Guard.** Expected origin, branch and GitHub account, and no git operation in progress.
2. **Commit.** Scans the edits, waits 60 seconds, scans again, and commits only if both scans match. Refuses secrets, databases, logs, keys, runtime folders and files over 16 MiB. It also refuses a new page, note or picture that lies loose in the main folder: agents leave such files there by mistake, and they can hold private data. A refused **new** file is left out: it stays on the PC, everything else goes on, and you get one notice. A refused change to a **tracked** file, more than 300 files or a total over 64 MiB stops the commit. **Books are refused everywhere:** book and archive formats, the root folders `vault`, `vaults` and `books`, and any binary content that is not an image or font, so a renamed book is caught too. Git ignores the usual book formats. A book saved as plain text or HTML outside those folders cannot be recognised.
3. **Take in `main`.** When a merged pull request is on `main` and its CI passed, merges it into the live checkout. Uncommitted edits are never overwritten: the merge waits. On a conflict the live files stay as they are and you get an alert.
4. **Push** the live branch. Unknown commits on it are saved to `autosync-backup/*` first.
5. **Promote.** Fast-forwards `main` to the newest live commit with a green `ci` check.

If CI gives no result within an hour, that counts as a problem. The same problem on three runs in a row raises one notice, even while an older problem is still open.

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

`.github/workflows/ci.yml` runs on the live branch, on `main` and on pull requests: forbidden files and secrets, the Python suite in four Windows shards, both frontends, the live adapter tests, and [the reader in Chrome](READER.md#newer-versions-of-folio) in four parts at the same time, if a change can touch it. The `ci` job passes only if all of them pass. It holds no secrets and has read-only access.

## Owner approval

`.github/workflows/owner-approval.yml` adds the second required check, `owner-approval`. For a pull request it runs `tools/owner_only.py`, which looks for two things: paths on the `OWNER_ONLY` list, and database changes: a changed `.sql` file, or any edit to a Python function or top-level statement that holds SQL for tables (tests excluded). [Going live](GOING_LIVE.md) uses the same rule. If it finds neither, the check passes in seconds. Otherwise it comments on the pull request and waits for an approval.

- **Agents approve, not the owner.** The owner decided this on 23 December 2026, because there were too many approvals to do by hand. `python tools\issues.py approve <number>` approves with the GitHub login of this PC. It refuses drafts, forks, other accounts, other base branches and pull requests with the label `needs-owner`. The fixing agent approves a pull request that still waits after CI passes. A new commit needs a new approval and cancels the old request.
- **To stop a merge,** convert the pull request to a draft.
- **The rules come from `main`**, so a pull request cannot shorten the list for itself. The workflow file does come from the pull request: GitHub blocks `pull_request_target`, which would avoid that, in public repositories. Look closely at any pull request that changes `owner-approval.yml`.
- **The live folder is not held.** The check always passes on the live branch, because edits there are already in use.
- **Limit:** the check does not stop a bad change from an agent. It records which changes are sensitive, and [going live](GOING_LIVE.md#what-waits-for-the-owner) needs that record. Agents use the owner's GitHub login, so GitHub shows each approval as the owner's.

## Start with Windows

These tasks run without a signed-in user: the sync, going live, the fixing agent and the Reading Room sync. `ops\windows\start-with-windows.ps1` sets this up. `install-go-live.ps1` runs it at the end, so one installer is sufficient.

- **GitHub login.** Windows opens its credential store only for a signed-in user. The script therefore copies the login of `gh` to the user environment variable `SWARMHOLLER_GH_TOKEN`. Only `git` and `gh` get it from these tools. The coding agent, the page builds and the services do not. One part of a service is different since 27 December 2026: the [backup of the repositories](REPOSITORIES.md#the-login) gives it to its own `git` and `gh` commands, which only read.
- **The variable is not encrypted.** A program that runs as the owner, or a person who reads the disk, can read it. The owner's Windows password is not stored.
- **Check first.** The script tests the login in a task without a signed-in user. If the test fails, the tasks stay as they were.
- **After `gh auth login`** with a new login, run the installer again, because the variable keeps the old one.
- **Way back:** `start-with-windows.ps1 -Remove`. It deletes the variable, and the tasks need a sign-in again. The fixing agent goes back to its agent-autoloop rule.

## Notices

A notice is a Windows notification from `Swarmholler`. It stays on the screen until the owner closes it. A notice about an issue or a pull request has a button that opens it.

The tools save each notice in `%LOCALAPPDATA%\SwarmhollerAutoSync\notices\`. The task `Swarmholler AA - notices` shows the saved notices every 2 minutes while the owner is signed in. A notice from a time without a signed-in user is thus shown after the next sign-in. To see one, run `tools\notices.py --test`.

## Pull requests that repair themselves

The scheduled task `Swarmholler AA - fixing agent` runs `tools\issues.py work` when Windows starts and every 5 minutes. A new issue starts it at once. Each run takes one step, in this order:

1. **Red `main` or live branch.** Repeats the failed jobs once. If CI fails again and nobody commits for 15 minutes, it fixes the cause in a pull request from `agent/repair-main` or `agent/repair-live`. While `main` is red, other repairs and new issues wait, because they would fail for the same reason.
2. **Open pull requests** from the owner's account into `main`, whichever agent opened them:

| State | What happens |
|---|---|
| CI failed | Repeats the failed jobs once, then commits a repair to the same branch |
| Conflicts with `main` | Merges `main` into the branch and resolves the conflict |
| CI passed, but it waits for an approval or is not set to merge | Approves it and turns on auto-merge |

3. **Queued issues**, described below.
4. **A newer version of the reading engine**, if nothing else waits. It looks four times a day and opens a pull request. [READER.md](READER.md#newer-versions-of-folio) has the rules.
5. **Newer rules of translation.** It brings the fork of translate-book up to its parent four times a day, and opens a pull request if the rules changed. [TRANSLATION.md](TRANSLATION.md#newer-versions-of-translate-book) has the rules.
6. **Newer rules for names.** It also brings the fork of Dynamic X-ray up to its parent. If a rule that we follow changed, it files an issue with the difference for itself. [XRAY.md](XRAY.md#newer-versions-of-dynamic-x-ray) has the rules.

- Another agent's branch is left alone until 15 minutes pass without a new commit. The fixing agent only adds commits. If the author pushes meanwhile, its repair is dropped.
- **Draft pull requests are ignored.** Use a draft for work that is not ready.
- Up to 3 rounds per pull request and up to 5 USD per round. After that it gets the label `needs-owner` and a notice. Remove the label for another 3 rounds.
- Every repair goes through the same `ci` and `owner-approval` checks.

## Issues that fix themselves

**File one:** tell the `issue-reporter` agent, run `tools\issues.py new`, or open an "Agent task" on GitHub. The tool refuses text that contains credentials, email addresses or IP addresses, because the repository is public. The go-live tool also files one when a tested version [fails to go live](GOING_LIVE.md#what-a-run-does).

**What happens:** the same rule also runs at once after a new issue. It takes the oldest issue that has the label `agent-fix` **and** was opened by the owner. Issues, comments and pull requests from anyone else are ignored. The coding agent reads the owner's comments on the issue.

| Label | Meaning |
|---|---|
| `agent-fix` | queued |
| `agent-working` | being fixed |
| `agent-pr` | pull request open |
| `needs-owner` | stopped; the comment and the notice say why |

Limits:

- The agent works in its own clone. It can read and edit there, but cannot run commands or read other files. Its code runs first on GitHub's runners.
- Up to 3 rounds per issue, counting repairs. Up to 5 USD per round.
- A change that needs an approval merges like any other. The agent approves it after CI passes.

**Answer a paused issue:** write a comment on it. At its next run, the fixing agent removes `needs-owner`, reads your comments and starts again, with 3 new rounds.

- Only comments from the owner's account count. Agents use this account too, so a comment from an agent also starts the issue again.
- A paused pull request does not read comments. Remove its label `needs-owner`.

**Retry a stopped issue without an answer:** remove `needs-owner`.

**Pause:** `Disable-ScheduledTask 'Swarmholler AA - fixing agent'`. Resume with `Enable-ScheduledTask`.

## Page police

The page police (`tools/page_police.py work`) has its own task, every ten minutes, with a low priority. Its repairs are pull requests on branches `police/…` and take the same way as each other change. `ops/windows/install-police.ps1` installs the task. [POLICE.md](POLICE.md) explains it.
