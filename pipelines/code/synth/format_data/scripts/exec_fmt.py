#!/usr/bin/env python3
"""Host wrapper: run exec_runner_fmt.py in the BigCodeBench container (no network, /dev/shm work dirs), sharded by id hash.
Same container/binds as codesyn exec_s1.py. Writes OUT/results.jsonl, OUT/kept.jsonl (passed AND copy_killed), OUT/summary.json.
Usage: exec_fmt.py TASKS_JSONL --out OUT_DIR [--workers 28] [--timeout 60] [--shard i/n]"""
import argparse, hashlib, json, os, shutil, subprocess
from collections import Counter
BIG = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_eval_20261107/bigcode"
SIF = BIG + "/container/bigcodebench_evaluate_v024_amd64.sif"
HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks"); ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=28); ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--shard", default="0/1")
    a = ap.parse_args()
    si, sn = [int(x) for x in a.shard.split("/")]
    os.makedirs(a.out, exist_ok=True)
    tasks = [t for t in (json.loads(l) for l in open(a.tasks)) if int(hashlib.sha1(t["id"].encode()).hexdigest(), 16) % sn == si]
    work = "/dev/shm/claude_fmt_%s_%d" % (os.environ.get("SLURM_JOB_ID", "x"), os.getpid())
    for d in ("work", "tmp", "cache"):
        os.makedirs(os.path.join(work, d), exist_ok=True)
    with open(os.path.join(work, "work", "tasks.jsonl"), "w") as f:
        for t in tasks:
            f.write(json.dumps({k: t[k] for k in ("id", "cases", "expected", "solution", "copy_solution")}) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SINGULARITY", "APPTAINER"))}
    cmd = ["singularity", "exec", "--cleanenv", "--containall", "--no-home", "--net", "--network", "none",
           "--no-mount", "hostfs,bind-paths", "--pwd", "/work",
           "--bind", HERE + ":/code:ro", "--bind", BIG + "/runtime_assets:/assets:ro",
           "--bind", os.path.join(work, "work") + ":/work:rw", "--bind", os.path.join(work, "tmp") + ":/tmp:rw",
           "--bind", os.path.join(work, "cache") + ":/cache:rw",
           "--env", "HOME=/tmp,XDG_CACHE_HOME=/cache,NLTK_DATA=/assets/nltk_data,MPLBACKEND=Agg,PYTHONPATH=/code",
           SIF, "python3", "/code/exec_runner_fmt.py", "/work/tasks.jsonl", "/work/results.jsonl", str(a.workers), str(a.timeout)]
    rc = subprocess.run(cmd, env=env).returncode
    shutil.copy(os.path.join(work, "work", "results.jsonl"), os.path.join(a.out, "results.jsonl"))
    shutil.rmtree(work, ignore_errors=True)
    res = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(a.out, "results.jsonl"))}
    st = Counter()
    with open(os.path.join(a.out, "kept.jsonl"), "w") as f:
        for t in tasks:
            r = res.get(t["id"]); lay = t.get("layout", "?")
            if not r:
                st[lay + ":missing"] += 1; continue
            st[lay + (":pass" if r["passed"] else ":fail")] += 1
            if r["passed"] and not r["copy_killed"]:
                st[lay + ":copy_survives"] += 1
            if r["passed"] and r["copy_killed"]:
                st[lay + ":kept"] += 1; f.write(json.dumps(t) + "\n")
    s = dict(rc=rc, tasks=len(tasks), **st)
    json.dump(s, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps(s))


if __name__ == "__main__":
    main()
