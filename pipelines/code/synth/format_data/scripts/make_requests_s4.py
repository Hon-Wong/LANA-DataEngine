#!/usr/bin/env python3
"""S4 requests (Claude 623cf627, 2026-11-27): execution-verified Python L3 exercises (code_ultra_l3_exec, python) whose
asserts call one top-level function with >= 3 literal argument tuples of contest-encodable types (int/str/bool, flat or
2-level lists of int/str). Layout alternates single/multi by id hash. The reference cases go into meta for exec_s4.
Usage: make_requests_s4.py MANIFEST_TXT OUT_JSONL N [SEED]"""
import ast, hashlib, json, os, random, sys
import pyarrow.parquet as pq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prompts_s4 import s4_messages

man, out, N = sys.argv[1], sys.argv[2], int(sys.argv[3])
rng = random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 20261127)


def ok_val(v, depth=0):
    if isinstance(v, bool) or isinstance(v, int):
        return abs(v) < 10 ** 18
    if isinstance(v, str):
        return 0 < len(v) <= 200 and "\n" not in v and v.strip() == v and " " not in v
    if isinstance(v, (list, tuple)) and depth < 2:
        return 0 < len(v) <= 50 and all(ok_val(x, depth + 1) for x in v)
    return False


def cases_of(src):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None, None
    funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    calls = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assert) and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Call):
            c = n.test.left
            if isinstance(c.func, ast.Name) and c.func.id in funcs and not c.keywords:
                try:
                    args = [ast.literal_eval(a) for a in c.args]
                except Exception:
                    continue
                if args and all(ok_val(a) for a in args):
                    calls.setdefault(c.func.id, []).append(args)
    if not calls:
        return None, None
    fname, cs = max(calls.items(), key=lambda kv: len(kv[1]))
    uniq = []
    for a in cs:
        if a not in uniq:
            uniq.append(a)
    return (fname, uniq) if len(uniq) >= 3 else (None, None)


files = [l.split("\t")[1].strip() for l in open(man) if l.startswith("code_ultra_l3_exec\t")]
rng.shuffle(files)
rows = []
PER_FILE = max(200, N // 12)  # spread the sources over many files
for f in files:
    pf = pq.ParquetFile(f)
    n_file = len(rows)
    rgs = list(range(pf.num_row_groups)); rng.shuffle(rgs)
    for rg in rgs:
        if len(rows) - n_file >= PER_FILE:
            break
        meta = pf.read_row_group(rg, columns=["language", "n_assert"]).to_pydict()
        idx = [i for i, (l, n) in enumerate(zip(meta["language"], meta["n_assert"])) if l in ("python", "py") and int(n or 0) >= 3]
        if not idx:
            continue
        cols = pf.read_row_group(rg, columns=["text", "source_uid"]).to_pydict()
        for i in idx:
            src = cols["text"][i]
            if not (300 < len(src) < 6000) or "input(" in src or "open(" in src or "random" in src:
                continue
            fname, cs = cases_of(src)
            if not fname:
                continue
            uid = cols["source_uid"][i]
            lay = "single" if int(hashlib.sha1(uid.encode()).hexdigest(), 16) % 2 == 0 else "multi"
            rows.append(dict(id="s4_%s_%s" % (lay, uid[:18]), kind="s4", messages=s4_messages(lay, fname, src),
                             meta=dict(layout=lay, fname=fname, cases=cs[:12], source_uid=uid, source=src)))
        if len(rows) >= N:
            break
    print("files", files.index(f) + 1, "rows", len(rows), flush=True)
    if len(rows) >= N:
        break
rng.shuffle(rows)
rows = rows[:N]
with open(out, "w") as fo:
    for r in rows:
        fo.write(json.dumps(r) + "\n")
print(json.dumps(dict(rows=len(rows), single=sum(r["meta"]["layout"] == "single" for r in rows))))
