"""In-container runner (Claude 623cf627, 2026-11-27): each task {id, code} must exit 0 twice (run() from the unchanged codesyn
exec_runner.py copied next to this file). Usage: python3 exec_runner_code.py TASKS.jsonl RESULTS.jsonl WORKERS [TIMEOUT_S]"""
import json, multiprocessing as mp, sys
from exec_runner import run


def check(args):
    t, timeout = args
    ok1, tail = run(t["code"], timeout)
    ok2 = ok1 and run(t["code"], timeout)[0]
    return dict(id=t["id"], passed=bool(ok1 and ok2), tail=("" if ok1 and ok2 else (tail or "flaky")[-200:]))


def main():
    tasks_path, out_path, workers = sys.argv[1], sys.argv[2], int(sys.argv[3])
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 30
    tasks = [json.loads(l) for l in open(tasks_path)]
    with open(out_path, "w") as f, mp.Pool(workers) as pool:
        for r in pool.imap_unordered(check, [(t, timeout) for t in tasks], chunksize=4):
            f.write(json.dumps(r) + "\n"); f.flush()


if __name__ == "__main__":
    main()
