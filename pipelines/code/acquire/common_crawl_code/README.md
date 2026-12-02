# code/acquire/common_crawl_code

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Pilot done; plan A (host-targeted index pass over all crawls) and plan B (full processing of 2-3 recent crawls) not started.

## Purpose

Common Crawl pages that contain code (web_code category): columnar-index selection by host, WARC byte-range fetch.

## Inputs

Common Crawl columnar index (parquet, SURT-sorted) and WARC files.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127/{ccidx,warc,refetch}/`.

## How to run

`ccidx_select.py` (streamed, url_surtkey prefix match), `fetch_warcs.sh CRAWL N`, `opc_refetch.py`; host list from `build_hostlist.py`.

## Scripts

- `scripts/build_hostlist.py`
- `scripts/ccidx_probe.py`
- `scripts/ccidx_select.py`
- `scripts/codelike_stats.py`
- `scripts/domain_analysis.py`
- `scripts/fetch_warcs.sh`
- `scripts/opc_refetch.py`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
