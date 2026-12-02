# code/acquire/hf_code_sets

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** acquire  
**Status:** Done.

## Purpose

Ready-made code/commit/PR datasets from Hugging Face, ModelScope and Zenodo.

## Inputs

Dataset listings; `plan_extra.py` turns them into swhdl plans (keeps sha256/md5).

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_bulk_20261115/mirror/hf/...` (Locus commit pool 3.41 TB, the-stack-v2-pr 196 GB, GitHub-Agentic-PR 87 GB, CommitChronicle 14 GB) and `/leonardo_scratch/large/userexternal/hwang004/claude_bulk2_20261116/mirror/{hf,ms,zenodo}/` (AIDev, ASSERT-KTH, SWE-rebench-V2-PRs, github-code-2025, gitee-code, daVinci-Dev, AgentPack, MCMD, COPPeR; 2.49 TB).

## How to run

`plan_extra.py` -> `../swh_graph/scripts/run.sh ROOT hf|ms,zenodo CONC`.

## Scripts

- `scripts/plan_extra.py`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.
