# code/acquire/github_history

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Running. Raw mode since 2026-11-30 (~370k repos/h on phase A, ~200k/h on B, network-bound at ~1.3 GB/s). Phase A lists v5a_01..04 done; v5a_05 waits for the GraphQL resolver; B list v7b_001 in progress.

## Purpose

Full git history of GitHub repositories: default branch + up to 3,000 highest refs/pull/N/head, one tar per repository. Lists run in order: v6p, v234, v6a, v5a_01, v6b, v5a_02..13 (phase A, zero-star repos active since 2025-08), then B (list_v7b_001..032, history of small Stack v3 repos).

## Inputs

Repository lists `/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/list_*.jsonl` (from acquire/github_registry). GitHub token of account W-Hhan in `~/.config/claude_gh/token` (header only, never argv or logs).

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/bare/<key[:2]>/<key>.tar` (raw mode: `raw.pack` unindexed + `refs.json`; older: bare repo). Per-host records `full/run_<host>/done.jsonl`; O_EXCL claims in `full/claims/`.

## How to run

One `ghh_loop.sh LIST CONC` per login node (login01/02/05/07), chained by `queue_next.sh ghseqm ...`; `ghh_gapfill.sh` runs B lists while the next phase A list is not built yet; two `ghh_serial.sbatch` slots on `lrd_all_serial`. Live knobs: `full/run_<host>/{CONC,GAP,STOP,RESTART}`, `full/RAW` (raw smart-HTTP mode), `full/PARTS` (per-host hash share, `configs/PARTS.json`), `full/STOP`. `ghh_orphan_reaper.sh --loop` on each host.

## Scripts

- `scripts/b_chain.sh`
- `scripts/bigdisc.py`
- `scripts/gh_auth_pilot.py`
- `scripts/ghh_gapfill.sh`
- `scripts/ghh_loop.sh`
- `scripts/ghh_orphan_reaper.sh`
- `scripts/ghh_serial.sbatch`
- `scripts/ghhist.py`
- `scripts/head_export.py`
- `scripts/head_export.sbatch`
- `scripts/hx_lists.py`
- `scripts/queue_next.sh`
- `scripts/rawtest_compare.py`
- `scripts/ops/`: one-off switch / restart scripts kept for the record

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
