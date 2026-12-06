# Script sources: code.synth.xlate_factory

Copied unchanged. Abbreviations as in `docs/storage.md`: `W` = Leonardo WORK root, `SC` = Leonardo scratch root.
`R` = the local mirror `rl_code/claude_data_breakthrough_20261128/` (Mac). All jobs ran on Leonardo `boost_usr_prod`.

Original locations on the cluster:
- factory scripts: `W/claude_data_breakthrough_20261128/xlate/`
- shared teacher client and decontamination index: `W/claude_data_breakthrough_20261128/code/rewrite/`

| File | Original path | sha256 | Where it ran |
|---|---|---|---|
| `xl_extract.py` | `W/claude_data_breakthrough_20261128/xlate/xl_extract.py` (= `R/xlate/`) | `3b9b191c512d2df1fbe3ef13ca972b0ed5ab204458d340cf433e45ad1b223ce3` | stage A v4, job 65570413 (extract v4; v1-v3 used earlier revisions kept beside it as `xl_extract_v1/v2/v3.py`) |
| `xl_extract_oci.py` | `W/.../xlate/xl_extract_oci.py` | `36c772a3f6f8e73ae287e9ea82653e77f0c8c9d90c2fd67c553bd410144f95e3` | stage A v4, job 65570413 (v3 job 65569447 ran revision `0e35e706`, not kept) |
| `xl_dropids.py` | `W/.../xlate/xl_dropids.py` | `52e9f9ad5af7ba407eb00e9e6e509a26767f520f3f33db29d794a659316b5f18` | stage A v3/v4: removes question ids of earlier batches |
| `xl_verify_py.py` | `W/.../xlate/xl_verify_py.py` | `d71c6e7370da6774dde0788948476a8313c1340292bbf052cbe9ae5e8915f59b` | A2, inside stage-A jobs |
| `xl_decon.py` | `W/.../xlate/xl_decon.py` | `17976785448cff8f028aceb207a5f7c59960353290115ad7bf0ac40f315b8f27` | A1, inside stage-A jobs |
| `decontam_render.py` | `W/claude_data_breakthrough_20261128/code/rewrite/decontam_render.py` (= `R/rewrite/`) | `c210a162c5d3426a85121b1e700dfdc6dab1c05fe17240498958eac2632b1e9d` | benchmark index loaded by `xl_decon.py` (codesyn original, unchanged) |
| `xl_neardup.py` | `W/.../xlate/xl_neardup.py` | `db771be3dc25c526a21f7998513a3fb63b5a684d8e67fcaab7913debc791f0a4` | A0, inside stage-A jobs |
| `xl_prod_ab_v4.sbatch` | `W/.../xlate/xl_prod_ab_v4.sbatch` | `6e92aeb9ca823b2201274fb3cd8ff2db72827ad755dad7fc487921e322e4f8d2` | job 65570413 (1 node) |
| `xl_namecap.py` | `W/.../xlate/xl_namecap.py` | `5048a7b7dd57dbaaaa5a06a51a04393933278170745aee95768c9aa1a25fd32c` | A6, jobs 65576278 (v4), 65582386 (v3) |
| `xl_namecap_v4.sbatch` | `W/.../xlate/xl_namecap_v4.sbatch` | `11953675692ea0e80183bc2d6cc013747630a52e35fb7e7bd3e12a6eb47f4d1d` | job 65576278 (debug QOS) |
| `xl_junk.py` | `W/.../xlate/xl_junk.py` | `c17124a8dc6c4f1915f918ab0c449bad4571cf8ba8cb3094b7911aa36fcbd313` | A5 via `xl_gate.sbatch JUNK=1` and imported by `xl_render.py`; the A5 phase of v4 generation (65576597, started before this revision) ran the previous revision `4a3449d6`, not kept here |
| `xl_srcjudge.py` | `W/.../xlate/xl_srcjudge.py` | `9b3d67d669819a5c93af3503814c0f90c990862174dea1b92668d0bebe631621` | A3 inside generation jobs; prompt reused by A7 |
| `xl_diff.py` | `W/.../xlate/xl_diff.py` | `da4e27b4d188936efa5b729741269d9ba1608b89be487f2603f424f6aafe9b5a` | A4: v1/v2 job 65563657; inside generation jobs from v3 |
| `xl_translate.py` | `W/.../xlate/xl_translate.py` | `06c4fde41762df98382e3ad435bac674d6f04cfc3d2da3799d33ab3c3dc8b23e` | stage B inside stage-A jobs |
| `xl_requests.py` | `W/.../xlate/xl_requests.py` | `e60c95844b73ddcd5667fa992798bde23999f605738094e84522dc32d47fda8a` | teacher requests (prompt v2) inside generation jobs |
| `gen_client_rw.py` | `W/claude_data_breakthrough_20261128/code/rewrite/gen_client_rw.py` (= `R/rewrite/`) | `003d34bbb5d737bcc6ff46d8ea2c005581879849834da9263ff5d676331beb19` | client for every Flash-Next and MiniMax phase |
| `xl_prod_gen_v3.sbatch` | `W/.../xlate/xl_prod_gen_v3.sbatch` | `6ba13d83721fafe89a8d92e677b4611fa0d90929fc6dc1e0a38ae3a3a347f251` | job 65576597 (v4; `PROD=prod_v4 KEEPNAME=namecap_keep.txt`), 16 nodes; v3 job 65570220 ran revision `1b4ef34d` (no KEEPNAME), not kept |
| `xl_exec.py` | `W/.../xlate/xl_exec.py` | `fdf78f6f0cb4caacea7f053220f3a5bf97b9c7c319d8a77b84add224fdd6bf10` | stage D inside generation jobs (v4 execution ran with this revision) |
| `xl_judge.py` | `W/.../xlate/xl_judge.py` | `ca41a0f04b80c41432722c41e8c35607336f34193039d08b90afdb22458b55a2` | monitoring judge in generation jobs; its judge-v2 prompt is used by the G gate |
| `xl_gate.py` | `W/.../xlate/xl_gate.py` | `c0ecfba69a92806cbc83aa6c31b4aa55b739d08ef3086c6127d920f31d184401` | G gate jobs 65579059 (v1/v2), 65582387 (v3), 65703336 (v4) |
| `xl_gate.sbatch` | `W/.../xlate/xl_gate.sbatch` | `9cd97eacb692e1e5ae3d19464f6560d57491e67bd6108dbfa6f5e43280d59c1a` | same jobs (16 nodes) |
| `xl_mmjudge.py` | `W/.../xlate/xl_mmjudge.py` | `216630d3aa23c862389cb802c588d192a5ff8ce211f73237cafd4d9cddcef515` | A7 jobs 65583728 (v1-v3), 65703357 (v4) |
| `xl_mm.sbatch` | `W/.../xlate/xl_mm.sbatch` | `5a309be2a6df34ce5e0a08d5d7beae6126f9551d1ec6b5ea095bf783a3c99131` | same jobs (15 nodes) |
| `xl_render.py` | `W/.../xlate/xl_render.py` (cluster copy; the Mac mirror `R/xlate/xl_render.py` is the previous revision) | `418131985e0faecda695a99a79d041810f31b619e62a2bb028820cb227453352` | renders 65790108 (`code_xlate_kcfb`), 65790109 (`code_xlate_ocfb`). Differs from the previous revision `e6311b4b1e92` only by `--no-tests`; the v4 gate and A7 loaded `target_problem` from an earlier revision (`e6311b4b1e92` or `366380104aba`), and the render re-applies it |
| `xl_finalize_v3.sbatch` | `W/.../xlate/xl_finalize_v3.sbatch` (cluster only) | `484076624a4a26b7035bc0a1bef400d69e6647df1394a6ff3c2119ebce0985f2` | jobs 65790108, 65790109 (1 node) |

Not copied (external or other lines):
- MultiPL-E translators: a clone of the MultiPL-E repository at commit `5d60ac01`, passed to `xl_translate.py` as `MULTIPL_E_SRC`.
- MultiPL-E evaluation container `SC/claude_code8b_qwenproto_20261112/containers/multipl_e_eval.sif` and its runner
  `SC/claude_code8b_qwenproto_20261112/code/mple_exec.py` (PHP via `php -f`, C# via `mcs -d:DEBUG`).
- Flash-Next fleet launcher `W/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh`; model
  `SC/claude_sft_20261004/models/Qwen3.8-Flash-Next`.
- E0c exclusion job `W/claude_data_breakthrough_20261128/code/claude_e0c_excl.sbatch` and `claude_e0c_exclude.py`
  (E0c held-out line); receipts in `CM/heldout_code_20261115/exclude/receipts/code_xlate_{kcfb,ocfb}.json`.
- Earlier-batch scripts kept beside the copies on the cluster: `xl_extract_v1/v2/v3.py`, `xl_junk_v1.py`, `xl_pilot*.sbatch`,
  `xl_prod_ab*.sbatch`, `xl_prod_gen.sbatch`, `xl_finalize*.sbatch`, `xl_reexec.sbatch`, `xl_diff.sbatch`, `xl_decon.sbatch`,
  `xl_oci_probe.sbatch`, `xl_mm_pilot.sbatch`, `xl_namecap_v3.sbatch`; hash lists `SHA256SUMS.pilot1/pilot2/prod1/prod2`.

Notes used for this pipeline: `rl_distill_notes/claude_data_breakthrough_20261128/XLATE_FACTORY.md`, `PLAN.md` (sections
5-6), `rl_distill_notes/claude_dataengine_20261202/lana_pipeline_inventory.md` (section 12), and the shared ledger
`rl_distill_notes/claude_codex_sync.md` (entries 2026-11-29T23:58Z to 2026-12-06T00:50Z). Counts were read from
`render.json`, `gate_make.json`, `gate_summary.json` and `mm_summary.json` on the cluster.
