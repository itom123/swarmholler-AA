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
- Use here: **vendored source, with local changes** (`docs/UPSTREAMS.md`). The glass controls in the live search page and in The Library of Babel come from this kit. Version `4.0.3`, pinned to upstream commit `38ed8b9b2792e80cc6878230f395318a9c1d4d61` (directory tree `0e25bc2dc9eabe7d45f521678cee5ca142fcf7ea`).
- Vendored copies (44 files each):
  - `live-ui/src/components/liquid-glass/` with licence at `live-ui/src/components/liquid-glass.LICENSE`
  - `babel/frontend/src/components/liquid-glass/` with licence at `babel/frontend/src/components/liquid-glass.LICENSE`
- Version 4 of the kit contains parts of [unzoid/liquid-glass](https://github.com/unzoid/liquid-glass) (MIT, Copyright (c) 2026 Glass HQ, 2026 unzoid, 2024-2026 ktiays). The full notice is in `glass-surface.tsx` and `glass-tab-bar-motion.ts` of each copy.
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

The favicon adapts [Book](https://thenounproject.com/icon/book-2349051/) by scott desmond from [Noun Project](https://thenounproject.com/browse/icons/term/book/) under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The adaptation simplifies the shapes for small sizes and adds colour. The files in `site-icons/` are pictures of the same adaptation.

## The reader in The Library of Babel

These files are not in this repository. The server downloads them when it starts for the first time.

| Component | Licence | Version |
|---|---|---|
| [proclus381/folio](https://github.com/proclus381/folio) | GPL-3.0 since commit `ea1160e36cd8` of 26 December 2026. Older versions have no licence text. See [docs/READER.md](docs/READER.md#licence-of-the-engine) | the commit in `babel/reader_engine.py` |
| In it: [three.js](https://github.com/mrdoob/three.js) | MIT | r170 |
| In it: [PDF.js](https://github.com/mozilla/pdf.js) | Apache-2.0 | 4.10.38 |
| In it: [pdf-lib](https://github.com/Hopding/pdf-lib) | MIT | as in the commit |
| In it: typefaces and word-division tables | SIL Open Font License, GUST Font License, Arphic Public License and others | listed in its `assets/type/LICENSES.txt` |

**Our own files that run together with Folio** are under GPL-3.0 too: `babel/reader/` and `babel/frontend/src/reader-glass/`, Copyright (C) 2026 itom123. The text of the licence is in [babel/reader/LICENSE](babel/reader/LICENSE).

## Translation and X-ray in The Library of Babel

### deusyu/translate-book

- Upstream: <https://github.com/deusyu/translate-book>, used through the fork <https://github.com/itom123/translate-book>
- Licence: MIT
- Copyright (c) 2025 Rainman
- Use here: the rules of its translation prompt are in `babel/translate_book/rules.md`, and the glossary of each book has its form. The exact commit is in `babel/translate_book/pin.json`, and the licence is in [babel/translate_book/LICENSE](babel/translate_book/LICENSE). No program code of the project is in this repository. [docs/TRANSLATION.md](docs/TRANSLATION.md#newer-versions-of-translate-book) tells how newer versions come.

### smartscripts-nl/dynamic-xray

- Upstream: <https://github.com/smartscripts-nl/dynamic-xray>, followed through the fork <https://github.com/itom123/dynamic-xray>
- Licence: GPL-3.0
- Copyright: the authors of Dynamic X-ray
- Use here: the idea of the [X-ray](docs/XRAY.md), and its rules for the forms of a name. They are written again for the browser in `babel/reader/names.js`, which is under GPL-3.0 like all of `babel/reader/`. No file of the plugin is in this repository. `babel/dynamic_xray/pin.json` has the commit and checksums of the functions that we compare.

### jeanxcrj/good-rag

- Upstream: <https://github.com/jeanxcrj/good-rag>, version 0.4.5, read through the fork <https://github.com/itom123/good-rag>
- Licence: MIT
- Use here: its lists of small words for 25 languages, and its rules for words that belong together, are in `babel/reader/lines.js`, together with our own. [docs/TRANSLATION.md](docs/TRANSLATION.md#what-we-took-from-good-rag) tells what we compared. No other part of the project is in this repository.

```text
Copyright (c) 2026 Jean Chen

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

### Typefaces

These files are not in this repository. The server downloads them from npm when it starts for the first time, and gives each one its licence. All of them are under the SIL Open Font License 1.1. The package of LXGW WenKai itself is under MIT.

| Typeface | Package | Version |
|---|---|---|
| Noto Serif SC | `@fontsource-variable/noto-serif-sc` | 6.0.1 |
| Noto Sans SC | `@fontsource-variable/noto-sans-sc` | 6.0.1 |
| Noto Serif TC | `@fontsource-variable/noto-serif-tc` | 6.0.1 |
| Noto Sans TC | `@fontsource-variable/noto-sans-tc` | 6.0.1 |
| Noto Serif JP | `@fontsource-variable/noto-serif-jp` | 6.0.1 |
| Noto Sans JP | `@fontsource-variable/noto-sans-jp` | 6.0.1 |
| Noto Serif KR | `@fontsource-variable/noto-serif-kr` | 6.0.1 |
| Noto Sans KR | `@fontsource-variable/noto-sans-kr` | 6.0.1 |
| LXGW WenKai | `lxgw-wenkai-webfont` | 1.7.0 |
| Klee One | `@fontsource/klee-one` | 6.0.1 |
| EB Garamond | `@fontsource-variable/eb-garamond` | 6.0.2 |
| Source Serif 4 | `@fontsource-variable/source-serif-4` | 6.0.3 |
| Libre Baskerville | `@fontsource-variable/libre-baskerville` | 6.0.2 |
| Tinos | `@fontsource/tinos` | 6.0.2 |
| Old Standard TT | `@fontsource/old-standard-tt` | 6.0.2 |
| Inter | `@fontsource-variable/inter` | 6.0.2 |
| Source Sans 3 | `@fontsource-variable/source-sans-3` | 6.0.2 |
| Jost | `@fontsource-variable/jost` | 6.0.1 |
| Courier Prime | `@fontsource/courier-prime` | 6.0.1 |

## Scan reading in The Library of Babel

These files are not in this repository. The worker downloads them when it reads its first scan.

| Component | Licence | Version |
|---|---|---|
| [baidu/Unlimited-OCR](https://github.com/baidu/Unlimited-OCR) | MIT | GGUF files from [sabafallah/Unlimited-OCR-GGUF](https://huggingface.co/sabafallah/Unlimited-OCR-GGUF), revision `af78953` |
| [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT | `b13710`, with the NVIDIA CUDA runtime libraries under the NVIDIA CUDA Toolkit EULA |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | BSD-3-Clause or Apache-2.0 | `5.16.0`, with PDFium |

## Books in other forms in The Library of Babel

These files are not in this repository. The worker downloads them when it reads its first DjVu file. Calibre is a program that the owner installs.

| Component | Licence | Version |
|---|---|---|
| [DjVuLibre](https://djvu.sourceforge.net/) | GPL-2.0-or-later | 3.5.30, from the packages of [MSYS2](https://packages.msys2.org/) |
| [libjpeg-turbo](https://github.com/libjpeg-turbo/libjpeg-turbo) | IJG, BSD-3-Clause and Zlib | 3.2.2 |
| libgcc, libstdc++ and winpthreads | GPL-3.0-or-later with the GCC Runtime Library Exception; MIT and BSD for winpthreads | 16.2.0 and 14.0.0 |
| [calibre](https://calibre-ebook.com/) | GPL-3.0 | the installed one |
