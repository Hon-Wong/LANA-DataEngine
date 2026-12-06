# Script sources: code.synth.format_data

Abbreviations: `W` = `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014`,
`SC` = `/leonardo_scratch/large/userexternal/hwang004` (Leonardo, CINECA). All scripts were copied on 2026-12-06 from
`W/claude_fmtdata_20261127/code/`. The local mirror `rl_code/claude_fmtdata_20261127/` holds the same bytes for every file
except `verify2.sbatch` and `fleet_node_fmt.sh`, which exist only on the cluster (hashes compared on 2026-12-06). Cluster
hash lists: `SHA256SUMS.p1_20261127`, `SHA256SUMS.s4_20261127`. Data root: `SC/claude_fmtdata_20261127/`; submission
record `submissions.jsonl` there.

Dependencies on `../../codesyn_exercises/scripts/`: `fs_build.py`, `s4_render.py` and `gen_items.py` import
`decontam_render` from the codesyn code directory; `exec_runner_fmt.py` and `exec_runner_code.py` import `exec_runner`
(a byte-identical copy, sha256 `8727f740949e66e82f3bed530a28141fde8e9f97ab31b9e84f11f560b4ec210a`, sat in this directory);
`s4v_gen.sbatch` runs the codesyn `gen_client.py`.

| script | original path | sha256 (original) | where it ran |
|---|---|---|---|
| `fmt_build.py` | `W/claude_fmtdata_20261127/code/fmt_build.py` | `1d4fb9ca61f2430a98104931bd5a43e30f27cd97df9b768530f6ebf66f37723b` | Leonardo, no Slurm log (text only); receipt `SC/claude_fmtdata_20261127/p1/build.json` |
| `fix_chat_schema.py` | `W/claude_fmtdata_20261127/code/fix_chat_schema.py` | `3d9ce9ca4bdaf574f0f892536ff9e1f081ee71b3a12b728eea6522da85b12a37` | Leonardo, no Slurm log; rewrites `p1/cc_fmt_lang__le8k` |
| `exec_fmt.py` | `W/claude_fmtdata_20261127/code/exec_fmt.py` | `d6a7cfdde3bdf2e4e13d2bd70265d3399812161b541e089913406ac436c8560a` | job 65380610 (debug QOS, 4 nodes) |
| `exec_runner_fmt.py` | `W/claude_fmtdata_20261127/code/exec_runner_fmt.py` | `8be815b4cd343d17e7be9a14f34e9f3caac1c0300d94dd3f5e62b5403c67989e` | inside the BigCodeBench evaluation image, job 65380610 |
| `fmt_exec.sbatch` | `W/claude_fmtdata_20261127/code/fmt_exec.sbatch` | `1b71bbb56cb85b908157f79be4574dc2cbc6c7f307b192cad8ba1d6de09a5177` | job 65380610 |
| `render_ds.py` | `W/claude_fmtdata_20261127/code/render_ds.py` | `2a31e45d33a01f569c753b14a9724a4d578b85a7623346478ec7273fe4f1b278` | Leonardo, no Slurm log; writes `p1/code_fmt_ds` |
| `make_requests_s4.py` | `W/claude_fmtdata_20261127/code/make_requests_s4.py` | `57f3ba8d80d4f2295bd53f906f93589cdb777a235f08a342b20b68e1be29b64b` | jobs 65382069, 65382611 (1 node, CPU) -> `s4/requests_s4.jsonl` |
| `prompts_s4.py` | `W/claude_fmtdata_20261127/code/prompts_s4.py` | `24d0e96ef607de9d7238ceb88b05ea6ae0025c87df025d9c7ad13721d13a3dde` | imported by `make_requests_s4.py` |
| `s4v_gen.sbatch` | `W/claude_fmtdata_20261127/code/s4v_gen.sbatch` | `27b04fe4c810047e5f4a4e12e8bb1fe2b10363583a911a7435c11f17a7d86767` | job 65391703 (bprod, 66 nodes): S4 generation, Flash-Next verifier answers, S4 execution -> `s4/65391703/`, `gen/verify/65391703/` |
| `exec_s4.py` | `W/claude_fmtdata_20261127/code/exec_s4.py` | `61b9b95990f7a7c9050ee58b830ec53666f2f7a784cd810f8def68e59f926a49` | job 65391703, host side on every node |
| `exec_runner_s4.py` | `W/claude_fmtdata_20261127/code/exec_runner_s4.py` | `d0fd8128a053ceb346e9dc90683a02b42e0a60aa0ff6f65f478ebd62d4f229ac` | inside the BigCodeBench evaluation image, job 65391703 |
| `s4_render.py` | `W/claude_fmtdata_20261127/code/s4_render.py` | `ad36bfd36e1da077c914f1ffb94e3d72eaa1e833af1373fa43998a922e86cb91` | job 65404211 (final; receipt `v7/s4_render.json`). The first run 65404190 used an earlier version without the boilerplate exclusion; 65404141 failed on an input path |
| `fs_build.py` | `W/claude_fmtdata_20261127/code/fs_build.py` | `c3cb43dac5951002e0644b33cb2902884314e5c34c9ce9cdb0353bfe9f479939` | job 65384353 (1 node); receipt `fs/fs_build.json` |
| `exec_code.py` | `W/claude_fmtdata_20261127/code/exec_code.py` | `7673b7d05fdccb3831ef972f88f1cf63a8e18c2707d66d3b8c947150388350e9` | job 65384568 (debug QOS, 4 nodes) |
| `exec_runner_code.py` | `W/claude_fmtdata_20261127/code/exec_runner_code.py` | `a32197cbfaa619c87a14bf4d66a09d46dc636243a12d64e47ef855c02c142696` | inside the BigCodeBench evaluation image, job 65384568 |
| `fs_exec.sbatch` | `W/claude_fmtdata_20261127/code/fs_exec.sbatch` | `a6615fd1bd34d4673fa809c46b6a7a286bb1e526895f087ac9a2e41d42df4f15` | job 65384568 |
| `fs_render.py` | `W/claude_fmtdata_20261127/code/fs_render.py` | `ac9bdb216374497441069942977f67b70ebf8b9fdf3d54fec928c93f54572e6c` | job 65384568; receipt `fs/fs_render.json` |
| `fetch_mcq.py` | `W/claude_fmtdata_20261127/code/fetch_mcq.py` | `1bbb4fe6362de8a87975ecd9963fe0055c33c4c36e81da93241d93e8fde86101` | Leonardo, no Slurm log (downloads public train splits from Hugging Face) |
| `gen_items.py` | `W/claude_fmtdata_20261127/code/gen_items.py` | `a5c77fa78f07dc884e74f64632654a65d334ff9cb30f15c59677596c2f1989f9` | job 65386267 (1 node); receipt `gen/gen_items.json` |
| `minimax_bf16.py` | `W/claude_fmtdata_20261127/code/minimax_bf16.py` | `d53ba6589ab3d1a9fac7f7c5a2fb4fde2f825a8f99a492c02b7371791f3a49ba` | job 65393913 (4 nodes) -> `SC/models/MiniMax-M3.1-Flash-BF16` |
| `fleet_node_fmt.sh` | `W/claude_fmtdata_20261127/code/fleet_node_fmt.sh` | `911a51c4bd59b491cb0c718f5e2aff5805a5f96cbdb87ccae21593d4fd3244cb` | verifier serving inside job 65397751 (LAYOUT=multi for MiniMax) and the smoke jobs |
| `verify2.sbatch` | `W/claude_fmtdata_20261127/code/verify2.sbatch` | `72b58c4eb685949a981a6ca2362a821494463d9426735941b4cd93f81735e98c` | job 65397751 (bprod, 66 nodes: Qwen3.8-27B 21, MiniMax 45) -> `gen/verify/65397751/` |
| `gen_client_fmt.py` | `W/claude_fmtdata_20261127/code/gen_client_fmt.py` | `c2be7a43c81e8783ade332d98902c4b320e40adab9e0a608ae85c924da789b79` | client steps inside job 65397751 |
| `gen_score.py` | `W/claude_fmtdata_20261127/code/gen_score.py` | `7bda6da78e877797b62723a3b9e83dedb84f24e0d8bd74b440185e995ec7bc13` | job 65403645 (1 node); receipt `gen/score_all3/gen_score.json` |
| `gen_render.py` | `W/claude_fmtdata_20261127/code/gen_render.py` | `760d81e035c01b776fc075d606ee245bb9789d53ac7d855ceede42c15098d223` | job 65404141 (1 node); receipt `v7/gen_render.json` |

Relative paths in the last column are under `SC/claude_fmtdata_20261127/`. The BigCodeBench evaluation image is
`SC/claude_code8b_eval_20261107/bigcode/container/bigcodebench_evaluate_v024_amd64.sif`.

## Deviation from "copied unchanged"

`fmt_build.py`: one phrase of the module docstring that quoted a failure rate measured on our checkpoint's DS-1000
answers was replaced by `[rate redacted]`, following the repository rule against publishing our model evaluation numbers.
Code is unchanged. sha256 of the repository copy: `26721b378c20d074847c3e10580690fb8fbbd17b2a2f95a66a291f2153c82a7f`.

## Used but not copied

| file | why not copied |
|---|---|
| `exec_runner.py` | byte-identical to `codesyn_exercises/scripts/exec_runner.py` |
| `W/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh` | shared Flash-Next launcher used by `s4v_gen.sbatch` (teacher-serving line) |
| `verify.sbatch`, `allv.sbatch` | earlier verifier launchers; the kept data came from `verify2.sbatch` |
| `s4_gen.sbatch` | S4 generation job 65382826, cancelled before start and replaced by `s4v_gen.sbatch` |
| `s4_exectest.py` | hand-written S4 executor self-test (job 65381967) |
| `patch_fleet_multi.py`, `patch_fleet_stage.py`, `patch_verify_*.py` | one-off edits whose results are `fleet_node_fmt.sh` and `verify2.sbatch` |
| `minimax_bf16.sbatch` | wrapper for `minimax_bf16.py` |
| `mimo_bf16.py`, `mimo_attn_bf16.py`, `mimo_bf16_audio.py`, `mimo_bf16.sbatch` | MiMo-V2.6-Flash conversion; the verifier was dropped |
| `dl_verifiers.sh`, `dl_minimax.sh`, `dl_dsv41*.sh`, `dl_dsv41_1017_serial.sbatch` | model downloads (the DeepSeek downloads belong to other work) |
| `rl_code/claude_fmtdata_20261127/README.md` | original notes (summarized in README.md); the cluster directory has no README |

Other evidence: ledger `rl_distill_notes/claude_codex_sync.md` (entries 2026-11-27T20:26Z to 2026-11-30T05:27Z), memory
note `verifier-models-a100`, mix builders `rl_code/claude_lanacoder_20261119/make_stage2_v6b.py`, `make_stage2_v6c.py`,
`make_stage2_v7.py`, weights `W/claude_lanacoder_20261119/weights/stage2_v{6b,6c,7,10,11}_final.json`, logs
`SC/claude_fmtdata_20261127/logs/`.
