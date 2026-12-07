# Pipeline directory and `pipeline.yaml` format

Every pipeline lives in `pipelines/<domain>/<stage>/<name>/` and is registered in `registry/pipelines.yaml`
under the id `<domain>.<stage>.<name>`.

```
pipelines/<domain>/<stage>/<name>/
  pipeline.yaml     steps, counts and edges (this format); the diagram is generated from it
  README.md         purpose, inputs, keep rules, outputs, how to run, decisions; contains the generated block
  LOG.md            incidents: Symptom / Root cause / Fix / Lesson, newest first
  scripts/          the code that produced the data, copied unchanged from where it ran
  scripts/SOURCES.md  for every script: original path, sha256, where it ran
```

After editing any `pipeline.yaml` or the registry, run `python3 tools/render_pipelines.py`. It rewrites the block
between `<!-- BEGIN GENERATED -->` and `<!-- END GENERATED -->` in the README and regenerates
`docs/pipelines.md`. `--check` validates without writing, which is what CI runs.

## Fields

| field | required | meaning |
|---|---|---|
| `id` | yes | `<domain>.<stage>.<name>`, must match the directory |
| `title` | yes | short human name |
| `domain`, `stage` | yes | see the taxonomy in the top-level README |
| `owner` | yes | owning session or person, e.g. `claude-623cf627` |
| `status` | yes | `planned`, `active`, `paused`, `frozen`, `superseded`, `retired`, `dormant` |
| `updated` | yes | date of the last change to the facts in this file |
| `summary` | yes | one or two sentences: what goes in, what comes out, why |
| `targets` | no | abilities or benchmarks the data is meant to improve (names only, no model scores) |
| `teacher` | no | generator / judge / verifier models used |
| `direction` | no | `LR` (default) or `TD` |
| `verification` | yes for `synth` and `post` | one entry per non-dropped output: the top-level rule in POLICIES.md (executed + verifiable cases + two votes); see below |
| `nodes` | yes | list, see below |
| `edges` | yes | list of `[from, to]` or `[from, to, "label"]` with node ids |

Node fields: `id` (unique within the file), `kind`, `label`, and optionally `count` (short text, with a unit),
`level` (required for `step` and `gate`), `tool` (component or script name shown under the label), `script`
(path relative to the pipeline directory, checked to exist), `group` (nodes with the same group are drawn in one
box), `dropped: true` (greyed out: a branch that was tried and removed), `ref` (for `pipeline` and `mixture`
nodes: a registered pipeline id; mixtures are registered as `<domain>.mix.<name>`), `note` (not drawn; for readers of the YAML).

| kind | drawn as | use |
|---|---|---|
| `input` | grey stadium | a raw source or an external dataset |
| `pipeline` | dashed blue box | output of another registered pipeline (`ref: <pipeline id>`); creates an edge in the overview |
| `step` | box coloured by `level` | a processing step |
| `gate` | orange box, thick border | a keep/drop decision (verification, judge, decontam); put the keep rule in `label` and the kept share in `count` |
| `output` | green cylinder | a dataset this pipeline produces (name as used by the trainer) |
| `mixture` | pink flag | a training mixture that consumes the outputs (`ref:` its registry id, e.g. `code.mix.lanacoder`) |

Processing levels (from the top-level plan): `L0` acquisition, `L1` format normalization, `L2` rule-based filtering,
exact/near dedup and decontamination, `L3` light model filtering, tagging or LLM judging, `L4` generative
refinement (rewrite), `L5` generation of new content (synthesis, CoT, trajectories).

Labels: keep them short (a few words); the full rule goes in `note` and the README. Counts: state the unit (`problems`, `files`, `rows`, `docs`, `B tokens`) and keep them to what the sources
support. Mark a count `~` when it is an estimate.

## Verification block

```yaml
verification:
  - output: o1                 # output node id
    status: pass               # pass | partial | fail | n/a
    executed: all              # all | upstream (answer already executed elsewhere) | sample | none | n/a
    cases: "tests pass twice; >= 1 semantic mutant fails"     # what makes a wrong answer fail
    negative_control: "mutant must fail per row"              # how the verifier was shown to reject wrong answers
    votes: {required: 2, coverage: all, judge: "Qwen3.8-Flash-Next, two samples", storage: work, path: W/<dir>/verify}   # or "n/a: <reason>"
    gap: "..."                 # what is missing for a full pass (optional)
    records:                   # per-row evidence (docs/schemas/lana-verify-v1.md)
      path: W/<dir>/verify
      schema: lana-verify-v1
      coverage: all            # all | kept-only | sample | none
      program: stored          # stored | in-row | reconstructible | none
      tests: stored            # stored | in-row | none
      logs: full               # full | truncated | status-only | none
      negative_control: stored # stored | result-only | none | n/a
      storage: work            # work | hf | scratch
```

A declared `pass` is shown as `partial` until `records` shows complete evidence for every row (coverage all, full logs,
tests and program kept, negative control stored, not on scratch). Outputs executed before 2026-12-06 set
`legacy: true` in `records` and keep their declared status; new executions use `lana_de.verify`. From 2026-12-07 on a `pass` also needs
`votes` with `required >= 2`, `coverage: all` and storage on WORK or Hugging Face, or `votes: "n/a: <reason>"` for data without a task statement.

`pass` requires every row executed (`all` or `upstream`) and a check that fails on a wrong answer. `sample` alone is
never `pass`. The README shows the table; the index shows the worst status per pipeline. Registry rows without a
directory may set `verified:` directly; `acquire`, `publish`, `eval`, `serve` and `tools` default to `n/a`.

## Example

```yaml
id: code.synth.example
title: Example exercise synthesis
domain: code
stage: synth
owner: claude-623cf627
status: frozen
updated: 2026-12-06
summary: Generate exercises with a teacher, keep those whose tests pass twice.
targets: [MultiPL-E]
teacher: Qwen3.8-Flash-Next (BF16)
nodes:
  - {id: seeds, kind: input, label: seed problems, count: 100k problems}
  - {id: gen, kind: step, level: L5, label: generate solution + tests, tool: gen_client.py, script: scripts/gen_client.py}
  - {id: run, kind: gate, level: L2, label: tests pass twice, count: 41% kept}
  - {id: dec, kind: gate, level: L2, label: 13-gram decontam vs all code benchmarks}
  - {id: out, kind: output, label: code_example, count: 1.2B tokens}
  - {id: mix, kind: mixture, label: LANA-Coder stage 2 v7+, ref: code.mix.lanacoder}
edges:
  - [seeds, gen]
  - [gen, run, 100k]
  - [run, dec, 41k]
  - [dec, out]
  - [out, mix]
```
