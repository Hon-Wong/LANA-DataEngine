# Script sources

Every file here is a byte-identical copy of the script that ran; the sha256 was taken on the copy and matches the
original on the cluster (checked 2026-12-06). Paths: SC = Leonardo scratch root, W = work root
(`codex_recovery_20261014`), CM = `W/claude_mathcode_20261029` (as in the registry); R = `rl_code/` and
N = `rl_distill_notes/` in the local SLF workspace. The scripts keep the absolute cluster paths they ran with.

## p1_py_cpp: Python/C++ execution filter and group build

| file | original path (local copy) | sha256 | where it ran |
|---|---|---|---|
| `l3_verify.py` | SC/claude_sft_20261004/code_eval/l3_verify.py (N/codex_mathcode_takeover_20261011/code_continuation_v1/original_sources/) | `720dcfcd9dbfea809176335817b65e69c6cb758b02e55f877ebe2d27bd234495` | imported by every phase-1 worker (Claude's and Codex's, byte-identical) and by `verify_prod.py` / `l3_verify_ext.py`; compute nodes |
| `l3_filter_all.py` | SC/claude_sft_20261004/code_eval/l3_filter_all.py (same local dir) | `5994786547961fc6f3fb5f92670544c8b43f75ff7676342de9980924a0cc8f05` | 10-10 to 10-17: overlap step 59906178.3, `l3_filter_all.sbatch` / `l3_cur.sbatch` workers, fleet 60765929 |
| `l3_filter_all_v2.py` | SC/claude_sft_20261004/code_eval/l3_filter_all_v2.py (cluster only) | `3b287b40b414fecdecf7e04152bdd676995fde432e796f016c2348a5a852b9f9` | 10-17: 110 `claude_l3_filter` overlap steps in 60765929; 10-18 last units on 4 nodes; 10-19/20 Codex relaunches in 61140965 / 61298857 |
| `publish_original_filter_union.py` | W/takeover_20261019/fastclean/ (R/codex_l3_fastclean_20261019/) | `0889b253a10a690b8745402342a7172ebbedb4d427619ae7a9fa1204d2af4b3b` | Codex union publisher, step 61491113.320; wrote `original_filter_union/units.jsonl` |
| `c8k.py` | CM/code8k_build/c8k.py (N/claude_mathcode_takeover_20261029/code8k_build/) | `f5d00f126611d2116a938d146151214c315e4261af6737b79b6022667fe5270a` | 10-31, set `l3`: `claude_c8k_*` CPU steps in the fleet allocation, driven by `run_set.sh l3` on a login node |

## p2_regen_sft: side branch (regenerated answers, test repair, publication)

| file | original path (local copy) | sha256 | where it ran |
|---|---|---|---|
| `task_code_extractor.py` | R/codex_l3_extraction_20261013/extractor_v3/; deployed as SC/lana/l3_testfix_witness_20261019/source_v2/extractor_baseline.py and SC/lana/l3_testfix_native_20261020_v2/source_v1/extractor_baseline.py (same sha) | `76db1138d5d2da15ccd00148bf06dbfe12616a5c955577d98da4226eabd14798` | imported by the witness and native publisher steps in fleet 61491113 |
| `gen_testfix.py` | SC/claude_sft_20261004/code_eval/testfix/gen_testfix.py (cluster only) | `832fe266ae35fd311621036ceb5c4ed0824b156f151d00254ca43e820b37f50c` | 10-17/18 pilot; afterwards the prompt module imported by `gen_prod.py` |
| `gen_prod.py` | SC/claude_sft_20261004/code_eval/testfix/gen_prod.py (cluster only) | `de787f80dbe8d1a71baf93a51b61c294d645dbe1c3c885554df6bdcf70df5efc` | CPU step in the teacher fleets 60765961, 61096726, 61140965, 61298857 (10-18 on); this version includes Codex's 10-19 deadline patch |
| `verify_prod.py` | SC/claude_sft_20261004/code_eval/testfix/verify_prod.py (cluster only) | `15e21fdc98a804633677e222d7f2cb6e1d8b40785636eeead0b5bf201a7af921` | 16 verify workers (12 processes each) in the fleet allocations |
| `witness.py` | SC/lana/l3_testfix_witness_20261019/source_v2/witness.py (R/codex_l3_assertion_witness_20261019/) | `17cde80d7fd02938ea757c77850a5d7fa0e651e30f7b53fd54ef3633483988a7` | Codex revalidation, 16 actors x 6 processes in fleet 61491113 |
| `publish_native.py` | SC/lana/l3_testfix_native_20261020_v2/source_v1/publish_native.py (R/codex_l3_assertion_witness_20261019/) | `0d5c9b33140988962277db36578eeb0548f06fa366a0dbf4a9f72fdf29587ff8` | Codex publisher, step 61491113.583; wrote `l3_testfix_native_20261020_v2` |
| `freeze_l3.py` | CM/l3_freeze_20261104/freeze_l3.py (N/claude_mathcode_takeover_20261029/l3_freeze_20261104/) | `1dffd63f2e6aa0202cb5eef7e25fa66c549d29435e9cfb654f808aa82cdaa410` | 11-04, fleet step 63380587.277 |

## p3_java_js_rs_sh: Java/JS/Rust/Shell execution filter and group build

| file | original path (local copy) | sha256 | where it ran |
|---|---|---|---|
| `l3_verify_ext.py` | CM/rawcode8k/scripts/l3_verify_ext.py (N/claude_mathcode_takeover_20261029/rawcode8k/scripts/) | `f6464278d16dcf7569a43824786f268445478a48a4ba780126b2158878d2c76e` | imported by `l3ext_run.py` (Java single-row path, Shell) |
| `l3_verify_ext2.py` | CM/rawcode8k/scripts/l3_verify_ext2.py (same local dir) | `f03bdfdaae16857954142023dcd330bdd473d34c557c4013c943369bd614be0e` | imported by `l3ext_run.py` (JS, Rust; Go on 11-28) |
| `l3ext_run.py` | CM/rawcode8k/scripts/l3ext_run.py (same local dir) | `cc45ec5db3d2fa9dba0273d636a690ff704d93f557330f83870dfe3e53bcfa19` | 11-02/03: `claude_rc8k_l3x_*` steps in fleet allocations 63105228 / 63217304, launched by `l3ctl.sh`; 11-28: Go job 65412464 |
| `get_toolchains.sh` | CM/rawcode8k/scripts/get_toolchains.sh (same local dir) | `f87e237c37a0a9564da2e5f3e53d880c544ac9b7829562d10fd7c515781b55eb` | login node, 11-02 (installs into SC/claude_toolchains_20261102) |
| `lc_build.py` | CM/data_mix_code_anneal_20261114/scripts/lc_build.py (N/claude_lanacode_data_20261114/scripts/) | `6c134dffc7c907e76fb768e6f8fadb2bc23aaf197e9e937d84b6cc4fa395d789` | job 64500840 (1 node, 32 CPU), 11-14 23:58Z to 11-15 00:22Z |
| `lc_common.py` | CM/data_mix_code_anneal_20261114/scripts/lc_common.py (same local dir); identical copy in W/claude_data_breakthrough_20261128/pool_l3x/scripts/ | `9f4f66916ee8b1f2a4834ea8e1d410497c0160c510c165d6d3cef07ade8e9f15` | imported by `lc_build.py` and `lc_build_l3x.py` |

## p4_go_cs_php: Go/C#/PHP execution filter and group build

| file | original path (local copy) | sha256 | where it ran |
|---|---|---|---|
| `claude_l3go_20261128.sbatch` | CM/rawcode8k/scripts/claude_l3go_20261128.sbatch (cluster only) | `c4694c6e30df10297f28ec1bb1e71dea0a5c306b4931b391857318458bfc3f09` | job 65412464, 4 nodes (runs `l3ext_run.py --langs go`) |
| `l3_cspx.py` | W/claude_data_breakthrough_20261128/code/l3_cspx.py (R/claude_data_breakthrough_20261128/) | `7ca362ceca7607e977c2320ceb4f3192bf6105850c9030c3a7497253420981c5` | pilot 65412537 (`--validate 300`), full run 65413823 (8 nodes) |
| `l3_cspx_inner.py` | W/claude_data_breakthrough_20261128/code/l3_cspx_inner.py (same local dir) | `110450cb215e334560d8a483a53161c09292a16d213c0d9830de98917ca1867d` | inside the MultiPL-E container, called by `l3_cspx.py` |
| `l3_cspx_run.sbatch` | W/claude_data_breakthrough_20261128/code/l3_cspx_run.sbatch (same local dir) | `d83041686581c97de73f495989ea18b700793478f1ce33dd1e61f84ff37c5ec5` | job 65413823 |
| `lc_build_l3x.py` | W/claude_data_breakthrough_20261128/pool_l3x/scripts/lc_build_l3x.py (cluster only) | `4b029e3c30febe2258ab395c537f644b316c31108499eaf0ec1145c6138d8761` | job 65422978; differs from `lc_build.py` only in line 61 (`L3LANGS` from `LC_L3LANGS`) |
| `claude_l3x_pool.sbatch` | W/claude_data_breakthrough_20261128/pool_l3x/scripts/claude_l3x_pool.sbatch (cluster only) | `356ce4556f72b06d977f2da060cea1167e4c9e6f148969d1d1ee7fdb472306b6` | job 65422978 |
| `claude_e0c_exclude.py` | W/claude_data_breakthrough_20261128/code/claude_e0c_exclude.py (R/claude_data_breakthrough_20261128/) | `ed6fbaba7e473323ab277a2496bf51028ab2b7a7033475938ee8f5e953ceb29d` | job 65426448 (`claude_e0c_excl.sbatch`, MODE=full) |

## Not copied (kept at the original location)

| what | where |
|---|---|
| phase-1 launchers `l3_filter_all.sbatch`, `l3_filter_overlap_worker{,_v2}.sh`; pre-10-10 backups `*.bak_20261010_*` | SC/claude_sft_20261004/code_eval/ |
| Codex phase-1 runner `filter_recovery.py` (+ guard, launcher, tests) | N/codex_mathcode_takeover_20261011/code_l3_original_filter_recovery_20261011/source_working/ |
| c8k drivers `run_set.sh`, `c8k_lib.sh`; reader check | CM/code8k_build/ (N/claude_mathcode_takeover_20261029/code8k_build/) |
| Codex answer producer `l3_shared.py`, `l3_direct.py` | R/codex_l3_direct_recovery_20261016/ |
| test-repair seed builders `build_prod.py`, `build_orig.py`, `close_shards.py`; L2 `build_l2.py`, `verify_l2.py` | SC/claude_sft_20261004/code_eval/testfix/ |
| revalidation helpers `revalidate.py`, `binding.py`, `executor_bounded.py`, `bounded_process.py` | R/codex_l3_assertion_witness_20261019/ (= SC/lana/l3_testfix_witness_20261019/source_v2/) |
| pending recovery (10-22) and format-v2 patches (10-27) | R/codex_l3_pending_20261022/, R/codex_l3_format_v2_20261027/ |
| retry2 sources | SC/lana/l3_retry2_20261027/, W/l3_retry2_20261027/source/ |
| HF release `prepare.py`, `upload.py` (the uploader reads its token from a staged file; nothing is embedded) | R/codex_l3_hf_release_20261022/ |
| phase-3 controller `l3ctl.sh`, `fleet.sh`, `step.sh`; unused plan `rc8k_l3rest.py` | CM/rawcode8k/scripts/ |
| 11-14 launchers `claude_lc_build{,_boost}.sbatch`; verifier `lc_verify.py` | CM/data_mix_code_anneal_20261114/scripts/ |
| C#/PHP pilot launcher `l3_cspx_validate.sbatch`; E0c launcher `claude_e0c_excl.sbatch` | W/claude_data_breakthrough_20261128/code/ |
| HumanEval-X check `hx_decon_scan.py`, `hx_overlap.py` (+ sbatch) | W/claude_data_breakthrough_20261128/code/hxdecon/ |

## Notes this documentation was built from

- N/claude_dataengine_20261202/lana_pipeline_inventory.md, sections 8, 9, 25
- N/claude_codex_sync.md (ledger): 10-10 entries (l3_filter_all, /tmp rule), 10-12 (L2 pause), 10-13 (parser
  MemoryError), 10-17/18 (test-repair pilot and production, duplicate relaunch), 10-19/20 (Codex takeover, union and
  failure inventory), 10-22/23 (pending recovery, HF release), 10-27/28 (format-v2, retry2, L2 pause), 10-31 (c8k
  freeze, l3_stale), 11-02 (L3 ext run), 11-04 (retry2 complete, freeze), 11-15 (11-14 pool), 11-19 (chat re-render),
  11-28 (Go/C#/PHP, HumanEval-X, E0c), 11-29 (LANA-Coder v8/v9)
- N/claude_mathcode_takeover_20261029/code8k_build/README.md and summaries/l3_keep_summary.json
- N/data_catalog/DATASETS.md (entries `code_ultra_l3_exec`, `code_ultra_l3_exec_codex`)
- N/codex_mathcode_takeover_20261019/l3_completion_20261019.md; N/codex_l3_fastclean_20261019/README.md;
  N/codex_l3_pending_20261022/README.md; N/codex_l3_hf_release_20261022/{README.md,prepared.json,uploaded.json}
- N/codex_mathcode_takeover_20261011/code_l3_original_filter_recovery_20261011/source_working/README.md
- N/claude_lanacode_data_20261114/README.md and summaries/{l3_plan,l3_dedup_decon,tokens}.json
- N/claude_data_breakthrough_20261128/PLAN.md (rows 1a/1b, section 5) and VALIDATION.md;
  W/claude_data_breakthrough_20261128/pool_l3x/summaries/{l3_plan,l3_dedup_decon,tokens}.json
- N/claude_lanacode_micro_20261115/build_arms.py (A1 weights); R/claude_lanacoder_20261119/compute_weights.py
  (L3 text groups at weight 0)
