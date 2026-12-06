"""Shared helpers for the LANA-code execution-reasoning build (Claude claude_lx_, 2026-11-14).

Pure analysis only: this module parses code with `ast` but NEVER executes snippet code (execution happens only in
lx_sandbox.py child processes).
"""
import ast
import builtins
import hashlib
import json
import random
import re

ALLOWED_MODULES = {"array", "bisect", "cmath", "collections", "copy", "decimal", "fractions", "functools", "heapq",
                   "itertools", "keyword", "math", "numbers", "operator", "re", "statistics", "string", "textwrap",
                   "typing", "unicodedata", "json"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "input", "print", "globals", "locals", "vars", "id", "hash",
                "breakpoint", "exit", "quit", "help", "memoryview", "__import__", "getattr", "setattr", "delattr",
                "__builtins__",
                "random", "time", "datetime", "os", "sys", "subprocess", "socket", "threading", "multiprocessing",
                "asyncio", "uuid", "secrets", "pathlib", "shutil", "io", "tempfile", "requests", "urllib", "numpy",
                "np", "pandas", "pd", "torch"}
OK_DECORATORS = {"lru_cache", "cache"}
BUILTIN_NAMES = set(dir(builtins))
MAX_CODE_CHARS = 1500
MAX_CODE_LINES = 40
MAX_IO_CHARS = 200


def sha1(s):
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()


def stable_rng(key):
    return random.Random(int(hashlib.blake2b(key.encode(), digest_size=8).hexdigest(), 16))


# ----------------------------------------------------------------------------------------------- extraction
def _strip_docstring(body):
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return body or [ast.Pass()]


class _Normalizer(ast.NodeTransformer):
    """Strip docstrings and annotations; rename the target function to f."""

    def __init__(self, old):
        self.old = old

    def _fn(self, node):
        node.body = _strip_docstring(node.body)
        node.returns = None
        if hasattr(node, "type_comment"):
            node.type_comment = None
        a = node.args
        for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
            if x is not None:
                x.annotation = None
                x.type_comment = None
        if node.name == self.old:
            node.name = "f"
        self.generic_visit(node)
        return node

    visit_FunctionDef = _fn

    def visit_ClassDef(self, node):
        node.body = _strip_docstring(node.body)
        self.generic_visit(node)
        return node

    def visit_AnnAssign(self, node):
        if node.value is None:
            return ast.Pass()
        new = ast.Assign(targets=[node.target], value=node.value)
        ast.copy_location(new, node)
        self.generic_visit(new)
        return new

    def visit_Name(self, node):
        if node.id == self.old:
            node.id = "f"
        return node

    def visit_Expr(self, node):
        # drop bare string expressions (stray comments-as-strings) inside bodies
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return ast.Pass()
        self.generic_visit(node)
        return node


def _names(node, ctx=None):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and (ctx is None or isinstance(n.ctx, ctx)):
            out.add(n.id)
    return out


def _bound_names(fn):
    b = set()
    for n in ast.walk(fn):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b.add(n.name)
            if not isinstance(n, ast.ClassDef):
                a = n.args
                for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
                    if x is not None:
                        b.add(x.arg)
        elif isinstance(n, ast.Lambda):
            a = n.args
            for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
                if x is not None:
                    b.add(x.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            b.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            b.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for al in n.names:
                b.add((al.asname or al.name).split(".")[0])
        elif isinstance(n, ast.arg):
            b.add(n.arg)
    return b


def _static_bad(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id in BANNED_NAMES:
            return "banned_name:" + n.id
        if isinstance(n, ast.Attribute) and n.attr.startswith("__") and n.attr.endswith("__"):
            return "dunder_attr"
        if isinstance(n, ast.Global):
            return "global"
        if isinstance(n, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith)):
            return "async"
        if isinstance(n, (ast.Yield, ast.YieldFrom)):
            return "yield"
        if isinstance(n, ast.With):
            return "with"
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [al.name for al in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mods:
                if m.split(".")[0] not in ALLOWED_MODULES:
                    return "import:" + m.split(".")[0]
            if isinstance(n, ast.ImportFrom) and n.level:
                return "relative_import"
    return None


def _const_expr(node, depth=0):
    """Module-level constant: literals combined with arithmetic (e.g. MOD = 10**9 + 7), no names or calls."""
    if depth > 6:
        return False
    if isinstance(node, ast.Constant):
        return not isinstance(node.value, bytes) or len(node.value) < 200
    if isinstance(node, ast.UnaryOp):
        return _const_expr(node.operand, depth + 1)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Pow) and not (isinstance(node.right, ast.Constant) and
                                                 isinstance(node.right.value, int) and node.right.value <= 64):
            return False
        return _const_expr(node.left, depth + 1) and _const_expr(node.right, depth + 1)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return len(node.elts) <= 64 and all(_const_expr(e, depth + 1) for e in node.elts)
    if isinstance(node, ast.Dict):
        return len(node.keys) <= 64 and all(k is not None and _const_expr(k, depth + 1) and
                                            _const_expr(v, depth + 1) for k, v in zip(node.keys, node.values))
    return False


def extract_function(src, target):
    """Return (code, info) or (None, reason). code defines imports/constants/helpers then `f`."""
    try:
        tree = ast.parse(src)
    except Exception:
        return None, "parse"
    defs, consts, imports = {}, {}, []
    for st in tree.body:
        if isinstance(st, ast.FunctionDef):
            defs[st.name] = st
        elif isinstance(st, (ast.Import, ast.ImportFrom)):
            imports.append(st)
        elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            if _const_expr(st.value):
                consts[st.targets[0].id] = st
    if target not in defs:
        return None, "no_target"
    if target != "f" and ("f" in _names(tree) or "f" in defs or "f" in consts):
        return None, "f_conflict"
    imported = {}
    for st in imports:
        for al in st.names:
            imported[(al.asname or al.name).split(".")[0]] = st
    need_defs, need_consts, need_imps = [target], [], []
    queue, seen = [target], {target}
    while queue:
        fn = defs[queue.pop()]
        for dec in fn.decorator_list:
            d = dec.func if isinstance(dec, ast.Call) else dec
            nm = d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", None)
            if nm not in OK_DECORATORS:
                return None, "decorator"
        free = _names(fn, ast.Load) - _bound_names(fn) - BUILTIN_NAMES
        for nm in sorted(free):
            if nm in seen:
                continue
            seen.add(nm)
            if nm in defs:
                need_defs.append(nm)
                queue.append(nm)
            elif nm in consts:
                need_consts.append(nm)
            elif nm in imported:
                need_imps.append(imported[nm])
            else:
                return None, "free_name"
        if len(need_defs) > 3:
            return None, "too_many_helpers"
    # keep import statements in source order, only those needed
    imp_nodes = [st for st in imports if any(st is x for x in need_imps)]
    body = imp_nodes + [consts[c] for c in need_consts] + [defs[d] for d in need_defs[1:][::-1]] + [defs[target]]
    mod = ast.Module(body=body, type_ignores=[])
    bad = _static_bad(mod)
    if bad:
        return None, bad
    mod = _Normalizer(target).visit(mod)
    # drop typing imports and any import alias that is no longer referenced (annotations were removed)
    used = _names(mod)
    attrs_used = {n.value.id for n in ast.walk(mod) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    newbody = []
    for st in mod.body:
        if isinstance(st, (ast.Import, ast.ImportFrom)):
            keep = [al for al in st.names if (al.asname or al.name).split(".")[0] in used | attrs_used]
            if isinstance(st, ast.ImportFrom) and st.module == "typing":
                keep = [al for al in keep if (al.asname or al.name) in used and (al.asname or al.name) not in
                        {"List", "Dict", "Tuple", "Set", "Optional", "Any", "Union", "Callable", "Iterable",
                         "Iterator", "Sequence", "Mapping", "TypeVar", "Generic", "FrozenSet", "Deque",
                         "DefaultDict", "Counter", "OrderedDict", "Type", "Literal"}]
            if not keep:
                continue
            st.names = keep
        newbody.append(st)
    mod.body = newbody
    ast.fix_missing_locations(mod)
    try:
        code = _tidy(ast.unparse(mod))
        ast.parse(code)
    except Exception:
        return None, "unparse"
    if len(code) > MAX_CODE_CHARS:
        return None, "code_too_long"
    if code.count("\n") + 1 > MAX_CODE_LINES:
        return None, "code_too_many_lines"
    fnode = mod.body[-1]
    n_stmts = sum(1 for n in ast.walk(fnode) if isinstance(n, ast.stmt)) - 1
    if n_stmts < 1:
        return None, "empty"
    return code, {"n_helpers": len(need_defs) - 1, "n_stmts": n_stmts}


def _tidy(code):
    """Drop blank lines (CRUXEval code has none); keep one blank line before each later top-level def.
    Only safe because ast.unparse never emits multi-line string literals for our (docstring-free) code; the
    result is re-parsed by the caller."""
    out = []
    for ln in code.split("\n"):
        if not ln.strip():
            continue
        if ln.startswith("def ") and out:
            out.append("")
        out.append(ln)
    return "\n".join(out)


def pick_target(src, test):
    try:
        tree = ast.parse(src)
    except Exception:
        return None
    names = [st.name for st in tree.body if isinstance(st, ast.FunctionDef)]
    if not names:
        return None
    best, bc = None, 0
    for nm in names:
        c = len(re.findall(r"\b%s\s*\(" % re.escape(nm), test))
        if c > bc:
            best, bc = nm, c
    return best


# ------------------------------------------------------------------------------------------------- inputs
def _lit(node):
    try:
        v = ast.literal_eval(node)
    except Exception:
        return False, None
    return True, v


def _args_repr(args, kwargs):
    parts = [repr(a) for a in args] + ["%s=%r" % (k, v) for k, v in kwargs]
    return ", ".join(parts)


def _ok_value(v, depth=0):
    if depth > 4:
        return False
    if v is None or isinstance(v, (bool, int, str)):
        if isinstance(v, int) and not isinstance(v, bool) and abs(v) > 10 ** 12:
            return False
        return True
    if isinstance(v, float):
        return v == v and v not in (float("inf"), float("-inf"))
    if isinstance(v, (list, tuple, set, frozenset)):
        return len(v) <= 40 and all(_ok_value(x, depth + 1) for x in v)
    if isinstance(v, dict):
        return len(v) <= 20 and all(_ok_value(k, depth + 1) and _ok_value(x, depth + 1) for k, x in v.items())
    return False


def _canon_input(args, kwargs):
    if not all(_ok_value(a) for a in args) or not all(_ok_value(v) for _, v in kwargs):
        return None
    if any(isinstance(a, (set, frozenset)) for a in args):
        return None  # set literal reprs are hash-order dependent
    s = _args_repr(args, kwargs)
    try:
        # must round-trip as a call argument list
        t = ast.parse("f(%s)" % s, mode="eval")
        args2 = [ast.literal_eval(a) for a in t.body.args]
        if args2 != list(args):
            return None
    except Exception:
        return None
    if len(s) > MAX_IO_CHARS or not s:
        return None
    return s


def inputs_from_tests(test, target, max_n=10):
    """Literal argument lists of calls to `target` in the test code (assert lines, pytest functions...)."""
    out, seen = [], set()
    trees = []
    try:
        trees = [ast.parse(test)]
    except Exception:
        for line in test.splitlines():
            try:
                trees.append(ast.parse(line.strip()))
            except Exception:
                pass
    for tree in trees:
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            fn = n.func
            nm = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
            if nm != target:
                continue
            if any(isinstance(a, ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords):
                continue
            args, ok = [], True
            for a in n.args:
                good, v = _lit(a)
                if not good:
                    ok = False
                    break
                args.append(v)
            if not ok:
                continue
            kws = []
            for k in n.keywords:
                good, v = _lit(k.value)
                if not good:
                    ok = False
                    break
                kws.append((k.arg, v))
            if not ok:
                continue
            s = _canon_input(args, kws)
            if s and s not in seen:
                seen.add(s)
                out.append((args, kws, s))
                if len(out) >= max_n:
                    return out
    return out


_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _mut(v, rng, depth=0):
    if isinstance(v, bool):
        return not v
    if isinstance(v, int):
        c = rng.randrange(6)
        return [v + 1, v - 1, v * 2, -v, 0, v + rng.randint(2, 9)][c]
    if isinstance(v, float):
        c = rng.randrange(4)
        return [v + 1.0, v / 2, round(v * 3, 2), -v][c]
    if isinstance(v, str):
        if not v:
            return rng.choice(_LETTERS)
        i = rng.randrange(len(v))
        c = rng.randrange(7)
        if c == 0 and len(v) > 1:
            return v[:i] + v[i + 1:]
        if c == 1:
            return v[:i] + v[i] + v[i:]
        if c == 2 and len(v) > 1:
            j = min(i + 1, len(v) - 1)
            l = list(v)
            l[i], l[j] = l[j], l[i]
            return "".join(l)
        if c == 3:
            return v[::-1]
        if c == 4:
            return v[:i] + rng.choice(v + _LETTERS[:6]) + v[i + 1:]
        if c == 5:
            return v[:i] + v[i].swapcase() + v[i + 1:]
        return v + v[rng.randrange(len(v)):]
    if isinstance(v, (list, tuple)):
        l = list(v)
        if not l:
            return v
        i = rng.randrange(len(l))
        c = rng.randrange(6)
        if isinstance(v, tuple):
            c = 5  # tuples are often fixed-arity: only mutate an element
        if c == 0 and len(l) > 1:
            del l[i]
        elif c == 1:
            l.insert(i, l[i])
        elif c == 2:
            l = l[::-1]
        elif c == 3 and len(l) > 1:
            k = rng.randrange(1, len(l))
            l = l[k:] + l[:k]
        elif c == 4 and len(l) > 1:
            j = rng.randrange(len(l))
            l[i], l[j] = l[j], l[i]
        else:
            if depth < 3:
                l[i] = _mut(l[i], rng, depth + 1)
        return type(v)(l) if isinstance(v, tuple) else l
    if isinstance(v, dict):
        if not v:
            return v
        d = dict(v)
        ks = list(d)
        k = ks[rng.randrange(len(ks))]
        if rng.random() < 0.3 and len(d) > 1:
            del d[k]
        else:
            d[k] = _mut(d[k], rng, depth + 1)
        return d
    return v


def mutate_inputs(seeds, key, n_want=4, tries=24):
    rng = stable_rng(key)
    out, seen = [], {s for _, _, s in seeds}
    if not seeds:
        return out
    for _ in range(tries):
        args, kws, _s = seeds[rng.randrange(len(seeds))]
        if not args and not kws:
            continue
        args = list(args)
        kws = list(kws)
        if args and (not kws or rng.random() < 0.85):
            i = rng.randrange(len(args))
            args[i] = _mut(args[i], rng)
        else:
            i = rng.randrange(len(kws))
            kws[i] = (kws[i][0], _mut(kws[i][1], rng))
        s = _canon_input(args, kws)
        if s and s not in seen:
            seen.add(s)
            out.append((args, kws, s))
            if len(out) >= n_want:
                break
    return out


# ----------------------------------------------------------------------------------- canonical AST forms
class _Alpha(ast.NodeTransformer):
    def __init__(self, keep):
        self.map = {}
        self.keep = keep

    def _r(self, name):
        if name in self.keep or name in BUILTIN_NAMES:
            return name
        if name not in self.map:
            self.map[name] = "v%d" % len(self.map)
        return self.map[name]

    def visit_Name(self, node):
        node.id = self._r(node.id)
        return node

    def visit_arg(self, node):
        node.arg = self._r(node.arg)
        node.annotation = None
        return node

    def visit_FunctionDef(self, node):
        node.name = "f" if node.name == "f" else self._r(node.name)
        node.returns = None
        node.body = _strip_docstring(node.body)
        node.decorator_list = []
        self.generic_visit(node)
        return node


def canon_forms(code, fname="f"):
    """(exact_dump, alpha_dump, alpha_body_dump) of the function `fname` in code, or None."""
    try:
        tree = ast.parse(code)
    except Exception:
        return None
    fn = None
    for st in tree.body:
        if isinstance(st, ast.FunctionDef) and st.name == fname:
            fn = st
    if fn is None:
        return None
    fn = _Normalizer(fname).visit(fn)
    ex = ast.dump(fn, annotate_fields=False, include_attributes=False)
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for al in n.names:
                mods.add((al.asname or al.name).split(".")[0])
    al = _Alpha(mods | {"f"}).visit(ast.parse(ast.unparse(fn)).body[0])
    ad = ast.dump(al, annotate_fields=False, include_attributes=False)
    bd = ast.dump(ast.Module(body=al.body, type_ignores=[]), annotate_fields=False, include_attributes=False)
    return sha1(ex), sha1(ad), sha1(bd)


# ---------------------------------------------------------------------------------- 13-gram normalization
_NORM = re.compile(r"[^0-9a-z$^_{}()+\-*/=<>.,]+")
N_GRAM = 13


def norm_words(t):
    return _NORM.sub(" ", t.lower()).split()


def grams(words):
    return {hash(tuple(words[i:i + N_GRAM])) for i in range(len(words) - N_GRAM + 1)}


def grams_list(words):
    return [tuple(words[i:i + N_GRAM]) for i in range(len(words) - N_GRAM + 1)]


# --------------------------------------------------------------------------------------- trace rendering
def _src_lines(code):
    return code.split("\n")


def stmt_map(code):
    """lineno -> (kind, node info) for statements of the top-level f."""
    tree = ast.parse(code)
    fn = [st for st in tree.body if isinstance(st, ast.FunctionDef) and st.name == "f"][-1]
    m = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.stmt) and n is not fn:
            # nested function bodies are not traced (separate frames); keep only their def line
            m.setdefault(n.lineno, n)
    # body ranges of compound statements
    return fn, m


def _in_body(node, line):
    body = getattr(node, "body", None) or []
    if not body:
        return False
    return body[0].lineno <= line <= max(getattr(b, "end_lineno", b.lineno) for b in body)


def _fmt_val(vv):
    r, tn, n = vv
    if r is not None and len(r) <= 100:
        return r
    if n >= 0:
        return "a %s of length %d" % (tn, n)
    return "a %s" % tn


def _fmt_changes(diff, order):
    ks = [k for k in order if k in diff] + [k for k in diff if k not in order]
    return ", ".join("%s = %s" % (k, _fmt_val(diff[k])) for k in ks)


def render_trace(code, inp, out, events, max_steps=40, head=24, tail=12):
    """Mechanical walk-through from line events. Returns (thought_text, n_line_events) or (None, reason)."""
    try:
        fn, smap = stmt_map(code)
    except Exception:
        return None, "parse"
    lines = _src_lines(code)
    if not events or events[0][0] != "line":
        return None, "no_events"
    params = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
    if fn.args.vararg:
        params.append(fn.args.vararg.arg)
    if fn.args.kwarg:
        params.append(fn.args.kwarg.arg)
    state = {}
    order = []
    steps = []
    first = events[0]
    init = first[2]
    for k in init:
        if k not in order:
            order.append(k)
    state.update(init)
    shown = [k for k in params if k in init] + [k for k in init if k not in params]
    if shown:
        steps.append(("The function f is called with %s." % _fmt_changes(init, shown), dict(state)))
    else:
        steps.append(("The function f is called with no arguments.", dict(state)))
    n_line = sum(1 for e in events if e[0] == "line")
    ret_repr = None
    for idx in range(len(events) - 1):
        ev, nxt = events[idx], events[idx + 1]
        if ev[0] != "line":
            return None, "event_order"
        line = ev[1]
        diff, gone = nxt[2], nxt[3]
        for k in diff:
            if k not in order:
                order.append(k)
        state.update(diff)
        for k in gone:
            state.pop(k, None)
        node = smap.get(line)
        if line - 1 >= len(lines) or line < 1:
            return None, "line_range"
        src = lines[line - 1].strip()
        nxt_line = nxt[1] if nxt[0] == "line" else None
        ch = _fmt_changes(diff, order)
        if isinstance(node, (ast.If, ast.While)):
            kw = "while" if isinstance(node, ast.While) else ("if" if src.startswith("if") else "elif")
            cond = src[len(kw):].rstrip(":").strip()
            taken = nxt_line is not None and _in_body(node, nxt_line)
            if isinstance(node, ast.While):
                txt = ("The loop condition `%s` is %s" % (cond, "True" if taken else "False")) + \
                      ("." if taken else ", so the loop ends.")
            else:
                txt = "The condition `%s` is %s." % (cond, "True" if taken else "False")
            if ch:
                txt = txt[:-1] + " (%s)." % ch
        elif isinstance(node, ast.For):
            taken = nxt_line is not None and _in_body(node, nxt_line)
            tnames = [n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)]
            if taken:
                vals = {k: state[k] for k in tnames if k in state}
                if vals:
                    txt = "`%s`: %s." % (src.rstrip(":"), _fmt_changes(vals, tnames))
                else:
                    txt = "`%s`: next item." % src.rstrip(":")
            else:
                txt = "`%s`: no more items, so the loop ends." % src.rstrip(":")
        elif isinstance(node, ast.Return):
            if nxt[0] == "return":
                rv = nxt[4]
                ret_repr = rv
                if rv is None or rv[0] is None:
                    return None, "ret_view"
                txt = "`%s` returns %s." % (src, rv[0])
            else:
                txt = "`%s`." % src
        elif isinstance(node, ast.Break):
            txt = "`break` exits the loop."
        elif isinstance(node, ast.Continue):
            txt = "`continue` skips to the next iteration."
        elif isinstance(node, ast.Pass):
            txt = "`pass` does nothing."
        elif isinstance(node, ast.Try):
            txt = "Enter the `try` block."
        elif isinstance(node, ast.FunctionDef):
            txt = "Define the helper function %s." % node.name
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            txt = "`%s`." % src
        elif isinstance(node, ast.Assert):
            txt = "`%s` passes." % src
        elif isinstance(node, ast.Raise):
            txt = "`%s` raises an exception." % src
        else:
            if ch:
                txt = "`%s`: %s." % (src, ch)
            else:
                tn = [n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)] \
                    if node is not None else []
                same = {k: state[k] for k in tn if k in state}
                if same:
                    txt = "`%s`: %s (unchanged)." % (src, _fmt_changes(same, tn))
                else:
                    txt = "`%s`." % src
        if len(ev) > 4 and not isinstance(node, (ast.If, ast.While, ast.For, ast.Return, ast.Try)):
            txt = "`%s` raises %s." % (src, ev[4])
        if node is None and not src.startswith("except"):
            # line event on a continuation/except line
            txt = "`%s`." % src if not ch else "`%s`: %s." % (src, ch)
        if src.startswith("except"):
            txt = "`%s` catches the exception." % src.rstrip(":")
        steps.append((txt, dict(state)))
    last = events[-1]
    if last[0] != "return":
        return None, "no_return"
    if ret_repr is None:
        # implicit return (fell off the end) or return on a line whose return step was not rendered
        rv = last[4]
        if rv is None:
            return None, "ret_view"
        if rv[0] is None:
            return None, "ret_view"
        steps.append(("The function ends and returns %s." % rv[0], dict(state)))
        ret_repr = rv
    if ret_repr[0] != out:
        return None, "ret_mismatch"
    # compress long traces: keep head and tail; summarize the variables that changed in between
    labels = [str(i + 1) for i in range(len(steps))]
    if len(steps) > max_steps:
        a, b = head, len(steps) - tail  # skipped steps are indices a..b-1
        before, after = steps[a - 1][1], steps[b - 1][1]
        changed = {k: v for k, v in after.items() if before.get(k) != v}
        summ = "These steps continue in the same way; after them: %s." % (
            _fmt_changes(changed, order) if changed else "no variable has changed")
        steps = steps[:a] + [(summ, after)] + steps[b:]
        labels = labels[:a] + ["%d-%d" % (a + 1, b)] + labels[b:]
    body = "\n".join("%s. %s" % (lab, s) for lab, (s, _) in zip(labels, steps))
    thought = "Let's execute the code step by step:\n\n" + body + \
              "\nSo the function returns %s." % out
    return thought, n_line


# ------------------------------------------------------------------------------------- CRUXEval formats
def load_official_templates(prompts_py_path):
    """Exact header/few-shot prefixes from CRUXEval prompts.py (parsed by AST, no execution)."""
    src = open(prompts_py_path).read()
    tree = ast.parse(src)
    T = {}
    for st in tree.body:
        if isinstance(st, ast.FunctionDef) and st.name in ("make_direct_output_prompt", "make_cot_output_prompt",
                                                           "make_direct_input_prompt", "make_cot_input_prompt"):
            ret = [n for n in ast.walk(st) if isinstance(n, ast.Return)][0].value
            assert isinstance(ret, ast.JoinedStr)
            parts = []
            for v in ret.values:
                if isinstance(v, ast.Constant):
                    parts.append(v.value)
                else:
                    parts.append("{%s}" % v.value.id)
            T[st.name] = "".join(parts)
    out = {}
    for k, t in T.items():
        i = t.index("[PYTHON]\n{code}")
        prefix = t[:i]                      # header + official few-shot examples
        header = t[:t.index("\n\n[PYTHON]")]  # instruction sentence(s) only
        out[k] = {"full": t, "prefix": prefix, "header": header}
    return out


def block_out(code, inp, out):
    return "[PYTHON]\n%s\nassert f(%s) == ??\n[/PYTHON]\n[ANSWER]\nassert f(%s) == %s\n[/ANSWER]" % (
        code, inp, inp, out)


def block_in(code, inp, out):
    return "[PYTHON]\n%s\nassert f(??) == %s\n[/PYTHON]\n[ANSWER]\nassert f(%s) == %s\n[/ANSWER]" % (
        code, out, inp, out)


def block_trace(code, inp, out, thought):
    return ("[PYTHON]\n%s\nassert f(%s) == ??\n[/PYTHON]\n[THOUGHT]\n%s\n[/THOUGHT]\n[ANSWER]\n"
            "assert f(%s) == %s\n[/ANSWER]") % (code, inp, thought, inp, out)
