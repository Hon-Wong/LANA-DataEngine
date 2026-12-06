# Policies

Hard rules for all data work in this repository. A pipeline that cannot meet one documents the exception in its
README and in `docs/decisions/`.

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
