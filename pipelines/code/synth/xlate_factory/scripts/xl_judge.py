#!/usr/bin/env python3
"""Translation factory stage E judge (Claude 623cf627, 2026-11-29). The judge is the same Flash-Next fleet at temperature 0
(no thinking), so it may be lenient on its own outputs; it is a screen, and a manual blind spot check on the Mac follows.
  make  KEPT.jsonl OUT_REQ.jsonl [--per-lang N]  -> judge requests (seeded sample per language)
  parse JUDGE_GEN.jsonl OUT_DIR                   -> verdicts.jsonl + judge_summary.json (defect rate per language)
Defect = any of real / idiomatic / match / clean is 0, or the verdict cannot be parsed."""
import json, random, re, sys, collections

NAMES = {"cpp": "C++", "java": "Java", "js": "JavaScript", "ts": "TypeScript", "php": "PHP", "cs": "C#", "sh": "Bash", "go": "Go"}
PROMPT = """You are reviewing training data for a code model. Below is a programming problem and a {L} solution that already passes its unit tests.

The imports, the class wrapper, the function name, the parameter and return types and the leading doc comment are fixed by the task format (generated automatically); do not judge them. Judge only the code the solver wrote inside the function.

Judge four properties, each 1 (yes) or 0 (no):
- real: the code implements the general algorithm for every valid input; it does not special-case particular inputs or outputs.
- idiomatic: the code reads like normal {L} written by a competent {L} programmer (reasonable use of the language's own constructs and standard library); 0 if it is awkward, Python-flavoured or uses non-existent APIs.
- match: the code does what the problem statement asks (names, inputs, outputs, edge cases mentioned in the statement).
- clean: no leftover Python syntax or comments mentioning Python, no debugging output, no commented-out code, no TODOs.

Problem:
{Q}

{L} solution:
```
{C}
```

Reply with one line of JSON only: {{"real": 0 or 1, "idiomatic": 0 or 1, "match": 0 or 1, "clean": 0 or 1, "reason": "<at most 20 words>"}}"""


def full_function(r):
    """prompt + completion + the closing braces that MultiPL-E keeps at the start of the tests (+ the class brace)."""
    close = []
    for line in r["tests"].split("\n"):
        if line.strip() in ("}", ""):
            close.append(line)
        else:
            break
    s = r["prompt"] + r["completion"].rstrip("\n") + "\n" + "\n".join(close).strip("\n")
    if r["lang"] in ("java", "cs") and "class Problem" in r["prompt"]:
        s = s.rstrip() + "\n}"
    return s


def make(kept, out, per):
    by = collections.defaultdict(list)
    for l in open(kept):
        r = json.loads(l); by[r["lang"]].append(r)
    n = 0
    with open(out, "w") as f:
        for lang, rs in sorted(by.items()):
            random.Random(20261130).shuffle(rs)
            for r in rs[:per]:
                q = "\n".join(x[4:] if x.startswith("    ") else x for x in r["problem"].split("\n"))
                msg = PROMPT.format(L=NAMES[lang], Q=q.strip(), C=full_function(r).strip())
                f.write(json.dumps(dict(id=r["id"], kind=f"xjudge_{lang}", messages=[{"role": "user", "content": msg}],
                                        meta=dict(lang=lang))) + "\n")
                n += 1
    print("judge requests", n)


def parse(gen, outdir):
    import os
    os.makedirs(outdir, exist_ok=True)
    st = collections.defaultdict(collections.Counter)
    with open(f"{outdir}/verdicts.jsonl", "w") as f:
        for l in open(gen):
            g = json.loads(l)
            lang = g["id"].split("|")[1]
            v = None
            m = re.search(r"\{.*\}", g.get("content") or "", re.S)
            if g.get("status") == "ok" and m:
                try:
                    v = json.loads(m.group(0))
                except Exception:  # noqa: BLE001
                    v = None
            keys = ["real", "idiomatic", "match", "clean"]
            ok = isinstance(v, dict) and all(v.get(k) in (0, 1) for k in keys)
            defect = (not ok) or any(v[k] == 0 for k in keys)
            s = st[lang]; s["judged"] += 1; s["defect"] += defect; s["unparsed"] += (not ok)
            if ok:
                for k in keys:
                    s[f"{k}_0"] += (v[k] == 0)
            f.write(json.dumps(dict(id=g["id"], lang=lang, verdict=v, defect=defect)) + "\n")
    summ = {lang: dict(c, defect_rate=round(c["defect"] / max(1, c["judged"]), 3)) for lang, c in st.items()}
    json.dump(summ, open(f"{outdir}/judge_summary.json", "w"), indent=1)
    for lang, c in sorted(summ.items()):
        print(lang, json.dumps(c))


if __name__ == "__main__":
    if sys.argv[1] == "make":
        a = sys.argv[2:]
        per = 200
        if "--per-lang" in a:
            i = a.index("--per-lang"); per = int(a[i + 1]); del a[i:i + 2]
        make(a[0], a[1], per)
    else:
        parse(sys.argv[2], sys.argv[3])
