#!/usr/bin/env python3
"""Rewrite-pilot execution = copy of codesyn exec_s3.py (sha 53b8edac) with two documented changes (Claude 623cf627 rewrite
agent, 2026-11-28): (1) --runner chooses the in-container runner (default exec_runner_rw.py, the multi-site mutant copy;
exec_runner_ml.py = the original S3 runner, run as a comparison); (2) the /dev/shm work dir is tagged claude_rw. parse_row()
(three fenced blocks, marker lines dropped, per-language test-shape checks) and the keep rule are unchanged.
v2 (Claude 623cf627, 2026-11-28 after pilot 65416418): parse_row accepts fence headers with labels ("```go: PROMPT") and picks
blocks by their PROMPT/SOLUTION/TESTS marker when present; SOLUTION+TESTS without a PROMPT block is accepted with an empty prompt.
Unlabelled output still needs 3 blocks (positional). v2.1 (after pilot 65434333, where 88 of 298 PHP answers had two blocks
labelled on the line after "<?php"): the label may sit on the line after a leading "<?php" line. Test-shape checks and the keep rule are unchanged; default runner = exec_runner_rw2.py.
Allocated compute only. Usage: exec_rw.py GEN_JSONL [...] --out OUT_DIR [--workers 24] [--timeout 60] [--shard i/n] [--runner R]"""
import argparse, collections, hashlib, json, os, re, shutil, subprocess

SIF = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112/containers/multipl_e_eval.sif"
HERE = os.path.dirname(os.path.abspath(__file__))
FENCE = re.compile(r"```([^\n`]*)\n(.*?)```", re.S)
LABEL = re.compile(r"\b(PROMPT|SOLUTION|TESTS?)\b", re.I)
MARK = re.compile(r"^\s*(//|#|--|/\*)?\s*(PROMPT|SOLUTION|TESTS)\b[^\n]*\n", re.I)


def parse_row(r):
    bl = FENCE.findall(r.get("content") or "")
    lab = {}
    for hdr, body in bl:  # label from the fence header or the block's first line (v2.1: after an optional leading <?php line)
        b2 = re.sub(r"\A\s*<\?php[^\n]*\n", "", body)
        first = b2.split("\n", 1)[0]
        m = LABEL.search(hdr) or (LABEL.search(first) if MARK.match(b2) else None)
        if m:
            lab.setdefault(m.group(1).upper().rstrip("S") if m.group(1).upper().startswith("TEST") else m.group(1).upper(), body)
    if "SOLUTION" in lab and "TEST" in lab:
        prompt, sol, tests = lab.get("PROMPT", ""), lab["SOLUTION"], lab["TEST"]
    elif len(bl) >= 3:
        prompt, sol, tests = [b for _, b in bl[:3]]
    else:
        return None, "missing_block"
    prompt, sol, tests = [MARK.sub("", b, count=1) for b in (prompt, sol, tests)]
    lang = (r.get("meta") or {}).get("lang")
    if not lang:
        return None, "no_lang"
    if len(sol.strip()) < 40 or len(tests.strip()) < 40:
        return None, "short"
    if lang == "go" and "func Test" not in tests:
        return None, "tests_shape"
    if lang == "java" and "class Main" not in tests:
        return None, "tests_shape"
    if lang == "csharp" and "Main(" not in tests:
        return None, "tests_shape"
    if lang in ("cpp",) and "main(" not in tests:
        return None, "tests_shape"
    return dict(id=r["id"], lang=lang, prompt=prompt.rstrip() + "\n", solution=sol.rstrip() + "\n", tests=tests.rstrip() + "\n",
                meta=r.get("meta")), "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gen", nargs="+"); ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=24); ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--shard", default="0/1"); ap.add_argument("--runner", default="exec_runner_rw2.py")
    a = ap.parse_args()
    assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "allocated compute only"
    si, sn = (int(x) for x in a.shard.split("/"))
    os.makedirs(a.out, exist_ok=True)
    stat = collections.Counter(); tasks = []
    for g in a.gen:
        for l in open(g):
            r = json.loads(l)
            if int(hashlib.sha1(r["id"].encode()).hexdigest(), 16) % sn != si:
                continue
            if r.get("status") != "ok":
                stat["gen_error"] += 1; continue
            if r.get("finish_reason") == "length":
                stat["gen_length"] += 1; continue
            t, why = parse_row(r)
            stat[why] += 1
            if t:
                tasks.append(t)
    work = "/dev/shm/claude_rw2_%s_%d" % (os.environ["SLURM_JOB_ID"], os.getpid())
    for d in ("work", "tmp"):
        os.makedirs(os.path.join(work, d), exist_ok=True)
    with open(os.path.join(work, "work", "tasks.jsonl"), "w") as f:
        for t in tasks:
            f.write(json.dumps({k: t[k] for k in ("id", "lang", "solution", "tests")}) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SINGULARITY", "APPTAINER"))}
    cmd = ["singularity", "exec", "--cleanenv", "--containall", "--no-home", "--net", "--network", "none",
           "--no-mount", "hostfs,bind-paths", "--pwd", "/work", "--bind", HERE + ":/code:ro",
           "--bind", os.path.join(work, "work") + ":/work:rw", "--bind", os.path.join(work, "tmp") + ":/tmp:rw",
           SIF, "python3", "/code/" + a.runner, "/work/tasks.jsonl", "/work/results.jsonl", str(a.workers), str(a.timeout)]
    rc = subprocess.run(cmd, env=env).returncode
    shutil.copy(os.path.join(work, "work", "results.jsonl"), os.path.join(a.out, "results.jsonl"))
    shutil.rmtree(work, ignore_errors=True)
    res = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(a.out, "results.jsonl"))}
    kept = 0; by = collections.Counter()
    with open(os.path.join(a.out, "kept.jsonl"), "w") as f:
        for t in tasks:
            r = res.get(t["id"])
            if not r:
                stat["exec_missing"] += 1; continue
            by[(t["lang"], r["status"] if not r["passed"] else ("kept" if r["killed"] else "weak_tests"))] += 1
            if r["passed"] and r["killed"]:
                kept += 1; f.write(json.dumps(t) + "\n")
    s = dict(rc=rc, tasks=len(tasks), kept=kept, **stat, by_lang={"%s:%s" % k: v for k, v in sorted(by.items())})
    json.dump(s, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps(s))


if __name__ == "__main__":
    main()
