# Working in this repository

- **USE ASD-STE100 AS THE INTERNAL AGENTIC STANDARD OF LANGUAGE.**
- **AVOID UNNECESSARY SECONDARY LABELS AND DESCRIPTIONS. LET THE LAYOUT DO THE EXPLAINING.** This is a hard rule for every page. The Apple Human Interface Guidelines are the authority for details. [docs/UI.md](docs/UI.md) section 10 has the design rules.
- **No comments or docstrings in code.** Names and tests carry the meaning; rationale goes in `docs/`. Keep only shebangs, tool directives (`type: ignore`, `eslint-disable`), licence notices, and a module docstring that `argparse` prints.
- **Do not take changes live yourself.** Send every change through an issue or a pull request from a separate worktree. CI, merge and sync are automatic. No deploying, no restarting services, no pushing to `main`, unless the owner asks for exactly that in this session. [README.md](README.md) has the steps.
- **Do not wait for the owner to merge.** If your pull request waits at the `owner-approval` check, run `python tools/issues.py approve <number>`. Use only this command to approve: it refuses forks, drafts and other accounts.
- **The checkout on branch `review-implementation-20261221` is the live folder.** `tools/auto_sync.py` publishes what is saved there within minutes. Do not edit, build, commit, switch branches, reset or stash in it.
- **The repository is public.** No credentials, personal data, hostnames or addresses.
- **Never put a book on GitHub**, not even as a test fixture. That covers whole books, extracts and catalogue data. Book storage stays outside this checkout; tests generate their own made-up files. The sync, the issue worker and CI refuse book formats, archives and any binary that is not an image or font.
- **Tests:** `.venv\Scripts\python.exe tools\run_tests.py`. They must pass from a clean clone: no real databases, and nothing written into the repository.
- **Frontends:** `npm run typecheck` and a live build in `live-ui/` and `babel/frontend/`. `index.html` and `babel/frontend/dist-live/` are the served pages: change them only through a deploy.
- **Vendored code** in `components/liquid-glass/` stays identical to upstream, except the changes that `docs/UPSTREAMS.md` lists.
- **Clean up your workspace.** This is part of each task. Do it without a question to the owner.
  - When your pull request is merged or closed, remove its worktree, its local branch and its work folder in `swarmholler-agent-work`. First make sure that `git status --short --ignored` shows nothing to keep.
  - Remove a `node_modules` junction first (`cmd //c rmdir <junction>`). If you do not, the delete can reach the `node_modules` of the live folder. Then use `git worktree remove` without `--force`.
  - For test runs and browser checks, set `TMP` and `TEMP` to a folder in your work folder. Delete this folder after the run. Stop each server and browser that you started.
  - Keep `browser-checks`, the live folder, the data folders, all backups and the release folder. Do not remove the worktree of a different session: give the owner its path and size.
- **To hand off a problem** instead of fixing it: `python tools/issues.py new --title "…"` with the body on standard input. It is fixed through a pull request.
- `docs/AUTO_SYNC.md` explains the sync, CI and the issue pipeline.
