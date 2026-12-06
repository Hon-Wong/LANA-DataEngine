#!/usr/bin/env python3
"""Split rewrite v2 production requests into chunks (Claude 623cf627, 2026-11-28). Requests are shuffled with a fixed seed (languages
mixed evenly), cut into chunks of --chunk-size, and each chunk gets the layout analyze/filter expect: OUT/chunk_XX/requests/
requests_nothink.jsonl and OUT/chunk_XX/seeds/seeds_<lang>.jsonl (only that chunk's seeds). Usage: split_chunks_rw2.py ALL_DIR OUT --chunk-size N"""
import argparse, collections, json, os, random

ap = argparse.ArgumentParser()
ap.add_argument("all"); ap.add_argument("out"); ap.add_argument("--chunk-size", type=int, default=250000)
a = ap.parse_args()
reqs = [l for l in open(os.path.join(a.all, "requests", "requests_nothink.jsonl"))]
random.Random(20261130).shuffle(reqs)
seeds = {}
for f in os.listdir(os.path.join(a.all, "seeds")):
    if f.startswith("seeds_") and f.endswith(".jsonl"):
        for l in open(os.path.join(a.all, "seeds", f)):
            seeds[json.loads(l)["id"]] = l
summary = {}
for k in range(0, len(reqs), a.chunk_size):
    name = "chunk_%02d" % (k // a.chunk_size)
    d = os.path.join(a.out, name)
    os.makedirs(os.path.join(d, "requests"), exist_ok=True); os.makedirs(os.path.join(d, "seeds"), exist_ok=True)
    part = reqs[k:k + a.chunk_size]
    by = collections.defaultdict(list)
    with open(os.path.join(d, "requests", "requests_nothink.jsonl"), "w") as f:
        for l in part:
            f.write(l)
            r = json.loads(l)
            sid = r["id"].split("_", 1)[1]
            by[r["meta"]["lang"]].append(seeds[sid])
    for lang, ls in by.items():
        with open(os.path.join(d, "seeds", "seeds_%s.jsonl" % lang), "w") as f:
            f.writelines(ls)
    summary[name] = {lang: len(ls) for lang, ls in sorted(by.items())}
json.dump(summary, open(os.path.join(a.out, "chunks.json"), "w"), indent=1)
print(json.dumps(summary))
