# code/acquire/stackv3_full

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Done; how to filter the full set is still to be discussed with Han.

## Purpose

Index of the Stack v3 full copy (file and content tables) before the scratch copy was purged.

## Inputs

HuggingFaceCode Stack v3 full (scratch copy, purged ~11-29).

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_stackv3full_index_20261127/index/{files,contents}/` (71.9B file rows, 6.03B contents).

## How to run

`index.sbatch` -> `build_index.py`; `verify_index.py`.

## Scripts

- `scripts/build_index.py`
- `scripts/index.sbatch`
- `scripts/verify_index.py`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
