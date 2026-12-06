#!/usr/bin/env python3
"""Translation factory stage A3 (Claude 623cf627, 2026-11-30): source-problem correctness screen.
Pilot 65556831 showed that ~13 % of KodCode problems have a Python reference that does not solve the stated problem (and
sometimes tests that encode the wrong answer, e.g. can_sort_with_k_reversals asserts [4,3,2,1], k=1 -> False although
one reversal sorts it). Execution cannot catch these because solution and tests share the misreading. Each problem is
judged once on the Python side, by two independent no-think calls (T0 and T0.7); the problem is dropped if either call
says the reference or any test is wrong, or the statement is ambiguous.
  make  STAGE_A_DIR OUT_PREFIX [--names FILE] [--start N --count M]  -> OUT_PREFIX.a.jsonl (run at T0), OUT_PREFIX.b.jsonl (T0.7)
        (gen_client_rw.py has one global temperature, so the two votes are two request files)
  parse OUT_DIR GEN_A.jsonl GEN_B.jsonl    -> src_verdicts.jsonl, keep.txt (problem names passing both votes), src_summary.json"""
import json, re, sys, collections

PROMPT = """You are checking a programming problem before it is used as training data.

Problem statement:
{Q}

Reference solution (Python):
```python
{PY}
```

Unit tests (each must hold):
```python
{T}
```

Answer three questions, each 1 (yes) or 0 (no):
- correct: the reference solution solves the problem exactly as stated, for every valid input (not just these tests).
- tests_ok: every test's expected value is what a correct solution of the stated problem returns.
- clear: the statement is unambiguous enough that a careful programmer would write a solution with the same behaviour.

Work it out carefully, then reply with one line of JSON only: {{"correct": 0 or 1, "tests_ok": 0 or 1, "clear": 0 or 1, "reason": "<at most 25 words>"}}"""


def make(A, out, names=None, start=0, count=None):
    probs = [json.loads(l) for l in open(f"{A}/problems.jsonl")]
    if names:
        keep = set(x.strip() for x in open(names) if x.strip())
        probs = [p for p in probs if p["file"][:-3] in keep]
    probs = probs[start:start + count if count else None]
    n = 0
    fa, fb = open(out + ".a.jsonl", "w"), open(out + ".b.jsonl", "w")
    if True:
        for p in probs:
            name = p["file"][:-3]
            q = "\n".join(x[4:] if x.startswith("    ") else x for x in p["doc"].split("\n")).strip()
            py = "".join(i + "\n" for i in p["imports"]) + p["sig"] + "\n" + p["canon"].rstrip()
            t = "\n".join(f"assert {p['fn']}({', '.join(c['args'])}) == {c['want']}" for c in p["cases"])
            msg = PROMPT.format(Q=q, PY=py, T=t)
            for v, f in (("a", fa), ("b", fb)):
                f.write(json.dumps(dict(id=f"{name}|src{v}", kind="xsrc", messages=[{"role": "user", "content": msg}],
                                        meta=dict(name=name, vote=v))) + "\n")
                n += 1
    fa.close(); fb.close()
    print("source judge requests", n, "problems", len(probs))


def parse(outdir, *gens):
    import os
    os.makedirs(outdir, exist_ok=True)
    votes = collections.defaultdict(dict)
    for l in (x for gen in gens for x in open(gen)):
        g = json.loads(l)
        name, v = g["id"].split("|")
        x = None
        m = re.search(r"\{[^{}]*\}", g.get("content") or "", re.S)
        if g.get("status") == "ok" and m:
            try:
                x = json.loads(m.group(0))
            except Exception:  # noqa: BLE001
                x = None
        votes[name][v] = x
    st = collections.Counter()
    keep = []
    with open(f"{outdir}/src_verdicts.jsonl", "w") as f:
        for name, vs in votes.items():
            ok = len(vs) == 2 and all(isinstance(x, dict) and x.get("correct") == 1 and x.get("tests_ok") == 1 and x.get("clear") == 1
                                      for x in vs.values())
            st["problems"] += 1; st["kept"] += ok
            for x in vs.values():
                if not isinstance(x, dict):
                    st["unparsed_votes"] += 1
                else:
                    for k in ("correct", "tests_ok", "clear"):
                        st[f"{k}_0"] += (x.get(k) == 0)
            if ok:
                keep.append(name)
            f.write(json.dumps(dict(name=name, votes=vs, keep=ok)) + "\n")
    open(f"{outdir}/keep.txt", "w").write("".join(n + "\n" for n in keep))
    st["keep_rate"] = round(st["kept"] / max(1, st["problems"]), 3)
    json.dump(dict(st), open(f"{outdir}/src_summary.json", "w"), indent=1)
    print(json.dumps(dict(st)))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "make":
        kw = {}
        for flag, key, cast in (("--names", "names", str), ("--start", "start", int), ("--count", "count", int)):
            if flag in a:
                i = a.index(flag); kw[key] = cast(a[i + 1]); del a[i:i + 2]
        make(a[1], a[2], **kw)
    else:
        parse(a[1], *a[2:])
