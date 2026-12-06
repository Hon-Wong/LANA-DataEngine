#!/usr/bin/env python3
"""Translation factory stage A7 (Claude 623cf627, 2026-11-30): cross-family problem vote. Every Flash-Next judgement in the factory
(A3 votes, A4 independent solver, G gate) comes from the teacher's own family, and KodCode/OCI themselves are model-generated, so
shared misreadings survive. MiniMax-M3.1-Flash (BF16, adaptive thinking) answers the A3 prompt once at T0; the problem is kept only
if the verdict parses and correct = tests_ok = clear = 1 (unparsed / length-capped -> dropped). Pilot 65580942: 2,000 problems that
had passed both Flash-Next votes and A4 -> 58 rejected; hand check of 8: 3 real reference bugs/efficiency, 2 ambiguous statements,
3 MiniMax errors (two from missing typing imports in the shown code, hence the import line below).
  make  OUT_DIR --dir A_DIR:KEEP[,KEEP...] [--dir ...]   candidates = problems in A_DIR ∩ every KEEP file, minus xl_junk.JUNK
        statements and xl_render.target_problem drops -> OUT_DIR/mm_req.jsonl, candidates.txt, make.json
  parse OUT_DIR GEN.jsonl                                -> OUT_DIR/mm_keep.txt, mm_verdicts.jsonl, mm_summary.json"""
import collections, importlib.util, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    s = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py")); m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m); return m


SJ, K, R = _load("xl_srcjudge"), _load("xl_junk"), _load("xl_render")


def make(out, dirs):
    os.makedirs(out, exist_ok=True)
    st, cands = collections.Counter(), []
    with open(f"{out}/mm_req.jsonl", "w") as f:
        for spec in dirs:
            A, keeps = spec.split(":", 1)
            sets = [set(x.strip() for x in open(k if os.path.isabs(k) else os.path.join(A, k)) if x.strip()) for k in keeps.split(",")]
            for l in open(f"{A}/problems.jsonl"):
                p = json.loads(l); nm = p["file"][:-3]; st["problems"] += 1
                if not all(nm in s for s in sets):
                    continue
                st["in_keeps"] += 1
                if K.JUNK.search(p["doc"]):
                    st["junk"] += 1; continue
                if R.target_problem(dict(problem=p["doc"], python_sig=p["sig"], prompt="f(", lang="x", id=nm)) is None:
                    st["target_problem_drop"] += 1; continue
                q = "\n".join(x[4:] if x.startswith("    ") else x for x in p["doc"].split("\n")).strip()
                py = "from typing import *\n" + "".join(i + "\n" for i in p["imports"]) + p["sig"] + "\n" + p["canon"].rstrip()
                t = "\n".join(f"assert {p['fn']}({', '.join(c['args'])}) == {c['want']}" for c in p["cases"])
                f.write(json.dumps(dict(id=f"{nm}|mm", kind="xmm", messages=[{"role": "user", "content": SJ.PROMPT.format(Q=q, PY=py, T=t)}],
                                        meta=dict(name=nm))) + "\n")
                cands.append(nm); st["requests"] += 1
    open(f"{out}/candidates.txt", "w").write("".join(n + "\n" for n in cands))
    json.dump(dict(st), open(f"{out}/make.json", "w"), indent=1)
    print(json.dumps(dict(st)))


def parse(out, gen):
    st, keep = collections.Counter(), []
    with open(f"{out}/mm_verdicts.jsonl", "w") as fv:
        for l in open(gen):
            g = json.loads(l); nm = g["id"].split("|")[0]; st["rows"] += 1
            st["finish_" + str(g.get("finish_reason"))] += 1
            m = re.search(r"\{[^{}]*\}", g.get("content") or "", re.S); v = None
            if g.get("status") == "ok" and m:
                try:
                    v = json.loads(m.group(0))
                except Exception:  # noqa: BLE001
                    v = None
            ok = isinstance(v, dict) and all(v.get(k) == 1 for k in ("correct", "tests_ok", "clear"))
            if not isinstance(v, dict):
                st["unparsed"] += 1
            else:
                for k in ("correct", "tests_ok", "clear"):
                    st[k + "_0"] += v.get(k) == 0
            st["accept" if ok else "reject"] += 1
            if ok:
                keep.append(nm)
            fv.write(json.dumps(dict(name=nm, verdict=v, ok=ok)) + "\n")
    open(f"{out}/mm_keep.txt", "w").write("".join(n + "\n" for n in sorted(keep)))
    st["keep_rate"] = round(st["accept"] / max(1, st["rows"]), 4)
    json.dump(dict(st), open(f"{out}/mm_summary.json", "w"), indent=1)
    print(json.dumps(dict(st)))


if __name__ == "__main__":
    if sys.argv[1] == "make":
        a = sys.argv[3:]
        dirs = [a[i + 1] for i in range(len(a)) if a[i] == "--dir"]
        make(sys.argv[2], dirs)
    else:
        parse(sys.argv[2], sys.argv[3])
