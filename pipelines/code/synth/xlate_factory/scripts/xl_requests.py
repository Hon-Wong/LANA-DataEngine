#!/usr/bin/env python3
"""Translation factory stage C requests (Claude 623cf627, 2026-11-29). One teacher request per (problem, language): the
target-language prompt from stage B (signature + doc comment, MultiPL-E translator output) plus the Python reference
solution; the teacher must return the complete code starting with the prompt verbatim. No thinking (short outputs).
Rows: {id, kind, messages, meta} for gen_client_rw.py. usage: xl_requests.py STAGE_A_DIR STAGE_B_DIR OUT.jsonl [--per-lang N] [langs]"""
import json, re, sys

# one match per translated assertion line (cpp/java assert(, cs Debug.Assert(, js/ts assert.x(, sh [[ $(candidate, php deep_equal, go table rows)
ASSERT_RX = re.compile(r"^\s*(assert\(|Debug\.Assert\(|assert\.\w+\(|\[\[ \$\(candidate|if \(!?deep_equal\(candidate\(|if \(candidate\(|\{ actual: candidate\()", re.M)

NAMES = {"cpp": ("C++", "cpp"), "java": ("Java", "java"), "js": ("JavaScript", "javascript"), "ts": ("TypeScript", "typescript"),
         "php": ("PHP", "php"), "cs": ("C#", "csharp"), "sh": ("Bash", "bash"), "go": ("Go", "go")}
SYSTEM = "You are an expert programmer who writes correct, idiomatic, self-contained code."
USER = """Translate the reference Python solution below into idiomatic {L}.

Rules:
- Output the COMPLETE {L} code: start by copying the given {L} code exactly as it is (every line, including its comment lines, unchanged), then write the function body and close the function.
- Keep all logic inside the given function: do not define helper functions, classes or global variables after it, and do not add a main function, tests, prints or example usage.
- Use only the {L} standard library. Write natural {L} (use its own idioms and library functions), not a line-by-line copy of the Python.
- Never hard-code answers for particular inputs; the function must work for every valid input described in the problem.
- Comments: only brief ones where they help a reader of the {L} code. Do not copy the problem statement into comments, and never mention Python, the reference solution or this translation.
- If you believe the reference solution does not solve the problem, reply with the single word SKIP instead of code.
- Reply with one ```{F} code block and nothing else.

Reference Python solution:
```python
{PY}
```

{L} code to complete:
```{F}
{P}
```"""

argv = sys.argv[1:]
per = None
keep = None
if "--keep" in argv:  # stage-A3 source-judge survivors (one problem name per line)
    i = argv.index("--keep"); keep = set(x.strip() for x in open(argv[i + 1]) if x.strip()); del argv[i:i + 2]
if "--per-lang" in argv:
    i = argv.index("--per-lang"); per = int(argv[i + 1]); del argv[i:i + 2]
A, B, out = argv[0], argv[1], argv[2]
langs = argv[3:] or ["cpp", "java", "js", "ts", "php", "cs", "sh"]
probs = {}
for l in open(f"{A}/problems.jsonl"):
    d = json.loads(l)
    probs[d["file"][:-3]] = d
n = 0
weak = {}
with open(out, "w") as f:
    for lang in langs:
        k = 0
        for l in open(f"{B}/{lang}.jsonl"):
            r = json.loads(l)
            p = probs.get(r["name"])
            if p is None or (keep is not None and r["name"] not in keep):
                continue
            if len(ASSERT_RX.findall(r["tests"])) != len(p["cases"]):  # translators drop untranslatable asserts
                weak[lang] = weak.get(lang, 0) + 1
                continue
            py = "".join(i + "\n" for i in p["imports"]) + p["sig"] + "\n" + p["canon"].rstrip() + "\n"
            L, F = NAMES[lang]
            msg = USER.format(L=L, F=F, PY=py.rstrip(), P=r["prompt"].rstrip("\n"))
            f.write(json.dumps(dict(id=f"{r['name']}|{lang}", kind=f"xlate_{lang}",
                                    messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": msg}],
                                    meta=dict(name=r["name"], lang=lang, question_id=p["question_id"]))) + "\n")
            k += 1; n += 1
            if per is not None and k >= per:
                break
        print(lang, k, "skipped_weak_tests", weak.get(lang, 0))
print("total", n)
