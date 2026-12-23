# Working in this repository

- **USE ASD-STE100 AS THE INTERNAL AGENTIC STANDARD OF LANGUAGE.**
- **No comments or docstrings in code.** Names and tests carry the meaning; rationale goes in `docs/`. Keep only shebangs, tool directives (`type: ignore`, `eslint-disable`), licence notices, and a module docstring that `argparse` prints.
- **Do not take changes live yourself.** Send every change through an issue or a pull request from a separate worktree. CI, merge and sync are automatic. No deploying, no restarting services, no pushing to `main`, unless the owner asks for exactly that in this session. [README.md](README.md) has the steps.
- **Do not wait for the owner to merge.** If your pull request waits at the `owner-approval` check, run `python tools/issues.py approve <number>`. Use only this command to approve: it refuses forks, drafts and other accounts.
- **The checkout on branch `review-implementation-20261221` is the live folder.** `tools/auto_sync.py` publishes what is saved there within minutes. Do not edit, build, commit, switch branches, reset or stash in it.
- **The repository is public.** No credentials, personal data, hostnames or addresses.
- **Never put a book on GitHub**, not even as a test fixture. That covers whole books, extracts and catalogue data. Book storage stays outside this checkout; tests generate their own made-up files. The sync, the issue worker and CI refuse book formats, archives and any binary that is not an image or font.
- **Tests:** `.venv\Scripts\python.exe tools\run_tests.py`. They must pass from a clean clone: no real databases, and nothing written into the repository.
- **Frontends:** `npm run typecheck` and a live build in `live-ui/` and `babel/frontend/`. `index.html` and `babel/frontend/dist-live/` are the served pages: change them only through a deploy.
- **Vendored code** in `components/liquid-glass/` stays identical to upstream, except the changes that `docs/UPSTREAMS.md` lists.
- **To hand off a problem** instead of fixing it: `python tools/issues.py new --title "…"` with the body on standard input. It is fixed through a pull request.
- `docs/AUTO_SYNC.md` explains the sync, CI and the issue pipeline.

## pstack

- pstack is installed for Claude Code as `pstack@cursor-plugins`, version 0.15.51. `.claude/settings.json` enables it for this repository. `docs/PSTACK.md` records the install, the model rule and the update steps.
- Start a task that needs rigor with `/pstack:poteto-mode`. Use `/pstack:interrogate` for a review, `/pstack:tdd` for a fix with a local test, and `/pstack:unslop` for prose. `/pstack:poteto-help` names the right skill when you are not sure.
- pstack skills use Cursor names. Read the Claude Code adapter in the installed plugin (`docs/harness/claude-code.md`) before you follow a skill that uses `Task`, `AskQuestion`, or Cursor subagent fields. In Claude Code, name the agents `pstack:poteto-agent` and `pstack:comment-sicko`.
- The rules above and in `README.md` override a pstack playbook. Do not edit, build, commit, or push in the live folder. Work in a separate worktree, open a pull request, and let CI and the sync pipeline publish the change. Do not deploy or restart a service.
- The model rule is at `~/.claude/rules/pstack-models.md`. Do not copy role model lines into this file or into `CLAUDE.md`.
