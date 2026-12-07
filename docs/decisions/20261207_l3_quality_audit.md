# 2026-12-07: passing its own test does not make an L3 row correct

**Question.** UltraData-Code L3 rows enter training when their own solution passes their own test. How many of those rows are right?

**Method.** Two blind reviews of 100 random rows each. The reviewers saw only the task and the answer, ran the code, and had to reproduce every claimed wrong solution.

| Sample | Defects | of them clear | Wrong solution | Main problem |
|---|---|---|---|---|
| Python rows as used in the LANA-Coder mixture (`cc_l3_py__le8k` 70, `cc_l3_py_codex__le8k` 30) | 38 / 100 | 26 | 20 | weak tests, wrong explanations, tasks that refer to a missing snippet |
| Teacher answer + repaired test, tier A (`LANA-Code-L3-Verified`, rendered as documents, not in training) | 21 / 100 | about 15-17 | 3-4 | task text: worked examples with wrong results, contradictory rules |

"Borderline" and "clear" are the reviewers' own labels. With 100 rows the 95% interval of the first number is roughly 29-48%.

**What follows.**
- Execution with the row's own test is necessary, not sufficient. The test and the solution come from the same generator and share its mistakes, and tests are often too weak.
- Simple text rules do not fix it. Rules for "missing snippet" references and thinking aloud hit 19 of the 100 training rows; the remaining 81 still hold 27 defects.
- Only Python was reviewed. The other languages come from the same generator and are unmeasured.
- `code_ultra_l3_exec` and `code_ultra_l3_exec_codex` are marked `partial`.

**Open.** A pilot tests a stronger route: the teacher corrects the task, repairs the test, writes a fresh answer, the row is executed with mutants, and two independent votes must pass.
The acceptance limit is 5% defects in a blind review of 100 rows. No mixture was changed.

**Decision (project lead, 2026-12-07):** the top-level rule gets a third condition. Two independent teacher votes on the statement and the
answer must both pass ([POLICIES.md](../../POLICIES.md)). `lana_de.verify` enforces it: `finalize` admits a row only with both votes, and a pipeline output
without votes is shown as `partial`. What happens to the L3 groups already in the LANA-Coder mixture is decided after the pilot.
