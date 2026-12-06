# Per-row execution and verification records: audit of 7 code-synth pipelines (2026-12-06)

Read-only audit. Scripts were read under `LANA-DataEngine/pipelines/code/synth/<name>/scripts/`; the cluster was
inspected with `ls`, `stat`, `head`, `du` on small dirs and in-memory `python3 -I` reads (schemas, a few rows, counts).
Nothing was written, submitted or deleted on the cluster. Reading sampled files refreshes their atime; that is the only
side effect.

Paths: `SC` = `/leonardo_scratch/large/userexternal/hwang004` (purges files untouched for 40 days),
`W` = `/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014`, `CM` = `W/claude_mathcode_20261029`.

Vocabulary follows `docs/schemas/lana-verify-v1.md`:
coverage `all` (every executed row, rejects included) / `kept-only` / `sample` / `none`;
program `stored` / `in-row` / `reconstructible` (from stored inputs + documented deterministic assembly) / `none`;
logs `full` / `truncated` / `status-only` / `none`.

## Findings that apply to every pipeline

- No output has a `verify/` directory (lana-verify-v1). Checked: `code_ultra_l3_exec`, `code_ultra_l3_ext_java`,
  `code_ultra_l3_ext_go`, `code_exec_out_v2`.
- Environment and command are never recorded per row. They exist only in the runner scripts (sha256 in each
  `scripts/SOURCES.md`); some per-unit JSON files add host, Slurm job and a sandbox description string. No record
  stores an interpreter/compiler version or a container image sha256.
- No record stores full stdout/stderr. Every runner keeps a tail (400-4,000 chars) or a verdict string, and most
  discard the output of passing runs.
- Only one output stores a negative-control program: `code_fmt_ds` (the copy mutant, `copy_solution` in
  `ds_tasks.jsonl`, verdict as a boolean). Elsewhere, where a mutant was run (codesyn, format S4, rewrite), only
  "killed yes/no" or a kill count is kept. Those mutants are deterministic functions of the solution (rewrite: seeded
  by row id), so they can be regenerated with the stored scripts.
- "Pass twice" is never recorded as two full runs. Runners that run twice keep one boolean (and the second run's tail
  only when it failed). The L3 side branch (HF release, retry2 freeze) is the only place with two separately recorded
  verdicts (verify_prod + witness), and only the witness run has its log in-row.
- Raw upstream inputs needed to rebuild L3 programs (`SC/data/UltraData-Code/data/UltraData-Code-L3/`) have mtime
  2026-09-08 and still exist; they are scratch-only.

## 1. l3_exec_verify

Join key everywhere: trainer column `source_uid` = upstream L3 `uuid` = status-parquet `uuid`
(spot check: see "Join spot checks" below). Whether the chat re-renders `cc_l3_*` (code.pretrain.code_chat_pool)
keep the uuid was not checked.

| output (rows) | coverage | storage, newest mtime | status | tests | program | env / command | exit code | stdout / stderr | pass twice | negative control | verifier sha |
|---|---|---|---|---|---|---|---|---|---|---|---|
| code_ultra_l3_exec (13,446,773; Claude units) | all: 1,897 unit status parquets (886 py + 1,011 cpp) = union manifest `claude_original` 1,897; 43.35M executed rows across all providers | SC `data/UltraData-Code-L3-verified/status/{py,cpp}/<stem>__rg<k>.{parquet,json}` (1.9 GB), newest 2026-10-19 22:23 (py 10-17); kept-row copies (all source columns + n_assert) in `.../{py,cpp}/`; unit map on W `takeover_20261019/fastclean/original_filter_union/units.jsonl` | `status` (pass / assert_fail / compile_error / compile_timeout / error:<X> / timeout / no_assert_pass), `stage`, `timed_out`, `sec`, `n_assert` | not in record; in trainer `text` (full_content contains the test), raw L3 `test`, kept copies | reconstructible: `solution + "\n\n" + test + "\n"` as prog.py / prog.cpp | script only (`python -I` veomni env; `g++ -std=c++17 -O2`; rlimits); unit JSON has host + job | `rc` (C++ passing rows: run rc only, compile rc not kept) | truncated: stderr last 4,000 chars (all rows), stdout last 1,000 chars for non-pass rows only, passing-row stdout dropped. Sample unit: fail tails mean 327 chars, 0.2% at the 4,000 cap | no, one run | none | not in records (`l3_verify.py` 720dcfcd in SOURCES.md) |
| code_ultra_l3_exec_codex (6,624,227; Codex units) | all: 928 units with `complete.json` + 1 bounded unit | SC `codex_mathcode_takeover_20261011/code_l3_original_filter_recovery_20261011/output_v1/units/<unit>/{complete.json, row_state.sqlite3, emission_*/status.parquet}`, newest 2026-10-12; bounded unit SC `lana/l3_last_bounded_20261020/status/cpp/` | same 9-column schema | as above | reconstructible, same assembly | `complete.json` has runtime/authorization block; command in script | `rc` | truncated, same rule | no | none | yes per unit: `complete.json.executor_sha256` = 720dcfcd (= l3_verify.py) |
| HF LANA-Code-L3-Verified (795,558; not in training) | kept-only in the release (records in-row); all candidates in scratch ledgers | W `l3_hf_release_20261022/release/data/{main_32k,recovery_64k}` (2026-10-23) + Hugging Face; ledgers SC `lana/l3_testfix_witness_20261019/prod_v{1,2,3}/<shard>/{results.jsonl,complete.json}` (2026-10-20); verify_prod rows SC `claude_sft_20261004/code_eval/testfix/prod_v*/verify_<k>.rows.jsonl` | in-row `record_json.execution_witness`: outcome, confirmation {passed, distinct_sites_reached}, execution {status, rc, timed_out, sec, err, out} | in-row: `solution`, `repaired_test`, `original_test` | reconstructible and checkable: solution + `witness.prepare(repaired_test, nonce)`; `derived_test_sha256`, `solution_sha256` in-row | script only | in-row `rc` | truncated (err ≤4,000 incl. the witness nonce line; out only for failures) | two runs (verify_prod + witness); in-row full record only for the witness run, verify_prod as verdict (`prior_pipeline_verification.exec_new`, `hits_new`) | reached-assert witness (≥ max(2, half) distinct sites), no mutant; tier B rows record that the original solution failed (verdict only) | per shard in ledger `complete.json.binding` (worker, witness 17cde80d, executor 1d5c6efe); not in-row |
| l3_freeze_20261104 (3,557; not in training) | kept-only, in-row | W `CM/l3_freeze_20261104/published` (2026-11-04, read-only, sha-verified); inputs referenced in-row under SC `lana/l3_retry2_20261027/` | same in-row witness record | in-row | reconstructible as above | script only | in-row `rc` | truncated | witness run only (`prior_pipeline_verification` null) | witness; tier A rows also bind the original-solution witness input (pointer) | not in-row |
| code_ultra_l3_ext_java (10,561,295) | all: 1,233 units | SC `data/UltraData-Code-L3-verified-ext/status/java/` (1.1 GB), newest 2026-11-03 21:46 | 9-column schema; unit JSON adds `sandbox` ("l3_verify limits + unshare -Urn") and `java_batched_compile` | in trainer text and raw L3 | reconstructible, but batch-dependent: each row rewritten into package `p<i>` by its position in a 64-row batch; files named after the public type | script only (`javac` batch, `java -ea`) | `rc` (batch compile errors attributed per row) | truncated (stderr 4,000 / stdout 1,000 failures only) | no | none (`-ea` on) | not recorded |
| code_ultra_l3_ext_js (3,649,132) | all: 261 units | SC same root `/status/js/` (280 MB), newest 2026-11-03 21:42 | 9-column | as above | reconstructible (`prog.js`) | script only (Node 20.18 user-space) | `rc` | truncated | no | none | not recorded |
| code_ultra_l3_ext_rs (341,590) | all executed units: 61 of 63 (2 never ran, rows absent from output) | SC `/status/rs/` (72 MB), newest 2026-11-03 21:40 | 9-column | as above | reconstructible | script only (rustc 1.82) | `rc` | truncated | no | none | not recorded |
| code_ultra_l3_ext_sh (84,288) | all executed units: 15 of 16 | SC `/status/sh/` (16 MB), newest 2026-11-03 03:10 | 9-column | as above | reconstructible | script only (bash) | `rc` | truncated | no | none | not recorded |
| code_ultra_l3_ext_go (886,899) | all: 108 units | SC `/status/go/` (117 MB), newest 2026-11-28 15:37 | 9-column (`stage` = compile+run) | as above | reconstructible (header/import insertion rule) | script only (`go test`, Go 1.23.2, GOPROXY=off) | `rc` | truncated (`go test` FAIL text lands in `out`) | no | none | not recorded |
| code_ultra_l3_ext_cs (1,293,788) | all: 252 units; rows without a check are `no_check` (not executed) | SC `/status/cs/` (151 MB), newest 2026-11-28 13:33 | 3-column schema only: `uuid`, `status` (pass / fail / compile_error / timeout / error / no_check), `why`; unit JSON adds sandbox, `assembly: l3_cspx.build v1`, runner name | as above | reconstructible (`l3_cspx.build`) | script only (MultiPL-E sif, `mcs -d:DEBUG`, mono) | none | `why` = last 400 chars of stderr (or stdout) for failures; empty for passes; no duration | no | none (DEBUG defined) | not recorded |
| code_ultra_l3_ext_php (942,853) | all: 211 units | SC `/status/php/` (101 MB), newest 2026-11-28 13:52 | 3-column, as cs | as above | reconstructible | script only (`php -d zend.assertions=1 -d assert.exception=1`) | none | as cs | no | none | not recorded |

## 2. exec_reasoning

Here the "tests" are the executed inputs and the answers are recorded return values (no stdout: `print` is banned in
the sandbox).

| output (docs) | coverage | storage, newest mtime | status | tests / cases | program | env / command | exit code | stdout / stderr | pass twice | negative control | verifier sha | join |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| code_exec_{out,in,trace,synth} v1 (666k / 308k / 648k / 332k) | kept functions only (superset of trainer rows, before global dedup and caps); dropped functions and failing inputs only as counts in `<unit>.stats.json` | W `CM/data_mix_code_anneal_20261114/exec/work/full/units/*.jsonl.gz` (645 units, 606 MB), newest 2026-11-15 01:26; sample re-execution counts `exec/_receipts/verify_sample.json` | implicit (a stored case passed); no per-input status | stored: `cases[]` = {fmt, inp, out, seed flag (test-derived vs mutated input), n_steps, text}; also in-row as text | stored: `code` (the normalized function that ran); harness call in script | script only (`lx_sandbox.py`: fork, RLIMIT_AS 1.5 GB, 0.3 s/input, restricted builtins, `unshare -rn`; PYTHONHASHSEED 0 and 918273645, +4 seeds for set users) | n/a (in-process); not stored | none (value repr ≤200 chars stored) | two hash-seed runs required to agree; only the agreed value stored | none per row; 4,000 docs/group re-executed under 2 unseen seeds, counts only (v1: 1 failure in 27,337) | not in records | trainer `source_uid` = ";"-joined `uid` list (e.g. `l3py:<uuid>`) = unit record `uid` (by construction in `lx_pack.py`) |
| code_exec_{out,in,trace,synth}_v2 (7.25M / 3.37M / 5.78M / 3.49M) | kept functions only, as v1 | W `claude_data_breakthrough_20261128/exec_v2/work/v2/units/` (1,822 units, 6.1 GB), newest 2026-11-28 13:40; `exec_v2/_receipts/verify_sample.json` (27,472/27,472 pass, counts only) | as v1 | as v1 | as v1 | as v1 | as v1 | as v1 | as v1 | as v1 | as v1 | as v1 |
| code_sft_codeio (4,042,851) | none: never executed by us | rows on W `claude_data_breakthrough_20261128/ingest/codeio_ds/code_sft_codeio`; upstream raw on SC `claude_data_breakthrough_20261128/dl/ifm_codeio/` | label copied: `comparison_method = codeio_feedback_correct` (upstream last turn "Correct output!/input!"); the column `whole_cot_verified = true` is misleading | none | none | none | none | none | none | none | none | `id` = `codeio:<chunk>:<row>`, `raw_path` points to the upstream row |

## 3. notebook_ds

| output | coverage | storage | what exists |
|---|---|---|---|
| code_notebook_ds (2.54M notebooks) | none | W `claude_data_breakthrough_20261128/notebook_ds/{summary.json, work/u*.json}` | Confirmed: only selection statistics (`rows_in`, `rows_kept`, reason counts, decon counts, library counts). No execution, status, test or log field anywhere. |

## 4. codesyn_exercises

All on scratch: `SC/claude_codesyn_20261123/prod/exec_20261127/{s1,s2,s3}/shard_{0..65}/` with `results.jsonl`,
`kept.jsonl`, `summary.json` and (S1/S2 only) `parsed.jsonl`; newest mtime 2026-11-27 07:00. Raw teacher outputs for
every request: `exec_20261127/gen_s{1,2,3}_union.jsonl` (53,288 / 66,365 / 46,004 rows, 0.96 GB), so every executed
program, including rejects, can be rebuilt with `exec_s1.parse_row` / `exec_s3.parse_row`. Trainer renders are also on
scratch (`render_20261127/{s1,s2}`, `render_20261201_s3b`).

| output (docs) | coverage | status | tests | program | env / command | exit code | stdout / stderr | pass twice | negative control | verifier sha | join |
|---|---|---|---|---|---|---|---|---|---|---|---|
| code_syn_s1 (33,119) | all executed: 44,642 results (kept 34,467); parse status for all S1 rows in `parsed.jsonl` | `passed`, `killed` (bool) | stored in `kept.jsonl` (`tests`, unittest class); also in the doc text | reconstructible: `solution + "\n\n" + tests + unittest tail` (kept.jsonl has solution/tests; rejects from gen union) | script only (BigCodeBench evaluate v0.2.4 sif, `--network none`, PYTHONHASHSEED 0) | none (bool) | `tail` = last 500 chars of merged stdout+stderr of run 1 (or "flaky: " + run-2 tail) | implied by `passed` (both runs exit 0); run 2 log only if it failed | counts only: `n_mutants`, `n_semantic`, `killed_semantic`; mutant text not stored, regenerable (`exec_runner.mutants`) | per-release `SHA256SUMS.*` in W `claude_codesyn_20261123/code/`, not per row | doc `source_uid` = `codesyn_s1_<id>` = results `id` |
| code_syn_s2 (42,699) | all executed: 65,142 results (kept 49,767) | `passed`, `killed` | stored in `kept.jsonl` (`cases` ×3, independent `expected`); the doc shows only case 1's input setup | reconstructible: `S2_SCRIPT % (cases, solution, expected)` | as S1 | none | tail ≤500 | as S1 | counts only (`killed_semantic`) | as S1 | `codesyn_s2_<id>` |
| code_syn_s3b (35,907) | all executed: 44,192 results (kept 38,386); no `parsed.jsonl` for S3 | `passed`, `killed`, `status` (pass / fail / compile / flaky; a timeout is recorded as fail with tail "timeout") | stored in `kept.jsonl`; TS/JS tests stripped from s3b docs | reconstructible via `exec_runner_ml.build` | script only (multipl_e_eval.sif; PHP run as plain `php a.php`, i.e. zend.assertions off) | none | tail ≤400 | implied | counts only: `n_mutants`, `killed_n`, `mutant_compile_fail` | as S1 | `codesyn_s3_<id>` |

## 5. format_data

All on scratch under `SC/claude_fmtdata_20261127/`. `gen_fs_*` skipped (not code).

| output (rows) | coverage | storage, newest mtime | status | tests | program | env / command | exit code | stdout / stderr | pass twice | negative control | join |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cc_fmt_lang__le8k (15,725) | no own execution; answers are codesyn S1/S3 solutions verbatim → upstream codesyn records | `p1/cc_fmt_lang__le8k`; records = codesyn above | upstream | upstream (`kept.jsonl`) | upstream | upstream | upstream | upstream | upstream | upstream | row `id` = `fmt_lang:<kind>:<codesyn id>` |
| code_fmt_ds (14,989) | all: 15,000 tasks, 15,000 results | `p1/ds_tasks.jsonl`, `p1/exec/shard_{0..3}/{results,kept,summary}`, `p1/ds_kept.jsonl`; 2026-11-27 20:53 | `passed`, `copy_killed` | stored in `ds_tasks.jsonl` (cases, expected) | reconstructible: `S2_SCRIPT % (cases, solution, expected)` | script only (BigCodeBench sif) | none | `tail` ≤300 (run 1, or flaky run 2) | implied by `passed` | copy-mutant program stored (`copy_solution`), verdict as bool `copy_killed` | `source_uid` = `fmt_ds_<id>` |
| code_fs_stdin (7,861) / cc_fmt_stdin__le8k (3,023) | all parsed: 22,071 results (14,562 kept) | `s4/65391703/exec/shard_{0..65}/{results,kept,summary}`; teacher raw `s4/65391703/gen_s4.jsonl`, requests `s4/requests_s4.jsonl`; 2026-11-28 04:22 | `passed`, `killed` (single layout), `why` | cases stored in `kept.jsonl` (reference function = L3 source); expected outputs computed in the container, not stored | reconstructible (kept.jsonl: statement, solution, encode, decode, cases; rejects from gen + requests) | script only | none | `why` ≤120 chars of the error only | no (single run; multi layout runs forward and reversed) | multi-test template mutant (single layout): bool only, text not stored | `s4pair_<a>_<b>` / `s4one_<id>`; chat `id` = `fmt_stdin:<id>` |
| code_fs_mbpp (17,789) / code_fs_crux (14,857) | all: 32,665 tasks, 32,665 results | `fs/fs_tasks.jsonl` (exact program `code`), `fs/fs_items.jsonl`, `fs/exec/shard_{0..3}/results.jsonl`; 2026-11-27 22:07 | `passed` | stored: mbpp = 3 asserts inside `code`; crux = value/type check inside `code` | stored (`fs_tasks.jsonl.code`) | script only | none | `tail` ≤200, failures only | implied by `passed` | none | `source_uid` = `fs_<kind>_<layout>_k<k>_<target id>`: names the target item only; the k-1 shot items are not named (taken from the passed set by construction) |

## 6. xlate_factory

| output (docs) | coverage | storage, newest mtime | status | tests | program | env / command | exit code | stdout / stderr | pass twice | negative control | verifier sha | join |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| code_xlate_kcfb (10,049) and code_xlate_ocfb (297,758) | all executed target-language rows: 600,765 results in 67 v4 batches (rows dropped by the pre-execution filters have no result row) | SC `claude_data_breakthrough_20261128/xlate/prod3/prod_v4/<batch>/exec/shard_0/{results,kept,summary}`, newest 2026-11-30 11:54. Python side on W `xlate/prod_v4/A_<batch>/` (`verify.json` counts + `verify_keep.txt` names for A2) and SC `.../prod3/prod_v4/<batch>/diff/diff_verdicts.jsonl` (A4, one verdict per problem) | `passed`, `result` | stored: `tests` (MultiPL-E translated); trainer docs rendered with `--no-tests` | reconstructible: `process_test(lang, prompt, prompt + completion, tests)` (stored `prompt`, `completion`, `tests`) | script only (multipl_e_eval.sif, MultiPL-E `mple_exec.py`, 10 s per check) | none | `result` = MultiPL-E result string ≤400 chars ("passed" / "failed: ..."); no separate stdout/stderr | no, one run | none per row (PHP tests throw on mismatch is a harness property) | not recorded | doc `source_uid` = `xlate_<g>:<id>` = results `id`; `question_id` also in row |

## 7. rewrite_multilang (judge-PASS rows, not admitted)

| output (rows) | coverage | storage, newest mtime | status | tests | program | env / command | exit code | stdout / stderr | pass twice | negative control | join |
|---|---|---|---|---|---|---|---|---|---|---|---|
| judge-PASS `final.jsonl` (149,794 in chunks 00-04) | all executed: 1,008,214 tasks + results (chunk 00 202,876; 01 196,391; 02 202,634; 03 203,205; 04 203,108) | SC `claude_data_breakthrough_20261128/rewrite/v2prod/chunk_0X/job_*/follow/shard_{0..15}/{tasks,results,stats}`, `.../filter/final.jsonl`; chunk 00 2026-11-29, chunks 01-04 2026-12-05 | `passed`, `killed`, `status` (pass / fail / compile / flaky; a timeout is recorded as fail with tail "timeout") | stored in `tasks.jsonl` and `final.jsonl` (`tests`) | reconstructible via `exec_runner_rw2.build` (two-file layout for JS/TS, include/tag stripping) from stored `solution`, `tests` | script only (multipl_e_eval.sif; PHP without zend.assertions: the known 308-row gap) | none | `tail` ≤400 merged | implied; `status = flaky` when run 2 failed | counts only: `n_mutants`, `killed_n`, `mutant_compile_fail`, `mutants_tried`; mutants seeded per id, regenerable | no trainer group yet; `final.jsonl id` = results `id` |

## Join spot checks

200 random trainer rows per group (4 random files × 50 rows), looked up in the records by the join key:

| trainer group | key | found | record verdict |
|---|---|---|---|
| code_ultra_l3_exec | `source_uid` → Claude unit status `uuid` (all 1,897 units scanned) | 200/200, each in exactly one unit | 200 `pass` |
| code_ultra_l3_exec_codex | `source_uid` → Codex + bounded unit status `uuid` | 200/200, each in exactly one unit | 200 `pass` |
| code_ultra_l3_ext_sh | `source_uid` → ext status `uuid` | 200/200 | 200 `pass` |
| code_ultra_l3_ext_php | `source_uid` → ext status `uuid` | 200/200 | 200 `pass` |
| code_syn_s1 / s2 / s3b | `source_uid` = `codesyn_<kind>_<id>` → results `id` | 200/200 each | 200 `passed` and `killed` each |
| code_xlate_ocfb | `source_uid` = `xlate_ocfb:<id>` → v4 OCF results `id` | 200/200 | 200 `passed` |

Not spot-checked (key exists by construction in the scripts): exec v1/v2 (`source_uid` → unit `uid`), format_data
groups, HF/freeze (records are in-row), rewrite (no trainer group).

## What each output needs

Two levels. "Export" means: convert the existing records to lana-verify-v1, rebuild `program` with the documented
assembly, fill `env`/`command`/`verifier` from the script and SOURCES.md, and copy to WORK or Hugging Face. That
protects the evidence from the scratch purge but cannot supply what was never captured. Full compliance with the rule
(full logs, two runs, a recorded negative control) needs re-execution with full logging in every pipeline.

| output | export now (from existing records) | still missing after export → needs re-execution |
|---|---|---|
| code_ultra_l3_exec, _codex | status for all 43.35M rows (scratch), program from raw L3 (scratch) | full stdout/stderr (passing-row stdout dropped), second run, negative control, env versions |
| code_ultra_l3_ext_java/js/rs/sh/go | status for all rows (scratch) | as above; Java program depends on batch position (rebuild must replay batching or re-run per row) |
| code_ultra_l3_ext_cs/php | verdict + failure tail only (scratch) | exit code, duration, any log of passing rows, second run, negative control |
| HF L3-Verified, l3_freeze | already in-row on WORK/HF (witness run); move ledger `complete.json` sha bindings and verify_prod rows off scratch | full logs, mutant-style negative control (not in training: low priority) |
| code_exec_* v1/v2 | per-function records on WORK (code + cases) | per-input run records for both seeds, negative control; dropped rows have counts only |
| code_sft_codeio | nothing to export | full execution of every predicted output/input against its function, or drop the group |
| code_notebook_ds | nothing to export | execution plus checks, or drop (as the pipeline already states) |
| code_syn_s1/s2/s3b | results for all executed rows + raw generations (scratch) | exit codes, full logs, run-2 logs, mutant programs and per-mutant verdicts; S3 PHP with assertions on |
| cc_fmt_lang__le8k | upstream codesyn records (via id) | as codesyn |
| code_fmt_ds | results + tasks (incl. copy mutant) for all rows (scratch) | exit codes, full logs, run-2 log |
| code_fs_stdin, cc_fmt_stdin__le8k | results (`why` only) for all parsed rows (scratch) | expected outputs, logs, exit codes, mutant program, second run |
| code_fs_mbpp/crux | tasks (exact program) + results for all rows (scratch) | logs of passing runs, exit codes, run-2 record, negative control |
| code_xlate_kcfb/ocfb | results (program parts + result string) for all executed rows (scratch) | exit code, stdout/stderr, second run, negative control |
| rewrite judge-PASS | tasks + results for all executed rows (scratch) | logs, exit codes, mutant programs/verdicts, PHP re-run with assertions (already pending) |

Urgent regardless of the decision: almost all existing records sit on scratch. Phase-1 L3 status files have mtime
2026-10-11 to 10-19 (older than 40 days) and still exist, so the purge evidently does not go by mtime alone, but they
are exposed. Done 2026-12-06 17:47 UTC: the legacy records were copied unchanged to
`W/claude_verify_legacy_20261206/sc/` (28,003 files, 29.5 GB; `SIZES.tsv` and `SHA256SUMS` beside it). Sizes before the copy: phase-1 Claude status 1.9 GB; Codex
`status.parquet` files ~1.1 GB (928 × ~1.15 MB; the unit dirs also hold passing-row parquets and sqlite, ~41 MB each);
ext status 1.8 GB; codesyn `exec_20261127` 2.2 GB (includes the 0.96 GB raw generations); format exec dirs ~0.25 GB;
xlate exec dirs ~73 MB per large OCI batch (67 batches, a few GB at most); rewrite `follow/` 2.3 GB per chunk
(~11.5 GB raw jsonl for 5 chunks, compresses well). The exec_reasoning unit records (6.7 GB) and the in-row L3 witness
records are already on WORK.

## Size estimate for full per-row records (lana-verify-v1, zstd parquet)

Method: program sizes measured on the cluster (in memory, zstd via pyarrow) on samples of 500-2,000 rows per source;
"×3 adjacent" = main + repeat + mutant rows next to each other, which zstd mostly deduplicates. Logs: passing runs print
little (unittest summary, `go test` ok line, nothing for assert scripts); failing tails in the phase-1 sample average
327 chars. Assumed +0.15 KB per row for logs and repetitive metadata after compression. Estimates for codeio and
notebooks are not measured (marked).

| source | raw program bytes (mean) | zstd per row, 3 adjacent runs | trainer rows | est. size, trainer rows | all executed rows | est. size, all |
|---|---|---|---|---|---|---|
| L3 py / cpp (exec + _codex) | 3,231 / 3,482 | 0.94 / 1.08 KB | 20.07M | ~23 GB | 43.35M | ~50 GB |
| L3 java / js / rs / sh | 3,605 / 2,130 / 3,479 / 2,686 | 0.94 / 0.62 / 1.10 / 0.67 KB | 14.64M | ~15 GB | 28.78M | ~29 GB |
| L3 go / cs / php | 2,934 / 4,111 / 5,005 | 0.87 / 1.07 / 1.30 KB | 3.12M | ~3.9 GB | 7.87M | ~9.5 GB |
| HF L3-Verified + freeze | (≈ L3 py) | ~1 KB | 0.80M | ~0.9 GB | – | – |
| exec v1 + v2 (per function, 3.63 cases) | 466 per case | ~0.2-0.25 KB per function | 10.3M functions | ~2.5-3 GB | – | – |
| codeio (not measured) | ~1-2 KB assumed | ~0.5 KB assumed | 4.04M | ~2 GB | – | – |
| notebook_ds (not measured; 5.76B tokens / 2.54M) | ~7.5 KB | ~2 KB + unknown outputs | 2.54M | ~5-10 GB | – | – |
| codesyn s1 / s2 / s3b | 8,308 / 1,706 / 2,848 | 2.09 / 0.47 / 0.77 KB | 111,725 | ~0.13 GB | 153,976 | ~0.25 GB |
| format (lang, ds, s4, fs) | 707-1,723 | 0.19-0.48 KB (+ codesyn for lang) | ~79k | ~0.04 GB | ~84k | ~0.05 GB |
| xlate | 2,744 | 0.57 KB | 307,807 | ~0.2 GB | 600,765 | ~0.4 GB |
| rewrite (up to 8 mutants) | 8,192 | 1.99 KB (+ mutants ~0.15) | 149,794 | ~0.35 GB | 1,008,214 | ~2.3 GB |

Total: about 55-60 GB for every row now in training or published (dominated by the 37.8M L3 rows, ~42 GB), about
100-110 GB if records for rejected rows are kept as the schema asks. `W` is nearly full (docs/storage.md), so Hugging Face or a
WORK quota increase is the realistic home.
