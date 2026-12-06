#!/usr/bin/env python3
"""Full re-judge requests (vote 0 only; vote 1 is added by judge_client_seq.py when vote 0 is PASS) for every production row of
rewrite v2prod chunks 00-04, except rows that already have both votes in the given output files (calibration audit, probe).
usage: build_full.py V2PROD_DIR OUT_JSONL DONE_OUT1.jsonl [DONE_OUT2.jsonl ...]"""
import collections, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prompt_dsv41j import build  # noqa: E402

v2, out = sys.argv[1], sys.argv[2]
votes = collections.defaultdict(set)
for p in sys.argv[3:]:
    if os.path.exists(p):
        for line in open(p):
            r = json.loads(line)
            votes[r["rid"]].add(r["vote"])
skip = {k for k, v in votes.items() if v >= {0, 1}}
n = s = 0
with open(out + ".tmp", "w") as fo:
    for c in ["00", "01", "02", "03", "04"]:
        jd = [d for d in os.listdir(os.path.join(v2, "chunk_" + c)) if d.startswith("job_")][0]
        rows = [json.loads(l) for l in open(os.path.join(v2, "chunk_" + c, jd, "filter", "final.jsonl"))]
        for lang in sorted({r["lang"] for r in rows}):
            want = {r["seed_id"] for r in rows if r["lang"] == lang}
            seeds = {}
            for line in open(os.path.join(v2, "chunk_" + c, "seeds", "seeds_%s.jsonl" % lang)):
                d = json.loads(line)
                if d["id"] in want:
                    seeds[d["id"]] = d["text"]
            for r in rows:
                if r["lang"] != lang:
                    continue
                if r["id"] in skip:
                    s += 1
                    continue
                it = dict(lang=lang, seed=seeds[r["seed_id"]], prompt=r.get("prompt") or "", solution=r["solution"], tests=r["tests"])
                fo.write(json.dumps(dict(id=r["id"] + "#v0", rid=r["id"], vote=0, src="full", lang=lang, chunk=c,
                                         messages=[{"role": "user", "content": build(it)}])) + "\n")
                n += 1
os.replace(out + ".tmp", out)
print(json.dumps(dict(requests=n, skipped_already_judged=s)))
