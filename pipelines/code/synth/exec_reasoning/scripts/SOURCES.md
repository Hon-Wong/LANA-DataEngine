# Script sources: code.synth.exec_reasoning

Copied unchanged on 2026-12-06; every hash below equals the hash of the cluster file (checked with `sha256sum` on
Leonardo the same day). Abbreviations: `W` = `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014`,
`CM` = `W/claude_mathcode_20261029`, `SC` = `/leonardo_scratch/large/userexternal/hwang004`. All jobs ran on Leonardo
`boost_usr_prod` nodes, CPU only.

## Exec builder (`src/` = `W/claude_data_breakthrough_20261128/exec_v2/src/`)

The 11-14 files are byte-identical in the v1 directory `CM/data_mix_code_anneal_20261114/exec/src/` and in the local
mirror `rl_distill_notes/claude_lanacode_exec_20261114/src/`.

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `src/lx_bench.py` | `.../exec_v2/src/lx_bench.py` | `eb9fc7540753ebe8e5ee018ef64a634236244889332afe9c2a7fbc6edbd65b36` | 11-14, built `CM/.../exec/work/bench_refs.json` (reused by v2) |
| `src/lx_build.py` | `.../exec_v2/src/lx_build.py` | `c31059747c7581f3b772f407ccf3814c2002f13a2a79a1ba3bc70b3b14813be3` | v1 64500841; v2 65415135 (8 nodes) |
| `src/lx_common.py` | `.../exec_v2/src/lx_common.py` | `ffee56196d9e6b1e27efbe78f077056eb8a096a0e28bbde6c23e0e07a5606cd0` | imported by build, pack, verify |
| `src/lx_sandbox.py` | `.../exec_v2/src/lx_sandbox.py` | `a594fdceaf6817965e71dfe22955d8823506ebb1b86b37a1fcce2ac9683e143b` | sandbox children of 64500841 / 65415135 / verify jobs |
| `src/lx_synth.py` | `.../exec_v2/src/lx_synth.py` | `27a9eea0abb7d009d8b05d633732f1b5757d5ab44b5bd4799f5cf98f5cf4f65d` | imported by build (procedural units) |
| `src/lx_stats.py` | `.../exec_v2/src/lx_stats.py` | `9b91357929c16cf84e8bea707da38cac8230810eac3a0b985eda79b7b1eee903` | v1 64500841; v2 65422755 |
| `src/lx_pack.py` | `.../exec_v2/src/lx_pack.py` | `cac3acb9ce6c40e999400a710a0972f09e7e6922e3b054253b294f68156026f8` | v1 64500841 |
| `src/lx_verify.py` | `.../exec_v2/src/lx_verify.py` | `00e15a6a7f86fe02796a8e85f4f84540897bebe8bfa61950638892f386dcb520` | v1 64500841 |
| `src/make_units.py` | `.../exec_v2/src/make_units.py` | `2e4865bc3632ed97108b3f2ca56f2beb7b8391c680d23fbecdce6da1fa65e76b` | 11-14, wrote v1 `work/full_units.tsv` (645 units) |
| `src/make_units_v2.py` | `.../exec_v2/src/make_units_v2.py` | `3cf0e85dfefe81a32625222208dffdc0557d2fe23710ba790e43b3cd2c107966` | 65415135 (first step), wrote `work/units_v2.tsv` (1,823 units); local mirror `rl_code/claude_data_breakthrough_20261128/exec_v2/` |
| `src/lx_pack_v2.py` | `.../exec_v2/src/lx_pack_v2.py` | `636acd62ec6399cec74c6da66e079ca3d348627bcb2f6f20827521d90a3c8c35` | v2 65422755; generated from `lx_pack.py` by `patch_lx_v2.py` |
| `src/lx_verify_v2.py` | `.../exec_v2/src/lx_verify_v2.py` | `4735d63bdfe4ad6ad1684b695e8c56acd5a72f722efbf236a443def8ea54129e` | v2 65422755; generated from `lx_verify.py` by `patch_lx_v2.py` |

## Launchers and patch

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `claude_lx_boost.sbatch` | `CM/data_mix_code_anneal_20261114/exec/src/claude_lx_boost.sbatch` | `0073857bf0721e9c06867102293feb733a7f9b14ff0f4cd2c9ca4eb2d983d206` | job 64500841 (11-14/15, 1 node, 32 CPUs, GPUs unused): v1 build, stats, pack, verify |
| `exec_v2_build.sbatch` | `W/claude_data_breakthrough_20261128/exec_v2/exec_v2_build.sbatch` | `ea7644b34965ded21ac17c87c574150db724a5fa2f7962475a007da63ad6a8e2` | job 65415135 (11-28, 8 nodes, qos_llm_prod) |
| `patch_lx_v2.py` | `W/claude_data_breakthrough_20261128/exec_v2/patch_lx_v2.py` | `6e16f4fd28b99142b62b688a35512a142b38d1d954da761c5eb587e805b2a3cd` | run once on 11-28 before 65422755 (host not recorded) |
| `exec_v2_post.sbatch` | `W/claude_data_breakthrough_20261128/exec_v2/exec_v2_post.sbatch` | `db0fcdd03016bac9a72ae2ef8850c7cb537f734c088412875f703e3688622d74` | job 65422755 (11-28, 1 node, normal QOS): stats, pack v2, verify v2 |

Not copied: `claude_lx_build.sbatch` / `claude_lx_post.sbatch` (serial-partition alternatives; the only submission,
64499371, was cancelled before it ran; see LOG.md).

## CodeI/O branch

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `codeio/codeio_build.sbatch` | `W/claude_data_breakthrough_20261128/ingest/codeio/codeio_build.sbatch` | `87274140acbe0af1efa7f2642dcee1de19610cc8fa23fb27a87301a46c64b260` | job 65452007 (11-28) |
| `codeio/lc_build_cio.py` | `W/claude_data_breakthrough_20261128/ingest/codeio/scripts/lc_build_cio.py` | `e93d68a58803d273b26a9777b6d5262985602e1819909a4495d308b97079fa26` | job 65452007; = the 11-14 `lc_build.py` (sha `6c134dff…`, not copied) plus a codeio source |
| `codeio/lc_common.py` | `W/claude_data_breakthrough_20261128/ingest/codeio/scripts/lc_common.py` | `9f4f66916ee8b1f2a4834ea8e1d410497c0160c510c165d6d3cef07ade8e9f15` | imported by `lc_build_cio.py`; identical to `CM/data_mix_code_anneal_20261114/scripts/lc_common.py` |
| `codeio/doc_ingest.py` | `W/claude_data_breakthrough_20261128/code/ingest/doc_ingest.py` | `88a03a6e76ed25385ded16e51727936e0cc859e4664fc19a70994b3072d4e87d` | imported by `ds_audit_codeio.py` for its DS-1000-aware benchmark scan; local mirror `rl_code/claude_data_breakthrough_20261128/ingest/` |
| `codeio/ds_audit_codeio.py` | `W/claude_data_breakthrough_20261128/code/ingest/ds_audit_codeio.py` | `7d0aea1fbf49ed9b6325e0ef41c66cbbce9691a6542115025cf6cf9d8fe3fbee` | job 65458522 (boost_qos_dbg; launcher `ds_audit_codeio.sbatch`, sha `deaf1879…`, not copied) |
| `codeio/ds_drop_codeio.py` | `W/claude_data_breakthrough_20261128/code/ingest/ds_drop_codeio.py` | `1721ea4d130efcb574b41534c23c55ea93e34b8f9aabb9cecff2c444b4e8f6b1` | job 65459417 (boost_qos_dbg; launcher `ds_drop_codeio.sbatch`, sha `58b7cabe…`, not copied) |

The CodeI/O download itself (`SC/claude_data_breakthrough_20261128/dl/ifm_codeio/`, sha256-verified by job 65452060)
belongs to `code.pretrain.public_reasoning_sets`.

## E0c exclusion

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `e0c/claude_e0c_exclude.py` | `W/claude_data_breakthrough_20261128/code/claude_e0c_exclude.py` | `ed6fbaba7e473323ab277a2496bf51028ab2b7a7033475938ee8f5e953ceb29d` | 65426177 (smoke), 65426448 (`MODE=full`, exec v2), 65459816 (`MODE=generic`, CodeI/O filtered); 65458524 (CodeI/O unfiltered) superseded |
| `e0c/claude_e0c_excl.sbatch` | `W/claude_data_breakthrough_20261128/code/claude_e0c_excl.sbatch` | `d71bae0254948695f43b1ee231425b2ac07118116e2559351829cffb6e2eecce` | same jobs |

Local mirror of both: `rl_code/claude_data_breakthrough_20261128/`. Receipts: `CM/heldout_code_20261115/exclude/receipts/`.

## Receipts and logs (cluster, not copied)

- v1: `CM/data_mix_code_anneal_20261114/exec/_receipts/{summary,build_stats,verify_sample}.json`, log `exec/logs/claude_lx_build-64500841.out`.
- v2: `W/claude_data_breakthrough_20261128/exec_v2/_receipts/{summary,build_stats,verify_sample}.json`, per-rank logs `exec_v2/logs/lx2_65415135_*.log`.
- CodeI/O: `W/claude_data_breakthrough_20261128/ingest/codeio/summaries/{sft_dedup_decon,tokens,finalize}.json`, `ingest/codeio_ds/summary.json`.
- Notes: `rl_distill_notes/claude_lanacode_exec_20261114/README.md`, `rl_distill_notes/claude_data_breakthrough_20261128/PLAN.md` (rows 1d, sections 5–6), ledger `rl_distill_notes/claude_codex_sync.md` (11-14 to 11-29 entries).
