#!/usr/bin/env python3
"""S1/S2 parse + contained execution (Claude 623cf627, 2026-11-23). Allocated compute only (generated code never runs on a
login node). Parses teacher outputs (three fenced blocks: PROMPT / SOLUTION / TESTS), checks structure, then runs
exec_runner.py inside the BigCodeBench evaluation container with no network and /dev/shm work dirs.
Output: OUT_DIR/parsed.jsonl (all rows with parse status), OUT_DIR/results.jsonl (execution), OUT_DIR/kept.jsonl
(passed twice and at least one mutant killed), OUT_DIR/summary.json.
Usage: exec_s1.py GEN_JSONL [GEN_JSONL ...] --out OUT_DIR [--kind s1|s2] [--workers 24] [--timeout 60] [--shard i/n]"""
import argparse, ast, collections, hashlib, json, os, re, shutil, subprocess, sys

BIG = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_eval_20261107/bigcode"
SIF = BIG + "/container/bigcodebench_evaluate_v024_amd64.sif"
HERE = os.path.dirname(os.path.abspath(__file__))
FENCE = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.S)


def blocks(text):
    out = {}
    for b in FENCE.findall(text or ""):
        first = b.lstrip().split("\n", 1)[0].strip()
        m = re.match(r"#\s*(PROMPT|SOLUTION|TESTS|PROBLEM|CASES|EXPECTED)\b", first)
        if m and m.group(1) not in out:
            out[m.group(1)] = b.lstrip().split("\n", 1)[1] if "\n" in b.lstrip() else ""
    return out


def top_function(src):
    tree = ast.parse(src)
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    return fns, tree


def parse_row(r):
    b = blocks(r.get("content"))
    if not all(k in b for k in ("PROMPT", "SOLUTION", "TESTS")):
        return None, "missing_block"
    try:
        pf, _ = top_function(b["PROMPT"] + "\n    pass\n")
        sf, stree = top_function(b["SOLUTION"])
        ast.parse(b["TESTS"])
    except SyntaxError:
        return None, "syntax"
    if len(pf) != 1 or len(sf) < 1:
        return None, "function_count"
    fname = pf[0].name
    if fname not in {f.name for f in sf}:
        return None, "name_mismatch"
    target = [f for f in sf if f.name == fname][0]
    doc = ast.get_docstring(target) or ""
    if len(doc) < 80 or "Requirements" not in doc:
        return None, "docstring"
    if "class TestCases" not in b["TESTS"] or fname not in b["TESTS"]:
        return None, "tests_shape"
    if re.search(r"\b(requests\.(get|post)|urlopen|socket\.connect|smtplib\.SMTP\()", b["SOLUTION"] + b["TESTS"]) and \
            "mock" not in b["TESTS"]:
        return None, "network"
    return dict(id=r["id"], fname=fname, prompt=b["PROMPT"].rstrip() + "\n", solution=b["SOLUTION"].rstrip() + "\n",
                tests=b["TESTS"].rstrip() + "\n", meta=r.get("meta")), "ok"


def parse_row_s2(r):
    import difflib
    b = blocks(r.get("content"))
    if not all(k in b for k in ("PROBLEM", "CASES", "SOLUTION", "EXPECTED")):
        return None, "missing_block"
    cases = [c.strip() for c in re.split(r"^#\s*---\s*case\s*\d+\s*---\s*$", b["CASES"], flags=re.M) if c.strip()]
    if len(cases) != 3:
        return None, "case_count"
    try:
        for c in cases:
            ast.parse(c)
        st, et = ast.parse(b["SOLUTION"]), ast.parse(b["EXPECTED"])
    except SyntaxError:
        return None, "syntax"
    assigned = lambda tree, name: any(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store) for n in ast.walk(tree))
    if not assigned(st, "result") or not assigned(et, "expected"):
        return None, "result_var"
    if difflib.SequenceMatcher(None, b["SOLUTION"], b["EXPECTED"]).ratio() > 0.9:
        return None, "expected_copies_solution"
    if len(b["PROBLEM"].split()) < 30:
        return None, "problem_short"
    if re.search(r"(read_csv|read_excel|open)\(\s*['\"]", "\n".join(cases) + b["SOLUTION"]) and "io.StringIO" not in "\n".join(cases):
        return None, "file_io"
    return dict(id=r["id"], mode="s2", problem=b["PROBLEM"].strip() + "\n", cases=cases, solution=b["SOLUTION"].rstrip() + "\n",
                expected=b["EXPECTED"].rstrip() + "\n", meta=r.get("meta")), "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gen", nargs="+"); ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=24); ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--shard", default="0/1", help="i/n: keep rows with sha1(id) % n == i")
    ap.add_argument("--kind", default="s1", choices=["s1", "s2"])
    a = ap.parse_args()
    si, sn = (int(x) for x in a.shard.split("/"))
    assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "allocated compute only"
    os.makedirs(a.out, exist_ok=True)
    stat = collections.Counter(); tasks = []
    with open(os.path.join(a.out, "parsed.jsonl"), "w") as f:
        for g in a.gen:
            for l in open(g):
                r = json.loads(l)
                if int(hashlib.sha1(r["id"].encode()).hexdigest(), 16) % sn != si:
                    continue
                if r.get("status") != "ok":
                    stat["gen_error"] += 1; continue
                if r.get("finish_reason") == "length":
                    stat["gen_length"] += 1; continue
                t, why = (parse_row if a.kind == "s1" else parse_row_s2)(r)
                stat[why] += 1
                f.write(json.dumps(dict(id=r["id"], parse=why)) + "\n")
                if t:
                    tasks.append(t)
    work = "/dev/shm/claude_codesyn_%s_%d" % (os.environ["SLURM_JOB_ID"], os.getpid())
    for d in ("work", "tmp", "cache"):
        os.makedirs(os.path.join(work, d), exist_ok=True)
    with open(os.path.join(work, "work", "tasks.jsonl"), "w") as f:
        for t in tasks:
            f.write(json.dumps({k: t[k] for k in ("id", "mode", "fname", "solution", "tests", "cases", "expected") if k in t}) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SINGULARITY", "APPTAINER"))}
    cmd = ["singularity", "exec", "--cleanenv", "--containall", "--no-home", "--net", "--network", "none",
           "--no-mount", "hostfs,bind-paths", "--pwd", "/work",
           "--bind", HERE + ":/code:ro", "--bind", BIG + "/runtime_assets:/assets:ro",
           "--bind", os.path.join(work, "work") + ":/work:rw", "--bind", os.path.join(work, "tmp") + ":/tmp:rw",
           "--bind", os.path.join(work, "cache") + ":/cache:rw",
           "--env", "HOME=/tmp,XDG_CACHE_HOME=/cache,NLTK_DATA=/assets/nltk_data,MPLBACKEND=Agg",
           SIF, "python3", "/code/exec_runner.py", "/work/tasks.jsonl", "/work/results.jsonl", str(a.workers), str(a.timeout)]
    rc = subprocess.run(cmd, env=env).returncode
    shutil.copy(os.path.join(work, "work", "results.jsonl"), os.path.join(a.out, "results.jsonl"))
    shutil.rmtree(work, ignore_errors=True)
    res = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(a.out, "results.jsonl"))}
    kept = 0
    with open(os.path.join(a.out, "kept.jsonl"), "w") as f:
        for t in tasks:
            r = res.get(t["id"])
            if not r:
                stat["exec_missing"] += 1; continue
            stat["exec_pass" if r["passed"] else "exec_fail"] += 1
            if r["passed"] and not r["killed"]:
                stat["weak_tests"] += 1
            if r["passed"] and r["killed"]:
                kept += 1; f.write(json.dumps(t) + "\n")
    s = dict(rc=rc, tasks=len(tasks), kept=kept, **stat)
    json.dump(s, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps(s))


if __name__ == "__main__":
    main()
