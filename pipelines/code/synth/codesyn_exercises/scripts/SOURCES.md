# Script sources: code.synth.codesyn_exercises

Abbreviations: `W` = `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014`,
`SC` = `/leonardo_scratch/large/userexternal/hwang004` (Leonardo, CINECA). All scripts were copied on 2026-12-06 from
`W/claude_codesyn_20261123/code/`; the local mirror `rl_code/claude_codesyn_20261123/` holds the same bytes (hashes
compared on 2026-12-06), except `strip_s3_harness.py`, which exists only on the cluster. Cluster hash lists:
`SHA256SUMS.pilot_20261123`, `SHA256SUMS.20261124`, `SHA256SUMS.20261125`, `SHA256SUMS.20261125b` in the same directory.

| script | original path | sha256 (original) | where it ran |
|---|---|---|---|
| `seeds_s1.py` | `W/claude_codesyn_20261123/code/seeds_s1.py` | `1ae88198b6f3164851d5daf92397df5269d28d3ce5f8a4aa08fc511123b04714` | compute node, job 65180367 (1 node, CPU) -> `SC/claude_codesyn_20261123/seeds/s1_seeds_v1.jsonl` |
| `prompts.py` | `W/claude_codesyn_20261123/code/prompts.py` | `4b6d0af0f6bd953b046542efbf73904c0f6f129bb22fb302c7f780cb46da8d98` | imported by the request builders |
| `make_requests.py` | `W/claude_codesyn_20261123/code/make_requests.py` | `e012b3a4a5d8a80a5857e8ace6b37ccac5636689dfdc37615efdbd8f6589270c` | production requests job 65253309 (1 node, CPU) -> `SC/claude_codesyn_20261123/prod_req_v1/`; pilot requests in `SC/.../pilot/` |
| `make_requests_s3.py` | `W/claude_codesyn_20261123/code/make_requests_s3.py` | `0d8af6e7e3610605d530bb8fec3a0fd3a16601670afd705cbfd4bff2c6dec250` | job 65253309, as above |
| `gen_client.py` | `W/claude_codesyn_20261123/code/gen_client.py` | `45e7de5b597cca7a3930e219e6201a9a6db0f593caafba5d609e681de434f827` | client steps inside pilot jobs 65194202 / 65209737 and production job 65262511 (also reused by `format_data`, job 65391703) |
| `pilot.sbatch` | `W/claude_codesyn_20261123/code/pilot.sbatch` | `b809e5c2f41d763cb16149dbb0d65a52e8d8f2844469e8991bac7c463c5fdf6f` | jobs 65194202, 65209737 (8 nodes) |
| `exec_rerun.sbatch` | `W/claude_codesyn_20261123/code/exec_rerun.sbatch` | `e52412fddf9cfadbb72d2cdbe8739dee35237c5520cf3b7ee0bae6d54872f65d` | job 65253256 (4 nodes), pilot re-execution |
| `production.sbatch` | `W/claude_codesyn_20261123/code/production.sbatch` | `29c3aee0e4010ea427dc4cff00bef4f4f337f6050f4dff67d64df94a6d7beeec` | job 65262511 (bprod, 66 nodes) -> `SC/claude_codesyn_20261123/prod/65262511/` |
| `dedupe_union.py` | `W/claude_codesyn_20261123/code/dedupe_union.py` | `9cd644477ec84d9a8c7a8ca26ebe9796a181c578486338ca7742c619678aa335` | job 65332438 (bprod, 66 nodes) |
| `exec_prod2.sbatch` | `W/claude_codesyn_20261123/code/exec_prod2.sbatch` | `211a28fa49cc1261efa3521259808448fe80028218f7748017fe9b1bbacb8a01` | job 65332438 -> `SC/claude_codesyn_20261123/prod/exec_20261127/`, `.../prod/render_20261127/` |
| `exec_s1.py` | `W/claude_codesyn_20261123/code/exec_s1.py` | `448590766020dc067c61e2f7c384f2809053dc8a2fe1a695aa41797ed3b70b79` | job 65332438, host side on every node |
| `exec_runner.py` | `W/claude_codesyn_20261123/code/exec_runner.py` | `8727f740949e66e82f3bed530a28141fde8e9f97ab31b9e84f11f560b4ec210a` | inside `SC/claude_code8b_eval_20261107/bigcode/container/bigcodebench_evaluate_v024_amd64.sif`, no network |
| `exec_s3.py` | `W/claude_codesyn_20261123/code/exec_s3.py` | `53b8edacc33456f376929dce283f704c73615709aad05a0c55be9ea4c124f716` | job 65332438, host side on every node |
| `exec_runner_ml.py` | `W/claude_codesyn_20261123/code/exec_runner_ml.py` | `1af12b9556fefa1d25301da34e761a27716c2f04a1f50682dfd5d5f651c0396c` | inside `SC/claude_code8b_qwenproto_20261112/containers/multipl_e_eval.sif`, no network |
| `decontam_render.py` | `W/claude_codesyn_20261123/code/decontam_render.py` | `c210a162c5d3426a85121b1e700dfdc6dab1c05fe17240498958eac2632b1e9d` | job 65332438; receipt `SC/claude_codesyn_20261123/prod/render_20261127/decontam.json` |
| `strip_s3_harness.py` | `W/claude_codesyn_20261123/code/strip_s3_harness.py` | `48b570bb0d1f78890cdfac198a892565107870b791cfdb4548476fe6744c4e00` | 2026-12-01 on Leonardo (text only; no Slurm log found) -> `SC/claude_codesyn_20261123/prod/render_20261201_s3b/` (receipt `strip.json`) |

## Deviation from "copied unchanged"

`strip_s3_harness.py`: one phrase of the module docstring that quoted checkpoint evaluation numbers was replaced by
`[evaluation numbers redacted for the public repo]`, following the repository rule against publishing our model scores.
Code is unchanged. sha256 of the repository copy: `64a6e5df0a2a7c3b78ef944884c690765af3d29130422aa1e6a8469808fba843`.

## Used but not copied

| file | why not copied |
|---|---|
| `W/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh` | shared teacher launcher (Flash-Next, LAYOUT=pair) used by `pilot.sbatch` / `production.sbatch`; belongs to the teacher-serving line (`all.serve.teacher_judge_fleet`) |
| `W/claude_codesyn_20261123/code/build_ab.py`, `segment_ab.sbatch` | prepared A/B training arms; no run is recorded, and they produce no data |
| `rl_distill_notes/claude_codesyn_20261123/diag/*.py` | failure-type analysis of evaluation outputs, not data production |
| `W/claude_codesyn_20261123/code/README.md`, `rl_distill_notes/claude_codesyn_20261123/PLAN.md` | original notes (summarized in README.md); they contain checkpoint evaluation numbers |
| Execution images (`*.sif` above) | binary images on scratch |

Other evidence: ledger `rl_distill_notes/claude_codex_sync.md` (entries 2026-11-23T01:01Z to 2026-12-06T00:50Z), memory
note `synthetic-test-harness-leak`, mix builders `rl_code/claude_lanacoder_20261119/make_stage2_v6.py` and
`make_stage2_v10.py`, weights `W/claude_lanacoder_20261119/weights/stage2_v{6,7,10,11}_final.json`, production logs
`SC/claude_codesyn_20261123/logs/`.
