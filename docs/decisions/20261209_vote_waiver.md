# 2026-12-09: every data set is checked against the clauses; votes can be waived below 2 % defects

**Decision (project lead, 2026-12-09):** the data sets of a mixture are gone through one by one, and each has to guarantee the
clauses of [POLICIES.md](../../POLICIES.md). For executed data whose measured defect rate is below 2 %, the two votes may be waived.

**How the 2 % is measured:** blind review of at least 200 random rows that execution admitted, with the usual instructions (the
reviewer runs code where possible and does not know where a row comes from). Every defect counts, borderline ones too. At most 3
defects in 200 rows. The rule is fixed before the rows are read.

**Reason for trying it with `code_sft_codeio`:** a row asks for the output of a given program on a given input, or for an input that
gives a given output. Execution proves the value itself. Votes on 4.0 M rows would cost about 13 B teacher tokens and could only find
faults in the reasoning text or in the problem text, so their share is measured first. The execution of every row with complete
records started on 2026-12-09.

**Result for `code_sft_codeio` (same day):** 3,889,142 of 4,042,851 rows pass the execution. In the blind review none of 200 admitted
rows has a wrong final value, but 35 have a defect (17.5 %; 13 clear): a false statement in the reasoning that is never corrected (27),
a problem text that disagrees with the program (7), a program that needs the network (1). The limit is 3, so the votes are **not**
waived. Execution checks the value, not the text around it.

## State of the LANA-Coder mixture on that day

47 of its 82 data sets show code as an answer (60 % of the tokens). None of them met every clause: 22 % of the mixture had been
executed by our pipelines, and two votes on statement and answer existed for none. The benchmark list used for decontamination lacked
LBPP for every set and DS-1000 for the sets built before 2026-11-28.

**Correction of the audit of 2026-12-06:** `code_nemotron_v3match_nd` was counted there as synthetic code answers. It is source code
recovered from repositories and outside the execution rule.
