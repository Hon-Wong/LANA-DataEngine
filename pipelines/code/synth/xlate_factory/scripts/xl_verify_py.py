#!/usr/bin/env python3
"""Translation factory stage A2 (Claude 623cf627, 2026-11-30): the Python reference must pass every extracted case.
Needed since extraction v2 resolves names bound in the test functions (a mis-resolved case would otherwise reach the
teacher as a wrong test). Each problem is rendered exactly as the MultiPL-E original (xl_extract.render) plus a call
of test_check(), and run in its own subprocess under /dev/shm with a 10 s timeout, 4 GB address-space limit, no stdin,
isolated mode. Compute node only (executes dataset code).
usage: xl_verify_py.py XL_EXTRACT_PY STAGE_A_DIR [STAGE_A_DIR ...] [--workers 28] [--python PY]
writes <dir>/verify_keep.txt and <dir>/verify.json"""
import importlib.util, json, os, resource, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

argv = sys.argv[1:]
nw, py = 28, sys.executable
for flag in ("--workers", "--python"):
    if flag in argv:
        i = argv.index(flag); v = argv[i + 1]; del argv[i:i + 2]
        if flag == "--workers":
            nw = int(v)
        else:
            py = v
assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "executes dataset code: compute only"
spec = importlib.util.spec_from_file_location("xx", argv[0])
xx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xx)
root = tempfile.mkdtemp(prefix="claude_xlv_", dir="/dev/shm")


def limits():
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    os.setsid()


def run(p):
    d = tempfile.mkdtemp(dir=root)
    f = os.path.join(d, "prob.py")
    open(f, "w").write(xx.render(p) + "\n\nif __name__ == '__main__':\n    test_check()\n")
    try:
        r = subprocess.run([py, "-I", f], cwd=d, stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                           preexec_fn=limits, env={"PATH": "/usr/bin:/bin", "HOME": d})
        ok, why = r.returncode == 0, (r.stderr.decode(errors="replace").strip().splitlines() or [""])[-1][:120]
    except subprocess.TimeoutExpired:
        ok, why = False, "timeout"
    shutil.rmtree(d, ignore_errors=True)
    return p["file"][:-3], ok, why


try:
    for A in argv[1:]:
        probs = [json.loads(l) for l in open(f"{A}/problems.jsonl")]
        with ThreadPoolExecutor(nw) as ex:
            res = list(ex.map(run, probs))
        keep = [n for n, ok, _ in res if ok]
        fails = {}
        for _, ok, why in res:
            if not ok:
                k = why.split(":")[0][:40]
                fails[k] = fails.get(k, 0) + 1
        open(f"{A}/verify_keep.txt", "w").write("".join(n + "\n" for n in keep))
        st = dict(problems=len(probs), passed=len(keep), fail_kinds=dict(sorted(fails.items(), key=lambda x: -x[1])[:12]))
        json.dump(st, open(f"{A}/verify.json", "w"), indent=1)
        print(A, json.dumps(st), flush=True)
finally:
    shutil.rmtree(root, ignore_errors=True)
