# lana-verify-v1: per-row execution and verification records (2026-12-06)

The top-level rule in [POLICIES.md](../../POLICIES.md) requires that every code-answer row is executed and checked by
verifiable cases, **and that the evidence is kept**. For every training row, we store whether it was executed,
the tests that verified it, the execution log and the verdict. This schema defines that record.

## Layout

The records sit next to the dataset they certify:

```
<dataset_dir>/verify/
  part_*.parquet        lana-verify-v1 rows (zstd); one row per execution run
  verify_info.json      counts, verifier versions, environment digests, coverage check result
  .complete             written last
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
| log_truncated | bool | must be false; if a log exceeds 1 MiB the full text goes to `verify/logs/<sha256>.zst` and `stdout`/`stderr` hold the first 64 KiB |
| log_ref | str or null | path of the full log when `log_truncated` |
| verdict | str | `pass`, `fail`, `error`, `timeout`, `skipped`; for `negative_control`, `fail` is the desired outcome |
| verdict_reason | str | short machine-readable reason (`assert_failed`, `compile_error`, `no_checks`, ...) |
| verifier | str | `<script>@<sha256[:12]>` of the runner that produced the verdict |
| ts | str | ISO 8601 UTC |

**Row-level decision:** a row is admitted only if all of these hold:
- every `main` and `repeat` run has verdict `pass`;
- `n_checks ≥ 1`;
- every `negative_control` run has verdict `fail` (when the pipeline declares one).

The decision is stored in the dataset row's `stamps`, which links to the records.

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
