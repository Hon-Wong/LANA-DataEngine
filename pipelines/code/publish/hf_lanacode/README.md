# LANA-Code / LANA-Code-2 Hugging Face publication

Publishes the code data LANA crawled itself on the Hugging Face organisations
[LANA-Code](https://huggingface.co/LANA-Code) and [LANA-Code-2](https://huggingface.co/LANA-Code-2), as public datasets
with manual gated access that the dataset viewer can preview. Third-party datasets and the Software Heritage graph are
not mirrored.

## Datasets (2026-12-06)

| repository | content | rows | size |
|---|---|---:|---:|
| LANA-Code/github-repo-registry | one row per GitHub repository name: presence in every source, ids, captured commit, crawl status | 527,078,235 | 28 GB |
| LANA-Code/github-pr-threads | PR threads from GH Archive 2011-2026 + OpenDigger, full conversation, pseudonymised authors | 556,105,295 | 432 GB |
| LANA-Code/github-issue-threads | issue threads, same source | 198,154,862 | 143 GB |
| LANA-Code/github-git-crawl-log | every git-history clone attempt: HEAD, time, PR refs, archive size or error | 54,384,999 | 6 GB |
| LANA-Code/github-code-snapshots | default-branch HEAD files with git blob id / SWHID | 1,454,921,798 | 1.4 TB |
| LANA-Code/github-commits | non-merge commits with message and code diff | 2,092,425,211 | 2.7 TB |
| LANA-Code/github-pr-diffs | PR heads with commit messages and code diff | 228,755,028 | 162 GB |
| LANA-Code/github-git-raw-s100-2 | raw bare repositories, >= 100 stars, key 2* | 29,870 repos | 1.66 TB |
| LANA-Code-2/github-git-raw-s100-{0,1,8,9} | raw bare repositories, >= 100 stars | ~120k repos | ~6.6 TB |

Each free organisation holds about 6.6–6.9 TB of public storage (Hugging Face answered `403 You have exceeded your
public storage space`); the remaining raw archives (~1.2 PB in total) are not online.

## Rules

- Every repository is created public and `gated=manual` is set and verified before any file is uploaded
  (`hf_publish.py`); after upload every local file size is checked on the hub and an anonymous download must be refused.
- Per-row provenance: `source_ref` (`github://owner/name/...`), capture time, content pins (`blob_sha1_git`/`swhid`,
  `head`, `sha256` of each raw archive), `in_e0c_reserved` (held-out evaluation repositories, flag only).
- Credential patterns are scanned and flagged (`secret_hits`, `secret_types`); rows are published unchanged (Han,
  2026-12-06). Raw archives are published unmodified and unscanned.
- Cards hold the column dictionary, provenance, statistics and charts; README files are public even when a dataset is
  gated, so no internal paths or credentials go into them.

## How it runs

- Exports: `export_registry.py`, `export_threads.py`, `export_snapshots.py`, `export_phase2.py`, `crawl_log.py`
  (debug-QOS task farms via `farm.py` and `*_dbg.sbatch`, or one process per unit on login nodes).
- Raw archives: `pack_raw.py` (star band and key prefix, ~8 GB tar shards with an offset/size/sha256 index), driven by
  `run_raw.sh` (pack only).
- Uploads: `upload_driver.sh` around `hf_publish.py`. TB-scale uploads run in `raw_uploader.sbatch` on serial nodes
  (no 600 CPU-second limit, ~750 MB/s); `HF_XET_CACHE` points to scratch.

Scripts and their sha256 are listed in `scripts/SOURCES.md`; incidents are in `LOG.md`.
