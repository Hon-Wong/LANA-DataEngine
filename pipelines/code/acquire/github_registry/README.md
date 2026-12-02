# code/acquire/github_registry

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Resolver running: list_v5a_05 3.5M/5M on 2026-12-02 15Z, ~1 list per 40 h.

## Purpose

Single table of GitHub repositories from all sources (527M names) and the fetch lists built from it; GraphQL resolver for phase A lists (existence, renames, forks, size).

## Inputs

Stack v3 metadata, GH Archive/OpenDigger actors, SWH origins, snapshot tiers, HF sets.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/{v1,v2}/`; phase A lists `.../claude_ghhist_20261115/full/list_v5a_NN.jsonl`, B lists `list_v7b_NNN.jsonl`.

## How to run

`repo_registry.py` (registry_v*.sbatch), `extend_lists.py` (extend_lists_*.sbatch), `gql_resolve_loop.sh` (4 GraphQL threads, ~125k names/h; THREADS file in the gql dir).

## Scripts

- `scripts/build_lowstar.sh`
- `scripts/build_tier.py`
- `scripts/extend_lists.py`
- `scripts/extend_lists.sbatch`
- `scripts/extend_lists_nos3.sbatch`
- `scripts/extend_lists_v3.sbatch`
- `scripts/extend_lists_v4.sbatch`
- `scripts/extend_lists_v5.sbatch`
- `scripts/extend_lists_v5a.sbatch`
- `scripts/extend_lists_v7b.sbatch`
- `scripts/gql_pilot.py`
- `scripts/gql_resolve.py`
- `scripts/gql_resolve_loop.sh`
- `scripts/gql_timing.py`
- `scripts/registry_v1.sbatch`
- `scripts/registry_v2.sbatch`
- `scripts/repo_registry.py`
- `scripts/resolve.py`
- `scripts/resolve_loop.sh`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
