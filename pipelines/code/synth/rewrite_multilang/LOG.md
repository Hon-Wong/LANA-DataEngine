# Incident log: multilingual signature-preserving rewrite

Newest first.

## 2026-12-06 - PHP assert() never ran in the executor

- **Symptom.** During the fresh blind audit, the PHP reviewer found a row whose `assert` expected an obviously wrong value,
  yet the row was recorded as passing.
- **Root cause.** The MultiPL-E evaluation container (`multipl_e_eval.sif`) runs PHP 8.1.2 with the default
  `zend.assertions=-1`: `assert()` is compiled out, so `assert(1 === 2)` continues and the script exits 0.
  `exec_runner_rw2.py` (and the S3 runner it copies) runs plain `php a.php`. Reproduced on a login node; with
  `-d zend.assertions=1 -d assert.exception=1` the same script throws `AssertionError` (rc 255).
- **Impact.** 308 of 9,555 PHP rows in the Flash-Next PASS set use `assert()`; 167 rely on it alone, so their "tests pass"
  and "mutant killed" results are not real checks. C#: 0 rows use `Debug.Assert`. Java already runs with `-ea`. Not
  affected: the translation factory (MultiPL-E throw-style tests), codesyn S3 (0 PHP/C# rows with assert), and the L3
  C#/PHP execution filter (already passes `-d zend.assertions=1`).
- **Fix.** Pending: re-execute the 308 rows with `-d zend.assertions=1 -d assert.exception=1` and drop failures before any
  admission. `scan_asserts.py` produced the counts.
- **Lesson.** An executor that silently disables checks makes failing tests pass. Every verifier states its flags and is
  tested with a deliberately failing assert before it is used: PHP with assertions on, C# compiled with `DEBUG;TRACE`
  when tests use `Debug.Assert`, Java with `-ea`, C/C++ without `-DNDEBUG`.

## 2026-12-06 - fresh blind audit: 20% defects after filter v3 and the Flash-Next judge

- **Symptom.** 140 fresh production rows (20 per language) reviewed blind with the pilot rules: 28 rejects (20.0%,
  CI about 14-27%). By language: cpp 6, csharp 6, php 7, java 3, js 3, ts 2, go 1. By category: NOTE 11, NOLOGIC 5,
  WRONG 4, WEAKTEST 3, IO 2, HOLLOW 1, FORMAT 1, SECRET 1.
- **Root cause.** The writer-note filter and the 7.1% estimate were tuned on the same 140 pilot rows; the estimate did not
  hold on fresh data. The Flash-Next judge (the writer's own model, T0, 256 tokens) did not catch the rest.
- **Fix.** These rows became the labelled set for a DSV41 re-judge (two votes, both must PASS): 2.0% defects among kept
  rows on this set. The full run waits for the project lead's decision.
- **Lesson.** Never report a filter's precision on the sample it was tuned on; hold out a fresh blind sample before
  production.

## 2026-12-04 - chunks 01-04 ran after the GPUs had been reassigned

- **Symptom.** Production chunks 01-04 started on 12-04 21:50Z and ran to 12-05 08:49Z (4 x 16 nodes, about 700
  node-hours), although the project lead had given all GPUs to the RL line on 12-02.
- **Root cause.** The jobs had been pending on normal QOS since 11-28 and were not cancelled when priorities changed.
- **Fix.** Disclosed in the shared ledger on 12-06; no synthesis jobs are queued now. The output (119,693 PASS rows) is kept.
- **Lesson.** When compute priorities change, review and cancel your own queued jobs at once.

## 2026-11-28 - smoke run lost to a task-launch failure

- **Symptom.** Smoke job 65437933 produced nothing: "Task launch ... Communication connection failure" on 5 of 8 nodes.
- **Root cause.** Node-level launch failure, not the pipeline.
- **Fix.** `prod_rw2.sbatch` retries the fleet launch 3 times and exits if no instance registers within 50 minutes. Smoke
  65442288 then passed end to end.
- **Lesson.** Every fleet job needs a launch retry and a readiness watchdog so a bad start does not idle the allocation.

## 2026-11-28 - pilot 2: 88 of 298 PHP answers lost by the parser

- **Symptom.** Many PHP answers were dropped as unparsable.
- **Root cause.** The block label ("SOLUTION", "TESTS") sat on the line after a leading `<?php`, which the parser did not
  expect.
- **Fix.** Parser v2.1 accepts the label after a leading `<?php` line.
- **Lesson.** Look at the raw output of every language before reading a pass rate.

## 2026-11-28 - pilot 2: writer notes passed the judge

- **Symptom.** Blind review of pilot 2: 21.4% rejects overall and 16.9% among judge-PASS rows; 12 of those 20 were writer
  notes ("the original ...", "X is replaced with ...", "requirement says TESTS is appended", "-> wait", "Let's").
- **Root cause.** Most notes were in the description block, which filter v2 did not scan.
- **Fix.** Filter v3 scans description, module and tests and adds the writer-note patterns.
- **Lesson.** Filters must cover every block that reaches the document.

## 2026-11-28 - pilot 1: half of the no-think rewrites were rejects

- **Symptom.** Blind spot check of 120 kept rows: no-think 28 of 55 rejects (51%) - simulated stand-ins, hard-coded returns,
  renamed or dropped names, deliberation inside tests, "original code" / "for training" comments, real I/O kept. Think mode
  4 of 65, at more than 10x the cost per good token. Bash was bad in both modes.
- **Root cause.** Partly our own prompt: it asked to "replace external dependencies ... with minimal in-file stand-ins" and
  mentioned "a code-training corpus". Seeds built around external systems had nothing real left to rewrite.
- **Fix.** v2: explicit keep-name list, no faked results, SKIP allowed for glue files, external-heavy seeds dropped, Bash
  dropped, seven text filters plus a judge.
- **Lesson.** Do not tell a writer model what the data is for, and do not ask it to fake what it cannot implement.

## 2026-11-28 - pilot 1: JS/TS tests could not load the module

- **Symptom.** JavaScript kept 2 of 149 rows; TypeScript had 104 compile errors.
- **Root cause.** No-think tests import the solution as a local module (`require('./solution')`, `import ... from
  './SOLUTION'`), but the executor concatenated everything into one file.
- **Fix.** `exec_runner_rw2.py`: two-file layout for JS/TS, C++ quoted-include drop, PHP tag/declare strip, stdin from
  `/dev/null`; the same generations re-executed (no-think kept 41.9%).
- **Lesson.** Run the executor on real model outputs for every language before judging the generator.

## 2026-11-28 - pilot 1: mutants that did not compile

- **Symptom.** The first-position mutation rule produced mutants that failed to compile, so "mutant killed" tested nothing.
- **Root cause.** In whole-file modules the first `<` is often a generic bracket such as `vector<int>`.
- **Fix.** `exec_runner_rw.py` (kept in `exec_runner_rw2.py`): skip `->`, `<-`, `=>` and comments, require a space before
  `<`/`>`, try the first and one random later site per operator, at most 8 mutants, stop at the first kill.
- **Lesson.** Check that mutants compile; a mutant that fails to build is not a test.
