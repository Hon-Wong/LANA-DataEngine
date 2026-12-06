"""Procedural CRUXEval-style programs over built-in str/list/dict/int methods (Claude claude_lx_, 2026-11-14).

No model is involved: a typed random program generator composes 2-7 statements (method calls, slicing, comprehensions,
small loops and branches) on 1-3 parameters, and draws 6 random literal inputs. The pipeline then treats each program
like a dataset function (sandbox execution under two hash seeds, mutations, trace, decontamination). Output functions are
named `f`, like CRUXEval. Generated text is plain code; nothing here is executed.
"""
import random

ALPHA = "abcdefghijklmnopqrstuvwxyz"
UP = ALPHA.upper()
COMMON = "aeiou bcdxyz-_.,!#1234567890ABEXYZ "
WORDS = ["apple", "bob", "cat", "dog", "egg", "fig", "go", "hi", "ink", "jam", "key", "lol", "mom", "nap", "ox",
         "pie", "quiz", "red", "sun", "tea", "up", "van", "wow", "xo", "yes", "zip", "a", "b", "aa", "abc", "", "x1",
         "Hello", "WORLD", "py", "3", "10", "-"]
NAMES_S = ["text", "s", "string", "st", "word", "line", "sentence", "name", "code", "message"]
NAMES_L = ["nums", "arr", "lst", "array", "numbers", "values", "items", "data", "seq", "a"]
NAMES_W = ["words", "names", "strings", "tokens", "parts", "letters"]
NAMES_D = ["d", "dic", "counts", "mapping", "dct", "table", "scores"]
NAMES_I = ["n", "k", "num", "x", "count", "m", "size", "idx", "step", "limit"]
NAMES_C = ["ch", "char", "c", "sep", "sub", "delim", "prefix", "suffix", "fill", "value"]


def rs(rng, lo=0, hi=12, pool=None):
    pool = pool or (ALPHA * 3 + UP + COMMON)
    return "".join(rng.choice(pool) for _ in range(rng.randint(lo, hi)))


def rint(rng, lo=-5, hi=20):
    return rng.randint(lo, hi)


def gen_value(t, rng):
    if t == "str":
        r = rng.random()
        if r < 0.15:
            return rng.choice(["", " ", "a", "  hello  ", "abc", "AbC", "123", "a-b-c", "x y z"])
        if r < 0.35:
            return " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 4)))
        return rs(rng, 1, 16)
    if t == "chr":
        return rng.choice(list("aeiouxyz -_.,!#1AB") + ["ab", "", "  ", "x", "o"])
    if t == "int":
        return rint(rng, -3, 12) if rng.random() < 0.8 else rint(rng, -50, 120)
    if t == "lint":
        return [rint(rng, -9, 20) for _ in range(rng.randint(0, 8))]
    if t == "lstr":
        return [rng.choice(WORDS) for _ in range(rng.randint(0, 6))]
    if t == "dict":
        ks = rng.sample(WORDS[:26], rng.randint(0, 5))
        return {k: rint(rng, -5, 15) for k in ks}
    raise ValueError(t)


class Gen:
    def __init__(self, rng):
        self.rng = rng
        self.lines = []
        self.vars = {}       # name -> type: str, int, lint, lstr, dict, bool, chr
        self.params = []
        self.used = set()
        self.n_tmp = 0
        self.recent = []     # variables in order of last write (recency bias keeps statements chained)

    def name(self, pool):
        for _ in range(20):
            n = self.rng.choice(pool)
            if n not in self.used:
                self.used.add(n)
                return n
        self.n_tmp += 1
        n = "v%d" % self.n_tmp
        self.used.add(n)
        return n

    def touch(self, v):
        if v in self.recent:
            self.recent.remove(v)
        self.recent.append(v)

    def pick(self, *types):
        c = [v for v in self.recent if self.vars.get(v) in types]
        if not c:
            return None
        return c[-1] if self.rng.random() < 0.65 else self.rng.choice(c)

    def emit(self, line, ind=1):
        self.lines.append("    " * ind + line)

    def lit_s(self):
        return repr(self.rng.choice(list("aeiouxyz -_.,!#1AB") + ["ab", "an", "  ", "x", "o", "is", "-", ""]))

    def lit_i(self, lo=-3, hi=8):
        return str(self.rng.randint(lo, hi))

    def newvar(self, t, pool):
        n = self.name(pool)
        self.vars[n] = t
        self.touch(n)
        return n

    # ------------------------------------------------------------------ statement templates (return True if used)
    def t_str(self):
        r = self.rng
        s = self.pick("str")
        if s is None:
            return False
        c = self.pick("chr")
        arg = c if (c and r.random() < 0.6) else self.lit_s()
        k = self.pick("int")
        kk = k if (k and r.random() < 0.5) else self.lit_i(0, 12)
        opts = [
            "{s}.replace({a}, {b})", "{s}.replace({a}, {b}, {k})", "{s}.strip({a})", "{s}.lstrip({a})",
            "{s}.rstrip({a})", "{s}.strip()", "{s}.upper()", "{s}.lower()", "{s}.swapcase()", "{s}.title()",
            "{s}.capitalize()", "{s}[::-1]", "{s}[{k}:]", "{s}[:{k}]", "{s}[::2]", "{s}[1::2]", "{s}[-{k}:]",
            "{s}.center({k}, {f})", "{s}.ljust({k}, {f})", "{s}.rjust({k}, {f})", "{s}.zfill({k})",
            "{s} * {k}", "{s} + {a}", "{a} + {s}", "{s}.removeprefix({a})", "{s}.removesuffix({a})",
            "''.join(sorted({s}))", "''.join(reversed({s}))", "{a}.join({s})", "{s}.expandtabs({k})",
            "''.join(c for c in {s} if c.isalpha())", "''.join(c for c in {s} if not c.isspace())",
            "''.join(c.upper() if i % 2 == 0 else c for i, c in enumerate({s}))", "{s}.casefold()",
            "' '.join({s}.split())", "{s}.translate(str.maketrans({a}, {b}))" ,
            "{s}.partition({a})[0]", "{s}.partition({a})[2]", "{s}.rpartition({a})[0]",
            "{s}.split({a})[0]", "{s}.split({a})[-1]", "''.join(dict.fromkeys({s}))", "{s}.title().swapcase()",
        ]
        tmpl = r.choice(opts)
        b = self.lit_s()
        f = repr(r.choice("*#-0 ab"))
        if "maketrans" in tmpl:
            x = r.choice(["abc", "aeiou", "xyz", "ab", "-_"])
            y = "".join(r.choice(ALPHA + "*#") for _ in x)
            arg, b = repr(x), repr(y)
        if "center" in tmpl or "ljust" in tmpl or "rjust" in tmpl or "zfill" in tmpl:
            kk = self.lit_i(0, 14)
        if "removeprefix" in tmpl or "removesuffix" in tmpl or "{a}.join" in tmpl:
            arg = self.lit_s()
        expr = tmpl.format(s=s, a=arg, b=b, k=kk, f=f)
        tgt = s if r.random() < 0.5 else self.newvar("str", NAMES_S)
        self.vars[tgt] = "str"
        self.touch(tgt)
        self.emit("%s = %s" % (tgt, expr))
        return True

    def t_str_query(self):
        r = self.rng
        s = self.pick("str")
        if s is None:
            return False
        c = self.pick("chr")
        arg = c if (c and r.random() < 0.6) else self.lit_s()
        opts = [("int", "{s}.count({a})"), ("int", "{s}.find({a})"), ("int", "{s}.rfind({a})"),
                ("int", "len({s})"), ("int", "sum(1 for c in {s} if c.isupper())"),
                ("int", "sum(c.isdigit() for c in {s})"), ("bool", "{s}.startswith({a})"),
                ("bool", "{s}.endswith({a})"), ("bool", "{s}.isdigit()"), ("bool", "{s}.isalpha()"),
                ("bool", "{s}.isupper()"), ("bool", "{s}.islower()"), ("bool", "{s}.istitle()"),
                ("bool", "{s}.isalnum()"), ("bool", "{a} in {s}"), ("bool", "{s}.isspace()"),
                ("lstr", "{s}.split()"), ("lstr", "{s}.split({a})"), ("lstr", "list({s})"),
                ("lstr", "{s}.rsplit({a}, 1)"), ("lstr", "{s}.split({a}, 1)"), ("lstr", "list({s}.partition({a}))"),
                ("lstr", "{s}.splitlines()"), ("lint", "[ord(c) for c in {s}]"),
                ("lint", "[i for i, c in enumerate({s}) if c == {a}]"), ("lint", "[len(w) for w in {s}.split()]"),
                ("dict", "{{c: {s}.count(c) for c in {s}}}")]
        t, tmpl = r.choice(opts)
        pool = {"int": NAMES_I, "bool": ["flag", "ok", "res", "found"], "lstr": NAMES_W, "lint": NAMES_L,
                "dict": NAMES_D}[t]
        v = self.newvar(t, pool)
        self.emit("%s = %s" % (v, tmpl.format(s=s, a=arg)))
        return True

    def t_list(self):
        r = self.rng
        l = self.pick("lint", "lstr")
        if l is None:
            return False
        isint = self.vars[l] == "lint"
        x = (self.pick("int") or self.lit_i()) if isint else (self.pick("str", "chr") or self.lit_s())
        k = self.pick("int")
        kk = k if (k and r.random() < 0.4) else self.lit_i(-2, 5)
        stmts = ["{l}.append({x})", "{l}.insert({k}, {x})", "{l}.extend([{x}, {x}])", "{l}.sort()",
                 "{l}.sort(reverse=True)", "{l}.reverse()", "{l}.pop()", "{l}.pop(0)", "{l}.clear()",
                 "{l}.remove({x})", "del {l}[{k}]", "{l}[{k}] = {x}", "{l} += {l}[:{k}]"]
        exprs = ["sorted({l})", "sorted({l}, reverse=True)", "{l}[::-1]", "{l}[{k}:]", "{l}[:{k}]", "{l}[::2]",
                 "{l} + [{x}]", "{l} * 2", "list(dict.fromkeys({l}))", "[e for e in {l} if e != {x}]",
                 "{l}[1:] + {l}[:1]"]
        if isint:
            exprs += ["[e * {k} for e in {l}]", "[e for e in {l} if e % 2 == 0]", "[e for e in {l} if e > {k}]",
                      "sorted({l}, key=lambda e: (e % 3, e))", "[abs(e) for e in {l}]",
                      "[e - {l}[0] for e in {l}]", "sorted(set({l}))", "[e // 2 for e in {l}]",
                      "[i * e for i, e in enumerate({l})]"]
        else:
            exprs += ["[w.upper() for w in {l}]", "[w for w in {l} if len(w) > {k}]",
                      "sorted({l}, key=len)", "[w[::-1] for w in {l}]", "[w + {x} for w in {l}]",
                      "[w for w in {l} if w.isalpha()]", "sorted({l}, key=lambda w: (len(w), w))"]
        if r.random() < 0.45:
            self.emit(r.choice(stmts).format(l=l, x=x, k=kk))
            self.touch(l)
        else:
            tgt = l if r.random() < 0.5 else self.newvar(self.vars[l], NAMES_L if isint else NAMES_W)
            self.touch(tgt)
            self.emit("%s = %s" % (tgt, r.choice(exprs).format(l=l, x=x, k=kk)))
        return True

    def t_list_query(self):
        r = self.rng
        l = self.pick("lint", "lstr")
        if l is None:
            return False
        isint = self.vars[l] == "lint"
        x = (self.pick("int") or self.lit_i()) if isint else (self.pick("str", "chr") or self.lit_s())
        if isint:
            opts = [("int", "sum({l})"), ("int", "len({l})"), ("int", "{l}.count({x})"), ("int", "max({l})"),
                    ("int", "min({l})"), ("int", "{l}.index({x})"), ("int", "sum(e for e in {l} if e > 0)"),
                    ("bool", "{x} in {l}"), ("bool", "all(e >= 0 for e in {l})"), ("bool", "any(e % 5 == 0 for e in {l})"),
                    ("str", "''.join(str(e) for e in {l})"), ("str", "','.join(map(str, {l}))"),
                    ("dict", "{{e: {l}.count(e) for e in {l}}}"), ("int", "{l}[-1] if {l} else -1")]
        else:
            opts = [("str", "''.join({l})"), ("str", "' '.join({l})"), ("str", "{x}.join({l})"),
                    ("int", "len({l})"), ("int", "{l}.count({x})"), ("int", "sum(len(w) for w in {l})"),
                    ("bool", "{x} in {l}"), ("str", "max({l}, key=len) if {l} else ''"),
                    ("dict", "{{w: len(w) for w in {l}}}"), ("dict", "dict(enumerate({l}))"),
                    ("lint", "[len(w) for w in {l}]")]
        t, tmpl = r.choice(opts)
        pool = {"int": NAMES_I, "bool": ["flag", "ok", "res"], "str": NAMES_S, "dict": NAMES_D,
                "lint": NAMES_L}[t]
        v = self.newvar(t, pool)
        self.emit("%s = %s" % (v, tmpl.format(l=l, x=x)))
        return True

    def t_dict(self):
        r = self.rng
        d = self.pick("dict")
        if d is None:
            return False
        key = self.pick("str", "chr") if r.random() < 0.4 else None
        key = key or repr(r.choice(WORDS[:26]))
        x = self.pick("int") or self.lit_i()
        opts = [("stmt", "{d}[{k}] = {x}"), ("stmt", "{d}.pop({k}, None)"), ("stmt", "{d}.setdefault({k}, {x})"),
                ("stmt", "{d}.update({{{k}: {x}}})"), ("stmt", "{d}[{k}] = {d}.get({k}, 0) + {x}"),
                ("int", "{d}.get({k}, {x})"), ("int", "len({d})"), ("int", "sum({d}.values())"),
                ("lstr", "sorted({d})"), ("lstr", "list({d}.keys())"), ("lint", "list({d}.values())"),
                ("lstr", "sorted({d}, key=lambda k: ({d}[k], k))"), ("dict", "{{k: v for k, v in {d}.items() if v > {x}}}"),
                ("dict", "dict(sorted({d}.items(), key=lambda kv: kv[1]))"), ("bool", "{k} in {d}"),
                ("str", "max({d}, key={d}.get) if {d} else ''"), ("dict", "{{v: k for k, v in {d}.items()}}"),
                ("stmt", "{d}.clear()") if r.random() < 0.1 else ("int", "len({d})")]
        t, tmpl = r.choice(opts)
        code = tmpl.format(d=d, k=key, x=x)
        if t == "stmt":
            self.emit(code)
            self.touch(d)
        else:
            pool = {"int": NAMES_I, "lstr": NAMES_W, "lint": NAMES_L, "dict": NAMES_D, "bool": ["flag", "ok"],
                    "str": NAMES_S}[t]
            v = self.newvar(t, pool) if not (t == "dict" and r.random() < 0.5) else d
            self.vars[v] = t
            self.touch(v)
            self.emit("%s = %s" % (v, code))
        return True

    def t_int(self):
        r = self.rng
        n = self.pick("int")
        if n is None:
            return False
        k = self.lit_i(1, 7)
        opts = ["{n} * {k} + 1", "{n} // {k}", "{n} % {k}", "abs({n} - {k})", "{n} ** 2", "{n} & {k}", "{n} | {k}",
                "{n} ^ {k}", "-{n}", "{n} << 1", "max({n}, {k})", "min({n}, {k})", "({n} + {k}) % 10",
                "sum(int(c) for c in str(abs({n})))", "int(str(abs({n}))[::-1])"]
        tgt = n if r.random() < 0.5 else self.newvar("int", NAMES_I)
        self.vars[tgt] = "int"
        self.touch(tgt)
        self.emit("%s = %s" % (tgt, r.choice(opts).format(n=n, k=k)))
        return True

    def t_loop(self):
        """A short for/while loop with an accumulator."""
        r = self.rng
        kind = r.randrange(6)
        s, l, n = self.pick("str"), self.pick("lint", "lstr"), self.pick("int")
        c = self.pick("chr")
        a = c if (c and r.random() < 0.5) else self.lit_s()
        if kind == 0 and s:
            acc = self.newvar("str", ["result", "out", "res", "new_text", "acc"])
            ch = r.choice(["ch", "c", "char", "letter"])
            cond = r.choice(["{ch}.isupper()", "{ch}.isdigit()", "{ch} in 'aeiou'", "{ch} == {a}",
                             "{ch}.isalpha()", "{ch} != ' '", "{ch}.islower()"]).format(ch=ch, a=a)
            then = r.choice(["{ch}.lower()", "{ch} * 2", "{ch}.upper()", "'*'", "{ch} + {a}", "''"]).format(ch=ch, a=a)
            els = r.choice(["{ch}", "{ch}.swapcase()", "''", "'-'"]).format(ch=ch)
            self.emit("%s = ''" % acc)
            self.emit("for %s in %s:" % (ch, s))
            self.emit("if %s:" % cond, 2)
            self.emit("%s += %s" % (acc, then), 3)
            if r.random() < 0.7:
                self.emit("else:", 2)
                self.emit("%s += %s" % (acc, els), 3)
            return True
        if kind == 1 and l:
            isint = self.vars[l] == "lint"
            acc = self.newvar("lint" if isint else "lstr", ["result", "output", "res", "new_list", "acc"])
            i, e = r.choice([("i", "x"), ("idx", "val"), ("i", "item"), ("j", "e")])
            cond = r.choice(["{i} % 2 == 0", "{i} > 0", "{i} % 3 != 1"]).format(i=i) if r.random() < 0.5 else \
                (r.choice(["{e} > {i}", "{e} % 2 == 1", "{e} not in {acc}"]) if isint else
                 r.choice(["len({e}) > {i}", "{e} not in {acc}", "{e}.islower()"])).format(e=e, i=i, acc=acc)
            then = (r.choice(["{acc}.append({e} + {i})", "{acc}.insert(0, {e})", "{acc}.append({e} * {e})",
                              "{acc}.append({e})"]) if isint else
                    r.choice(["{acc}.append({e}.upper())", "{acc}.insert(0, {e})", "{acc}.append({e}[::-1])",
                              "{acc}.append({e} + str({i}))"])).format(acc=acc, e=e, i=i)
            self.emit("%s = []" % acc)
            self.emit("for %s, %s in enumerate(%s):" % (i, e, l))
            self.emit("if %s:" % cond, 2)
            self.emit(then, 3)
            return True
        if kind == 2 and l and self.vars[l] == "lint":
            k = self.lit_i(0, 6)
            self.emit("while %s and %s[-1] %s %s:" % (l, l, r.choice([">", "<", ">=", "!="]), k))
            self.emit("%s.pop()" % l, 2)
            self.touch(l)
            return True
        if kind == 3 and n:
            acc = self.newvar("int", ["total", "digits", "acc", "res"])
            m = self.newvar("int", ["m", "t", "rest"])
            self.emit("%s = 0" % acc)
            self.emit("%s = abs(%s)" % (m, n))
            self.emit("while %s > 0:" % m)
            self.emit("%s += %s %% %s" % (acc, m, r.choice(["10", "2", "3", "7"])), 2)
            self.emit("%s //= %s" % (m, r.choice(["10", "2", "3"])), 2)
            return True
        if kind == 4 and s:
            cnt = self.newvar("dict", ["counts", "freq", "seen", "d"])
            ch = r.choice(["ch", "c", "char"])
            self.emit("%s = {}" % cnt)
            self.emit("for %s in %s:" % (ch, s))
            self.emit("%s[%s] = %s.get(%s, 0) + 1" % (cnt, ch, cnt, ch), 2)
            return True
        if kind == 5 and s and n:
            i = r.choice(["i", "j", "pos"])
            acc = self.newvar("str", ["result", "out", "res"])
            self.emit("%s = ''" % acc)
            self.emit("for %s in range(%s, len(%s), %s):" % (i, r.choice(["0", "1"]), s,
                                                             r.choice(["1", "2", "3", "max(1, abs(%s))" % n])))
            self.emit("%s = %s[%s] + %s" % (acc, s, i, acc) if r.random() < 0.5 else
                      "%s += %s[%s]" % (acc, s, i), 2)
            return True
        return False

    def t_branch(self):
        r = self.rng
        s = self.pick("str")
        l = self.pick("lint", "lstr")
        n = self.pick("int")
        opts = []
        if s:
            opts += [("len(%s) > %s" % (s, self.lit_i(1, 9)), s, "str"),
                     ("%s.startswith(%s)" % (s, self.lit_s()), s, "str"),
                     ("%s in %s" % (self.lit_s(), s), s, "str")]
        if l:
            opts += [("len(%s) %% 2 == 0" % l, l, self.vars[l]), ("not %s" % l, l, self.vars[l])]
        if n:
            opts += [("%s > %s" % (n, self.lit_i(0, 6)), n, "int"), ("%s %% 2 == 0" % n, n, "int")]
        if not opts:
            return False
        cond, v, t = r.choice(opts)
        self.touch(v)
        self.emit("if %s:" % cond)
        if t == "str":
            self.emit("%s = %s" % (v, r.choice(["%s[::-1]", "%s.upper()", "%s + '!'", "%s[1:]"]) % v), 2)
            if r.random() < 0.6:
                self.emit("else:")
                self.emit("%s = %s" % (v, r.choice(["%s.lower()", "%s * 2", "%s.strip()", "'#' + %s"]) % v), 2)
        elif t == "int":
            self.emit("%s = %s" % (v, r.choice(["%s // 2", "%s - 3", "%s * 3"]) % v), 2)
            self.emit("else:")
            self.emit("%s = %s" % (v, r.choice(["%s + 1", "-%s", "%s * 2"]) % v), 2)
        else:
            self.emit(r.choice(["return %s" % v, "%s = %s[::-1]" % (v, v), "return len(%s)" % v]), 2)
        return True

    def build(self):
        r = self.rng
        sig = r.choice([["str"], ["str", "chr"], ["str", "int"], ["lint"], ["lint", "int"], ["lstr"],
                        ["lstr", "chr"], ["dict"], ["dict", "chr"], ["str", "str"], ["lint", "lint"],
                        ["str", "chr", "chr"], ["lint", "int", "int"], ["dict", "lstr"], ["str", "lint"]])
        for t in sig:
            pool = {"str": NAMES_S, "chr": NAMES_C, "int": NAMES_I, "lint": NAMES_L, "lstr": NAMES_W,
                    "dict": NAMES_D}[t]
            p = self.newvar(t, pool)
            self.params.append((p, t))
        n_st = r.randint(2, 6)
        tmpls = [self.t_str, self.t_str_query, self.t_list, self.t_list_query, self.t_dict, self.t_int,
                 self.t_loop, self.t_branch]
        weights = [5, 3, 5, 3, 3, 2, 4, 2]
        done = tries = 0
        while done < n_st and tries < 40:
            tries += 1
            if r.choices(tmpls, weights)[0]():
                done += 1
        if done < 2:
            return None
        # return: the most recently written variable (usually), else another variable, or a tuple of the last two
        cands = list(self.recent)
        ret = cands[-1] if r.random() < 0.8 else r.choice(cands)
        if r.random() < 0.15 and len(cands) >= 2:
            ret = "(%s, %s)" % (cands[-2], cands[-1])
        elif r.random() < 0.08:
            ret = "f'{%s}-{len(str(%s))}'" % (ret, ret)
        self.emit("return %s" % ret)
        head = "def f(%s):" % ", ".join(p for p, _ in self.params)
        return "\n".join([head] + self.lines)


def gen_program(seed_key):
    """(code, test) — test is a few assert-free literal calls `f(...)` the pipeline reads as seed inputs."""
    rng = random.Random(seed_key)
    for _ in range(10):
        g = Gen(rng)
        code = g.build()
        if code is None or code.count("\n") > 16:
            continue
        calls = []
        for _ in range(6):
            args = [gen_value(t, rng) for _, t in g.params]
            calls.append("f(%s)" % ", ".join(repr(a) for a in args))
        return code, "\n".join(calls)
    return None, None
