# Incident log: L3 exercise execution verification

Newest first. Dates are 2026.

## 2026-11-28: C#/PHP job ranks exit 1 after a complete run

- **Symptom:** the C#/PHP execution job (65413823) finished in 1 h 27 min with all 463 units done, but some ranks
  exited with code 1.
- **Root cause:** PHP tests created read-only directories under the job's `/dev/shm` directory, so the final
  `rm -rf $TMPDIR` failed. The data was not affected.
- **Fix:** later sbatch files (`claude_l3x_pool.sbatch`, the E0c job) run `chmod -R u+w` before removing `TMPDIR`.
- **Lesson:** untrusted tests can leave trees that plain `rm` cannot delete. Judge a run by unit completeness, not by
  the job exit code.

## 2026-11-28: decontamination reference missed HumanEval-X Go

- **Symptom:** after the Go/C#/PHP freeze, the receipt noted that the decontamination references had no HumanEval-X
  Go solutions (only the HumanEval English prompts).
- **Root cause:** the 11-14 benchmark list (`lc_common.py`) did not include HumanEval-X, and Go was added later.
- **Fix:** a read-only scan with HumanEval-X prompts and solutions in five languages over the Go, Java and JS groups
  (jobs 65434595, 65435070). Hits were generic definitions and textbook functions; no rows dropped.
- **Lesson:** when a new language is added, check that the references cover every benchmark that tests that language.

## 2026-11-19: Codex half of the py/cpp rows not where expected

- **Symptom:** while re-rendering L3 rows as chat, the 6.62M rows of `code_ultra_l3_exec_codex` were missing from
  `UltraData-Code-L3-verified`.
- **Root cause:** Codex's 928 units were written to its own recovery output (`output_v1/units/*/emission_*/passing.parquet`
  on scratch, close to the 40-day purge), not to the shared directory used by Claude's runner.
- **Fix:** the chat builder got a switch for the Codex source and a separate chain. The frozen training group on work
  was never affected.
- **Lesson:** record where every part of a jointly built group lives, and keep a purge plan for scratch upstreams.

## 2026-10-31 and 2026-11-04: retry2 reported "alive" after it had finished

- **Symptom:** the monitor raised `l3_stale` on 10-31 (status file not updated since 02:22Z); later readouts said
  "L3 alive" for four days.
- **Root cause:** Codex's retry2 supervisor ends by design after a 4-day window. Its outputs had been at a fixed point
  since 10-31 03:31Z (3,557 admitted, all 19,092 witness shards complete). A fresh status file only meant the
  restarted supervisor was idling.
- **Fix:** wrote a completion marker in the retry2 directory, made the monitor skip `l3_stale` when the marker
  exists, and froze the output to work on 11-04.
- **Lesson:** measure progress by output counts, not heartbeat freshness. Read a supervisor's designed lifetime
  before treating its exit as a crash.

## 2026-11-02: first Java/Shell pilot wrote to compute-node /tmp

- **Symptom:** the first pilot (15:08Z) left about 45 small files in `/tmp` on lrdn1736 and an empty
  `/tmp/hsperfdata_root` on lrdn0538, against the project lead's no-`/tmp` rule.
- **Root cause:** tests write absolute `/tmp` paths and the JVM writes performance data to `/tmp` regardless of
  `TMPDIR`.
- **Fix:** every run moved into a user + network + mount namespace that bind-mounts the row's directory over `/tmp`;
  the JVM runs with `-XX:-UsePerfData`. The leftovers were listed for the project lead, because the agent's cleanup was blocked by
  the permission check.
- **Lesson:** `TMPDIR` does not stop programs from writing `/tmp`. Isolate `/tmp` before running untrusted tests.

## 2026-10-27: side-branch rows rejected by the answer parser

- **Symptom:** an audit of not-admitted rows found 22,548 answer-extraction and 705 format rejections, and an
  `execution_pending` label covering 26,751 failed witness runs plus 7,782 qualification failures.
- **Root cause:** C++ answers with one explicit `cpp` fence plus unlabeled example blocks were rejected as ambiguous.
  The `execution_pending` label named outcomes as if they were a queue.
- **Fix:** an isolated format-v2 recovery that accepts exactly one explicit C/C++ fence next to unlabeled examples,
  with all execution, native-length and dedup gates unchanged and dedup against earlier banks.
- **Lesson:** status labels must name outcomes. Measure parser strictness on real rejected responses.

## 2026-10-22: 73,065 withheld side-branch rows were not a queue

- **Symptom:** rows waiting as `execution_pending` looked unprocessed.
- **Root cause:** 51,623 were failed witness executions, 15,260 had unqualified tests and 6,182 failed the 32K
  full-fit rule, which counts the target twice (a 19,813-token answer does not fit 32K).
- **Fix:** a pending-recovery pass with fresh answers and fresh repaired tests, and a separate 64K cohort.
- **Lesson:** as above; also document how a length gate is computed before reading its rejections.

## 2026-10-19/20: last 15 C++ units of the original filter stalled

- **Symptom:** on 10-19 the union stood at 2,811 of 2,826 units; the first relaunch of the remaining 15 made no
  progress.
- **Root cause:** stale-claim races (several workers adopted the same old claim by mtime), then 32 GB steps that
  reached about 33.5 GB RSS and were killed, because workers forked the Arrow-loaded parent.
- **Fix:** a per-unit lifetime `flock`, multiprocessing `spawn`, 128 GB steps. The last unit (C++ part 156, row group
  6, 16,269 rows) finished in 7 min 29 s under Codex's bounded executor.
- **Lesson:** mtime-based stale claims race under load; use locks. Large units need memory headroom.

## 2026-10-19: millions of generator "errors" that were not requests

- **Symptom:** the side-branch generator logged millions of `not_sent_deadline` error records.
- **Root cause:** after its dispatch deadline the loop kept walking seed rows and wrote one error record per seed
  without sending a request.
- **Fix:** Codex patched the loop to stop at the deadline (`gen_prod.py` keeps a `.bak_codex_deadline_*` backup).
  These records are not model outputs and must not count as progress.
- **Lesson:** count only completed requests as progress.

## 2026-10-18: duplicate fleet relaunch by a stale session copy

- **Symptom:** 48 test-repair verify steps were running instead of 16, plus three closers of each kind and 88 failed
  git lanes.
- **Root cause:** an idle resumed copy of the same session had a background watcher that ran `relaunch_fleet.sh` a
  third time. Separately, `verify_worker_$J_$i.log` in that script parsed as the variable `J_`, so under `set -u` the
  script aborted there and the L2 verify workers never started.
- **Fix:** surplus steps cancelled, `${J}_$i` fixed, L2 verify workers started by hand, one session copy closed.
  Singleton locks had already prevented double generation.
- **Lesson:** after a restart, check for duplicate sessions before acting. Keep singleton locks on every producer.

## 2026-10-13: one malformed test stopped the side-branch verifier

- **Symptom:** Codex's L3 CPU verifier stopped.
- **Root cause:** a 367 KB original test with 6,563 nested conditional expressions made the Python parser raise
  `MemoryError`, reproducibly.
- **Fix:** the recovery isolated that one test, kept all 76,806 committed decisions and resumed.
- **Lesson:** parse untrusted tests in a bounded subprocess so one row cannot stop a worker.

## 2026-10-10: compute-node /tmp filled by another job

- **Symptom:** OJBench judging (job 59890912) filled a node's `/tmp` and hung for 4 h.
- **Root cause:** sandbox work directories defaulted to `/tmp`.
- **Fix:** The project lead's rule: nothing may be written to compute-node `/tmp`. `l3_verify.py` and every L3 sbatch file were
  switched to `/dev/shm/<tag>$SLURM_JOB_ID` (backups `*.bak_20261010_notmp`). The already running L3 production job
  59906178 still created one empty `/tmp/l3p59906178` directory at its end.
- **Lesson:** put the temp-path default in the shared sandbox code, not in each job script.
