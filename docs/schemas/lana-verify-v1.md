# lana-verify-v1: per-row execution and verification records (2026-12-06)

The top-level rule in [POLICIES.md](../../POLICIES.md) requires that every code-answer row is executed and checked by
verifiable cases, **and that the evidence is kept**. For every training row, we store whether it was executed,
the tests that verified it, the execution log and the verdict. This schema defines that record.

## Layout

The records sit next to the dataset they certify:

```
<dataset_dir>/verify/
  part_*.parquet        lana-verify-v1 rows (zstd); one row per execution run
  logs/<sha256>.gz      full stdout/stderr of runs whose output exceeded 1 MiB
  admitted.parquet      row-level decision for every dataset row (row_id, admitted, reason)
  verify_info.json      counts, verifier versions, environment digests, coverage, verifier self-test
  .complete             written last, only if coverage holds and the verifier self-test passed
```

- **Coverage:** every row of the dataset has at least one record. `verify_info.json` stores the result of the join
  check `dataset row ids ⊆ record row ids`. A dataset with incomplete coverage cannot enter a mixture.
- **Rejected rows:** records are kept for them too (verdict `fail` / `error` / `timeout`), so keep rates can be
  recomputed.
- **Storage:** on WORK or Hugging Face, never only on scratch, because scratch purges after 40 days.

## Fields (one row per run)

| field | type | meaning |
|---|---|---|
| schema_version | str | `"lana-verify-v1"` |
| row_id | str | id of the data row this run certifies; the same id is in the training parquet |
| dataset_id | str | dataset / trainer group, e.g. `code_syn_s1` |
| pipeline | str | pipeline id, e.g. `code.synth.codesyn_exercises` |
| run_kind | str | `main` (the answer under test), `repeat` (second run of "passes twice"), `negative_control` (mutant / known-wrong variant, which must fail) |
| run_index | int32 | 0, 1, ... within the row |
| executed | bool | the program actually ran (false for parse/compile refusal before execution; the reason goes in `verdict_reason`) |
| program | str | the exact source text that was executed (solution + tests as assembled) |
| program_sha256 | str | sha256 of `program` |
| tests | str | the verifiable test code or cases exactly as used (also inside `program`; kept separately for reading) |
| n_cases | int32 | number of test cases / input tuples |
| n_checks | int32 | number of checks (asserts, comparisons) in the tests |
| n_checks_reached | int32 or null | checks proven reached (witness), null if not measured |
| mutation | str or null | for `negative_control`: what was changed (e.g. `ast:compare@L12`, `copy_inputs`) |
| env | struct{image, image_sha256, runtime, runtime_version, flags} | container or interpreter, with the flags that matter (`zend.assertions=1`, `-d:DEBUG`, `-ea`, no `-O`) |
| command | str | the command line that ran |
| exit_code | int32 or null | process exit code |
| timed_out | bool | killed by the time limit |
| duration_s | float32 | wall time |
| stdout | str | full standard output (zstd-compressed in parquet) |
| stderr | str | full standard error |
| log_truncated | bool | true when a stream exceeds 1 MiB: its full text goes to `verify/logs/<sha256>.gz` and the inline field holds the first 64 KiB |
| log_ref | str or null | JSON object `{stream: path}` of the full logs when `log_truncated` |
| verdict | str | `pass`, `fail`, `error`, `timeout`, `skipped`; for `negative_control`, `fail` is the desired outcome |
| verdict_reason | str | short machine-readable reason (`assert_failed`, `compile_error`, `no_checks`, ...) |
| verifier | str | `<script>@<sha256[:12]>` of the runner that produced the verdict |
| ts | str | ISO 8601 UTC |

**Row-level decision:** a row is admitted only if all of these hold:
- every `main` and `repeat` run has verdict `pass`;
- `n_checks ≥ 1`;
- the `negative_control` runs are rejected (when the pipeline declares them): every one has verdict `fail` for known-wrong
  variants (`negative_control_rule="all"`, default), or at least one for sampled mutants (`"any"`), because a random mutant
  can be equivalent to the original. The rule used is stored in `verify_info.json`.

- both review votes are PASS and are about exactly the executed answer (from 2026-12-07 on, see "Votes").

The decision is stored in the dataset row's `stamps`, which links to the records.

## Votes (lana-vote-v1, from 2026-12-07 on)

`verify/votes_*.parquet`, one row per vote, at least two per row that execution admits:
`row_id`, `dataset_id`, `pipeline`, `vote_index`, `judge_model`, `sampling`, `statement`, `answer`, `prompt`, `reply`, `reasoning`,
`finish_reason`, `verdict` (`pass` / `fail`), `reason`, `judge_code`, `ts`.

- `lana_de.verify.review_prompt` is the standard prompt. The judge sees the statement and the answer only.
- `vote_record` derives the verdict from the reply. Anything but a finished reply whose last `VERDICT:` line says PASS is a fail.
- `finalize` (default `votes_required=2`) admits a row only with both votes and writes `.complete` only if no executed row lacks votes.
  `votes_required=0` needs `votes_na_reason`.

## Recording in pipeline.yaml

Each `verification` entry has a `records` field describing what exists for that output:

```yaml
records:
  path: W/<dir>/verify            # where the records live
  schema: lana-verify-v1          # or "legacy: <description>" for older formats
  coverage: all                   # all | kept-only | sample | none
  program: stored                 # stored | in-row | reconstructible | none
  tests: stored                   # stored | in-row | none
  logs: full                      # full | truncated | status-only | none
  negative_control: stored        # stored | result-only | none | n/a
  storage: work                   # work | hf | scratch
```

`tools/render_pipelines.py` shows an output as `pass` only if all of these hold:
- `coverage: all`, `logs: full`, `storage` is not `scratch`;
- tests and program are `stored` or `in-row`;
- `negative_control` is `stored` or `n/a`.

Otherwise a declared `pass` is shown as `partial`, with the missing items listed.

## Scope in time

The evidence rule applies to executions from 2026-12-06 on (project lead, 2026-12-06). Outputs executed before keep
their records as they are and set `legacy: true` in `records`; the renderer then shows their declared status. Their
files were copied off scratch to `W/claude_verify_legacy_20261206/sc/` (28,003 files, 29.5 GB, `SHA256SUMS`).

## Producing records: `lana_de.verify`

```python
from lana_de.verify import Env, RecordWriter, finalize, run_program, selftest, verifier_id

env = Env(image="multipl_e_eval.sif", image_sha256=SIF_SHA, runtime="php", runtime_version="8.1.2",
          flags="-d zend.assertions=1 -d assert.exception=1")
cmd = ["singularity", "exec", SIF, "php", "-d", "zend.assertions=1", "-d", "assert.exception=1", "{file}"]
ver = verifier_id(__file__)
shm = f"/dev/shm/xlate{os.environ['SLURM_JOB_ID']}"          # never /tmp on compute nodes
st = [selftest("php", command=cmd, env=env, workdir=shm, verifier=ver)]   # known-wrong answer must fail
w = RecordWriter(f"{out}/verify", prefix=f"w{worker}")
for row in rows:
    for kind, idx, prog, mut in [("main", 0, row.program, None), ("repeat", 1, row.program, None),
                                 ("negative_control", 2, row.mutant, row.mutation)]:
        w.add(run_program(row_id=row.id, dataset_id="code_xlate_php", pipeline="code.synth.xlate_factory",
                          run_kind=kind, run_index=idx, program=prog, tests=row.tests, n_cases=row.n_cases,
                          n_checks=row.n_checks, env=env, command=cmd, workdir=shm, filename="prog.php",
                          timeout_s=30, verifier=ver, mutation=mut, log_dir=f"{out}/verify/logs"))
w.close()
v = VoteWriter(f"{out}/verify")                      # two samples of the judge for every row that passed execution
for row, k, reply in judge_replies:                  # reply to review_prompt(row.statement, row.answer, "PHP 8.1", "php")
    v.add(vote_record(row_id=row.id, vote_index=k, statement=row.statement, answer=row.answer, reply=reply.text, ...))
v.close()
finalize(f"{out}/verify", all_candidate_ids, needs_negative_control=True, selftest=st)
```

- `run_program` captures stdout/stderr to files (each stream capped at 256 MiB; a run that hits the cap is an
  `error` with reason `output_limit`) and kills the whole process group on timeout.
- Rows refused before execution are recorded with `record_not_executed(..., reason=...)`.
- `selftest` has known-correct / known-wrong pairs for Python, PHP, Java, C#, C++, JavaScript, TypeScript, Go, Rust
  and shell. Each pair uses the language's own assertion mechanism, so `-O`, `zend.assertions=-1`, Java without `-ea`,
  C# without DEBUG and C++ with NDEBUG are caught.
- `python3 -m lana_de.verify.check <dir>/verify [--rows ids.txt]` validates a finished directory.
