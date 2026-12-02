# code/acquire/swh_graph

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Done (all groups).

## Purpose

Software Heritage graph export 2026-06-04 (metadata only: origins, revisions, directories, contents table; no file text).

## Inputs

SWH public S3 export (range requests), plan from `swhdl.py plan`.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/x2026-06-04/` (49.52 TB, 1,795 objects) and the derived contents table `x2026-06-04-derived/` (457 GB).

## How to run

`run.sh ROOT GROUPS CONC [PART]` loops `swhdl.py driver` (1 GiB ranges, resume via .part.ranges, receipt per file). `verify_dl.py` checks size and ORC readability; `swh_coverage.py` measures how many GitHub repos SWH covers.

## Scripts

- `scripts/run.sh`
- `scripts/swh_coverage.py`
- `scripts/swhcov.sbatch`
- `scripts/swhdl.py`
- `scripts/verify_dl.py`
- `scripts/verify_dl.sbatch`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
