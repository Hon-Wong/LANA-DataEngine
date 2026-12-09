# Policies

Hard rules for all data work in this repository. A pipeline that cannot meet one documents the exception in its
README and in `docs/decisions/`.

## Top-level rule: every row executed, checked by verifiable cases, and passed by two votes (set 2026-12-06, votes 2026-12-07)

Every code data row that presents code as a solution or answer must be **executed** in a declared environment and
**pass verifiable test cases**, and **two independent teacher votes on its statement and answer must both pass**, before it can
enter a training mixture. This covers synthesized, rewritten, translated
and exercise data, execution-reasoning documents, and code answers in instruction or chat data.

- **Verifiable case:** a check that fails when the answer is wrong, such as an assertion that is reached, comparison
  with a recorded execution result, a differential test against an independent solution, or a semantic mutant that
  must fail. A test file with no reached check does not count.
- **Every row:** sampling a share of rows is not enough. Rows that cannot be run, or that have no verifiable case,
  are dropped (precision over recall). Labels copied from an external dataset count only after we re-execute them.
- **Two votes** (project lead, 2026-12-07): after execution, a teacher model reads the final task statement and the final answer
  twice, in two independent samples. It does not see the tests or the other vote. It checks that the statement is complete, free of
  contradictions and has only correct examples, and that the answer (and any explanation) is right for every allowed input.
  - Both votes must be PASS. A missing vote, an unfinished reply or a reply without a verdict line counts as FAIL.
  - The votes must be about exactly the answer that was executed. If the statement or the answer changes afterwards, the row is voted again.
  - Each vote is stored (prompt, full reply, reasoning, verdict, judge model, sampling) as lana-vote-v1, for every row that execution admits.
  - Data without a task statement (for example recorded execution traces) is marked `votes: "n/a: <reason>"`.
  - **Waiver by measurement** (project lead, 2026-12-09): the votes can be waived for a data set whose defect rate is below 2 % in a blind
    review of executed and admitted rows. Every defect counts, borderline ones too; at least 200 random rows, at most 3 defects. The
    review, its sample and its result are stored, and the entry says `votes: "waived: <review>"`. The first set tried,
    `code_sft_codeio`, did not meet it ([decision](docs/decisions/20261209_vote_waiver.md)).
  - Reason: passing its own test does not make a row correct. In a blind review, 38 of 100 Python rows that passed their own tests were
    defective ([audit](docs/decisions/20261207_l3_quality_audit.md)).
  - The rule applies to everything made or admitted from 2026-12-07 on. Outputs already frozen before keep their status and show "none" under votes.
- **The verifier itself is checked:** it states its interpreter and compiler flags and is shown to reject a
  known-wrong case. For example, PHP needs `zend.assertions=1`, C# needs `-d:DEBUG`, Java needs `-ea`, and Python
  must not run with `-O`.
- **Evidence is kept for every row** (set 2026-12-06), in the [lana-verify-v1](docs/schemas/lana-verify-v1.md)
  format next to the dataset. Each record holds: whether the row was executed, the exact tests / cases, the exact program
  that ran, environment and command, exit code, full stdout/stderr, the verdict of every run (including the repeat run
  and the negative control), and the verifier version. Records cover 100% of the rows, rejected rows included, and live
  on WORK or Hugging Face, not only on scratch. A row without a complete record does not enter a mixture.
- **From 2026-12-06 on** (project lead): the evidence rule applies to every execution from that date. Outputs
  executed earlier keep their records as they are and are not re-run; their `records` carry `legacy: true` and the
  legacy files were copied off scratch to `W/claude_verify_legacy_20261206/`. Data that was never executed (e.g.
  `code_sft_codeio`, `code_notebook_ds`) counts as new: it must be executed with complete records before use.
- **Use the shared runner:** new verifiers run programs through `lana_de.verify` (`run_program`, `RecordWriter`, `VoteWriter`,
  `finalize`, `selftest`), which writes the records, joins execution and votes, checks coverage and refuses to mark a dataset
  complete without a passing verifier self-test or without the votes. `python3 -m lana_de.verify.check <dir>/verify` validates the result.
- **Per-row stamp in the dataset:** `{stage: verify, tool@version, record: <path>, verdict}` links each training row to
  its records.
- **Recorded per pipeline:** each `pipeline.yaml` carries a `verification` block, one entry per output. The pipeline
  index shows each pipeline's compliance.

Data that is not code (prose, multiple-choice, math text) and raw organic repository code are outside this rule. They
are marked `n/a` in the index and are governed by the rules below.

## Data

1. **Precision over recall.** When a row is doubtful, drop it. Do not patch suspicious rows with templates or
   glue text, and do not recover rows a filter removed. LLM judges vote per row; keep only if every vote passes.
2. **Keep raw data.** Raw downloads and intermediate stages are not deleted after processing. L4/L5 outputs
   (rewrites, synthesis) are new dataset variants and never replace their input.
3. **Licences.** GPL / copyleft code is included. Non-commercial licences are allowed (academic use). Licences
   are recorded per row, not used as a download filter.
4. **Download everything; record exclusions.** Held-out benchmark repositories are downloaded like everything else.
   Exclusion happens when a dataset is built, and the rule is written down.
5. **Decontamination.** Every training dataset is checked against all reported benchmarks with normalized
   13-token windows plus normalized exact match, and code against the E0c held-out repositories.
6. **Count code after global near-dedup.** Code token totals are reported only after cross-source near-duplicate
   removal; repository-level views are extra sampling, not extra tokens.
7. **No evaluation harness inside training documents.** Rendered documents must not contain a benchmark's own test
   scaffold (e.g. MultiPL-E templates). Each template is grepped for harness markers before mixing.
8. **Verify execution environments.** An executor that silently disables checks (PHP `zend.assertions=-1`, C#
   `Debug.Assert` without `DEBUG`, Java without `-ea`) makes failing tests pass. Every verifier states its flags
   and is tested with a known-failing case.
9. **Chat data in mid-training** uses the chat template with loss on responses only.
10. **Provenance.** Every row carries a self-describing `source_ref`; every step appends a stamp
    `{stage, level, tool@version, policy, ts}`. Scripts that produced data are kept unchanged with their sha256.

## Compute and storage

11. Never write to compute-node `/tmp`; use `/dev/shm/<tag>$SLURM_JOB_ID` or the job's own directory.
12. Scratch purges files untouched for 40 days. Track what lives on scratch; do not evade the purge by touching files.
13. Credentials are never committed, printed in logs, or passed on command lines.

## Process

14. Every model component (classifier, judge, rewriter, verifier) has an evaluation set and a no-regression gate.
15. Nothing enters a training mixture without a validation record; mixture changes cite evidence and keep negative
    results in `docs/decisions/`.
16. Registries are validated by tools; CI fails on drift between the registry, `pipeline.yaml` files and generated docs.
