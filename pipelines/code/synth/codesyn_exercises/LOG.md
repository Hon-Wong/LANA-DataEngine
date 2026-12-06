# Incident log: code.synth.codesyn_exercises

Newest first.

## 2026-12-06: PHP assertions are disabled in the S3 executor image (no impact found)

- **Symptom.** An audit of a related multilingual pipeline found PHP tests whose failing `assert()` still exited 0.
- **Root cause.** The MultiPL-E evaluation image runs PHP 8.1 with `zend.assertions=-1`, which compiles `assert()` out.
  `exec_runner_ml.py` runs plain `php a.php`, so S3 used the same setting.
- **Fix.** None needed for this pipeline: S3 prompts require PHP and C# tests that throw on failure, and the audit found
  no kept S3 PHP or C# task that uses `assert` or `Debug.Assert`. Java already runs with `-ea`. Runner flags
  (`-d zend.assertions=1 -d assert.exception=1`) are to be added before any rerun.
- **Lesson.** Every executor is tested with a known-failing case per language (POLICIES item 8).

## 2026-12-01: MultiPL-E test harness inside `code_syn_s3` TS/JS documents

- **Symptom.** `code_syn_s3` entered LANA-Coder stage 2 with mix v7 at step 300566. At step 303500 the model began ending
  MultiPL-E TypeScript and JavaScript completions with `declare var require: any;` / `const assert = require('assert');`
  and assert lines. The evaluator appends the same declarations, so TypeScript failed with TS2451 ("Cannot redeclare
  block-scoped variable"). No checkpoint before step 300566 emitted the block. The change showed up in per-language
  failure types, not in the aggregate.
- **Root cause.** The S3 prompt told the teacher to start TypeScript tests with exactly the MultiPL-E prelude and to write
  JavaScript tests with `require('assert')`, and `decontam_render.py` rendered S3 documents as solution followed by tests.
  5,630 TypeScript and 2,899 JavaScript documents (18% of S3 characters) therefore ended with the harness. The block is
  short and always follows a closing brace, so about 0.13% of the mix for roughly 3k steps was enough to teach it. A probe
  of 59 code groups (two files each) found the harness only in `code_syn_s3`.
- **Fix.** `strip_s3_harness.py` cuts the harness and keeps the executed solution; documents without a clean, balanced
  solution are dropped (TS 5,561 kept / 69 dropped, JS 2,047 / 852, plus 1 JS document without a marker). The result is
  `code_syn_s3b` (35,907 documents). Mix v10 gives S3b the draw weight of S3 and sets S3 to 0; training accepted it on
  the resume from step 304000 (2026-12-01). The translation factory's solution-plus-tests template had the same design
  and was changed to render without tests before it was mixed.
- **Lesson.** Training documents must never contain an evaluation's own harness. Before a rendered group enters a mix,
  grep a sample of every template for harness markers (`declare var require`, `require('assert')`, `candidate`,
  `check(`, `function test(`). Keep tests out of documents, or put them in a clearly separate file that does not match
  any evaluation scaffold. After a mix change, compare failure types per language.

## 2026-11-26: production clients timed out; only 30% of requests were answered

- **Symptom.** In production job 65262511 most requests ended in client timeouts (S1: 29.5k timeouts against 10.8k
  successes); successful requests had a median latency of 2,111 s.
- **Root cause.** With thinking on and 48k new tokens, latency approached `gen_client.py`'s default 2,400 s request timeout.
- **Fix.** The three in-job clients were frozen (SIGSTOP) so the fleet stayed up, and new clients with `--timeout 7200`,
  seeded with the 59.6k successful rows, ran in the same allocation. The job reached its time limit on 2026-11-27 at
  05:13Z, so its built-in execution phase never ran. `dedupe_union.py` merged both client outputs (one row per request id)
  and `exec_prod2.sbatch` (job 65332438) executed and rendered them. 165,657 of 555,715 requests were answered.
- **Lesson.** Set the client timeout from pilot latency at the production token budget, and run execution as its own job
  so a stalled generation phase cannot block it.

## 2026-11-25: pilot truncation and executor bugs

- **Symptom.** In pilot job 65209737 (16k-token cap) only 147 of 2,783 S1 responses were parseable; Java kept 31 of 97
  and C# 140 of 231 S3 tasks.
- **Root cause.** S1 responses spent the budget on thinking. Java tests were assembled into one file with more than one
  public class (all 63 Java compile errors). C# was built with Mono `mcs`, which supports only C# 7.
- **Fix.** Production used thinking with 48k new tokens. Java assembly demotes non-`Main` public classes; C# is built
  with Roslyn `csc -langversion:latest` and `System.Numerics`. Pilot outputs were re-executed in job 65253256.
- **Lesson.** Pilot every language and kind at the production token budget before scaling up.
