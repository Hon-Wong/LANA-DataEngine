# Script sources: code.synth.notebook_ds

Copied unchanged on 2026-12-06; every hash below equals the hash of the cluster file (checked with `sha256sum` on
Leonardo the same day). Abbreviations: `W` = `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014`,
`CM` = `W/claude_mathcode_20261029`. All jobs ran on Leonardo `boost_usr_prod` nodes, CPU only.

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `nb_build.py` | `W/claude_data_breakthrough_20261128/code/notebook/nb_build.py` | `0249e321c540f99728c8b64c77ff06a77095d17f8fda8eba2fbedc20432395f6` | jobs 65426397 (smoke, `LIMIT=2`) and 65426471 (full, 11-28); the hash is also recorded as `script_sha256` in `notebook_ds/summary.json` |
| `nb_build.sbatch` | `W/claude_data_breakthrough_20261128/code/notebook/nb_build.sbatch` | `9609dee8745f9f05102d4b1a1e03676507b6cc771e499eea021feda932b5a656` | same jobs |
| `nb_features.py` | `W/claude_data_breakthrough_20261128/code/notebook/nb_features.py` | `b4fb7ab03f56f771f758f6b1e5bb664ee63648077f8a8026a2d7a7b29966bb6a` | imported by `nb_build.py`; recorded as `features_sha256` in `summary.json` |
| `nb_sample_stats.py` | `W/claude_data_breakthrough_20261128/code/notebook/nb_sample_stats.py` | `4fe2e747d31bd338a8aa4d264fcdcb3462c6d6c067fd53c2e5876ca5032e1dcd` | 11-28, before the build: base-rule reasons on a 12-row-group sample (host not recorded); cluster only |
| `nb_tier_stats.py` | `W/claude_data_breakthrough_20261128/code/notebook/nb_tier_stats.py` | `5b772b7486a4cf25d247d7484c5dab644f1c71a7c9aaa034064eb83e4b9aa08f` | 11-28, before the build: five strict-tier variants on the same sample (host not recorded); cluster only |
| `lc_common.py` | `CM/data_mix_code_anneal_20261114/scripts/lc_common.py` | `9f4f66916ee8b1f2a4834ea8e1d410497c0160c510c165d6d3cef07ade8e9f15` | imported by `nb_build.py` (`LC_DIR`); DS-1000 is appended to its benchmark list at run time |
| `claude_e0c_exclude.py` | `W/claude_data_breakthrough_20261128/code/claude_e0c_exclude.py` | `ed6fbaba7e473323ab277a2496bf51028ab2b7a7033475938ee8f5e953ceb29d` | job 65427156 (`MODE=nb`, 11-28) |
| `claude_e0c_excl.sbatch` | `W/claude_data_breakthrough_20261128/code/claude_e0c_excl.sbatch` | `d71bae0254948695f43b1ee231425b2ac07118116e2559351829cffb6e2eecce` | same job |

Local mirrors: `rl_code/claude_data_breakthrough_20261128/notebook/` (`nb_build.py`, `nb_build.sbatch`,
`nb_features.py`), `rl_code/claude_data_breakthrough_20261128/` (E0c files),
`rl_distill_notes/claude_lanacode_data_20261114/scripts/lc_common.py`.

Receipts (cluster, not copied): `W/claude_data_breakthrough_20261128/notebook_ds/{summary.json, manifest_code_notebook_ds.tsv,
sha256_code_notebook_ds.txt, work/bench.json, work/u*.json}`, log `W/claude_data_breakthrough_20261128/logs/claude_nb_ds-65426471.out`,
E0c receipt `CM/heldout_code_20261115/exclude/receipts/code_notebook_ds.json`. Notes: `rl_distill_notes/claude_data_breakthrough_20261128/PLAN.md`
(row 1c), ledger `rl_distill_notes/claude_codex_sync.md` (2026-11-28T15:06Z and 15:24Z entries).
