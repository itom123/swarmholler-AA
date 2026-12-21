# File-mapping bottlenecks: implementation and measured state

This implements the advice in the 21 December 2026 file-mapping review against the live Swarmholler data. Existing whole-file and whole-archive retrieval remains as fallback.

## 1. Byte-range transport on the worker

`sg_worker.py` gains protocol mode `range`: one JSON request carries a cached descriptor, 1-based file index, relative offset and length. The worker uses libtorrent with all file priorities zero except the selected file and priority 7 only on pieces intersecting the range. It streams progress from completed pieces, writes only the requested slice to the private output file, and reports the usual typed errors. `sg_tunnel.fetch_torrent_range` and `retrieval.transfer_range` expose it locally.

- Remote binding: `python3-libtorrent 2.0.12-1` installed on SG-01; worker SHA-256 matches local after deploy.
- Loopback integration test: `test_retrieval.Retrieval.test_loopback_ranged_piece_fetch_through_worker`.
- Live test through restricted `swarmholler-worker`: Sci-Hub record `scimag_id 1`, MD5 `93b76bc6875ce7957eeec1247e7b83b9`, fetched as 268,853 bytes with matching MD5 from the 466 MiB ZIP torrent. Container byte cost is replaced by piece-granular cost (16 MiB pieces for Sci-Hub) and exact selected bytes on output.
- Upload is capped at 1 MiB/s by default (`SWARMHOLLER_LT_UPLOAD` overrides).

## 2. Sci-Hub ZIP partial path

`scimag_fetch.download` now tries, in order:

1. **Byte-offset direct member**: when the PDF MD5 is in `byteoffset_map.db`, fetch only the containing piece range and verify the file MD5.
2. **Central-directory partial path**: `ziprange.py` fetches the ZIP tail, parses EOCD and central directory (cached in `zip_cache.db` keyed by btih/index/zip size), selects a member by DOI-style name then catalog size, fetches its compressed bytes only, decompresses stored/deflate, checks CRC and MD5. Local header/extra field lengths are read from the range; oversized extra fields trigger a second exact data range.
3. **Existing whole-archive path**: unchanged fallback if range services or member selection fail.

Tests: `test_ziprange.py` (directory parsing/cache/CRC), `test_scimag_range.py` (direct byte-offset fast path and central-directory path both avoid `retrieval.transfer`), plus existing whole-archive tests.

## 3. Byte-offset metadata: verified layout and index

Source descriptor: `annas_archive_meta__aacid__torrents_byteoffsets_records__20250712T225427Z--20250712T225427Z.jsonl.seekable.zst`, 4,524,459,578 bytes, torrent `c8d8a82d0770a5c284b392c2e0d479f6e1fb0865`. Downloaded through the one-shot worker and stored at `aa-index/byteoffsets.jsonl.zst`.

The review said the layout was unverified. Measured layout is JSONL:

```json
{"aacid":"aacid__torrents_byteoffsets_records__20250712T225427Z__NNE3xmMZELDEMttyABPgGm","metadata":{"md5":"93b76bc6875ce7957eeec1247e7b83b9","torrent_filename":"sm_00000000-00099999.torrent","byte_start":99}}
```

- `metadata.byte_start` is an offset in the torrent's concatenated file data. For a single-file tar it is the offset in that tar file. For a multi-file Sci-Hub torrent, `byteoffset_index.locate` finds the containing file by cumulative manifest sizes and converts it to a 1-based file index plus a relative offset inside that ZIP.
- The source has **96,213,967 records**; deduplication by MD5 leaves **95,429,204 unique MD5 rows**, 0 unmatched torrent names. It is not Sci-Hub-only: SQL grouping over the finished index gives Sci-Hub 86,792,009 rows, Internet Archive 4,821,629 rows, Z-Library 3,815,566 rows across 987 distinct torrents.
- There is no `byte_length` field. Length is obtained from catalog `filesize` as a hint/window and from the fetched bytes: declared PDF `/L`, ZIP/tar boundary signatures, `%%EOF`, zero-padding trim, and next-record start distance. Candidates are accepted only when the MD5 of the exact prefix equals the catalog MD5. Example: for Sci-Hub record 1 the native catalog `filesize` is 1,268,853 but the PDF's actual `/L` and verified MD5 prefix are 268,853 bytes; a fixed catalog length would have failed. For tar-padded EPUBs the catalog hint or trimmed length is accepted by MD5; no `%PDF-` prefix is required for generic file downloads.
- Production database: `byteoffset_map.db`, 9.27 GiB including primary key and `(btih, byte_start)` index, `PRAGMA quick_check` = `ok`.

`byteoffset_fetch.fetch_file` resolves, fetches one neighbor-sized window through the ranged worker, truncates at the MD5-verified length, and atomically publishes. `releases.native_releases` checks this exact MD5 offset before container-only paths, so mapped Sci-Hub, IA and Z-Library records become exact-file download candidates. `retrieval.download` handles them with the ranged fetch branch and still verifies size and MD5 before publish.

Live evidence: Sci-Hub record 1 through `byteoffset_fetch.fetch_file` returned 268,853 bytes, catalog MD5 `93b76bc6875ce7957eeec1247e7b83b9` matched, header `%PDF-1.2`, in 18.3 s. A tar-member EPUB from Z-Library (`acb17f089101a003e91038493b82f6b0`) returned 3,548,588 bytes with matching MD5 and `PK\x03\x04` header in 69.6 s, exercising the generic tar-padded length path.

## 4. AACID reverse index

`aacid_index.py` reads cached, verified descriptors with a streaming bencode parser (`bencode_stream.py`) and stores basename-to-(torrent,index,size) rows in `aacid_map.db`. Only AACID-named files in pre-snapshot, non-parked upload/HathiTrust data collections are indexed; post-February parked collections are excluded.

- Current state after the peer-metadata pass: **769 descriptors, 16,704,305 AACID names, 13,800,906 on seeded releases**.
- `releases.native_releases` consults `aacid_index.lookup(file_level1)` before legacy manifest regex selection. `retrieval.select` trusts the indexed `(index,size)` for `archive_index` hits, avoiding a fresh 30,000-line listing for each download. MD5 and final file hash verification are unchanged.
- `mirror_manifests` refreshes the AACID index after new manifests are verified.

## 5. Seeder state and ranking

`archive_map.sync_stats` loads the already-scraped inventory fields into `release_stats` (25,505 releases at last run): seeders, leechers, completed, embargo, obsolete, partially broken, added date and scrape timestamp. `archive_map.lookup` joins it and orders exact MD5 candidates by seeders descending. `federation.sources` drops parked releases, attaches seeder counts, and chooses the candidate with the most seeders (original matching source breaks ties). Native byte-offset and AACID hits carry seeders too. The live UI shows a `N seeds` chip when a mapped release carries a count.

Current counts: 17,662 releases with seeders > 0; 7,843 with zero; 6,856 post-snapshot zero-seeder releases parked.

To refresh after a new inventory scrape, replace/point at the new `torrents.json` and run `python archive_map.py stats`; mirror passes call the same sync automatically. The supplied inventory is the 9 December scrape (`stats_scraped_at` retained per row).

## 6. Recovery policy

- Obsolete and newly spawned `tools/recover_manifests.py` passes refuse `r_collection` and parked post-snapshot unseeded releases, including when a hashes file is supplied. The explicit audit override is `--allow-r-collection`.
- `mirror_manifests.queue` skips parked releases; a mirror pass no longer spends time on the 3,019 post-snapshot zero-seeder missing descriptors.
- `tools/peer_metadata.py` performs a one-pass descriptor-only DHT/peer exchange through the remote worker (`mode: metadata` in `sg_worker.py` / `sg_tunnel.fetch_metadata`), verifies the torrent fingerprint, publishes into `manifests/`, updates archive index, stats and AACID index. The bounded pass recovered 6 descriptors (1 probe + 5 in the batch) and recorded 2 timeouts; recovered descriptors include zlib and libgen_rs non-fiction. It does not touch existing cached descriptors.

## 7. Parked post-snapshot collections

`release_policy.py` defines snapshot date `2026-02-08`. A release added after that date with zero scraped seeders is parked: excluded from AACID indexing, mirror queue, Wayback recovery, and federation search candidate sources. It remains in inventory and stats; when a refreshed scrape reports seeders > 0 it becomes eligible without code changes.

## Verification commands

```powershell
python tools\mapping_report.py
python aacid_index.py status
python aacid_index.py lookup aacid__upload_files_aaaaarg__20240510T042523Z__226f99uD83Aa6VRANc7UDu
python byteoffset_index.py status
python byteoffset_index.py lookup 93b76bc6875ce7957eeec1247e7b83b9
python archive_map.py stats
python tools\deploy_worker.py --check --host sg-01
```
