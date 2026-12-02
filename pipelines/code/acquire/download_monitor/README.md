# code/acquire/download_monitor

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** In use.

## Purpose

Progress, ETA and health of all code download lines; local dashboard.

## Inputs

done.jsonl / receipts of every line on the cluster.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/eta_state/` (dl_eta history); local `dashboard.html`.

## How to run

`check.sh` (every 30 min), `dl_eta.py`, `dashboard.py` (writes the local HTML only).

## Scripts

- `scripts/check.sh`
- `scripts/dashboard.py`
- `scripts/dl_eta.py`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
