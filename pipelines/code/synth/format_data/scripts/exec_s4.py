#!/usr/bin/env python3
"""Host side of S4: parse teacher outputs (4 named fenced blocks), run exec_runner_s4.py in the BigCodeBench container
(no network, /dev/shm work dirs), sharded by id hash. Writes OUT/kept.jsonl (passed and, for single, mutant killed).
Usage: exec_s4.py GEN_JSONL REQ_JSONL --out OUT_DIR [--workers 28] [--timeout 10] [--shard i/n]"""
import argparse, hashlib, json, os, re, shutil, subprocess
from collections import Counter
BIG = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_eval_20261107/bigcode"
SIF = BIG + "/container/bigcodebench_evaluate_v024_amd64.sif"
HERE = os.path.dirname(os.path.abspath(__file__))
FENCE = re.compile(r"^```[ \t]*(\w*)[^\n]*\n(.*?)^```[ \t]*$", re.S | re.M)
NAMES = ("STATEMENT", "SOLUTION", "ENCODE", "DECODE")


def parse(content):
    b = {}
    for _, body in FENCE.findall(content or ""):
        lines = body.split("\n")
        m = re.match(r"^\s*#\s*(STATEMENT|SOLUTION|ENCODE|DECODE)\b", lines[0]) if lines else None
        if m and m.group(1) not in b:
            b[m.group(1)] = "\n".join(lines[1:]).strip("\n") + "\n"
    return b if all(k in b for k in NAMES) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gen"); ap.add_argument("req"); ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=28); ap.add_argument("--timeout", type=float, default=10)
    ap.add_argument("--shard", default="0/1")
    a = ap.parse_args()
    si, sn = [int(x) for x in a.shard.split("/")]
    os.makedirs(a.out, exist_ok=True)
    meta = {}
    for l in open(a.req):
        r = json.loads(l)
        if int(hashlib.sha1(r["id"].encode()).hexdigest(), 16) % sn == si:
            meta[r["id"]] = r["meta"]
    st, tasks, seen = Counter(), [], set()
    for l in open(a.gen):
        r = json.loads(l)
        if r["id"] not in meta or r["id"] in seen:
            continue
        seen.add(r["id"])
        if r.get("status") != "ok":
            st["gen_error"] += 1; continue
        if r.get("finish_reason") == "length":
            st["gen_length"] += 1; continue
        b = parse(r.get("content"))
        if not b:
            st["parse_fail"] += 1; continue
        m = meta[r["id"]]
        if re.search(r"\bopen\(|__import__|subprocess|os\.system", b["SOLUTION"] + b["ENCODE"] + b["DECODE"]):
            st["unsafe"] += 1; continue
        tasks.append(dict(id=r["id"], layout=m["layout"], fname=m["fname"], cases=m["cases"], source=m["source"],
                          statement=b["STATEMENT"], solution=b["SOLUTION"], encode=b["ENCODE"], decode=b["DECODE"]))
    work = "/dev/shm/claude_s4_%s_%d" % (os.environ.get("SLURM_JOB_ID", "x"), os.getpid())
    for d in ("work", "tmp", "cache"):
        os.makedirs(os.path.join(work, d), exist_ok=True)
    with open(os.path.join(work, "work", "tasks.jsonl"), "w") as f:
        for t in tasks:
            f.write(json.dumps(t) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SINGULARITY", "APPTAINER"))}
    cmd = ["singularity", "exec", "--cleanenv", "--containall", "--no-home", "--net", "--network", "none",
           "--no-mount", "hostfs,bind-paths", "--pwd", "/work", "--bind", HERE + ":/code:ro",
           "--bind", os.path.join(work, "work") + ":/work:rw", "--bind", os.path.join(work, "tmp") + ":/tmp:rw",
           "--bind", os.path.join(work, "cache") + ":/cache:rw", "--env", "HOME=/tmp,XDG_CACHE_HOME=/cache",
           SIF, "python3", "/code/exec_runner_s4.py", "/work/tasks.jsonl", "/work/results.jsonl", str(a.workers), str(a.timeout)]
    rc = subprocess.run(cmd, env=env).returncode
    shutil.copy(os.path.join(work, "work", "results.jsonl"), os.path.join(a.out, "results.jsonl"))
    shutil.rmtree(work, ignore_errors=True)
    res = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(a.out, "results.jsonl"))}
    with open(os.path.join(a.out, "kept.jsonl"), "w") as f:
        for t in tasks:
            r = res.get(t["id"])
            if not r:
                st["exec_missing"] += 1; continue
            if not r["passed"]:
                st["fail:" + r["why"].split(":")[0]] += 1; continue
            if t["layout"] == "single" and not r["killed"]:
                st["single_mutant_survives"] += 1; continue
            st["kept_" + t["layout"]] += 1
            f.write(json.dumps(t) + "\n")
    s = dict(rc=rc, tasks=len(tasks), **st)
    json.dump(s, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps(s))


if __name__ == "__main__":
    main()
