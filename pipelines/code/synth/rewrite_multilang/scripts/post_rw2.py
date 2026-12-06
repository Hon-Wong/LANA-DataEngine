#!/usr/bin/env python3
"""Rewrite v2 production post-processing (Claude 623cf627, 2026-11-28) = analyze_rw2.py's kept-row logic, parallel, for one production
job: tasks/results come from exec_follow_rw2.py shards (OUT/follow/shard_*/), generation rows from OUT/gen_nothink.jsonl. A task is kept
when it passed twice and killed a mutant (unchanged keep rule), then decontam_render.py's rules (exact prompt / any shared 13-token window
with the benchmark index, unchanged) drop contaminated rows, then the rendered document (render_s3) is tokenized (Nemotron-3 v3).
Writes OUT/analysis/kept_nothink.jsonl (same row format as analyze_rw2.py, so filter_rw2.py runs unchanged) and OUT/analysis/yield.json
(per-language counts, kept tokens, fleet throughput via analyze_rw2.throughput). Text only; nothing is executed.
Usage: post_rw2.py OUT_DIR [--procs 30]"""
import argparse, collections, glob, json, os, sys
from multiprocessing import get_context

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import decontam_render as dr  # noqa: E402
from analyze_rw2 import throughput, TOK  # noqa: E402

_G = {}


def init():
    from tokenizers import Tokenizer
    _G["tk"] = Tokenizer.from_file(TOK)


def check(t):
    idx, prompts = _G["idx"], _G["prompts"]
    full, prompt = dr.task_text("rw", t)
    if " ".join(dr.norm_tokens(prompt)) in prompts:
        return t["id"], "decontam_exact", 0
    if dr.grams(dr.norm_tokens(full)) & idx:
        return t["id"], "decontam_13gram", 0
    return t["id"], "kept", len(_G["tk"].encode(dr.render_s3(t), add_special_tokens=False).ids)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--procs", type=int, default=30)
    a = ap.parse_args()
    tasks, res = {}, {}
    for d in sorted(glob.glob(os.path.join(a.out, "follow", "shard_*"))):
        for l in open(os.path.join(d, "tasks.jsonl")) if os.path.exists(os.path.join(d, "tasks.jsonl")) else []:
            t = json.loads(l); tasks[t["id"]] = t
        for l in open(os.path.join(d, "results.jsonl")) if os.path.exists(os.path.join(d, "results.jsonl")) else []:
            r = json.loads(l); res[r["id"]] = r
    gen = {}
    for l in open(os.path.join(a.out, "gen_nothink.jsonl")):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r["id"] not in gen or r.get("status") == "ok":
            gen[r["id"]] = {k: r.get(k) for k in ("status", "finish_reason", "usage", "instance", "t0", "t1", "meta")}
    c = collections.defaultdict(collections.Counter)
    for g in gen.values():
        lang = (g.get("meta") or {}).get("lang"); c[lang]["returned"] += 1
        if g.get("status") != "ok":
            c[lang]["gen_error"] += 1
        elif g.get("finish_reason") == "length":
            c[lang]["gen_truncated"] += 1
    cand = []
    for tid, t in tasks.items():
        lang = t["lang"]; c[lang]["parse_ok"] += 1
        r = res.get(tid)
        if not r:
            c[lang]["exec_missing"] += 1; continue
        if not r["passed"]:
            c[lang]["exec_" + r["status"]] += 1; continue
        if not r["killed"]:
            c[lang]["weak_tests"] += 1; continue
        cand.append(t)
    idx, prompts, nfiles = dr.build_index()
    _G.update(idx=idx, prompts=prompts)
    os.makedirs(os.path.join(a.out, "analysis"), exist_ok=True)
    ntok = collections.Counter()
    with get_context("fork").Pool(a.procs, initializer=init) as pool, open(os.path.join(a.out, "analysis", "kept_nothink.jsonl"), "w") as f:
        for tid, why, n in pool.imap_unordered(check, cand, chunksize=64):
            t = tasks[tid]; lang = t["lang"]; c[lang][why] += 1
            if why == "kept":
                ntok[lang] += n
                g = gen.get(tid, {})
                f.write(json.dumps(dict(t, mode="nothink", tokens=n, seed_id=tid.split("_", 1)[1],
                                        completion_tokens=(g.get("usage") or {}).get("completion_tokens"))) + "\n")
    rows = [dict(g, id=i) for i, g in gen.items()]
    y = dict(decontam_index_files=nfiles, table={"%s:nothink" % k: dict(v, kept_tokens=ntok[k]) for k, v in sorted(c.items()) if k},
             throughput={"nothink": throughput(rows)},
             completion_tokens=sum((g.get("usage") or {}).get("completion_tokens", 0) for g in gen.values() if g.get("status") == "ok"))
    json.dump(y, open(os.path.join(a.out, "analysis", "yield.json"), "w"), indent=1)
    print(json.dumps(dict(kept=sum(v["kept"] for v in c.values()), kept_tokens=sum(ntok.values()), completion_tokens=y["completion_tokens"])))


if __name__ == "__main__":
    main()
