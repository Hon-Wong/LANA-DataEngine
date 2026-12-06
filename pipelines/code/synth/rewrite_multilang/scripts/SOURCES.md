# Script sources: code.synth.rewrite_multilang

Copied unchanged. Abbreviations as in `docs/storage.md`: `W` = Leonardo WORK root, `SC` = Leonardo scratch root.
`R` = the local mirror `rl_code/claude_data_breakthrough_20261128/rewrite/` (Mac); `RJ` = `rl_code/claude_dsv41j_20261206/` (Mac).
All jobs ran on Leonardo `boost_usr_prod`.

Original locations on the cluster:
- rewrite pipeline: `W/claude_data_breakthrough_20261128/code/rewrite/` (identical to `R`; pilot hash list `SHA256SUMS.pilot_20261128`)
- DSV41 re-judge: `SC/claude_dsv41j_20261206/code/` (hash list `MD5SUMS`)

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `seeds_rw2.py` | `W/claude_data_breakthrough_20261128/code/rewrite/seeds_rw2.py` | `4c1adf28b0c59d396bd51b4e169a34b799ed87ffcd87b70932dd9bef3e97643e` | production seeds, job 65437781 (1 node, CPU) |
| `seeds_rw.py` | `W/.../code/rewrite/seeds_rw.py` | `1daebd26757e6a43ffc1d37cb7466c3f1b51e0ba01c434c3107cb24c7e7abe41` | pilot 1 seeds; imported by `filter_rw2.py` for `def_names` / `class_names` |
| `seeds_prod_rw2.sbatch` | `W/.../code/rewrite/seeds_prod_rw2.sbatch` | `376832f00e68d8e1021e3e576c4320c4f231d870a43a4945a7918e6ca41acf75` | job 65437781 |
| `prompts.py` | `W/.../code/rewrite/prompts.py` | `4b6d0af0f6bd953b046542efbf73904c0f6f129bb22fb302c7f780cb46da8d98` | codesyn S3 original, imported by `prompts_rw2.py` |
| `prompts_rw2.py` | `W/.../code/rewrite/prompts_rw2.py` | `cc085dabfdfc44648f4b7c0c01a666f84355b9a345ffcaf646c6d6924056982e` | rewrite prompt v2, imported by `make_requests_rw2.py` |
| `make_requests_rw2.py` | `W/.../code/rewrite/make_requests_rw2.py` | `b13e3e2c6668b3e6c8008f763ac3f0544b53b7ab37abd9e3b8934ef641d310bc` | job 65437781 |
| `split_chunks_rw2.py` | `W/.../code/rewrite/split_chunks_rw2.py` | `282c31e02c702a651ef6cbc58a01d330ac4592740d6a9e4e5ee74bb32b1f33a9` | job 65437781 (11 chunks) |
| `prod_rw2.sbatch` | `W/.../code/rewrite/prod_rw2.sbatch` | `faa00e8923cf3275a54b0d57fb3ba551f92cb25d1dbc096efbe4a2a79df795be` | chunk jobs 65444666 (chunk_00), 65444668, 65444673, 65444694, 65444695 (chunks 01-04); 16 nodes each |
| `gen_client_rw.py` | `W/.../code/rewrite/gen_client_rw.py` | `003d34bbb5d737bcc6ff46d8ea2c005581879849834da9263ff5d676331beb19` | rewrite and judge client inside the chunk jobs |
| `exec_follow_rw2.py` | `W/.../code/rewrite/exec_follow_rw2.py` | `a042754c88a4c7190649c5c4d525c0024e82c969f1beb244d921f20e758d12c9` | per-node executor inside the chunk jobs |
| `exec_rw2.py` | `W/.../code/rewrite/exec_rw2.py` | `03998ba0dbc71e69fc3b1d1b6c5e9d76dcaa11e6c97e6a62b64aa9038ab600dc` | parser and keep rule, imported by `exec_follow_rw2.py` |
| `exec_runner_rw2.py` | `W/.../code/rewrite/exec_runner_rw2.py` | `89fb14c47dadcb677101f88a0dad8c68e618825ecff828fab4fedfcdd1eef311` | in-container runner (runs PHP without assertions; see `LOG.md`) |
| `analyze_rw2.py` | `W/.../code/rewrite/analyze_rw2.py` | `5206faeb48502cbb1f03b8f41deade50e509356e4de055a64396313bd4be192b` | imported by `post_rw2.py` (throughput, tokenizer path) |
| `post_rw2.py` | `W/.../code/rewrite/post_rw2.py` | `f2c69c85d465a6f4b721786251894590a710a712750dca6cb9f3bf191da94e45` | decontam + token counts inside the chunk jobs |
| `decontam_render.py` | `W/.../code/rewrite/decontam_render.py` | `c210a162c5d3426a85121b1e700dfdc6dab1c05fe17240498958eac2632b1e9d` | codesyn original, unchanged |
| `filter_rw2.py` | `W/.../code/rewrite/filter_rw2.py` | `f5a0c524a19542820ea20e7d2114d26771dccfd5e85e2e789f70b884310c1aa5` | filter v3 and Flash-Next judge inside the chunk jobs |
| `scan_asserts.py` | `SC/claude_dsv41j_20261206/code/scan_asserts.py` (cluster only) | `66947df6670c5415f1e09d49e2dac5c9c707db41dd53eb5a6f3a74d633bcc7a2` | login node, 2026-12-06 (reads `final.jsonl`, executes nothing) |
| `prompt_dsv41j.py` | `SC/claude_dsv41j_20261206/code/prompt_dsv41j.py` (= `RJ`) | `61658256b4c3612cd7790c07ea6a5f65216cbf8fa993adeca9450ce03cd1eed8` | DSV41 judge prompt JUDGE_V1 |
| `build_calib.py` | `SC/claude_dsv41j_20261206/code/build_calib.py` (= `RJ`) | `89e5c3678713beeab2ba248c5f6f565b7880a46c06649c2945ec68b688d40602` | calibration and probe requests (seed 20261206) |
| `dsv41j_task.sh` | `SC/claude_dsv41j_20261206/code/dsv41j_task.sh` (= `RJ`) | `64cacae57e9166ea20f492f3acabe006afaf978c7eb494d49d994551553fe843` | task `claude_dsv41j_calib`, 4 nodes of the RL line's bprod allocation 66348465 |
| `serve_node3_bp.sh` | `SC/claude_dsv41j_20261206/code/serve_node3_bp.sh` (= `RJ`) | `f71aea262e3ac76dc9ae8b6dd8170e3ba34c83490fcbc103ebd47445f0e6540c` | DSV41 vLLM server inside that task |
| `judge_client.py` | `SC/claude_dsv41j_20261206/code/judge_client.py` (cluster copy) | `e66d6189ff891010336791ac7cca7cc3d5b3a580d811a7e92bdcf56d71549734` | calibration and probe votes (default effort, high) |
| `analyze_calib.py` | `SC/claude_dsv41j_20261206/code/analyze_calib.py` (= `RJ`) | `68affb9eb9dfef404ca7fef9f52997cc42bc6d5cec452aafeefb08ff70e533b9` | calibration reports |
| `build_full.py` | `SC/claude_dsv41j_20261206/code/build_full.py` (= `RJ`) | `6537b6f15d1420fe91abef42b36bd8a93e29021d08e59ef39321757a694ab710` | prepared for the full re-judge; not run yet |
| `judge_client_seq.py` | `SC/claude_dsv41j_20261206/code/judge_client_seq.py` (= `RJ`) | `b854fb5bec84b8dbb71c5279712210b24d0b2f76d8a35fa9df6ea9abfe35d04e` | prepared for the full re-judge (second vote only after a first PASS); not run yet |

Not copied:
- `SC/claude_dsv41j_20261206/code/judge_client_eff.py` (sha256 `d85f2d07c4a871d5b50d81fe821ab408eacbfc103bad24a97f146d5fc17340d4`,
  also the Mac copy `RJ/judge_client.py`): `judge_client.py` plus an optional `JUDGE_EFFORT` environment variable that sets
  `chat_template_kwargs.reasoning_effort`; it produced the low-effort calibration votes.
- Pilot scripts kept beside the copies: `seeds_rw.sbatch`, `seeds_rw2.sbatch`, `make_requests_rw.py`, `prompts_rw.py`,
  `pilot_rw.sbatch`, `pilot_rw2.sbatch`, `exec_s3.py`, `exec_rw.py`, `exec_runner_ml.py`, `exec_runner_rw.py`, `analyze_rw.py`,
  `reexec_rw2.sbatch`, `prod_rw2_smoke.sbatch`, `ab_think.sbatch`, `make_ab_requests.py`, `selftest_rw.py`, `gen_client.py`,
  `spotcheck_rubric.md`.
- Flash-Next fleet launcher `W/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh`; model
  `SC/claude_sft_20261004/models/Qwen3.8-Flash-Next`.
- MultiPL-E evaluation container `SC/claude_code8b_qwenproto_20261112/containers/multipl_e_eval.sif`.
- DSV41 serving stack `SC/claude_dsv41_20261201/` (vLLM sm80 build, `venv`); model `SC/models/DeepSeek-V4.1-Flash-1017`;
  bprod task runner `SL/claude_bprod_runner_20261205/` (`bp_srun.sh`, `bp2.py`).

Notes used for this pipeline: `rl_distill_notes/claude_data_breakthrough_20261128/rewrite_pilot.md`, `PLAN.md` (row 3a),
`rewrite_pilot2_65434333/blind_review.md`, `filter_stats.json`, `judge_stats.json`; `rl_distill_notes/claude_dsv41j_20261206/README.md`
and `calib_report_v1.md`; memory note `exec-harness-disabled-asserts`; the shared ledger `rl_distill_notes/claude_codex_sync.md`
(entries 2026-11-28T12:20Z to 2026-12-06T04:35Z). Production counts were read from each chunk's `analysis/yield.json`,
`filter/filter_stats.json`, `filter/judge_stats.json` and `filter/final.jsonl`, and seed counts from
`v2prod/all/seeds/seed_stats.json`.
