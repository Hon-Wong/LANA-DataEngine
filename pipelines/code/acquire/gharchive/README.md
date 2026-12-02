# code/acquire/gharchive

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Done (2.31B events).

## Purpose

GitHub event tables (PR, review, review comment, issue, issue comment) from GH Archive 2011-2026 and OpenDigger 2026-09-06..11-12.

## Inputs

https://data.gharchive.org hourly dumps; OpenDigger mirror for the recent months.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/{run*,opendigger}/events/<YYYY>/<day>.<family>.parquet`.

## How to run

`gharchive.py driver/worker/hour/merge`; `gha_qloop.sh` / `gha_autopilot.sh` keep it going; `gha_repair.py` reruns broken days.

## Scripts

- `scripts/gha_autopilot.sh`
- `scripts/gha_gather_rev.sbatch`
- `scripts/gha_qloop.sh`
- `scripts/gha_repair.py`
- `scripts/gha_repair.sbatch`
- `scripts/gharchive.py`
- `scripts/run_old_threads.sh`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
