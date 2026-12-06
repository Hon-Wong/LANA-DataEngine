# Incident log: multilingual translation factory

Newest first.

## 2026-12-01 - T2 template put executable tests into training documents

- **Symptom.** Another synthetic set (`code_syn_s3`) whose TS/JS documents ended with the MultiPL-E test harness made the
  model emit test scaffolding after its completions. A check of this factory's renders found the same pattern: template
  T2 (25% of docs) is the solution plus its executable tests (`require('node:assert')`, `function test()`, `candidate`).
- **Root cause.** T2 was designed to show tests next to solutions; it reproduces an evaluation harness verbatim.
- **Fix.** `xl_render.py --no-tests` renders T2 rows as T1 with the same seeded draws. `render_kcf_v1` / `render_ocf_v1`
  were never mixed and are marked SUPERSEDED; `render_kcf_v2` / `render_ocf_v2` (`code_xlate_kcfb` / `code_xlate_ocfb`) went
  into v11.
- **Lesson.** No synthetic or translated training document carries an evaluation-style test harness. Grep every
  template for harness markers before mixing. The gated v1-v3 renders (`code_xlate_kc` / `code_xlate_oci`) still have T2.

## 2026-12-01 - v4 gate lost 228 second votes

- **Symptom.** The v4 gate job finished generation with 228 second-vote rows missing.
- **Root cause.** Those requests ended as client errors (`status: error` rows) and were not re-run before parsing.
- **Fix.** Parsed directly with a missing vote counted as fail: 332,783 of 347,263 rows pass.
- **Lesson.** Under a both-votes rule a missing vote is a fail; never fill it in.

## 2026-12-01 - chat-style statements in gated renders

- **Symptom.** About 9% of statements in `render_kc_v1` / `render_oci_v1` were requests ("Hello, could you provide a code
  snippet", "I want ...", "please").
- **Root cause.** A5 caught only the KodCode phrasings it was written for; OCI has other ones.
- **Fix.** CHAT rule in `xl_render.target_problem` (shared with the gate); both groups re-rendered as `_v2`, the `_v1`
  renders marked SUPERSEDED.
- **Lesson.** Read a sample of rendered documents from every new source, not only from the source the rule was tuned on.

## 2026-12-01 - factory jobs cancelled to restart training

- **Symptom.** LANA-Coder stage 2 had been down about 19 h; the account's node cap blocked the restart.
- **Fix.** The just-started v4 gate and A7 jobs (fleets still loading) were cancelled and resubmitted held, then released
  once training stepped. Both are resumable, so nothing was lost.
- **Lesson.** Keep data-generation jobs resumable so they can yield nodes to training.

## 2026-11-30 - v3 monitoring judge above 5% for C++, Java and C#

- **Symptom.** Defect rates of 5.5-7% for cpp/java/cs, almost all "match".
- **Root cause.** OCI statements ask for Python exceptions (`raise ValueError`), runtime type checks ("non-numeric input")
  or floating-point results while the inferred signature is all-integer.
- **Fix.** `target_problem` drops statements with Python exception names, type-check wording, and float wording over an
  integer signature. Drop-only, so it is safe to apply after the gate.
- **Lesson.** Statement text that only makes sense in Python must be filtered before translation, not judged after.

## 2026-11-30 - one bad character crashed a whole execution dir

- **Symptom.** Execution of OCI dir OCIBL failed for every row.
- **Root cause.** A lone surrogate in one row raised `UnicodeEncodeError` inside `mple_exec.py`.
- **Fix.** `xl_exec.py` drops rows that cannot be encoded as UTF-8 (`bad_unicode`); OCIBL re-executed.
- **Lesson.** Validate encoding per row before handing a batch to an external harness.

## 2026-11-30 - execution work dirs collided; KodCodeI lost all rows

- **Symptom.** v1 shard KodCodeI had 0 kept rows; all 8 executor shards failed.
- **Root cause.** `xl_exec.py` used `/dev/shm/claude_xlx_<job>_<shard>` as work dir. KodCodeH and KodCodeI ran on the same node
  at the same time, and H's cleanup deleted I's files.
- **Fix.** The work dir also hashes the output dir; KodCodeI re-executed (34,043 kept rows). Audit: every other shard had all
  summaries and no tracebacks. Results are keyed by name and language, so a collision can only lose rows, never pass a bad one.
- **Lesson.** Scratch dirs must be unique per output, not per job and shard index.

## 2026-11-30 - render_v2 E0c refused to overwrite the render_v1 receipt

- **Symptom.** The E0c step of `render_v2` stopped.
- **Root cause.** Receipts are keyed by group, and `render_v1` already had one for `code_xlate_kodcode`. The guard worked.
- **Fix.** The `render_v1` receipt was renamed `..._superseded_20261130` and E0c rerun.
- **Lesson.** A re-render of the same group needs the old receipt retired explicitly.

## 2026-11-30 - a wrong problem passed both A3 votes

- **Symptom.** By hand: a kept "longest increasing subsequence" problem returned `len(set(s))`; all six tests and both judge
  votes agreed with it.
- **Root cause.** Tests and reference shared the misreading, and the judge rationalised it.
- **Fix.** A4 differential test (`xl_diff.py`): an independent solution must agree with the reference on 20 fuzzed inputs.
- **Lesson.** A same-family LLM judge is a screen, not a proof; add an execution-based check that does not share the
  reference's reading.

## 2026-11-30 - pilot 2: JavaScript execution fell to 64%

- **Symptom.** JS execution pass dropped from 88% (pilot 1) to 64%.
- **Root cause.** Prompt v2 told the teacher not to copy the statement, and it then dropped the doc-comment lines, so the
  output no longer started with the prompt.
- **Fix.** Fall back to the signature line as the anchor (recovers 91 of 105 offline) and adjust the prompt wording.
- **Lesson.** Check every prompt change against every downstream parser rule.

## 2026-11-30 - duplicate pilot submission

- **Symptom.** Pilot 2 was submitted twice (65559915 and 65560066).
- **Root cause.** The submit command timed out locally after `sbatch` had already succeeded.
- **Fix.** 65560066 cancelled.
- **Lesson.** After a submit timeout, check `squeue` before resubmitting.

## 2026-11-30 - pilot 1: judge defects 12-21% despite 84-99% execution

- **Symptom.** Execution passed most rows, yet the judge flagged 12-21% (Java 62.5%).
- **Root cause.** (a) Wrong source problems: KodCode solutions and tests come from one model, so execution cannot catch a
  shared misreading. (b) Judge artefact for Java: it saw the prompt plus completion without the closing braces that live in
  the tests. (c) Teacher comments mentioning Python or thinking aloud (2-9.5%).
- **Fix.** A3 two-vote problem judge, teacher prompt v2 (no Python mentions, SKIP allowed), comment filter in `xl_exec.py`,
  judge v2 that sees the whole function and ignores fixed template parts.
- **Lesson.** Before trusting a judge's defect rate, read its rejects; part of it can be the judge's view of the data.
