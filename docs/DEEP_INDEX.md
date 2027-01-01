# The Deep Index

The Deep Index is the Scry catalogue (`D6`), a snapshot of February 2026. It has books that the local indexes do not have. Each search costs the operator about one cent of Scry credit.

## For a member

The Index icon in the source bar has three states. A press goes to the next one.

| State | Search |
|---|---|
| On | The local indexes, as usual. |
| Glowing | The local indexes and the Deep Index. New finds come first, in the same section. |
| Off | The other sources only. |

- If Index is the only source that is on, it does not go off.
- A glow that starts after a search waits 0.8 seconds, then it searches again. A quick press through to "off" costs nothing.
- The browser remembers the state.
- The account panel of the profile page shows what is left of the budget for today.
- A guide with pictures explains this once, on the first visit to the search page. `guides_seen` keeps who saw it.

Each new find has the sign **Scry** as its last tag, and the link "Data via Scry" in its menu. The terms of Scry ask for a credit with a link that everyone can see. Do not remove the sign.

The order of the new finds: the title that was asked for, then the other titles that agree. Under an ISBN, the usual title comes first. Solutions, answers, summaries and study guides come after their book, unless the search asks for them. `companions()` in `federation.py` decides this: the title must have such a word, hold the whole title of a different find, and name the same author.

If the Deep Index refuses or is silent, the usual results stay and a short message tells why. If the budget is used up, the glow also goes out.

## For the librarian

**Sources → Deep Index** shows the Scry credit that is left, the cost and the searches of today, and the members who used it. Two settings: a switch for all members, and the budget for each member a day. The budget is 1 dollar at first. It starts again at midnight, in the time zone of the library computer.

The budgets of all members together can be more than the credit. Scry sells the credit: add to it there.

## How it works

| File | Role |
|---|---|
| `scry_lookup.py` | The only file that talks to Scry. It reads the cost of each answer. |
| `federation.py` `deeper()` | Asks for file records, removes what the local indexes have, and keeps only records that can be downloaded. |
| `webapp.py` `POST /archive` | One search. The header `X-Deep-Index-Cost` tells the cost in billionths of a dollar. The same question costs nothing for one day. `GET /catalogs` lists `archive` only if there is a key. `GET /api/admin/deep-index` reads the credit. |
| `babel/deep_index.py` | The budget. It reserves 4 cents before a search and writes the true cost after it, so that searches at the same time cannot pass the limit by much. |
| `babel/server.py` | `POST /archive` for members, `/api/v2/admin/deep-index`, `/api/v2/me/deep-index/taught`. |
| `babel/frontend/src/library/live-adapter.ts` | Joins the two lists into pages. |
| `babel/frontend/src/ui/SourceOrb.tsx`, `rail.css` | The glow. |
| `babel/frontend/src/ui/DeepGuide.tsx`, `babel/guide/` | The guide and its pictures. |

Babel keeps no search words of the Deep Index: only the member, the time, the cost, the number of results and the duration, for 90 days.

The direct page has the same icon. It has no members, so it has no budget and no guide.

## The pictures of the guide

They are real pictures of the search page and the account panel with a made-up library. There are four steps, each for a wide and a narrow screen, light and dark. Take them again if the source bar or the account panel changes. They must show made-up books and a made-up member only.
