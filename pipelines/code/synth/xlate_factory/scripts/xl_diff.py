#!/usr/bin/env python3
"""Translation factory stage A4 (Claude 623cf627, 2026-11-30): differential testing of the source problem.
Why: the A3 judge passes problems whose reference and tests share a misreading when the tests cannot tell the readings
apart (pilot 2: KodCode_386 longest_increasing_subsequence_length returns len(set(s)); all 6 tests agree with the
correct LIS reading too, e.g. "abcdcba" -> 4; "dcba" separates them: 1 vs 4). An independent solver writes the function
from the statement and signature only (no reference, no tests); both run on the original test inputs plus 20 fuzzed
inputs that keep the properties every observed input has (sorted, distinct, non-empty, sign, lowercase alphabet, value
range, an int parameter bounded by a list/string length). Keep the problem only if the independent solution passes the
original tests and agrees with the reference on every fuzzed input where the reference returns normally.
  make  STAGE_A_DIR NAMES_FILE OUT_REQ.jsonl
  run   XL_EXTRACT_PY STAGE_A_DIR GEN.jsonl OUT_DIR [--workers 28] [--python PY]    (compute node: executes code)
        -> OUT_DIR/diff_keep.txt, diff_verdicts.jsonl, diff_summary.json"""
import ast, json, os, random, re, sys

PROMPT = """Write a Python function for the problem below. Use exactly this signature:

{SIG}

Problem:
{Q}

Reply with one ```python code block containing the complete function (imports inside the block if needed) and nothing else."""


def make(A, names, out):
    keep = set(x.strip() for x in open(names) if x.strip())
    n = 0
    with open(out, "w") as f:
        for l in open(f"{A}/problems.jsonl"):
            p = json.loads(l)
            name = p["file"][:-3]
            if name not in keep:
                continue
            q = "\n".join(x[4:] if x.startswith("    ") else x for x in p["doc"].split("\n")).strip()
            f.write(json.dumps(dict(id=f"{name}|diff", kind="xdiff", messages=[{"role": "user", "content": PROMPT.format(SIG=p["sig"], Q=q)}],
                                    meta=dict(name=name))) + "\n")
            n += 1
    print("diff requests", n)


# ---------------- fuzzing ----------------
def props(vals):
    """properties shared by every observed value of one parameter"""
    P = {}
    lists = [v for v in vals if isinstance(v, (list, str))]
    if lists and len(lists) == len(vals):
        P["nonempty"] = all(len(v) > 0 for v in lists)
        P["sorted"] = all(list(v) == sorted(v) for v in lists if all(isinstance(x, (int, float, str)) for x in v))
        P["distinct"] = all(len(set(map(repr, v))) == len(v) for v in lists)
        P["maxlen"] = max(len(v) for v in lists)
    return P


def atoms(v, out):
    if isinstance(v, bool):
        out.setdefault("bool", []).append(v)
    elif isinstance(v, int):
        out.setdefault("int", []).append(v)
    elif isinstance(v, float):
        out.setdefault("float", []).append(v)
    elif isinstance(v, str):
        out.setdefault("str", []).append(v)
        out.setdefault("chars", []).extend(list(v))
    elif isinstance(v, (list, tuple)):
        for x in v:
            atoms(x, out)
    elif isinstance(v, dict):
        for k, x in v.items():
            atoms(k, out); atoms(x, out)


def gen_like(v, A, rng, P, depth=0):
    """a new value of the same shape as v, drawn from the observed atoms A (and preserving list properties P at depth 0)"""
    if isinstance(v, bool):
        return rng.random() < 0.5
    if isinstance(v, int):
        xs = A.get("int", [0, 1]); lo, hi = min(xs), max(xs)
        lo2, hi2 = (0 if lo >= 0 else lo - 2), hi + 3
        return rng.randint(lo2, max(lo2, hi2))
    if isinstance(v, float):
        xs = A.get("float", [0.0, 1.0]); lo, hi = min(xs), max(xs)
        return round(rng.uniform(lo, hi if hi > lo else lo + 1), 2)
    if isinstance(v, str):
        chars = A.get("chars") or list("ab")
        n = len(v)
        if depth == 0 and P.get("maxlen") is not None:
            n = rng.randint(1 if P.get("nonempty") else 0, max(1, P["maxlen"] + 2))
        s = [rng.choice(chars) for _ in range(n)]
        if depth == 0 and P.get("distinct"):
            s = list(dict.fromkeys(s))
        if depth == 0 and P.get("sorted"):
            s = sorted(s)
        return "".join(s)
    if isinstance(v, list):
        if not v:
            return []
        n = len(v)
        if depth == 0 and P.get("maxlen") is not None:
            n = rng.randint(1 if P.get("nonempty") else 0, max(1, P["maxlen"] + 2))
        out = [gen_like(rng.choice(v), A, rng, {}, depth + 1) for _ in range(n)]
        if depth == 0 and P.get("distinct"):
            seen, o2 = set(), []
            for x in out:
                if repr(x) not in seen:
                    seen.add(repr(x)); o2.append(x)
            out = o2
        if depth == 0 and P.get("sorted"):
            try:
                out = sorted(out)
            except TypeError:
                pass
        return out
    if isinstance(v, tuple):
        return tuple(gen_like(x, A, rng, {}, depth + 1) for x in v)
    if isinstance(v, dict):
        if not v:
            return {}
        ks = list(v.keys())
        return {gen_like(rng.choice(ks), A, rng, {}, depth + 1): gen_like(rng.choice(list(v.values())), A, rng, {}, depth + 1)
                for _ in range(len(v))}
    return v


def fuzz_inputs(cases, n, seed):
    """cases: list of arg lists (python values). Returns n new arg lists."""
    rng = random.Random(seed)
    k = len(cases[0])
    cols = [[c[i] for c in cases] for i in range(k)]
    P = [props(col) for col in cols]
    A = {}
    for c in cases:
        for v in c:
            atoms(v, A)
    # int parameter bounded by the length of a list/str parameter in every case
    bounds = []
    for i in range(k):
        for j in range(k):
            if i != j and all(isinstance(c[i], int) and not isinstance(c[i], bool) and isinstance(c[j], (list, str)) for c in cases):
                if all(0 <= c[i] <= len(c[j]) for c in cases):
                    bounds.append((i, j))
    out, tries = [], 0
    while len(out) < n and tries < 20 * n:
        tries += 1
        base = rng.choice(cases)
        new = [gen_like(base[i], A, rng, P[i]) for i in range(k)]
        for i, j in bounds:
            new[i] = rng.randint(0, len(new[j]))
        if all(isinstance(new[i], int) and not isinstance(new[i], bool) and new[i] > 0 for i in range(k)
               if all(isinstance(c[i], int) and not isinstance(c[i], bool) and c[i] > 0 for c in cases)):
            out.append(new)
    return out


HARNESS = r'''
import ast, json, sys, copy, math
sys.setrecursionlimit(10000)
{IMPORTS}
{REF}
_ref = {FN}
del {FN}
{IND}
_ind = {FN}
inputs = ast.literal_eval(sys.stdin.read())  # Python literals keep tuples / dict keys exactly
res = []
for args in inputs:
    r = {{}}
    for tag, f in (("ref", _ref), ("ind", _ind)):
        try:
            v = f(*copy.deepcopy(list(args)))
            r[tag] = ["ok", repr(v)]
        except Exception as e:
            r[tag] = ["err", type(e).__name__]
    res.append(r)
print(json.dumps(res))
'''


def code_block(text):
    m = re.search(r"```(?:python)?\n(.*?)```", text or "", re.S)
    return m.group(1) if m else None


def run(xx_path, A, gen, outdir, nw=28, py=sys.executable):
    import importlib.util, resource, shutil, subprocess, tempfile, collections
    from concurrent.futures import ThreadPoolExecutor
    assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "executes code: compute only"
    spec = importlib.util.spec_from_file_location("xx", xx_path)
    xx = importlib.util.module_from_spec(spec); spec.loader.exec_module(xx)
    probs = {json.loads(l)["file"][:-3]: json.loads(l) for l in open(f"{A}/problems.jsonl")}
    G = {json.loads(l)["id"].split("|")[0]: json.loads(l) for l in open(gen)}
    os.makedirs(outdir, exist_ok=True)
    root = tempfile.mkdtemp(prefix="claude_xld_", dir="/dev/shm")

    def lim():
        resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30)); os.setsid()

    def one(name):
        p, g = probs[name], G.get(name)
        if g is None or g.get("status") != "ok":
            return name, "no_gen", None
        ind = code_block(g.get("content"))
        if not ind or f"def {p['fn']}(" not in ind:
            return name, "no_solution", None
        orig = [[ast.literal_eval(a) for a in c["args"]] for c in p["cases"]]
        want = [ast.literal_eval(c["want"]) for c in p["cases"]]
        fz = fuzz_inputs(orig, 20, name)
        src = HARNESS.format(IMPORTS="from typing import *\n" + "\n".join(p["imports"]), REF=p["sig"] + "\n" + p["canon"],
                             FN=p["fn"], IND=ind)
        d = tempfile.mkdtemp(dir=root)
        f = os.path.join(d, "h.py"); open(f, "w").write(src)
        try:
            r = subprocess.run([py, "-I", f], input=repr(orig + fz).encode(), cwd=d, capture_output=True,
                               timeout=30, preexec_fn=lim, env={"PATH": "/usr/bin:/bin", "HOME": d})
            out = json.loads(r.stdout.decode() or "null")
        except Exception as e:  # noqa: BLE001
            out = None
        shutil.rmtree(d, ignore_errors=True)
        if not out:
            return name, "harness_error", None
        o_res, f_res = out[:len(orig)], out[len(orig):]
        for w, rr in zip(want, o_res):
            if not (rr["ref"][0] == "ok" and (rr["ref"][1] == repr(w) or _num_eq(rr["ref"][1], repr(w)))):
                return name, "ref_fails_tests", None
        for w, rr in zip(want, o_res):
            if rr["ind"][0] != "ok" or rr["ind"][1] != repr(w):
                if not (rr["ind"][0] == "ok" and _num_eq(rr["ind"][1], repr(w))):
                    return name, "ind_fails_tests", None
        dis = [i for i, rr in enumerate(f_res) if rr["ref"][0] == "ok" and rr["ref"] != rr["ind"] and not _num_eq(rr["ref"][1], rr["ind"][1])]
        used = sum(1 for rr in f_res if rr["ref"][0] == "ok")
        if dis:
            return name, "disagree", dict(input=fz[dis[0]], ref=f_res[dis[0]]["ref"], ind=f_res[dis[0]]["ind"], n_dis=len(dis), used=used)
        if used < 5:
            return name, "few_valid_fuzz", dict(used=used)
        return name, "agree", dict(used=used)

    with ThreadPoolExecutor(nw) as ex:
        res = list(ex.map(one, sorted(set(G) & set(probs))))
    shutil.rmtree(root, ignore_errors=True)
    st = collections.Counter(v for _, v, _ in res)
    open(f"{outdir}/diff_keep.txt", "w").write("".join(n + "\n" for n, v, _ in res if v == "agree"))
    with open(f"{outdir}/diff_verdicts.jsonl", "w") as f:
        for n, v, info in res:
            f.write(json.dumps(dict(name=n, verdict=v, info=info), default=repr) + "\n")
    st = dict(st); st["problems"] = len(res); st["keep_rate"] = round(st.get("agree", 0) / max(1, len(res)), 3)
    json.dump(st, open(f"{outdir}/diff_summary.json", "w"), indent=1)
    print(json.dumps(st))


def _num_eq(a, b):
    try:
        x, y = ast.literal_eval(a), ast.literal_eval(b)
    except Exception:  # noqa: BLE001
        return False
    if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool) and not isinstance(y, bool):
        return abs(x - y) <= 1e-6 * max(1.0, abs(x), abs(y))
    return False


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "make":
        make(a[1], a[2], a[3])
    else:
        kw = {}
        for flag, key, cast in (("--workers", "nw", int), ("--python", "py", str)):
            if flag in a:
                i = a.index(flag); kw[key] = cast(a[i + 1]); del a[i:i + 2]
        run(a[1], a[2], a[3], a[4], **kw)
