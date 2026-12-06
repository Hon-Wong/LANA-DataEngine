"""In-container check for S4 stdin tasks (Claude 623cf627, 2026-11-27). Kept when:
 (1) the reference function (verified L3 source) gives results for every literal case;
 (2) the SOLUTION program reproduces expected_output(results) on encode(cases): SINGLE one input per case, MULTI all cases
     at once and in reverse order (first input line must be the case count);
 (3) the statement's Sample Input 1 / Sample Output 1 is reproduced by the SOLUTION;
 (4) SINGLE only: the multi-test template mutant (first line read as T, solution looped T times) fails on some test.
Usage: python3 exec_runner_s4.py TASKS.jsonl RESULTS.jsonl WORKERS [TIMEOUT_S]"""
import copy, json, math, multiprocessing as mp, os, re, signal, subprocess, sys, tempfile


class Alarm(Exception):
    pass


def _alarm(*_):
    raise Alarm()


def same(out, exp):
    a, b = out.split(), exp.split()
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        try:
            fx, fy = float(x), float(y)
        except ValueError:
            return False
        if not math.isclose(fx, fy, rel_tol=1e-6, abs_tol=1e-6):
            return False
    return True


def run(path, inp, timeout):
    try:
        p = subprocess.run(["python3", path], input=inp, capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, p.stdout, p.stderr[-300:]
    except subprocess.TimeoutExpired:
        return False, "", "timeout"


SAMPLE = re.compile(r"Sample Input 1\s*\n\s*\n(.*?)\n\s*\n\s*Sample Output 1\s*\n\s*\n(.*?)(?:\n\s*\n|\Z)", re.S)


def check(args):
    t, timeout = args
    res = dict(id=t["id"], passed=False, killed=None, why="")
    signal.signal(signal.SIGALRM, _alarm)
    try:
        signal.alarm(30)
        ns = {"__name__": "ref"}
        exec(t["source"], ns)
        f = ns[t["fname"]]
        cases = [tuple(c) for c in t["cases"]]
        results = [f(*copy.deepcopy(c)) for c in cases]
        ne = {"__name__": "enc"}
        exec(t["encode"] + "\n\n" + t["decode"], ne)
        enc, dec = ne["encode"], ne["expected_output"]
        if t["layout"] == "single":
            tests = [(enc([c]), dec([r])) for c, r in zip(cases, results)]
        else:
            tests = [(enc(cases), dec(results)), (enc(cases[::-1]), dec(results[::-1]))]
            for inp, _ in tests:
                first = inp.strip().split("\n", 1)[0].strip()
                if first != str(len(cases)):
                    res["why"] = "multi_first_line"; return res
        signal.alarm(0)
    except Alarm:
        res["why"] = "ref_or_encode_timeout"; return res
    except Exception as e:
        signal.alarm(0)
        res["why"] = "ref_or_encode_error: " + repr(e)[:120]; return res
    m = SAMPLE.search(t["statement"])
    if not m:
        res["why"] = "no_sample"; return res
    d = tempfile.mkdtemp(prefix="s4_", dir="/tmp")
    sol = os.path.join(d, "sol.py")
    open(sol, "w").write(t["solution"])
    for inp, exp in tests + [(m.group(1).strip() + "\n", m.group(2))]:
        ok, out, err = run(sol, inp if inp.endswith("\n") else inp + "\n", timeout)
        if not ok or not same(out, exp):
            res["why"] = "wrong" if ok else "error: " + err.strip().split("\n")[-1][:120]
            return res
    res["passed"] = True
    if t["layout"] == "single":
        body = "\n".join(("    " + l) if l.strip() else l for l in t["solution"].split("\n"))
        mut = os.path.join(d, "mut.py")
        open(mut, "w").write("import sys\n_T = int(sys.stdin.readline())\nfor _ in range(_T):\n" + body + "\n")
        res["killed"] = False
        for inp, exp in tests:
            ok, out, _ = run(mut, inp if inp.endswith("\n") else inp + "\n", timeout)
            if not ok or not same(out, exp):
                res["killed"] = True; break
    return res


def main():
    tasks_path, out_path, workers = sys.argv[1], sys.argv[2], int(sys.argv[3])
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 10
    tasks = [json.loads(l) for l in open(tasks_path)]
    with open(out_path, "w") as f, mp.Pool(workers, maxtasksperchild=50) as pool:
        for r in pool.imap_unordered(check, [(t, timeout) for t in tasks], chunksize=1):
            f.write(json.dumps(r) + "\n"); f.flush()


if __name__ == "__main__":
    main()
