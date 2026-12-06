"""In-container check for formatting tasks (Claude 623cf627, 2026-11-27). Imports run() and S2_SCRIPT from the unchanged
codesyn exec_runner.py (copied next to this file). A task is kept when the clean answer passes all 3 input cases twice
and the copy mutant (answer re-creates the example inputs) fails.
Usage: python3 exec_runner_fmt.py TASKS.jsonl RESULTS.jsonl WORKERS [TIMEOUT_S]"""
import json, multiprocessing as mp, sys
from exec_runner import run, S2_SCRIPT


def check(args):
    t, timeout = args
    prog = lambda sol: S2_SCRIPT % (json.dumps(t["cases"]), sol, t["expected"])
    ok1, tail1 = run(prog(t["solution"]), timeout)
    res = dict(id=t["id"], passed=False, copy_killed=False, tail=tail1[-300:] if tail1 else "")
    if not ok1:
        return res
    ok2, tail2 = run(prog(t["solution"]), timeout)
    if not ok2:
        res["tail"] = "flaky: " + (tail2 or "")[-300:]
        return res
    res["passed"] = True
    okc, _ = run(prog(t["copy_solution"]), timeout)
    res["copy_killed"] = not okc
    return res


def main():
    tasks_path, out_path, workers = sys.argv[1], sys.argv[2], int(sys.argv[3])
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 60
    tasks = [json.loads(l) for l in open(tasks_path)]
    with open(out_path, "w") as f, mp.Pool(workers) as pool:
        for r in pool.imap_unordered(check, [(t, timeout) for t in tasks], chunksize=1):
            f.write(json.dumps(r) + "\n"); f.flush()


if __name__ == "__main__":
    main()
