# Swarmholler: start here if you are an agent

This repository holds two services that run on the owner's Windows PC: **Swarmholler**, a local search engine for books and papers, and **The Library of Babel** (`babel/`), a members' library built on top of it. Installing or using them is covered in the [user guide](docs/USER_GUIDE.md).

Changes travel through an automated pipeline: issue or pull request, CI, merge, sync, going live. **Your job ends when the issue is filed or the pull request is set to merge itself.**

## The rule: do not take your change live

You may be working on the PC that runs the real services, with the rights to publish, build and restart. Don't use them to finish your task. The live folder is the checkout on branch `review-implementation-20261221`. The services run straight from it until the owner installs the [go-live tool](docs/GOING_LIVE.md); after that they run from the release folder beside it, `swarmholler-release`.

| Don't | Why | Instead |
|---|---|---|
| Edit files in the live folder | The sync publishes them within minutes, tested or not | Work in a separate worktree |
| Run `npm run build` or `build:live` in the live folder's `babel/frontend` | `build:live` overwrites the page members are using | Build in your worktree |
| Run `tools/deploy_ui.py`, `tools/deploy_worker.py`, or copy a built page into place | Deploying is the owner's decision | Write "needs deploy" in the pull request |
| Edit anything in the release folder, or run `tools/go_live.py` with anything but `--status` or `--dry-run` | The services run from it, and an edited copy stops the automation | Merge your change; it goes live by itself |
| Restart a service or scheduled task | It can fail downloads in progress | Write "needs restart" in the pull request |
| Commit, switch branch, reset or stash in the live folder, or push to `main` | The sync owns that folder, and GitHub refuses untested commits on `main` | Push your own branch |
| Weaken or bypass the sync, CI, the branch rule or a test | They are what makes the automation safe | Fix the cause, or ask the owner |

A request to change something is not a request to deploy it. Deploy or restart only when the owner asks for that in your current session, and then follow [OPERATIONS.md](docs/OPERATIONS.md) or [UI.md](docs/UI.md).

## Make a change

### Hand it over: file an issue

Best for a clear, contained problem. A fixing agent picks it up within minutes and opens the pull request.

```powershell
.venv\Scripts\python.exe tools\issues.py new --kind bug --title 'One specific line' --body 'Problem, where it is, and how to tell it is fixed'
```

`--kind` is `bug`, `feature` or `chore`. Add `--no-fix` to record it without starting a fix. In Claude Code, the `issue-reporter` agent does this for you.

### Do it yourself: open a pull request

1. From the live folder, create a worktree. This doesn't touch the live files.

   ```powershell
   git fetch origin
   git worktree add ..\swarmholler-agent-work\my-task -b my-task origin/main
   ```

2. Make the change in the worktree and add a test for it.
3. Test from the worktree root, using the live folder's Python:

   ```powershell
   & ..\..\swarmholler-AA\.venv\Scripts\python.exe tools\run_tests.py
   ```

   For a page change, also run `npm ci`, `npm run typecheck` and `npm run build:live` in `live-ui` or `babel/frontend`. In `babel/frontend`, run `git restore dist-live` afterwards, so the built page stays out of your commit.
4. Commit, then publish:

   ```powershell
   git push -u origin my-task
   gh pr create --base main --fill
   gh pr merge --auto --squash
   ```

5. Once the pull request has merged, remove the worktree with `git worktree remove`, then its local branch and work folder. If the worktree has a `node_modules` junction, remove the junction first.

Not ready to merge? Open it with `gh pr create --draft`. Any other pull request is merged once its checks pass, even if you forget auto-merge.

**Some changes need an approval:** the automation itself, dependencies, deployment, the remote worker, the served pages and any database schema change, including any edit to Python code that creates or changes tables. GitHub holds the pull request at the `owner-approval` check. Turn on auto-merge as usual, then approve it yourself:

```powershell
python tools\issues.py approve <number>
```

The owner does not need to do anything. [tools/owner_only.py](tools/owner_only.py) has the exact rules.

## What happens after that

1. **CI** checks for secrets and books, runs the Python tests and builds both pages. It takes about three minutes. The `owner-approval` check passes by itself unless the change needs an approval.
2. **Merge** happens by itself when CI passes. If CI fails or the branch conflicts while you are still working, fix it on your branch. After 15 minutes without a new commit the fixing agent repairs it there, so run `git pull` before you push again.
3. **Sync** brings `main` into the live folder once CI has passed there too, usually within five minutes of the merge.
4. **Taking effect** depends on what changed:

| Changed | Takes effect |
|---|---|
| Docs, tests, tools | Once synced |
| Python in a service | When the go-live tool restarts that service, once nothing is in progress |
| Page source in `live-ui/src` or `babel/frontend/src` | When the go-live tool builds and deploys the page |
| `sg_worker.py`, the database schema or table code, dependencies, page build setup | Tables and page setup: after the approval on GitHub. Worker and dependencies: held until the owner does the manual work at the PC |
| The go-live tool and the service launcher | By themselves, after a check; the old one stays if the new one fails |
| The installer, the scheduled tasks and the guard | When the owner runs the installer again |

`tools\go_live.py --status` in the live folder shows the mode. While it says anything but `on`, the owner restarts services and deploys pages by hand.

So merged does not always mean live. That gap is intended; don't close it by hand. In your report, give the pull request link and say what is still needed. Don't say a change is live unless you have checked that it is.

## If something looks stuck

`.venv\Scripts\python.exe tools\auto_sync.py --status` in the live folder shows the last sync result without changing anything.

- `WAITING` is normal: files are still being edited or CI is running.
- `REVIEW` or `PAUSED` that doesn't clear needs a person. [AUTO_SYNC.md](docs/AUTO_SYNC.md) explains the cases.
- An issue labelled `needs-owner` has stopped, and its comments say why. To start it again, answer in a comment.
- An issue named `Going live fails for …` comes from the go-live tool. The previous version is back, and the fixing agent works on it.

## Never publish

This repository is public.

- **Books:** no whole books, extracts or samples, not even as test files. Tests make their own.
- **Data:** the search indexes, uploads, accounts and logs stay on the PC. GitHub holds only code, docs and built pages, so it is not a backup of them.
- **Private details:** no credentials, personal data, hostnames or addresses, in code, issues or pull requests.

The sync and CI block known book formats and common secrets. They can't recognise everything, such as a book saved as plain text.

## Where things are

| Path | What it is |
|---|---|
| `swarmholler`, `webapp.py`, `federation.py` | Command line, web server and search |
| `download_jobs.py`, `retrieval.py`, `sg_tunnel.py`, `sg_worker.py` | Download queue, transfers and the remote worker |
| `live-ui/` | Source of the Swarmholler page; the served copy is `index.html` |
| `babel/` | The Library of Babel: server, enrichment worker, mail and `frontend/`; the served page is `frontend/dist-live/index.html` |
| `tools/` | Sync, issues, tests, going live and deploy scripts |
| `ops/windows/` | Scheduled task installers |
| `test_*.py` | Tests |
| `design-pack/`, `topology-handover-20261221/`, `reports/` | Reference and history; not running code |

## Read next

- [AGENTS.md](AGENTS.md): coding rules. Read it before you write code.
- [ARCHITECTURE.md](docs/ARCHITECTURE.md): how the parts fit together.
- [AUTO_SYNC.md](docs/AUTO_SYNC.md): sync, CI and the issue pipeline in detail.
- [GOING_LIVE.md](docs/GOING_LIVE.md): how merged changes reach the running services.
- [babel/README.md](babel/README.md) and [live-ui/README.md](live-ui/README.md): the two applications.
- [REPOSITORIES.md](docs/REPOSITORIES.md): the backup of the owner's GitHub repositories, in a closed test.
- [TRANSLATION.md](docs/TRANSLATION.md): how the reader translates a book in the lines of its pages.
- [BOOK_PAGES.md](docs/BOOK_PAGES.md): how the library finds a book by the words on its pages.
- [AGENT_DESK.md](docs/AGENT_DESK.md): how an agent such as Claude uses the books of a member.
- [TRAFFIC.md](docs/TRAFFIC.md): when background work runs, and which work comes first.
- [XRAY.md](docs/XRAY.md): the people, places and terms of a book, on its pages and in a list.
- [READER.md](docs/READER.md): the reader of the library, and why its engine is not in this repository.

Swarmholler is a fork of [emberian/swarmholler](https://github.com/emberian/swarmholler). Credits are in the [user guide](docs/USER_GUIDE.md#credits-and-upstreams), licences in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
