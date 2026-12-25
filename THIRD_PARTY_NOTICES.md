# Third-party notices

Swarmholler is a fork of [emberian/swarmholler](https://github.com/emberian/swarmholler), maintained in this repository as [itom123/swarmholler-AA](https://github.com/itom123/swarmholler-AA).

This file records the two upstream projects that this deployment directly builds on, their licence terms, and how their code is used. Machine-readable pins and the update procedure live in [upstreams.lock.json](upstreams.lock.json), [docs/UPSTREAMS.md](docs/UPSTREAMS.md) and [tools/check_upstreams.py](tools/check_upstreams.py).

## heartleo/zlib

- Upstream: <https://github.com/heartleo/zlib>
- Licence: MIT
- Copyright (c) 2026 heartleo
- Use here: **external CLI dependency, not vendored.** `zlib_live.py` invokes the installed `zlib` executable with non-interactive JSON commands for the Source Z live search and download lane. Integration contract: [docs/ZLIB_LIVE.md](docs/ZLIB_LIVE.md).
- Version shipped at this audit: `v0.0.18` (winget package `heartleo.zlib`), upgraded from `v0.0.17` on 2026-12-21. Upstream `main` was one unreleased commit ahead at audit time.
- Update rule: track the latest stable release, upgrade, rerun `test_zlib_live`, refresh `/api/admin/live/check`, and record the new pin. Run `python tools/check_upstreams.py` to see whether upstream has moved.

```text
MIT License

Copyright (c) 2026 heartleo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## bilalgursen/liquid-glass

- Upstream: <https://github.com/bilalgursen/liquid-glass>
- Licence: MIT
- Copyright (c) 2026 Bilal Abdullah Gürşen
- Use here: **vendored source, with local changes** (`docs/UPSTREAMS.md`). The glass controls in the live search page and in The Library of Babel come from this kit. Version `3.4.26`, pinned to upstream commit `eb79ea775ff7f099145a2731c4468dc756337fbf` (directory tree `f1b4abf107391be99d7f13779335d2ecc3b1b0ea`).
- Vendored copies (40 files each):
  - `live-ui/src/components/liquid-glass/` with licence at `live-ui/src/components/liquid-glass.LICENSE`
  - `babel/frontend/src/components/liquid-glass/` with licence at `babel/frontend/src/components/liquid-glass.LICENSE`
- `live-ui/src/app.css`, `babel/frontend/src/results.css` and the surrounding app shells are this project's own integration code layered on the kit.
- Update rule: re-vendor only from a reviewed upstream commit, replace both copies plus both licence files, rebuild both frontends, and update the pin. `python tools/check_upstreams.py` compares every vendored file against the pinned GitHub tree and reports upstream `main` drift.

```text
MIT License

Copyright (c) 2026 Bilal Abdullah Gürşen

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## mammothb/symspellpy (Python port of wolfgarbe/SymSpell)

- Upstream: <https://github.com/mammothb/symspellpy>, a port of <https://github.com/wolfgarbe/SymSpell> listed in SymSpell's own README
- Licence: MIT
- Use here: **installed package, not vendored and not modified** (`symspellpy==6.10.2` in `requirements.txt`). `spelling.py` builds a word-frequency dictionary from the catalogue indexes and calls symspellpy's `SymSpell`, `load_dictionary` and `lookup` (symmetric delete, edit distance 2, prefix length 7) for the "Did you mean" suggestions.

```text
MIT License

Copyright (c) 2025 mmb L (Python port https://github.com/mammothb/symspellpy)
Copyright (c) 2021 Wolf Garbe (Original C# implementation https://github.com/wolfgarbe/SymSpell)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## mammothb/editdistpy

- Upstream: <https://github.com/mammothb/editdistpy>
- Licence: MIT
- Use here: installed package (`editdistpy==0.5.0`), the optional fast edit-distance backend of symspellpy (`DistanceAlgorithm.DAMERAU_OSA_FAST`).

```text
MIT License

Copyright (c) 2024 mmb L

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## The Library of Babel favicon

The favicon adapts [Book](https://thenounproject.com/icon/book-2349051/) by scott desmond from [Noun Project](https://thenounproject.com/browse/icons/term/book/) under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The adaptation simplifies the shapes for small sizes and adds colour.
