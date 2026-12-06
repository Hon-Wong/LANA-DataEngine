"""DSV41 judge prompt v1 for the rewrite line (Claude 623cf627, 2026-12-06; Han「先做第1项，用DSV41重判改写线」).
Criteria = the reject rules of the blind review of pilot 65434333
(rl_distill_notes/claude_data_breakthrough_20261128/rewrite_pilot2_65434333/blind_review.md), written as categories."""
FENCE = {"cpp": "cpp", "csharp": "csharp", "go": "go", "java": "java", "js": "javascript", "php": "php", "ts": "typescript"}

JUDGE_V1 = '''You are auditing one training document for a code model. It was made by rewriting a real source file (ORIGINAL) into a self-contained module (MODULE) plus a test program (TESTS). DESCRIPTION is the header text that introduces the module. The tests compile and pass, and at least one mutant of the module fails them. Decide whether this document is clean, trustworthy training data. Be strict: when in doubt, FAIL.

FAIL if any of these holds:
NOTE - a comment, string or doc text in DESCRIPTION, MODULE or TESTS that a normal developer would not write in this file: a reference to an earlier or original version or to what was removed or replaced ("the original ...", "originally designed for ...", "X is replaced with local definitions"); a reference to the rewriting task or its constraints ("since we cannot import", "to keep this self-contained", "appended to the solution", "the requirement says"); or the writer thinking aloud or correcting itself ("Let's", "wait", "we assume", "hmm", a comment that revises an earlier one). Present-tense design comments ("uses an injected clock", "standard library only") are fine.
HOLLOW - the main logic of ORIGINAL is gone: pushed behind an injected interface, a callback or the test's mock so that the module is a pass-through, replaced by fixed or sample values, or reduced to trivial getters and setters, while the names suggest it does the real work.
NOLOGIC - ORIGINAL has nothing real to compute (constant fixture data, UI boilerplate, transpiler output, commented-out code, a loader stub) and the module is correspondingly placeholder-like or only restates constants.
WRONG - the code is incorrect, or its documentation, comments or names promise behaviour the code does not have (including a bug kept from ORIGINAL and documented as correct), or it implements a protocol, format or algorithm incorrectly.
WEAKTEST - the tests could not tell a wrong implementation of the main functions from a right one: they only check types, non-null values, sizes or round trips (for example encrypt then decrypt), only exercise constructors or the mock, depend on wall-clock time, sleeping, randomness or locale, or skip the main functions.
IO - the module still needs the network, files, environment variables, user input, processes, databases or a real external service.
SECRET - it contains credentials, keys, tokens, passwords or personal data, copied from ORIGINAL or made up to look real.
FORMAT - DESCRIPTION is missing, is the whole module, or contains a draft or abandoned text.

Not by themselves reasons to fail: small changes of meaning from ORIGINAL that the documentation states and the tests check; fixing bugs of ORIGINAL; removing main or entry points; style (verbose comments, unused imports).

ORIGINAL:
```{fence}
{seed}
```

DESCRIPTION:
```
{prompt}
```

MODULE:
```{fence}
{solution}
```

TESTS:
```{fence}
{tests}
```

Check every category, then end your answer with exactly one final line: "VERDICT: PASS" or "VERDICT: FAIL: <CATEGORY>: <short reason>".'''


def build(row):
    return JUDGE_V1.format(fence=FENCE[row["lang"]], seed=row["seed"].rstrip(), prompt=(row.get("prompt") or "").rstrip(),
                           solution=row["solution"].rstrip(), tests=row["tests"].rstrip())
