# Code data: inventory and runbook

Owner: code-data session f92a5d38 (Claude). First version 2026-12-02. Numbers are counts of what is on disk, not
deduplicated tokens; the deduplicated counts come from `pipelines/code/pretrain/dedup_code` (planned, M4).

Paths: `SC = /leonardo_scratch/large/userexternal/hwang004` (scratch, no quota, purges files untouched for 40 days),
`CM = /leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029`.

## 1. Raw data by category

| Category | Source | Path | Size / count | State |
|---|---|---|---|---|
| code_file | GitHub snapshots (codeload), tiers t1000..t10, c*, z100 | `SC/claude_codedl_20261031/ghf/raw/` | 4.45M repos fetched | done |
| code_file | Big repos (> 1 GB), shallow HEAD | `SC/claude_ghhist_20261115/bigshallow/bare/` | 9,980 repos | done |
| code_file | github-code-2025, gitee-code (HF) | `SC/claude_bulk2_20261116/mirror/hf/` | 882 GB + 575 GB | done |
| code_file | Stack v3 full index (files / contents) | `SC/claude_stackv3full_index_20261127/index/` | 71.9B / 6.03B rows | done (copy purged) |
| commit + pr | ghhist git history (raw packs / bare repos) | `SC/claude_ghhist_20261115/full/bare/` | > 18M repos; B queue 159M repos | running |
| commit + pr | ghhist phase 2 rows | `SC/claude_ghhist_20261115/full/proc/` | 255M commits (149M with code), 60M PRs | running |
| commit | Locus commit pool, CommitChronicle | `SC/claude_bulk_20261115/mirror/hf/` | 3.41 TB, 14 GB | done |
| commit | AIDev, ASSERT-KTH, AgentPack, COPPeR, MCMD, daVinci-Dev | `SC/claude_bulk2_20261116/mirror/{hf,ms,zenodo}/` | 1.0 TB | done |
| pr | the-stack-v2-pr, GitHub-Agentic-PR, SWE-rebench-V2-PRs | `SC/claude_bulk*/mirror/hf/` | 196 GB, 87 GB, 2.7 GB | done |
| pr + issue | GH Archive 2011-2026 + OpenDigger event tables | `SC/claude_gharchive_20261115/{run*,opendigger}/events/` | 2.31B events | done |
| pr + issue | Threads (latest state per repo/number) | `SC/claude_gharchive_20261115/{threads_all_v1,dedup_all_v1,dedup_od_v3}/` | 557.3M PR + 200.5M issue threads | built; filtering not done |
| (all) | SWH graph 2026-06-04, metadata only | `SC/claude_swh_20261115/x2026-06-04/` | 49.5 TB | done |
| web_code | Common Crawl code pages (pilot) | `SC/claude_webcode_20261127/` | pilot crawls | plan A/B pending |

Repository registry (all names, fetch lists, GraphQL resolution): `SC/claude_repo_registry_20261116/` (527M names).

## 2. Standardized datasets (planned ids)

`code.pretrain.github_code_file`, `code.pretrain.github_code_repo` (view, not counted again),
`code.pretrain.github_commit`, `code.pretrain.github_pr`, `code.pretrain.github_issue`,
`code.pretrain.github_markdown_docs`, `code.pretrain.web_code`. Layout `lana_data/std/<id>/vYYYYMMDD/`.

## 3. Rules

- Download everything, including held-out repos; E0c exclusion and 13-gram decontam happen in `decontam_code`.
- GPL code included; licences not used as a filter.
- Raw data is kept (`raw` immutable). Scratch purges after 40 days: anything that must survive goes to WORK or HF.
- Count code only after the global near-dup dedup; `code_repo` tokens are extra sampling, never added to the total.
- Training manifests are written by the pretraining-data session; this line delivers std datasets and statistics.

## 4. Runbook (where to look first)

| Question | Command / file |
|---|---|
| Progress and ETA of every line | `pipelines/code/acquire/download_monitor/scripts/check.sh` |
| Fetch rate, errors, 401s per host | `SC/claude_ghhist_20261115/full/run_<host>/done.jsonl` |
| Phase 2 progress / failures | `SC/claude_ghhist_20261115/full/proc/logs/proc_<job>_<node>.jsonl` |
| Stop one host / all hosts | touch `full/run_<host>/STOP` / `full/STOP` |
| Gap filler | `full/gapfill_<host>.log`; stop with `full/GAPFILL_STOP` |
| Daily log of actions | `rl_distill_notes/claude_codex_sync.md` (entries tagged `[codedata f92a5d38]`) |
</content>
</invoke>
<invoke name="Bash">
<parameter name="command">cd /Users/han/Desktop/SLF/LANA-DataEngine-code && git add -A && git -c user.email=lzq990011@gmail.com -c user.name=han commit -q -m "code: acquire/pretrain pipelines of the code data line, docs/code_data.md

Copies of the running cluster code (ghhist raw fetch + gap filler + partitions,
snapshots, SWH, HF/MS/Zenodo sets, GH Archive, repo registry + GraphQL resolver,
Stack v3 full index, Common Crawl code, phase-2 extraction, threads, web_code
classifier, download monitor), one README + LOG per pipeline, planned stages
(standardize_files, dedup_code, decontam_code, count_tokens), inventory doc.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" && git log --oneline -1 && git show --stat HEAD | tail -3