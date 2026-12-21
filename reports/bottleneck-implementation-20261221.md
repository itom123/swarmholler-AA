# Bottleneck-breaking scheme — implementation and verification (2026-12-21)

Sources: `E:\Documents E\tomisresearching\06 Meta\Swarmholler_Architecture_Review_2026-12-21.md` and `Swarmholler_File_Mapping_Coverage_and_Bottleneck_2026-12-21.md`. Architecture-review work packages were already implemented and deployed in earlier commits; this record covers the seven file-mapping bottleneck actions.

## Delivered

| Review advice | Implementation | Evidence |
|---|---|---|
| 1. Byte-range transport on worker with piece priorities | `sg_worker.py` mode `range`, `sg_tunnel.fetch_torrent_range`, `retrieval.transfer_range`; remote `python3-libtorrent 2.0.12-1` installed, worker deployed SHA-256 `d47a508251754ce5c336ef8c05790848228422633c8495455884546f5907c78c` | Loopback range integration test passes; live Sci-Hub and Z-Library exact-byte fetches below |
| 2. Sci-Hub ZIP central directory / member partial fetch + cache | `ziprange.py` parses ZIP EOCD/central directory/local headers, caches directories in `zip_cache.db`, fetches only chosen member, checks CRC/MD5; `scimag_fetch.py` tries byte-offset direct then ZIP partial then existing whole-archive fallback | `test_ziprange.py` 3 pass; `test_scimag_range.py` 2 pass; existing whole-archive tests still pass |
| 3. Fetch/verify byte-offset records and serve by range | Downloaded 4,524,459,578-byte `aa-index/byteoffsets.jsonl.zst`; measured layout; built `byteoffset_map.db` with 95,429,204 unique MD5 rows from 96,213,967 records, 0 unmatched; `byteoffset_index.locate`, `byteoffset_fetch.fetch_file`, routing through `releases.native_releases` and `retrieval.download` | `PRAGMA quick_check` ok; live exact-file fetches below; 4,821,629 IA and 3,815,566 Z-Library rows plus 86,792,009 Sci-Hub rows |
| 4. AACID reverse index from cached descriptors | `bencode_stream.py`, `aacid_index.py`, `aacid_map.db`; native release selection and `retrieval.select` use indexed torrent/index/size without re-listing a 30k-file torrent | 769 descriptors, 16,704,305 AACID names, 13,800,906 on seeded releases; real native catalog lookup resolved `aacid__...` through the index |
| 5. Seeder state + ranking | `release_stats` in `archive_map.db`, `archive_map.sync_stats`, seeder join/order in MD5 lookup, seeder-aware candidate choice in `federation.sources`, seeder counts in AACID/byteoffset hits, live UI seeds chip | 25,505 releases: 17,662 seeded, 7,843 unseeded, 6,856 parked post-snapshot zero-seeder; real candidates show seeders 22 and 6 |
| 6. Stop r_collection Wayback recovery; bounded peer metadata for other missing descriptors | Default `tools/recover_manifests.py` refuses r_collection and parked releases even with a hashes file; `--allow-r-collection` only for explicit audit. Killed old/stray r_collection passes. Added remote `metadata` mode and `tools/peer_metadata.py` | One probe + batch recovered 6 descriptors (upload, zlib, libgen_rs_non_fic), 2 timed out; manifests 22,476/25,505; no default recovery pass running |
| 7. Park post-February collections until seeded again | `release_policy.py`; exclusions in AACID build, mirror queue, default recovery and federation sources; stats retained so a future scrape with seeders > 0 automatically unparks | 6,856 parked zero-seeder post-snapshot releases; missing descriptors now 3,029, of which 2,941 are r_collection |

## Byte-offset metadata layout correction

The source file is seekable zstd JSONL with records of the form:

```json
{"aacid":"aacid__torrents_byteoffsets_records__20250712T225427Z__NNE3xmMZELDEMttyABPgGm","metadata":{"md5":"93b76bc6875ce7957eeec1247e7b83b9","torrent_filename":"sm_00000000-00099999.torrent","byte_start":99}}
```

`byte_start` is an offset in the torrent's concatenated payload. It is not only for the 112 tar files: it covers Sci-Hub ZIP members (multi-file torrents) as well as single-file Internet Archive and Z-Library tar members. There is no `byte_length`; length is verified from catalog hints, PDF `/L`, package signatures, `%%EOF`/padding, and neighbor record starts, with MD5 as final authority. Example: the first Sci-Hub PDF declares `/L 268853` and its actual MD5 matches at 268,853 bytes even though the catalog hint is 1,268,853. Tar-padded ZIP/EPUB members are accepted without requiring a PDF prefix.

## Live exact-byte evidence

- Sci-Hub `scimag_id 1`, MD5 `93b76bc6875ce7957eeec1247e7b83b9`: `byteoffset_fetch.fetch_file` via restricted `swarmholler-worker` returned **268,853 bytes**, MD5 matched, `%PDF-1.2`, in ~18 s. Source ZIP is 489,137,878 bytes; requested output was ~1,820x smaller. Underlying libtorrent piece granularity is 16 MiB, so network bytes are piece-rounded rather than the whole 466 MiB ZIP.
- Z-Library tar member `acb17f089101a003e91038493b82f6b0`: returned **3,548,588 bytes**, MD5 matched, `PK\x03\x04` ZIP/EPUB header, in 69.6 s. This exercised the generic tar-padded path after the model was corrected to accept non-PDF files.
- Direct range test through the deployed worker also verified the restricted non-root forced-command account; no root login was needed for data transfer.

## Runtime state

- Worker deployed `d47a50825175...`; local/remote check matches; `.prev` retained.
- UI built/deployed hash `d22cf250f5612341afa110699e813e8274f8768578dcf0bbbe1533c1df7826e0` (1,099,608 bytes); served page hash matches; backup in `live-ui/releases/index.20261221T113649.514031Z.html`; title `The Library of Babel` and seeder-chip code present.
- Service task `Swarmholler Library (loopback 8743)` restarted on new code; `/api/health` ok remote; `/api/jobs` without client 400 and with client 200; `/status` warmed 0.025–0.032 s; live `/api/info` has no host/IP details.
- `byteoffset_map.db` 9.27 GiB including offset index; `aacid_map.db` 2.88 GiB; `archive_map.db` 0.54 GiB. Data files are gitignored.
- Tests: **172 run, 171 passed, 1 skipped** (optional libtorrent on local Python; remote has libtorrent and loopback range test ran through bundle Python), 0 failed across 32 test files.
- Final commits: `d2a8cfc`, `fe84ea8` on `review-implementation-20261221`; tag `reviewed-20261221` moved to final commit and pushed with branch.
- External r_collection recovery supervisor/work files created outside this implementation remain untracked workspace artifacts; the active supervisor and worker were stopped. The repository product files are committed.
