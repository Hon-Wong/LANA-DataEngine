# 2026-12-06: every code answer row must be executed and checked by verifiable cases

**Decision (project lead, 2026-12-06):** top-level rule. Every code data row must be shown to execute and be verified
by verifiable test cases before it is used. Written into [POLICIES.md](../../POLICIES.md) as the top-level rule;
`pipeline.yaml` now carries a `verification` block per output, `tools/render_pipelines.py` requires it for `synth` and
`post` pipelines, and the pipeline index shows a Verified column.

**Scope as written:** code presented as a solution or answer (synthesized, rewritten, translated, exercise,
execution-reasoning, code answers in chat/instruction data). Non-code data and raw organic repository code are `n/a`.

## First audit of the code synthesis pipelines

| Pipeline | Result | Outputs that fail or are partial |
|---|---|---|
| l3_exec_verify | ⚠️ partial | `code_ultra_l3_ext_sh`: the check regex accepts weak checks |
| exec_reasoning | ❌ fail | `code_sft_codeio`: labels copied from the CodeI/O dataset, never re-executed |
| notebook_ds | ❌ fail | `code_notebook_ds`: notebooks never executed, no cases |
| codesyn_exercises | ✅ pass | — |
| format_data | ✅ pass | — (few-shot MCQ / GSM / MATH are not code: n/a) |
| xlate_factory | ✅ pass | — |
| rewrite_multilang | ⚠️ partial | 308 PHP rows ran with assertions disabled; must be re-run before admission (nothing admitted yet) |

## What it means for the paused LANA-Coder stage-2 mixture (v11), by sampling weight

| Class | Share |
|---|---|
| Code answers executed and checked by our pipelines | 16.0% |
| Chat versions of the verified L3 exercises (`cc_l3_*`), not yet audited | 7.6% |
| Code-answer groups from external SFT / synthetic sets, not yet audited | ~35% (2026-12-09: about 6 points of this are recovered repository code, see [correction](20261209_vote_waiver.md)) |
| Failing groups (`code_notebook_ds`, `code_sft_codeio`) | 4.8% |
| Raw organic code (n/a) | ~13% |
| Non-code (n/a) | ~24% |

Next steps (open): audit `cc_l3_*`; re-execute external sets that ship tests; for sets without tests, generate tests
with mutant checks or drop them; re-run the 308 PHP rewrite rows; decide what the next LANA-Coder segment admits.

## Follow-up (same day): per-row evidence must be kept

**Decision (project lead):** whether each row was executed, its verifiable tests, the execution log and the
verification record are all stored. Format: [lana-verify-v1](../schemas/lana-verify-v1.md). A declared `pass` is shown
as `partial` until the records are complete.

**Audit of existing records** ([full report](20261206_verify_records_audit.md)): no output meets it yet.
- No runner kept full stdout/stderr. Tails of 120–4,000 characters were kept, mostly for failures only.
- Environment and command exist only in the scripts.
- "Passes twice" survives as one boolean.
- Mutant programs are kept for one output only (`code_fmt_ds`); elsewhere only the kill result is kept.
- Programs can be rebuilt from stored solutions and tests, with one exception: the Java L3 programs depend on the
  compile batch.
- `code_sft_codeio` and `code_notebook_ds` have no execution at all.
- Almost all existing records were on scratch. They were copied unchanged (rsync -a, read-only on scratch) to
  `W/claude_verify_legacy_20261206/sc/` on 2026-12-06 (finished 17:47 UTC): 28,003 files, 29.5 GB, with
  `SIZES.tsv` and `SHA256SUMS` beside it. This protects the evidence that exists; it does not make it complete.

**To reach full compliance**, re-execute with full logging into lana-verify-v1:
- the main run, the repeat run and the declared negative controls;
- every row, rejected rows included.

The size is about 55–60 GB for the rows now in training or published, and about 100–110 GB including rejected rows.
CPU cost is roughly 0.17M rows per node-hour (three runs per row). That gives about 70 node-hours for the groups in
the LANA-Coder mixture (L3 Go/C#/PHP, codesyn, format, xlate, rewrite, exec v2) and about 480 node-hours for all
executed L3 rows.

**Decision (project lead, 2026-12-06):** outputs already executed are left as they are; new executions must comply.
No re-execution of legacy outputs. Their `records` carry `legacy: true`. The shared runner `lana_de.verify` writes
complete records for every new run. Data never executed (`code_sft_codeio`, `code_notebook_ds`) is treated as new.

**Shared runner tested on Leonardo (2026-12-06)** with the production MultiPL-E container
(`tests/cluster/leonardo_selftest.py`):
- Production commands for Python, PHP, C#, Java, C++, JavaScript, Go, Rust and shell accept the known-correct
  program and reject the known-wrong one.
- Five broken setups are caught by the self-test: Python `-O`, PHP `zend.assertions=-1`, Java without `-ea`,
  C++ with `-DNDEBUG`, and C# judged by exit code alone (mono exits 0 on a failed `Debug.Assert`, so C# verifiers
  must judge stderr as `l3_cspx_inner.py` does).
- End to end with PHP: the correct row is admitted, the wrong one is rejected (`main_fail`), and
  `lana_de.verify.check` accepts the directory.
