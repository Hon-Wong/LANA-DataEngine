#!/usr/bin/env python3
"""Translation factory stage G (Claude 623cf627, 2026-11-30; Han 「数据一定保精度 召回少点都行」): per-row judge gate.
Every row that would be rendered is judged twice by the judge-v2 prompt (xl_judge.PROMPT; votes at T0 and T0.7) and kept only if
both votes parse and give real = idiomatic = match = clean = 1. Before judging: problem-name filter (A4 ∩ A5 keep list), statements
transformed exactly as rendered (xl_render.target_problem: stdin / Python None dropped, true/false, target function name), exact duplicate code per language judged once (first in sorted file order); the
renderer keeps only ids in gate_pass.txt, so unjudged duplicates never reach the data.
  make  OUT_DIR KEEP_NAMES_CSV KEPT_GLOB [KEPT_GLOB ...]  -> OUT_DIR/gate_req.a.jsonl, gate_req.b.jsonl, gate_make.json
  parse OUT_DIR GEN_A GEN_B                                -> OUT_DIR/gate_pass.txt, gate_verdicts.jsonl, gate_summary.json"""
import collections, glob, importlib.util, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    s = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py")); m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m); return m


J, K, R = _load("xl_judge"), _load("xl_junk"), _load("xl_render")
KEYS = ["real", "idiomatic", "match", "clean"]


def make(out, keep_csv, globs):
    os.makedirs(out, exist_ok=True)
    keep = set(x.strip() for f in keep_csv.split(",") for x in open(f) if x.strip())
    st, seen = collections.Counter(), set()
    fa, fb = open(f"{out}/gate_req.a.jsonl", "w"), open(f"{out}/gate_req.b.jsonl", "w")
    for g in globs:
        for f in sorted(glob.glob(g)):
            for l in open(f):
                r = json.loads(l); st["rows"] += 1
                if r["name"] not in keep:
                    st["not_in_keep"] += 1; continue
                q = R.target_problem(r)  # the exact statement text of the rendered document
                if q is None:
                    st["stdin_or_none_dropped"] += 1; continue
                key = (r["lang"], re.sub(r"\s+", " ", r["completion"]).strip())
                if key in seen:
                    st["exact_dup_code"] += 1; continue
                seen.add(key)
                msg = J.PROMPT.format(L=J.NAMES[r["lang"]], Q=q, C=J.full_function(r).strip())
                row = json.dumps(dict(id=r["id"], kind=f"xgate_{r['lang']}", messages=[{"role": "user", "content": msg}],
                                      meta=dict(lang=r["lang"]))) + "\n"
                fa.write(row); fb.write(row); st["requests"] += 1
    fa.close(); fb.close()
    json.dump(dict(st), open(f"{out}/gate_make.json", "w"), indent=1)
    print(json.dumps(dict(st)))


def verdict(g):
    m = re.search(r"\{.*\}", g.get("content") or "", re.S)
    if g.get("status") != "ok" or not m:
        return None
    try:
        v = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        return None
    return v if isinstance(v, dict) and all(v.get(k) in (0, 1) for k in KEYS) else None


def parse(out, ga, gb):
    votes = collections.defaultdict(dict)
    for tag, gen in (("a", ga), ("b", gb)):
        for l in open(gen):
            g = json.loads(l); votes[g["id"]][tag] = verdict(g)
    st = collections.defaultdict(collections.Counter)
    keep = []
    with open(f"{out}/gate_verdicts.jsonl", "w") as f:
        for i, vs in votes.items():
            lang = i.split("|")[1]
            ok = len(vs) == 2 and all(v is not None and all(v[k] == 1 for k in KEYS) for v in vs.values())
            s = st[lang]; s["judged"] += 1; s["pass"] += ok
            for v in vs.values():
                if v is None:
                    s["unparsed_vote"] += 1
                else:
                    for k in KEYS:
                        s[f"{k}_0"] += (v[k] == 0)
            if ok:
                keep.append(i)
            f.write(json.dumps(dict(id=i, votes=vs, ok=ok)) + "\n")
    open(f"{out}/gate_pass.txt", "w").write("".join(i + "\n" for i in sorted(keep)))
    summ = {lang: dict(c, pass_rate=round(c["pass"] / max(1, c["judged"]), 3)) for lang, c in sorted(st.items())}
    json.dump(summ, open(f"{out}/gate_summary.json", "w"), indent=1)
    for lang, c in summ.items():
        print(lang, json.dumps(c))


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        parse(sys.argv[2], sys.argv[3], sys.argv[4])
