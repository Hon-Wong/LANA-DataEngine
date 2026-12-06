#!/usr/bin/env python3
"""Claude 2026-10-09 (Han: sample a few thousand UltraData-Code L3 items and actually run reference solution + tests on
compute nodes; measure the pass rate). Python: solution + "\n\n" + test (module-level asserts) run by the veomni python;
C++: solution + test (test has its own includes and main with assert) compiled with g++ -std=c++17 -O2 (no NDEBUG).
Each item runs in its own temp dir and process group with RLIMIT_CPU 10 s, RLIMIT_AS 2 GiB, RLIMIT_FSIZE 50 MB and a
20 s wall timeout (whole group killed). Compute nodes only. Status: pass / assert_fail / error:<Exception> /
compile_error / timeout / no_assert (vacuous test: zero assert statements; also run). Writes items.jsonl + summary.json."""
import argparse, glob, json, os, random, re, resource, shutil, signal, subprocess, sys, tempfile, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

L3 = "/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code/data/UltraData-Code-L3"
PY = "/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python"
GXX = "/usr/bin/g++"


def limits():
    os.setsid()
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    resource.setrlimit(resource.RLIMIT_FSIZE, (50 << 20, 50 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


ERR_TAIL = int(os.environ.get("L3V_ERR_CHARS", "4000"))   # Han 10-10: keep error details for later filtering
OUT_TAIL = int(os.environ.get("L3V_OUT_CHARS", "1000"))


def run(cmd, cwd, timeout):
    """-> (returncode or None, stderr tail, stdout tail, timed_out, seconds)"""
    env = {"PATH": "/usr/bin:/bin", "HOME": cwd, "TMPDIR": cwd, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, preexec_fn=limits)
    try:
        out, err = p.communicate(timeout=timeout)
        return (p.returncode, err.decode("utf-8", "replace")[-ERR_TAIL:], out.decode("utf-8", "replace")[-OUT_TAIL:],
                False, round(time.time() - t0, 3))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        return (None, (err or b"").decode("utf-8", "replace")[-ERR_TAIL:], (out or b"").decode("utf-8", "replace")[-OUT_TAIL:],
                True, round(time.time() - t0, 3))


def check(item):
    """Run solution + test. Returns uuid/lang/file, status, n_assert and, for later filtering (Han 10-10): stage
    (compile / run), rc, timed_out, sec, err (stderr tail, L3V_ERR_CHARS) and out (stdout tail of failures, L3V_OUT_CHARS)."""
    lang, sol, test = item["lang"], item["solution"] or "", item["test"] or ""
    n_assert = len(re.findall(r"\bassert\b", test))
    # Han 2026-10-10: nothing may be written to compute-node /tmp; work dirs live in /dev/shm unless TMPDIR points elsewhere
    base = os.environ.get("TMPDIR") or ""
    if not base or base == "/tmp" or base.startswith("/tmp/"):
        base = "/dev/shm/l3v_" + os.environ.get("SLURM_JOB_ID", "x")
    os.makedirs(base, exist_ok=True)
    d = tempfile.mkdtemp(prefix="l3v_", dir=base)
    head = {k: item[k] for k in ("uuid", "lang", "file")}
    try:
        if lang == "py":
            open(f"{d}/prog.py", "w").write(sol + "\n\n" + test + "\n")
            stage = "run"
            rc, err, out, to, sec = run([PY, "-I", "prog.py"], d, 20)
        else:
            open(f"{d}/prog.cpp", "w").write(sol + "\n\n" + test + "\n")
            stage = "compile"
            rc, err, out, to, sec = run([GXX, "-std=c++17", "-O2", "-o", "prog", "prog.cpp"], d, 60)
            if to or rc != 0:
                return {**head, "status": "compile_error" if not to else "compile_timeout", "n_assert": n_assert,
                        "stage": stage, "rc": rc, "timed_out": to, "sec": sec, "err": err, "out": out}
            stage = "run"
            rc, err, out, to, sec = run(["./prog"], d, 20)
        if to:
            st = "timeout"
        elif rc == 0:
            st = "pass" if n_assert else "no_assert_pass"
        elif lang == "py":
            m = re.findall(r"^(\w+(?:Error|Exception|Exit|Interrupt))\b", err, re.M)
            st = "assert_fail" if (m and m[-1] == "AssertionError") else f"error:{m[-1] if m else 'rc' + str(rc)}"
        else:
            st = "assert_fail" if "Assertion" in err else f"error:rc{rc}"
        ok = st in ("pass", "no_assert_pass")
        return {**head, "status": st, "n_assert": n_assert, "stage": stage, "rc": rc, "timed_out": to, "sec": sec,
                "err": err, "out": "" if ok else out}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def sample(lang, n, seed):
    import pyarrow.parquet as pq
    rng = random.Random(seed)
    files = sorted(glob.glob(f"{L3}/{lang}/*.parquet"))
    picks = rng.sample(files, min(len(files), 40))
    per = n // len(picks) + 1
    items = []
    for f in picks:
        pf = pq.ParquetFile(f)
        g = rng.randrange(pf.metadata.num_row_groups)
        rows = pf.read_row_group(g, columns=["uuid", "solution", "test"]).to_pylist()
        for r in rng.sample(rows, min(per, len(rows))):
            items.append({**r, "lang": lang, "file": os.path.basename(f)})
    rng.shuffle(items)
    return items[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", nargs="+", default=["py", "cpp"])
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--procs", type=int, default=30)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if not os.environ.get("SLURM_JOB_ID"):
        sys.exit("refusing to execute dataset code outside a Slurm compute job")
    os.makedirs(a.out, exist_ok=True)
    items = [it for lang in a.langs for it in sample(lang, a.n, 20261009)]
    t0 = time.time(); res = []
    with ProcessPoolExecutor(a.procs) as ex, open(f"{a.out}/items.jsonl", "w") as fh:
        for r in ex.map(check, items, chunksize=4):
            res.append(r); fh.write(json.dumps(r) + "\n")
    summ = {}
    for lang in a.langs:
        rs = [r for r in res if r["lang"] == lang]
        c = Counter(r["status"] if not r["status"].startswith("error:") else "error" for r in rs)
        summ[lang] = {"n": len(rs), "pass_rate": round(100 * c["pass"] / len(rs), 2),
                      "pass_incl_no_assert": round(100 * (c["pass"] + c["no_assert_pass"]) / len(rs), 2),
                      "status": dict(c), "error_types": dict(Counter(r["status"] for r in rs if r["status"].startswith("error:")).most_common(12)),
                      "median_asserts": sorted(r["n_assert"] for r in rs)[len(rs) // 2]}
    summ["sec"] = round(time.time() - t0, 1)
    json.dump(summ, open(f"{a.out}/summary.json", "w"), indent=1)
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
