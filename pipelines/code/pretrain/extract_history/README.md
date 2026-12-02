# code/pretrain/extract_history

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** Running. As of the last tally: 255M commits (149M with code), 60M PRs, 1.33 TB commit diffs + 0.38 TB PR diffs. ~0.2% of big repos fail with MemoryError; needs a streamed git-log parser.

## Purpose

Phase 2 of github_history: tar -> commit rows (git log -p of the default branch, up to 20,000 commits) and PR rows (merge-base diff + messages, up to 3,000 PRs); raw tars are index-packed first.

## Inputs

`/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/bare/` + `run_*/done.jsonl`.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/proc/<key[:2]>/<key>/{commits,prs}.parquet` + `done.json`; failures `failed.json` (MemoryError / timeout).

## How to run

`ghh_proc_relay.sh` keeps PROC_JOBS (6) one-node `ghh_process.sbatch` jobs (`ghhist.py process`); `ghh_process_big.sbatch` retries failed.json repos with 6 workers and 4x git timeouts.

## Scripts

- `scripts/ghh_proc_relay.sh`
- `scripts/ghh_process.sbatch`
- `scripts/ghh_process_big.sbatch`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
