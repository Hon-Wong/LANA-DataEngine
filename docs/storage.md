# Storage

Existing data is registered where it is; it is not moved into a new layout.

| Abbreviation | Location | Notes |
|---|---|---|
| `SC` | Leonardo scratch `/leonardo_scratch/large/userexternal/hwang004` | no quota; **files untouched for 40 days are purged** |
| `W` | Leonardo WORK `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014` | project quota, nearly full; survives purges |
| `CM` | `W/claude_mathcode_20261029` | pretraining-data workspace: frozen groups, manifests, held-out sets, data catalog |
| `SL` | `/leonardo_work/EUHPC_E07_125/han/workspace/Megatron-LM/simplex_lta` | RL / long-text working dirs |
| HF | Hugging Face organisations `LANA-research`, `LANA-Code`, `LANA-Code-2`, `LANA-CyberSecurity` | published datasets; card states provenance and filters |

Rules:
- Anything that must survive goes to WORK or Hugging Face; scratch is for working copies and raw downloads that
  can be re-fetched.
- Standardized datasets: `train/*.parquet` (zstd), `dataset_info.json`, `validation.json`,
  `checksums/rows.sha256`, `post_validation.json`, and `.complete` written last.
- Dataset id `<domain>.<stage>.<source>[_<variant>]`, version `vYYYYMMDD`; trainer group names are recorded next to
  the dataset id in the pipeline README.
