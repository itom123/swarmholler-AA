# The direct page

This folder builds the page that the search service shows at `http://127.0.0.1:8743/`.
Build, deploy and rollback: [`../docs/UI.md`](../docs/UI.md).

Most files here are copies. The source is in `../babel/frontend/`, because both pages use the same search screen.
Change the file there, and then run this from the repository root:

```powershell
python tools\shared_ui.py
```

Files that belong only to this page:

- `src/App.tsx` - the header and the search screen.
- `src/HostSettings.tsx`, `src/host.css` - the live lookup settings. They show only on the host.
- `src/main.tsx`, `index.html` - the entry. `index.html` carries `data-build="%MODE%"`, and the deploy gate checks it.

The glass kit in `src/components/liquid-glass/` is [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) v4.0.3 (MIT).
Attribution and update steps: [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md), [`../docs/UPSTREAMS.md`](../docs/UPSTREAMS.md).

## Service calls

| Call | Request |
|---|---|
| `sources()` | `GET /catalogs` |
| `search()` | `GET /search?catalog=…&offset=…&q=…&title=…&author=…`; with the Deep Index, `POST /archive` too |
| `suggest()` | `GET /api/suggest?…` |
| `queue()` | `POST /api/jobs` |
| `jobs({ full })` | `GET /api/jobs?client=…&limit=14`, with `&since=<cursor>` for changes only |
| `clearJobs(ids)` | `DELETE /api/jobs?client=…&ids=a,b,c` |
| `cancelJob(id)` | `DELETE /api/jobs/<id>?client=…` |
| live lookup | `GET /api/live/status`, `/api/live/search`, `/api/live/book` |
| Many Copies | `GET /api/live/manycopies/status`, `/api/live/manycopies/search` |

The page always searches all local indexes together. It shows no `D` codes. The Deep Index (`D6`) is the glowing state of the Index icon: [`../docs/DEEP_INDEX.md`](../docs/DEEP_INDEX.md).

## Build

```powershell
npm ci
npm run build:live        # type check, then dist-live\index.html
```

No build writes outside `live-ui\`. Only `tools/deploy_ui.py` replaces `..\index.html`.
Never roll back with `git checkout`, `git stash` or `git restore`: HEAD holds an obsolete page.
`legacy-index.html` is the page from before Liquid Glass. Use it only by hand, as a last resort.
