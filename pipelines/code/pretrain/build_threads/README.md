# code/pretrain/build_threads

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** Threads built; bot/template filtering and lana-doc-v1 output not done.

## Purpose

PR and issue discussion threads from the event tables: latest state per (repo, number), bodies and comments joined, deduplicated across GH Archive and OpenDigger.

## Inputs

`/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/{run*,opendigger}/events/`.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/threads_all_v1/`, `dedup_all_v1/`, `dedup_od_v3/` (757.8M threads: 557.3M PR, 200.5M issue).

## How to run

`gha_threads.sbatch` (scatter -> gather), `gha_dedup.sbatch` (refs -> threads -> join).

## Scripts

- `scripts/gha_dedup.py`
- `scripts/gha_dedup.sbatch`
- `scripts/gha_threads.py`
- `scripts/gha_threads.sbatch`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
