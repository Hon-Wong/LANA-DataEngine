#!/usr/bin/env python3
"""Rewrite v2 production executor (Claude 623cf627, 2026-11-28): follows the growing generation file instead of running once at the end.
Each node runs one copy for its hash shard of request ids (same sha1 % n rule as exec_rw2.py). Every --poll seconds: read the complete
new lines since the saved byte offset, keep rows with status ok and not truncated, parse them with exec_rw2.parse_row (v2.1), run the
batch through exec_runner_rw2.py in the same contained singularity call as exec_rw2.py (no network, /dev/shm work dir), append to
OUT/tasks.jsonl (parsed tasks) and OUT/results.jsonl, save the offset. When --stop-file exists, one last pass, then exit.
Counters (gen_error, gen_length, missing_block, ...) accumulate in OUT/stats.json. Resumable after a restart (offset + appended files).
Usage: exec_follow_rw2.py GEN_JSONL --out DIR --shard i/n [--workers 12] [--timeout 60] [--poll 300] --stop-file PATH"""
import argparse, collections, hashlib, json, os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exec_rw2 as E  # noqa: E402


def run_batch(tasks, a, work):
    for d in ("work", "tmp"):
        shutil.rmtree(os.path.join(work, d), ignore_errors=True)
        os.makedirs(os.path.join(work, d), exist_ok=True)
    with open(os.path.join(work, "work", "tasks.jsonl"), "w") as f:
        for t in tasks:
            f.write(json.dumps({k: t[k] for k in ("id", "lang", "solution", "tests")}) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SINGULARITY", "APPTAINER"))}
    cmd = ["singularity", "exec", "--cleanenv", "--containall", "--no-home", "--net", "--network", "none",
           "--no-mount", "hostfs,bind-paths", "--pwd", "/work", "--bind", HERE + ":/code:ro",
           "--bind", os.path.join(work, "work") + ":/work:rw", "--bind", os.path.join(work, "tmp") + ":/tmp:rw",
           E.SIF, "python3", "/code/exec_runner_rw2.py", "/work/tasks.jsonl", "/work/results.jsonl", str(a.workers), str(a.timeout)]
    rc = subprocess.run(cmd, env=env).returncode
    p = os.path.join(work, "work", "results.jsonl")
    return rc, ([json.loads(l) for l in open(p)] if os.path.exists(p) else [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gen"); ap.add_argument("--out", required=True); ap.add_argument("--shard", required=True)
    ap.add_argument("--workers", type=int, default=12); ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--poll", type=float, default=300); ap.add_argument("--stop-file", required=True)
    a = ap.parse_args()
    assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "allocated compute only"
    si, sn = (int(x) for x in a.shard.split("/"))
    os.makedirs(a.out, exist_ok=True)
    stp = os.path.join(a.out, "stats.json")
    st = json.load(open(stp)) if os.path.exists(stp) else {"offset": 0, "counts": {}, "batches": 0}
    cnt = collections.Counter(st["counts"])
    work = "/dev/shm/claude_rw2f_%s_%d" % (os.environ["SLURM_JOB_ID"], si)
    last = False
    while True:
        stop = os.path.exists(a.stop_file)
        tasks = []
        if os.path.exists(a.gen):
            with open(a.gen, "rb") as f:
                f.seek(st["offset"])
                buf = f.read()
            end = buf.rfind(b"\n") + 1
            for line in buf[:end].split(b"\n"):
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    cnt["bad_json"] += 1; continue
                if int(hashlib.sha1(r["id"].encode()).hexdigest(), 16) % sn != si:
                    continue
                cnt["rows"] += 1
                if r.get("status") != "ok":
                    cnt["gen_error"] += 1; continue
                if r.get("finish_reason") == "length":
                    cnt["gen_length"] += 1; continue
                t, why = E.parse_row(r)
                cnt[why] += 1
                if t:
                    tasks.append(t)
            new_off = st["offset"] + end
        else:
            new_off = st["offset"]
        if tasks:
            rc, res = run_batch(tasks, a, work)
            got = {r["id"] for r in res}
            with open(os.path.join(a.out, "tasks.jsonl"), "a") as f:
                for t in tasks:
                    f.write(json.dumps(t) + "\n")
            with open(os.path.join(a.out, "results.jsonl"), "a") as f:
                for r in res:
                    f.write(json.dumps(r) + "\n")
            cnt["executed"] += len(res); cnt["exec_missing"] += len(tasks) - len(got); cnt["runner_rc_nonzero"] += rc != 0
            for r in res:
                cnt["status_" + (("kept" if r["killed"] else "weak_tests") if r["passed"] else r["status"])] += 1
        st.update(offset=new_off, counts=dict(cnt), batches=st["batches"] + (1 if tasks else 0), utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        tmp = stp + ".tmp"; json.dump(st, open(tmp, "w"), indent=1); os.replace(tmp, stp)
        print(json.dumps(dict(shard=si, batch=len(tasks), **{k: st[k] for k in ("offset", "batches", "utc")})), flush=True)
        if last:
            break
        if stop:
            last = True  # one more pass after the stop file appeared
            continue
        time.sleep(a.poll)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
