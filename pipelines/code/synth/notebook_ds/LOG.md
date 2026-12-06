# Incident log: code.synth.notebook_ds

Newest first.

## 2026-11-28: yield about 40 % below the pre-registration estimate

- **Symptom.** The pre-registration sample (3k rows) put the strict tier at ~22 % of `code_notebook` characters, about
  10B tokens. The frozen group has 19.67B of 150.76B characters (13 %), ~5.76B tokens.
- **Root cause.** The estimate was taken before decontamination. Decontamination with DS-1000 added removed 1,395,153 of
  the 3,936,825 selected notebooks (35 %), mostly through BigCodeBench hits on generic pandas / matplotlib idioms.
- **Fix.** None; the strict drop was kept because the data targets DS-1000 and BigCodeBench.
- **Lesson.** Estimate yield after decontamination on the pre-registration sample, especially when the target benchmark
  shares common library idioms with the data.

## 2026-11-28: the decontamination set had no DS-1000

- **Symptom.** The 11-14 benchmark list used by the code builders (13 benchmarks) did not contain DS-1000, the main
  target of this group.
- **Root cause.** The 11-14 list was assembled for the exercise and instruction pool and stops at BigCodeBench; why
  DS-1000 was left out is not recorded.
- **Fix.** `nb_build.py` appends DS-1000 (prompt, reference code, prompt + reference code for all 1,000 problems) as a
  14th benchmark at run time, with the same normalization and exemptions; the bench summary and reference hash are
  written to `work/bench.json`. Smoke test 65426397 on 2 files, full run 65426471.
- **Lesson.** Add a target benchmark to the shared decontamination list, not inside one builder: the CodeI/O builder of
  the same evening (`code.synth.exec_reasoning`) used the old list and needed a separate DS-1000 audit.
