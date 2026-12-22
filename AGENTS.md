# Working in this repository

- **No comments or docstrings in code.** Names and tests carry the meaning; rationale goes in `docs/`. Keep only shebangs, tool directives (`type: ignore`, `eslint-disable`), licence notices, and a module docstring that `argparse` prints.
- **The checkout on the workstation is live.** `tools/auto_sync.py` commits and publishes what you save there within minutes. Finish an edit before you leave it. Never commit, switch branches, reset or stash in it.
- **The repository is public.** No credentials, personal data, hostnames or addresses.
- **Never put a book on GitHub**, not even as a test fixture. That covers whole books, extracts and catalogue data. Book storage stays outside this checkout; tests generate their own made-up files. The sync, the issue worker and CI refuse book formats, archives and any binary that is not an image or font.
- **Tests:** `.venv\Scripts\python.exe tools\run_tests.py`. They must pass from a clean clone: no real databases, and nothing written into the repository.
- **Frontends:** `npm run typecheck` and a live build in `live-ui/` and `babel/frontend/`. `index.html` and `babel/frontend/dist-live/` are the served pages: change them only through a deploy.
- **Vendored code** in `components/liquid-glass/` stays identical to upstream.
- **To hand off a problem** instead of fixing it: `python tools/issues.py new --title "…"` with the body on standard input. It is fixed through a pull request.
- `docs/AUTO_SYNC.md` explains the sync, CI and the issue pipeline.
