#!/usr/bin/env python3
"""Translation factory stage F (Claude 623cf627, 2026-11-30): kept rows -> training documents. Text only.
Our own templates, not the MultiPL-E prompt text (repo licence clause 4): the MultiPL-E doc-comment block is removed and
the ORIGINAL problem statement (stage A, cleaned) is written in a randomly chosen native comment style; shell argument
hints ("$1 is a space-separated list") are kept because they define the calling convention; Java/C# class name is
Problem or Solution; unused MultiPL-E imports are pruned; the closing braces kept at the start of the tests are restored.
Statement text = target_problem(): stdin/stdout statements and statements with a Python None are dropped, True/False -> true/false,
the Python function name -> the target-language name; --keep-ids keeps only stage-G gate_pass rows.
Templates (seeded per row): T1 function file (55 %), T2 function file + its executable tests (25 %), T3 Markdown
problem/solution (20 %). Problem-level near-duplicates (MinHash over statement word 5-shingles, Jaccard >= 0.8 verified
exactly) keep only the first problem of a cluster for all languages.
usage: xl_render.py [--no-tests] [--group code_xlate_<x>] [--keep-names f1,f2] [--keep-ids g1,g2] OUT_DIR KEPT_GLOB [KEPT_GLOB ...]
  -> OUT_DIR/<group>/part_*.parquet (>= 32), render.json (default group code_xlate_kodcode)"""
import glob, hashlib, importlib.util, json, os, random, re, sys, textwrap, collections

NAMES = {"cpp": "C++", "java": "Java", "js": "JavaScript", "ts": "TypeScript", "php": "PHP", "cs": "C#", "sh": "Bash"}
FENCE = {"cpp": "cpp", "java": "java", "js": "javascript", "ts": "typescript", "php": "php", "cs": "csharp", "sh": "bash"}
NO_TESTS = False  # set by --no-tests


def dedent_problem(doc):
    return "\n".join(x[4:] if x.startswith("    ") else x for x in doc.split("\n")).strip()


def split_prompt(lang, prompt):
    lines = prompt.rstrip("\n").split("\n")
    sig = lines[-1]
    head, hints = [], []
    for l in lines[:-1]:
        s = l.strip()
        if lang == "sh" and s.startswith("#") and not s.startswith("#!"):
            if re.match(r"#\s*\$\d+ is ", s):
                hints.append(s.lstrip("# ").strip())
            continue
        if s.startswith("//") or (lang == "php" and s.startswith("#")):
            continue
        head.append(l)
    return head, hints, sig


def prune_head(lang, head, code):
    out = []
    for l in head:
        s = l.strip()
        if lang == "java" and s.startswith("import "):
            pkg = s[len("import "):].rstrip(";")
            need = {"java.util.*": True, "java.util.stream.*": bool(re.search(r"\bCollectors\b|\.stream\(\)|IntStream|Stream\.", code)),
                    "java.math.*": bool(re.search(r"\bBig(Integer|Decimal)\b", code)),
                    "org.javatuples.*": bool(re.search(r"\b(Pair|Triplet|Quartet|Unit|Quintet)\b", code)),
                    "java.security.*": "MessageDigest" in code, "java.io.*": bool(re.search(r"\b(BufferedReader|IOException)\b", code)),
                    "java.lang.reflect.*": False}.get(pkg, True)
            if need:
                out.append(l)
            continue
        if lang == "cs" and s.startswith("using "):
            ns = s[len("using "):].rstrip(";")
            need = {"System": True, "System.Collections.Generic": True,
                    "System.Linq": bool(re.search(r"\.(Select|Where|OrderBy|OrderByDescending|ToList|ToArray|Sum|Max|Min|Any|All|Count|Distinct|First|Last|Skip|Take|Aggregate|Reverse|Concat|Zip|GroupBy|SequenceEqual)\(", code)),
                    "System.Text": "StringBuilder" in code, "System.Numerics": "BigInteger" in code,
                    "System.Diagnostics": "Debug." in code, "System.Security.Cryptography": False}.get(ns, True)
            if need:
                out.append(l)
            continue
        if lang == "cpp" and s.startswith("#include<assert.h>"):
            if "assert(" in code:
                out.append(l)
            continue
        out.append(l)
    return out


def comment(lang, text, hints, rng, indent):
    wrap = lambda t: [w for para in t.split("\n") for w in (textwrap.wrap(para, 96) or [""])]  # noqa: E731
    body = wrap(text) + ([""] + hints if hints else [])
    if lang == "sh":
        return [indent + ("# " + b if b else "#") for b in body]
    if rng.random() < 0.5:
        return [indent + "/**"] + [indent + (" * " + b if b else " *") for b in body] + [indent + " */"]
    return [indent + ("// " + b if b else "//") for b in body]


def closing(tests):
    close = []
    for line in tests.split("\n"):
        if line.strip() in ("}", ""):
            close.append(line)
        else:
            break
    return "\n".join(close).strip("\n")


_spec = importlib.util.spec_from_file_location("xl_junk", os.path.join(os.path.dirname(os.path.abspath(__file__)), "xl_junk.py"))
_junk = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_junk)


# 2026-11-30 (v3 monitoring judge: C++/C#/Java 5.5-7 % "match" defects, almost all from these): statements that demand Python
# exceptions, runtime type checks, or floating-point values over an all-integer inferred signature cannot be matched in typed targets.
PYEXC = re.compile(r"\b(ValueError|TypeError|KeyError|IndexError|ZeroDivisionError|AttributeError|RuntimeError|NotImplementedError|"
                   r"AssertionError|StopIteration|OverflowError|FileNotFoundError|IOError|OSError|NameError|ImportError|ArithmeticError|"
                   r"LookupError|UnicodeError)\b|\braises?\b(?!\s+to\b)|\bexcept\b")
TYPECHK = re.compile(r"\bnon-(numeric|integer|integral|string|list|float|number)\b|\bisinstance\b|\btype[- ]check|\binvalid (input |argument )?types?\b|"
                     r"\bof (the )?(wrong|incorrect|invalid|unexpected) type\b|\bnot (an? )?(integer|int|number|numeric|float|string|list|"
                     r"dictionary|tuple)s?\b[^.\n]{0,60}\b(raise|error|exception|return)", re.I)
FLOATY = re.compile(r"\b(float|floats|floating[- ]point|real numbers?|decimal numbers?|double[- ]precision)\b", re.I)
# 2026-12-01 (render_kc_v1 spot check: ~9 % of statements are chat requests, 27 % of KodCode "Filter"): greetings, "can/could you",
# please/thanks, first-person "I have/want ...", "how can I", "code snippet", "my code" -> drop (precision first; no rewriting).
CHAT = re.compile(r"(?i:\b(hello|hi|hey|greetings)\b\s*[,!.])|(?i:\b(could|can|would|will) you\b)|(?i:\bplease\b)|(?i:\bthanks?\b|\bthank you\b)|"
                  r"(?i:\bcode snippet\b)|(?i:\bhow (can|do|should|would|could) (i|we)\b)|"
                  r"(?:^|[^\w'])I(?:'m|'d|'ve| (?:have|had|need|want|wanted|am|was|would|wrote|tried|think|know|got|came|found|use|used|like|hope)\b)|"
                  r"(?i:\bmy (code|program|function|script|solution|attempt|implementation|project|teacher|homework|assignment)\b)")


def target_problem(r):
    """The statement exactly as it appears in the rendered document, or None if the row must be dropped (shared with the stage-G
    gate, so the judge sees the final text). 2026-11-30 Han 「数据一定保精度 召回少点都行」:
    stdin/stdout statements -> drop; a Python None in the statement (no uniform target equivalent) -> drop; Python exception names /
    "raise" / runtime type checks -> drop; floating-point wording over a signature without float -> drop; True/False -> true/false
    (all seven targets spell booleans in lower case); the Python function name -> the target name when they differ (Java/C#)."""
    problem = dedent_problem(r["problem"])
    if _junk.STDIN.search(problem) or re.search(r"\bNone\b", problem) or PYEXC.search(problem) or TYPECHK.search(problem) or CHAT.search(problem):
        return None
    if FLOATY.search(problem) and "float" not in (r.get("python_sig") or "float"):
        return None
    problem = re.sub(r"\bTrue\b", "true", re.sub(r"\bFalse\b", "false", problem))
    sig = r["prompt"].rstrip("\n").split("\n")[-1]
    pyname = re.match(r"def (\w+)\(", r.get("python_sig") or "")
    tname = re.findall(r"(\w+)\s*\(", sig)
    if pyname and tname and tname[0] != pyname.group(1):
        problem = re.sub(rf"\b{re.escape(pyname.group(1))}\b", tname[0], problem)
    return problem


def render(r, rng):
    lang = r["lang"]
    head, hints, sig = split_prompt(lang, r["prompt"])
    problem = target_problem(r)
    assert problem is not None, r["id"]
    body = r["completion"].rstrip("\n")
    t = rng.random()
    tmpl = "T1" if t < 0.55 else ("T2" if t < 0.80 else "T3")
    if NO_TESTS and tmpl == "T2":
        tmpl = "T1"  # --no-tests (2026-12-01): no executable tests in training docs (code_syn_s3 harness taught TS harness emission)
    code_for_imports = body + ("\n" + r["tests"] if tmpl == "T2" else "")
    head = prune_head(lang, head, code_for_imports + sig)
    cls = "Solution" if rng.random() < 0.5 else "Problem"
    head = [l.replace("class Problem {", f"class {cls} {{") for l in head]
    indent = re.match(r"\s*", sig).group(0)
    close = closing(r["tests"])
    if tmpl == "T3":
        code = "\n".join(head + [sig]) + body + "\n" + close
        if lang in ("java", "cs") and f"class {cls}" in code:
            code = code.rstrip() + "\n}"
        return tmpl, (f"Problem:\n{problem}\n\nSolution in {NAMES[lang]}:\n```{FENCE[lang]}\n{code.strip()}\n```\n")
    doc = head + comment(lang, problem, hints, rng, indent) + [sig]
    text = "\n".join(doc) + body + "\n"
    if tmpl == "T2":
        tests = r["tests"].replace("class Problem", f"class {cls}")
        return tmpl, text + tests.rstrip() + "\n"
    text += close
    if lang in ("java", "cs") and f"class {cls}" in text:
        text = text.rstrip() + "\n}"
    return tmpl, text.rstrip() + "\n"


def shingles(text):
    w = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(w[i:i + 5]) for i in range(max(1, len(w) - 4))}


def minhash(sh, perms=64):
    out = []
    for i in range(perms):
        salt = str(i).encode()
        out.append(min(int.from_bytes(hashlib.blake2b(salt + s.encode(), digest_size=8).digest(), "big") for s in sh))
    return out


def main():
    import pyarrow as pa, pyarrow.parquet as pq
    argv = sys.argv[1:]
    global NO_TESTS
    if "--no-tests" in argv:  # 2026-12-01: T2 rows are rendered as T1 (same seeded draws); tests never reach training docs
        argv.remove("--no-tests"); NO_TESTS = True
    keepn, keepi, group = None, None, "code_xlate_kodcode"
    if "--keep-ids" in argv:  # stage-G gate_pass.txt files (row ids name|lang); rows not listed are dropped
        i = argv.index("--keep-ids"); fs = argv[i + 1].split(","); del argv[i:i + 2]
        keepi = set(x.strip() for f in fs for x in open(f) if x.strip())
    if "--group" in argv:  # output group name; v3 (OCI + multi-function KodCode) uses code_xlate_v3
        i = argv.index("--group"); group = argv[i + 1]; del argv[i:i + 2]
        assert re.fullmatch(r"code_xlate_[a-z0-9]+", group), group
    if "--keep-names" in argv:  # union of stage-A4 diff_keep.txt files (problem names)
        i = argv.index("--keep-names"); fs = argv[i + 1].split(","); del argv[i:i + 2]
        keepn = set(x.strip() for f in fs for x in open(f) if x.strip())
    out, globs = argv[0], argv[1:]
    rows = [json.loads(l) for g in globs for f in sorted(glob.glob(g)) for l in open(f)]
    n_in = len(rows)
    if keepn is not None:
        rows = [r for r in rows if r["name"] in keepn]
    n_a4 = len(rows)
    rows = [r for r in rows if target_problem(r) is not None]  # stdin statements / Python None
    n_stdin = n_a4 - len(rows)
    if keepi is not None:
        rows = [r for r in rows if r["id"] in keepi]
    probs = {}
    for r in rows:
        probs.setdefault(r["name"], dedent_problem(r["problem"]))
    # problem-level near-duplicate clusters (LSH 16 bands x 4 rows, exact Jaccard check)
    names = sorted(probs)
    sh = {n: shingles(probs[n]) for n in names}
    mh = {n: minhash(sh[n]) for n in names}
    buckets, drop = collections.defaultdict(list), set()
    for n in names:
        cand = set()
        for b in range(16):
            key = (b, tuple(mh[n][4 * b:4 * b + 4]))
            cand.update(buckets[key]); buckets[key].append(n)
        for m in cand:
            if m in drop:
                continue
            a, c = sh[n], sh[m]
            if len(a & c) / max(1, len(a | c)) >= 0.8:
                drop.add(n); break
    keep_rows = [r for r in rows if r["name"] not in drop]
    rng = random.Random(20261130)
    docs, tc = [], collections.Counter()
    seen = set()
    for r in keep_rows:
        key = (r["lang"], re.sub(r"\s+", " ", r["completion"]).strip())
        if key in seen:
            tc["exact_dup_code"] += 1; continue
        seen.add(key)
        tmpl, text = render(r, random.Random(f"{r['id']}|20261130"))
        tc[tmpl] += 1; tc[r["lang"]] += 1
        src = group[len("code_"):]
        docs.append(dict(text=text, source_uid=f"{src}:{r['id']}", language=NAMES[r["lang"]], template=tmpl,
                         provider=f"{src}_flashnext", question_id=r.get("question_id", "")))
    rng.shuffle(docs)
    od = os.path.join(out, group)
    os.makedirs(od, exist_ok=False)
    nparts = max(32, (len(docs) + 4999) // 5000)
    for i in range(nparts):
        part = docs[i::nparts]
        pq.write_table(pa.Table.from_pylist(part), os.path.join(od, f"part_{i:05d}.parquet"), row_group_size=256, compression="zstd")
    st = dict(rows_kept_rows_in=n_in, rows_after_a4=n_a4, stdin_or_none_dropped=n_stdin, rows_after_gate=len(rows), problems=len(names), near_dup_problems=len(drop), rows_after_near_dup=len(keep_rows),
              docs=len(docs), parts=nparts, chars=sum(len(d["text"]) for d in docs), no_tests=NO_TESTS, **tc)
    json.dump(st, open(os.path.join(out, "render.json"), "w"), indent=1)
    print(json.dumps(st))


if __name__ == "__main__":
    main()
