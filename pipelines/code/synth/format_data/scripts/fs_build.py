#!/usr/bin/env python3
"""Few-shot formatting data, step 1: items + verification tasks (Claude 623cf627, 2026-11-27; Han: 「xx shot的数据呢」).
Items from verified L3 Python exercises (the S4 request pool: module docstring task description, solution function, literal
asserts) and decontaminated against all reported code benchmarks (codesyn 13-gram index):
  mbpp  description (header sentences without "original snippet" notes) + 3 asserts + solution (imports/helpers/function);
  crux  target function alone, docstrings/comments stripped, renamed to f, <= 25 lines, one literal input and its output.
Each item becomes a verification task (exec_code.py): mbpp = solution + its 3 asserts; crux = renamed f + check that
f(input) has the asserted value and type. Output: OUT/fs_items.jsonl, OUT/fs_tasks.jsonl, OUT/fs_build.json.
Usage: fs_build.py OUT_DIR REQ_JSONL [REQ_JSONL ...]"""
import ast, ctypes, json, os, random, re, sys
from collections import Counter
try:
    ctypes.CDLL("libc.so.6").prctl(41, 1, 0, 0, 0)  # no THP (login-node allocation stalls)
except Exception:
    pass
sys.path.insert(0, "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_codesyn_20261123/code")
from decontam_render import build_index, norm_tokens, grams

OUT, REQS = sys.argv[1], sys.argv[2:]
os.makedirs(OUT, exist_ok=True)
rng = random.Random(20261128)
BAD = re.compile(r"original (code|snippet)|snippet|buggy|nonsensical|the given code|the code above|refactor", re.I)


def sentences(text):
    text = re.sub(r"\s+", " ", text).strip()
    return re.split(r"(?<=[.!?])\s+(?=[A-Z`(])", text)


def describe(doc):
    out = []
    for s in sentences(doc):
        if BAD.search(s):
            continue
        if sum(len(x) for x in out) + len(s) > 420 and out:
            break
        out.append(s)
    d = " ".join(out).strip()
    return d if 30 <= len(d) <= 600 else None


class Strip(ast.NodeTransformer):
    def __init__(self, old):
        self.old = old

    def visit_FunctionDef(self, n):
        self.generic_visit(n)
        if n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant) and isinstance(n.body[0].value.value, str):
            n.body = n.body[1:] or [ast.Pass()]
        if n.name == self.old:
            n.name = "f"
        return n

    def visit_Name(self, n):
        if n.id == self.old:
            n.id = "f"
        return n


def parse(src, fname):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    body = tree.body
    head = body[0] if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str) else None
    if head is None:
        return None
    keep, asserts = [], []
    for n in body[1:]:
        if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef)):
            keep.append(n)
        elif isinstance(n, ast.Assert):
            asserts.append(n)
        else:
            return None
    target = [n for n in keep if isinstance(n, ast.FunctionDef) and n.name == fname]
    if len(target) != 1:
        return None
    lit = []
    for a in asserts:
        t = a.test
        if not (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq) and isinstance(t.left, ast.Call)
                and isinstance(t.left.func, ast.Name) and t.left.func.id == fname and not t.left.keywords):
            continue
        try:
            args = [ast.literal_eval(x) for x in t.left.args]
            exp = ast.literal_eval(t.comparators[0])
        except Exception:
            continue
        seg = ast.get_source_segment(src, a)
        if seg and "\n" not in seg and len(seg) <= 300:
            lit.append(dict(src=seg, args_src=[ast.get_source_segment(src, x) for x in t.left.args],
                            exp_src=ast.get_source_segment(src, t.comparators[0]), exp_repr=repr(exp)))
    if len(lit) < 3:
        return None
    sol = "\n\n".join(ast.get_source_segment(src, n) for n in keep)
    return dict(desc=describe(head.value.value), solution=sol, asserts=lit, target=target[0], keep=keep)


idx, prompts, nfiles = build_index()
st, items, tasks, seen = Counter(), [], [], set()
for path in REQS:
    for l in open(path):
        r = json.loads(l)
        m = r["meta"]; uid = m["source_uid"]
        if uid in seen:
            continue
        seen.add(uid)
        p = parse(m["source"], m["fname"])
        if not p:
            st["parse"] += 1; continue
        if grams(norm_tokens(m["source"])) & idx:
            st["decontam"] += 1; continue
        base = uid[:18]
        if p["desc"]:
            a3 = rng.sample(p["asserts"], 3)
            it = dict(id="fs_mbpp_" + base, kind="mbpp", desc=p["desc"], asserts=[a["src"] for a in a3], solution=p["solution"])
            items.append(it)
            tasks.append(dict(id=it["id"], code=p["solution"] + "\n\n" + "\n".join(it["asserts"]) + "\n"))
            st["mbpp"] += 1
        else:
            st["no_desc"] += 1
        imports = [n for n in p["keep"] if isinstance(n, (ast.Import, ast.ImportFrom))]
        helpers = [n for n in p["keep"] if n is not p["target"] and not isinstance(n, (ast.Import, ast.ImportFrom))]
        if imports or helpers:
            st["crux_skip_deps"] += 1; continue
        fn = Strip(m["fname"]).visit(ast.parse(ast.get_source_segment(m["source"], p["target"])))
        code = ast.unparse(fn)
        if code.count("\n") + 1 > 25 or len(code) > 1200:
            st["crux_skip_long"] += 1; continue
        a = rng.choice(p["asserts"])
        if len(a["exp_repr"]) > 120 or any(len(x) > 120 for x in a["args_src"]):
            st["crux_skip_bigio"] += 1; continue
        call = "f(" + ", ".join(a["args_src"]) + ")"
        it = dict(id="fs_crux_" + base, kind="crux", code=code, call=call, out=a["exp_repr"])
        items.append(it)
        chk = ("import copy\n" + code + "\n_r = " + call + "\n_e = " + a["exp_repr"] +
               "\nassert _r == _e and type(_r) is type(_e), (_r, _e)\nassert repr(_r) == repr(_e)\n")
        tasks.append(dict(id=it["id"], code=chk))
        st["crux"] += 1
with open(f"{OUT}/fs_items.jsonl", "w") as f:
    for x in items:
        f.write(json.dumps(x) + "\n")
with open(f"{OUT}/fs_tasks.jsonl", "w") as f:
    for x in tasks:
        f.write(json.dumps(x) + "\n")
json.dump(dict(stats=dict(st), index_files=nfiles), open(f"{OUT}/fs_build.json", "w"), indent=1)
print(json.dumps(dict(st)))
