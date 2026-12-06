#!/usr/bin/env python3
"""Translation factory stage A (Claude 623cf627, 2026-11-29; Han 「数据质量需要好好做」).
KodCode-V1 rows -> typed Python problems in the MultiPL-E 'originals' layout, so the MultiPL-E translators (used as a
tool only) can produce target-language signatures and tests.
Per row (single-function solutions only):
  1. parse the pytest file with ast; keep only `assert fn(<literals>) == <literal>` statements (positional args, no
     keywords, no float tolerance calls, no side-effect tests); >= MIN_CASES distinct cases required;
  2. infer one static type per parameter and for the return value over all cases (bool < int < float promotion only;
     List/Dict/Tuple/Optional; empty containers need a non-empty witness in another case; anything else -> reject);
  3. the problem text (question) becomes the docstring; the KodCode solution becomes the canonical body;
  4. write KodCode_<n>_<fn>.py + a JSON record (types, cases, source ids).
Execution check of the reference solution on the kept cases is stage A2 (xl_verify_py.py, sandboxed); this script
never executes data. usage: xl_extract.py OUT_DIR PARQUET [PARQUET ...] [--limit N] [--prefix LETTERS] [--multi] [--strip-trailing] [--data-fences]"""
import ast, json, os, re, sys, hashlib

MIN_CASES, MAX_CASES = 3, 12
MAX_LITERAL_CHARS = 400


class Reject(Exception):
    pass


# v3 (2026-11-30, off by default so v1/v2 outputs stay reproducible): MULTI=True also accepts solutions with module-level helper
# functions. The entry is the only top-level function the tests call; helpers become nested defs at the top of the entry body
# (the canonical body only feeds the sandboxed reference execution in A2/A4 and the teacher prompt; translators read only the
# signature, docstring and tests). Classes and module-level statements other than imports / docstrings are still rejected.
MULTI = False
# v4 (2026-11-30, both off by default; prod_v4 turns them on):
# STRIP_TRAILING: drop module-level statements after the last top-level function (OCI solutions end with "# Example usage"
#   assignments / print calls / a __main__ guard); anything else at module level still rejects. A2 re-executes the reference,
#   so a stripped statement the function needed shows up as a failing reference and the problem is dropped.
# DATA_FENCES: fenced blocks in the statement that hold sample data, not code, become 4-space indented text (OCI statements put
#   "Sample Input/Output" in ``` fences). A block counts as data if its tag is empty/text/plaintext/txt/json/console and it has
#   no code markers, or its tag is python/py and its whole content parses as a Python literal. "Python dictionary/list/..." ->
#   "dictionary/list/...". Remaining code fences or Python wording still reject.
STRIP_TRAILING = False
DATA_FENCES = False
CODE_MARK = re.compile(r"(^|\n)\s*(def |class |import |from \w+ import |return\b|print\(|>>>|lambda\b|for \w+ in |while |if .*:\s*$)|\w+\s*=\s*\w+\(", re.M)
DFENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\n(.*?)```", re.S)


def data_fences(q):
    def sub(m):
        tag, body = m.group(1).lower(), m.group(2).strip("\n")
        if tag in ("", "text", "plaintext", "txt", "json", "console", "plain"):
            ok = not CODE_MARK.search(body)
        elif tag in ("python", "py"):
            try:
                ast.literal_eval(body.strip()); ok = True
            except Exception:  # noqa: BLE001
                ok = False
        else:
            ok = False
        if not ok:
            return m.group(0)
        return "\n" + "\n".join(("    " + l) if l.strip() else "" for l in body.split("\n")) + "\n"
    q = DFENCE.sub(sub, q)
    return re.sub(r"\b[Pp]ython\s+(dictionary|dictionaries|list|lists|set|sets|tuple|tuples|string|strings|object|objects|integer|integers)\b", r"\1", q)


def lit(node):
    try:
        v = ast.literal_eval(node)
    except Exception:  # noqa: BLE001
        raise Reject("non_literal")
    if len(ast.unparse(node)) > MAX_LITERAL_CHARS:
        raise Reject("literal_too_long")
    return v


def typ(v):
    if v is None:
        return ("None",)
    if isinstance(v, bool):
        return ("bool",)
    if isinstance(v, int):
        return ("int",)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise Reject("nan_inf")
        return ("float",)
    if isinstance(v, str):
        return ("str",)
    if isinstance(v, list):
        return ("list", unify_all([typ(x) for x in v]))
    if isinstance(v, tuple):
        if not v:
            raise Reject("empty_tuple")
        return ("tuple",) + tuple(typ(x) for x in v)
    if isinstance(v, dict):
        return ("dict", unify_all([typ(k) for k in v]), unify_all([typ(x) for x in v.values()]))
    raise Reject("unsupported_value")


def unify(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a == b:
        return a
    if a == ("None",):
        return b if b[0] == "opt" else ("opt", b)
    if b == ("None",):
        return unify(b, a)
    if a[0] == "opt" or b[0] == "opt":
        x = a[1] if a[0] == "opt" else a
        y = b[1] if b[0] == "opt" else b
        return ("opt", unify(x, y))
    if {a[0], b[0]} == {"int", "float"}:
        return ("float",)
    if a[0] == b[0] == "list":
        return ("list", unify(a[1], b[1]))
    if a[0] == b[0] == "dict":
        return ("dict", unify(a[1], b[1]), unify(a[2], b[2]))
    if a[0] == b[0] == "tuple" and len(a) == len(b):
        return ("tuple",) + tuple(unify(x, y) for x, y in zip(a[1:], b[1:]))
    raise Reject("type_conflict")


def unify_all(ts):
    u = None
    for t in ts:
        u = unify(u, t)
    return u  # None = no witness (empty container)


def ann(t):
    if t is None:
        raise Reject("no_witness")
    k = t[0]
    if k in ("int", "float", "str", "bool"):
        return k
    if k == "None":
        raise Reject("none_only")
    if k == "opt":
        return f"Optional[{ann(t[1])}]"
    if k == "list":
        return f"List[{ann(t[1])}]"
    if k == "dict":
        return f"Dict[{ann(t[1])}, {ann(t[2])}]"
    if k == "tuple":
        return "Tuple[" + ", ".join(ann(x) for x in t[1:]) + "]"
    raise Reject("bad_type")


FENCE = re.compile(r"```[A-Za-z0-9_+-]*\n(.*?)```", re.S)


def clean_question(q):
    """v2 (2026-11-30): drop fenced blocks that only show a Python signature (<= 6 non-empty lines with a def), then
    neutralise 'Python function/program/...' and 'in/using Python'; any remaining fence, 'python', 'def f(' -> reject."""
    def drop_sig(m):
        body = [l for l in m.group(1).splitlines() if l.strip()]
        if len(body) <= 6 and any(re.match(r"\s*def \w+\(", l) for l in body):
            return ""
        return m.group(0)
    q = FENCE.sub(drop_sig, q)
    if DATA_FENCES:
        q = data_fences(q)
    q = re.sub(r"^\s*#+\s*(Function Signature|Signature)\s*:?\s*$\n?(?=\s*(#|$))", "", q, flags=re.M | re.I)
    q = re.sub(r"\b[Pp]ython\s+(function|program|script|code|method|implementation|solution|module)", r"\1", q)
    q = re.sub(r"\s+(in|using|with)\s+[Pp]ython\b", "", q)
    q = re.sub(r"\n{3,}", "\n\n", q)
    if "```" in q or re.search(r"\bpython\b|\bdef \w+\(|\bpy\b|\bpip\b|\bimport\b", q, re.I):
        raise Reject("python_specific_text")
    return q


def resolve_cases(ttree, fname, nparams):
    """v2: asserts of the form fn(args) == expected where args / expected may be names bound earlier in the same test
    function to literals, and `x = fn(args)` followed by `assert x == expected` (also expected == fn(...))."""
    out = []
    scopes = [n for n in ttree.body if isinstance(n, ast.FunctionDef)] + [ttree]
    for sc in scopes:
        env = {}
        body = sc.body if isinstance(sc, ast.FunctionDef) else [n for n in sc.body if not isinstance(n, ast.FunctionDef)]
        for st in body:
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                env[st.targets[0].id] = st.value
                continue
            # any other statement that may mutate a bound name invalidates it (x.append(..), x[i] = .., x += .., del x[..])
            for n in ast.walk(st):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and not isinstance(st, ast.Assert):
                    env.pop(n.value.id, None)
                if isinstance(n, (ast.Subscript, ast.Name)) and isinstance(getattr(n, "ctx", None), (ast.Store, ast.Del)):
                    base = n.value if isinstance(n, ast.Subscript) else n
                    if isinstance(base, ast.Name):
                        env.pop(base.id, None)
            if not isinstance(st, ast.Assert):
                continue
            t = st.test
            if not (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq)):
                continue
            l, r = t.left, t.comparators[0]
            sub = lambda n: env.get(n.id, n) if isinstance(n, ast.Name) else n  # noqa: E731
            l, r = sub(l), sub(r)
            iscall = lambda n: isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fname  # noqa: E731
            if not iscall(l) and iscall(r):
                l, r = r, l
            if not iscall(l) or l.keywords or len(l.args) != nparams:
                continue
            args = [sub(a) for a in l.args]
            out.append((args, r))
    return out


def extract(row):
    sol, test = row["solution"], row["test"]
    try:
        stree = ast.parse(sol)
    except SyntaxError:
        raise Reject("solution_syntax")
    if STRIP_TRAILING:
        last = max((i for i, n in enumerate(stree.body) if isinstance(n, ast.FunctionDef)), default=None)
        if last is not None:
            stree.body = stree.body[:last + 1] + [n for n in stree.body[last + 1:] if isinstance(n, (ast.FunctionDef, ast.Import, ast.ImportFrom))]
    funcs = [n for n in stree.body if isinstance(n, ast.FunctionDef)]
    others = [n for n in stree.body if not isinstance(n, (ast.FunctionDef, ast.Import, ast.ImportFrom))
              and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    helpers = []
    if MULTI and len(funcs) > 1 and not others:
        try:
            called = {n.func.id for n in ast.walk(ast.parse(test)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        except SyntaxError:
            raise Reject("test_syntax")
        names = [f.name for f in funcs]
        entry = [f for f in funcs if f.name in called]
        if len(entry) != 1 or len(set(names)) != len(names):
            raise Reject("multi_entry_ambiguous")
        helpers = [f for f in funcs if f is not entry[0]]
        if any(isinstance(n, (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.AsyncFunctionDef)) for h in helpers for n in ast.walk(h)):
            raise Reject("body_shape")
        funcs = entry
    if len(funcs) != 1 or others:
        raise Reject("not_single_function")
    fn = funcs[0]
    a = fn.args
    if a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or a.defaults or not a.args:
        raise Reject("signature_shape")
    params = [x.arg for x in a.args]
    if any(isinstance(n, (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.AsyncFunctionDef)) for n in ast.walk(fn)):
        raise Reject("body_shape")
    try:
        ttree = ast.parse(test)
    except SyntaxError:
        raise Reject("test_syntax")
    cases, seen = [], set()
    for argn, exp in resolve_cases(ttree, fn.name, len(params)):
        try:
            args = [lit(x) for x in argn]
            want = lit(exp)
        except Reject:
            continue
        call = ast.Call(func=ast.Name(id=fn.name), args=argn, keywords=[])
        key = repr((args, want))
        if key in seen:
            continue
        seen.add(key)
        cases.append((args, want, [ast.unparse(x) for x in call.args], ast.unparse(exp)))
    if len(cases) < MIN_CASES:
        raise Reject("few_literal_cases")
    cases = cases[:MAX_CASES]
    ptypes = [ann(unify_all([typ(c[0][i]) for c in cases])) for i in range(len(params))]
    rtype = ann(unify_all([typ(c[1]) for c in cases]))
    body = ast.get_source_segment(sol, fn)
    # drop the solution's own docstring; the problem statement becomes the docstring
    btree = ast.parse(body).body[0]
    stmts = btree.body
    if stmts and isinstance(stmts[0], ast.Expr) and isinstance(stmts[0].value, ast.Constant) and isinstance(stmts[0].value.value, str):
        stmts = stmts[1:]
    if not stmts:
        raise Reject("empty_body")
    lines = body.splitlines()
    first = stmts[0].lineno - 1
    canon = "\n".join(lines[first:]) + "\n"
    if helpers:  # nested defs, re-indented to the entry body's indentation
        ind = re.match(r"\s*", lines[first]).group(0)
        hsrc = []
        for h in helpers:
            seg = ast.get_source_segment(sol, h, padded=True)
            if h.decorator_list:
                raise Reject("body_shape")
            hl = [l for l in seg.splitlines()]
            base = min((len(l) - len(l.lstrip()) for l in hl if l.strip()), default=0)
            hsrc += [(ind + l[base:]) if l.strip() else "" for l in hl] + [""]
        canon = "\n".join(hsrc) + canon
    imports = [ast.get_source_segment(sol, n) for n in stree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    q = clean_question(row["question"])  # v2: neutralise Python wording / signature blocks; reject what remains
    q = q.strip().replace('"""', "'''").replace("\\", "\\\\")
    if len(q) > 3000:
        raise Reject("question_too_long")
    doc = "\n".join("    " + l if l.strip() else "" for l in q.splitlines())
    sig = f"def {fn.name}(" + ", ".join(f"{p}: {t}" for p, t in zip(params, ptypes)) + f") -> {rtype}:"
    return dict(fn=fn.name, params=params, ptypes=ptypes, rtype=rtype, sig=sig, doc=doc, canon=canon, imports=imports,
                cases=[dict(args=c[2], want=c[3]) for c in cases])


def render(p):
    head = "from typing import List, Dict, Tuple, Optional\n" + "".join(i + "\n" for i in p["imports"]) + "\n\n"
    s = head + p["sig"] + '\n    """\n' + p["doc"] + '\n    """\n    ### Canonical solution below ###\n' + p["canon"]
    s += "\n### Unit tests below ###\ndef check(candidate):\n"
    s += "".join(f"    assert candidate({', '.join(c['args'])}) == {c['want']}\n" for c in p["cases"])
    s += f"\ndef test_check():\n    check({p['fn']})\n"
    return s


def main():
    import pyarrow.parquet as pq
    argv = sys.argv[1:]
    limit = None
    prefix = "KodCode"  # must be non-digits: MultiPL-E parses names with ([^0-9]+_\d+)_(.+).py
    if "--prefix" in argv:
        i = argv.index("--prefix"); prefix = argv[i + 1]; del argv[i:i + 2]
        assert re.fullmatch(r"[A-Za-z]+", prefix), prefix
    if "--limit" in argv:
        i = argv.index("--limit"); limit = int(argv[i + 1]); del argv[i:i + 2]
    global MULTI, STRIP_TRAILING, DATA_FENCES
    if "--multi" in argv:
        MULTI = True; argv.remove("--multi")
    if "--strip-trailing" in argv:
        STRIP_TRAILING = True; argv.remove("--strip-trailing")
    if "--data-fences" in argv:
        DATA_FENCES = True; argv.remove("--data-fences")
    out, files = argv[0], argv[1:]
    os.makedirs(f"{out}/originals", exist_ok=True)
    rec = open(f"{out}/problems.jsonl", "w")
    stats, n, kept = {}, 0, 0
    cols = ["question_id", "subset", "style", "question", "solution", "test", "gpt_difficulty", "benchmark_similarity",
            "benchmark_task_id"]
    for f in files:
        if limit is not None and n >= limit:
            break
        pf = pq.ParquetFile(f)
        for rg in range(pf.num_row_groups):
            if limit is not None and n >= limit:
                break
            for row in pf.read_row_group(rg, columns=cols).to_pylist():
                if limit is not None and n >= limit:
                    break
                n += 1
                try:
                    p = extract(row)
                except Reject as e:
                    stats[str(e)] = stats.get(str(e), 0) + 1
                    continue
                except Exception as e:  # noqa: BLE001
                    stats["error:" + type(e).__name__] = stats.get("error:" + type(e).__name__, 0) + 1
                    continue
                kept += 1
                name = f"{prefix}_{kept}_{p['fn']}.py"
                src = render(p)
                open(f"{out}/originals/{name}", "w").write(src)
                rec.write(json.dumps(dict(file=name, question_id=row["question_id"], subset=row["subset"],
                                          style=row["style"], difficulty=row["gpt_difficulty"],
                                          benchmark_similarity=row["benchmark_similarity"],
                                          benchmark_task_id=row["benchmark_task_id"],
                                          sha256=hashlib.sha256(src.encode()).hexdigest(), **p)) + "\n")
    rec.close()
    stats.update(rows=n, kept=kept)
    json.dump(stats, open(f"{out}/extract_stats.json", "w"), indent=1)
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
