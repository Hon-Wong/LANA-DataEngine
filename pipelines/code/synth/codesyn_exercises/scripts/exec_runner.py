"""Runs inside the BigCodeBench evaluation container (no network, writable /tmp and /work only). Claude 623cf627 2026-11-23.

For each task (id, solution, tests, fname): run solution+tests twice (unittest exit code), then up to 4 single-point AST mutants
of the target function with the same tests. A task is kept when both clean runs pass and at least one semantic mutant
(comparison / constant / arithmetic change) fails; return-None counts only when no semantic mutant exists. Usage: python3 exec_runner.py TASKS.jsonl RESULTS.jsonl WORKERS [TIMEOUT_S]"""
import ast, json, multiprocessing as mp, os, shutil, subprocess, sys, tempfile

TAIL = "\n\nif __name__ == '__main__':\n    import unittest as _u\n    _u.main(verbosity=0)\n"
ENV = dict(PATH=os.environ.get("PATH", "/usr/bin:/bin"), HOME="/tmp", MPLBACKEND="Agg", PYTHONHASHSEED="0",
           OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", NLTK_DATA=os.environ.get("NLTK_DATA", ""),
           HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")


def run(code, timeout):
    d = tempfile.mkdtemp(dir="/tmp")
    try:
        p = os.path.join(d, "prog.py")
        open(p, "w").write(code)
        r = subprocess.run([sys.executable, p], cwd=d, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        return r.returncode == 0, r.stdout.decode("utf-8", "replace")[-500:]
    except subprocess.TimeoutExpired:
        return False, "timeout"
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Mut(ast.NodeTransformer):
    """Applies the k-th occurrence of one mutation kind inside the target function only."""
    SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
    BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add, ast.Div: ast.Mult, ast.FloorDiv: ast.Mod}

    def __init__(self, fname, kind, k):
        self.fname, self.kind, self.k, self.seen, self.inside, self.done = fname, kind, k, 0, False, False

    def hit(self):
        self.seen += 1
        if self.seen - 1 == self.k and not self.done:
            self.done = True
            return True
        return False

    def visit_Module(self, node):
        if self.fname is None:
            self.inside = True
        return self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if node.name == self.fname and not self.inside:
            self.inside = True
            self.generic_visit(node)
            self.inside = False
            return node
        return self.generic_visit(node)

    def visit_Compare(self, node):
        self.generic_visit(node)
        if self.inside and self.kind == "cmp" and type(node.ops[0]) in self.SWAP and self.hit():
            node.ops[0] = self.SWAP[type(node.ops[0])]()
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if self.inside and self.kind == "bin" and type(node.op) in self.BIN and self.hit():
            node.op = self.BIN[type(node.op)]()
        return node

    def visit_Constant(self, node):
        if self.inside and self.kind == "const" and type(node.value) is int and self.hit():
            return ast.copy_location(ast.Constant(node.value + 1), node)
        return node

    def visit_Return(self, node):
        self.generic_visit(node)
        if self.inside and self.kind == "ret" and node.value is not None and self.hit():
            node.value = ast.Constant(None)
        return node


def mutants(src, fname, limit=4):
    """Up to `limit` semantic mutants (comparison / constant / arithmetic), then the return-None mutant as a fallback."""
    out = []
    for kind, k in (("cmp", 0), ("const", 0), ("bin", 0), ("cmp", 1), ("const", 1), ("bin", 1), ("cmp", 2), ("const", 2)):
        try:
            tree = ast.parse(src)
            m = Mut(fname, kind, k)
            tree = m.visit(tree)
            if m.done:
                out.append((kind, ast.unparse(ast.fix_missing_locations(tree))))
        except Exception:
            continue
        if len(out) >= limit:
            break
    try:
        tree = ast.parse(src); m = Mut(fname, "ret", 0); tree = m.visit(tree)
        if m.done:
            out.append(("ret", ast.unparse(ast.fix_missing_locations(tree))))
    except Exception:
        pass
    return out


def check(args):
    t, timeout = args
    if t.get("mode") == "s2":
        return check_s2(t, timeout)
    prog = t["solution"] + "\n\n" + t["tests"] + TAIL
    ok1, tail1 = run(prog, timeout)
    res = dict(id=t["id"], passed=False, killed=False, n_mutants=0, tail=tail1)
    if not ok1:
        return res
    ok2, tail2 = run(prog, timeout)
    if not ok2:
        res.update(tail="flaky: " + tail2)
        return res
    res["passed"] = True
    ms = mutants(t["solution"], t["fname"])
    sem = [m for k, m in ms if k != "ret"]
    res["n_mutants"], res["n_semantic"], res["killed_semantic"] = len(ms), len(sem), 0
    for k, m in ms:
        if k == "ret" and sem:
            continue  # with semantic mutants available, the trivial return-None mutant does not count
        ok, _ = run(m + "\n\n" + t["tests"] + TAIL, timeout)
        if not ok:
            res["killed_semantic"] += k != "ret"
            res["killed"] = True
    return res


S2_SCRIPT = """import json, sys, math
import warnings; warnings.filterwarnings("ignore")
CASES = json.loads(%r)
SOL = %r
EXP = %r
def same(a, b):
    try:
        import numpy as np, pandas as pd
        if isinstance(a, (pd.DataFrame, pd.Series)) or isinstance(b, (pd.DataFrame, pd.Series)):
            if type(a) is not type(b):
                return False
            f = pd.testing.assert_frame_equal if isinstance(a, pd.DataFrame) else pd.testing.assert_series_equal
            f(a, b, check_dtype=False, check_exact=False, rtol=1e-6, atol=1e-9)
            return True
        if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
            a2, b2 = np.asarray(a), np.asarray(b)
            if a2.shape != b2.shape:
                return False
            if a2.dtype.kind in "fc" or b2.dtype.kind in "fc":
                return bool(np.allclose(a2.astype(complex), b2.astype(complex), rtol=1e-6, atol=1e-9, equal_nan=True))
            return bool(np.array_equal(a2, b2))
        if hasattr(a, "toarray") and hasattr(b, "toarray"):
            return same(a.toarray(), b.toarray())
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
        if isinstance(a, dict) and isinstance(b, dict):
            return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
        if isinstance(a, float) or isinstance(b, float):
            return math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-9) or (a != a and b != b)
        return bool(a == b)
    except Exception:
        return False
bad = 0
for case in CASES:
    n1, n2 = {}, {}
    exec(case, n1); exec(SOL, n1)
    exec(case, n2); exec(EXP, n2)
    if "result" not in n1 or "expected" not in n2 or not same(n1["result"], n2["expected"]):
        bad += 1
sys.exit(1 if bad else 0)
"""


def check_s2(t, timeout):
    prog = S2_SCRIPT % (json.dumps(t["cases"]), t["solution"], t["expected"])
    ok1, tail1 = run(prog, timeout)
    res = dict(id=t["id"], passed=False, killed=False, n_mutants=0, tail=tail1)
    if not ok1:
        return res
    ok2, tail2 = run(prog, timeout)
    if not ok2:
        res.update(tail="flaky: " + tail2)
        return res
    res["passed"] = True
    ms = [m for k, m in mutants(t["solution"], None) if k != "ret"]
    res["n_mutants"] = res["n_semantic"] = len(ms)
    res["killed_semantic"] = 0
    for m in ms:
        ok, _ = run(S2_SCRIPT % (json.dumps(t["cases"]), m, t["expected"]), timeout)
        if not ok:
            res["killed_semantic"] += 1
            res["killed"] = True
    return res


def main():
    tasks_path, out_path, workers = sys.argv[1], sys.argv[2], int(sys.argv[3])
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 60
    tasks = [json.loads(l) for l in open(tasks_path)]
    with open(out_path, "w") as f, mp.Pool(workers) as pool:
        for r in pool.imap_unordered(check, [(t, timeout) for t in tasks], chunksize=1):
            f.write(json.dumps(r) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
