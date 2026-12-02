# code/acquire/github_snapshots

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Done: t10 759,044/766,002; c* 2,647,373/2,682,991; z100 1,041,211/1,117,328 (the rest skipped as too big or gone).

## Purpose

Current file tree of GitHub repositories as codeload tarballs (no history), by star tier.

## Inputs

Tier lists under `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k/` (t1000 ... t10, c10/c5/c3/c2/c1, z100*).

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf/raw/<tier>/` (raw batches); later stages of the old pipeline in the same root: `shards/`, `sig/`, `xd/`, `kept_keys/`.

## How to run

`chain_ghf.sh` submits `claude_dl_ghf.sbatch` serial jobs round by round (`ghf_fetch.py TIER`); `ghf_login_loop.sh` / `chain_ghf2.sh` ran extra tiers on login nodes.

## Scripts

- `scripts/chain_ghf.sh`
- `scripts/chain_ghf2.sh`
- `scripts/claude_dl_ghf.sbatch`
- `scripts/gh_pilot.py`
- `scripts/ghf_fetch.py`
- `scripts/ghf_login_loop.sh`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
