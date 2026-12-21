# Toolchain measured on 2026-12-21

| Component | Version / location |
|---|---|
| Workstation Python (`.venv`) | Python 3.14.7 |
| Remote worker Python | Python 3.14.4 (reported by 2026-12-21 review) |
| `duckdb` | 2.0.1 |
| `isal` | 1.9.1 |
| `orjson` | 3.13.0 |
| aria2 | 1.37.0 |
| curl (Windows) | 8.22.0, Schannel, zlib 1.3.2 |
| Calibre `ebook-convert` | 7.6.0 |
| Node.js | v26.13.1 |
| npm | 11.20.0 |
| Git for Windows | 2.53.0.windows.2 |

The optional bundle importer uses a separate Python 3.12 environment with the libtorrent binding described in `GUIDE.md`. That environment is not required for serving or retrieval.

System Python upgrades on either host change runtime behaviour without a code change. Pin or record them before a deployment; this file is the reference point for 2026-12-21.
