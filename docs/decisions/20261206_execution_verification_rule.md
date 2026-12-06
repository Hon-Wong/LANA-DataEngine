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
| Code-answer groups from external SFT / synthetic sets, not yet audited | ~35% |
| Failing groups (`code_notebook_ds`, `code_sft_codeio`) | 4.8% |
| Raw organic code (n/a) | ~13% |
| Non-code (n/a) | ~24% |

Next steps (open): audit `cc_l3_*`; re-execute external sets that ship tests; for sets without tests, generate tests
with mutant checks or drop them; re-run the 308 PHP rewrite rows; decide what the next LANA-Coder segment admits.
