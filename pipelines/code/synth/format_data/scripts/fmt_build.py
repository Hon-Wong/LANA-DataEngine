#!/usr/bin/env python3
"""Formatting data, part 1: re-render already execution-verified synthetic tasks (Claude 623cf627, 2026-11-27).
Han: 「我在想你是不是需要做一些formatting数据，少量的，可以用模型生成，但是一定要验证通过」.
Targets (rl_code/claude_codebench_20261120/regression_diag_20261127/README.md and chat_eval_20261126/results_20261126.md):
  A. chat, no-think: the prompt gives a function signature + doc comment in language L, the answer completes it in L
     (LANA answers non-Python chat prompts in Python). Source: S3 (8 languages) + S1 (Python) kept AND decontam-passed;
     the answer is the verified solution verbatim, so no new execution is needed.
  B. DS-1000-style slot filling, answer only (LANA re-creates the example inputs in [rate redacted] of DS-1000 answers and writes
     placeholder bodies in function-style prompts). Source: S2 kept + decontam-passed (3 independent input cases,
     independent `expected`). Two layouts: code block (`result = ...` slot) and function (`def f(x=example_x)` with
     BEGIN/END SOLUTION). Every rendered task goes through exec_fmt.py: clean run passes on all 3 cases (twice) AND the
     copy mutant (example inputs re-created inside the answer) fails.
Inputs: kept.jsonl of S1/S2/S3 (codesyn exec_20261127) and render_20261127 (decontam pass list).
Outputs: OUT/cc_fmt_lang__le8k/part_*.parquet (chat rows, L3 schema), OUT/ds_tasks.jsonl (to verify), OUT/build.json.
Usage: fmt_build.py EXEC_DIR RENDER_DIR OUT_DIR [N_LANG=12000] [N_PY=4000] [N_BLOCK=10000] [N_FUNC=5000]"""
import ast, glob, json, os, random, re, sys
from collections import Counter
import pyarrow as pa, pyarrow.parquet as pq

EX, RD, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
N_LANG, N_PY, N_BLOCK, N_FUNC = [int(x) for x in (sys.argv[4:8] + ["12000", "4000", "10000", "5000"][len(sys.argv[4:8]):])]
rng = random.Random(20261127)
os.makedirs(OUT, exist_ok=True)


def passed_ids(kind):
    ids, ds_layout = set(), set()
    for p in glob.glob(f"{RD}/{kind}/part_*.parquet"):
        t = pq.read_table(p, columns=["source_uid", "text"]).to_pydict()
        for u, x in zip(t["source_uid"], t["text"]):
            i = u.split(f"codesyn_{kind}_", 1)[1]
            ids.add(i)
            if kind == "s2" and x.startswith("Problem:\n"):
                ds_layout.add(i)
    return ids, ds_layout


def kept(kind):
    return [json.loads(l) for l in open(f"{EX}/{kind}/kept.jsonl")]


NAME_LINE = re.compile(r"^\s*(#|//|/\*+|\*|--)\s*(PROMPT|SOLUTION|TESTS)\b.*$")


def strip_name(code):
    lines = code.strip("\n").split("\n")
    while lines and NAME_LINE.match(lines[0]):
        lines.pop(0)
    return "\n".join(lines).strip("\n")


LANG = {"go": ("Go", "go"), "java": ("Java", "java"), "cpp": ("C++", "cpp"), "js": ("JavaScript", "javascript"),
        "ts": ("TypeScript", "typescript"), "php": ("PHP", "php"), "csharp": ("C#", "csharp"), "sh": ("Bash", "bash"),
        "python": ("Python", "python")}
USER = [
    "Complete the following {L} function:\n```{f}\n{p}\n```",
    "Complete the following function:\n```{f}\n{p}\n```",
    "```{f}\n{p}\n```\nComplete this function.",
    "Implement the function below.\n\n```{f}\n{p}\n```",
    "Here is the signature and documentation of a {L} function. Write the full implementation.\n\n```{f}\n{p}\n```",
    "Fill in the body of this function:\n\n```{f}\n{p}\n```",
    "Write the implementation of this {L} function.\n```{f}\n{p}\n```",
]


def chat_row(kind, t, lang):
    Ln, fence = LANG[lang]
    p, s = strip_name(t["prompt"]), strip_name(t["solution"])
    tmpl = rng.choice(USER)
    f = fence if rng.random() < 0.7 else ""
    user = tmpl.format(L=Ln, f=f, p=p)
    ans = f"```{fence}\n{s}\n```"
    if rng.random() < 0.15:
        ans = rng.choice(["Here is the implementation:\n\n", "Here is the completed function:\n\n"]) + ans
    msgs = [{"role": "user", "content": user}, {"role": "assistant", "content": ans}]
    n = (len(user) + len(ans)) // 3
    return dict(messages=msgs, id=f"fmt_lang:{kind}:{t['id']}", source="fmt_lang", subset=f"fmt_lang|{lang}", language=lang,
                thinking=False, rehydrated=False, prompt_tokens=len(user) // 3, target_tokens=len(ans) // 3, total_tokens=n,
                length_bucket="le2k" if n <= 2048 else "le8k", raw_sha256="")


CHAT_SCHEMA = pa.schema([("messages", pa.list_(pa.struct([("role", pa.string()), ("content", pa.string())]))),
                         ("id", pa.string()), ("source", pa.string()), ("subset", pa.string()), ("language", pa.string()),
                         ("thinking", pa.bool_()), ("rehydrated", pa.bool_()), ("prompt_tokens", pa.int32()),
                         ("target_tokens", pa.int32()), ("total_tokens", pa.int32()), ("length_bucket", pa.string()),
                         ("raw_sha256", pa.string())])  # = the L3 chat groups' schema (cc_l3_*__le8k)


def write_parts(rows, d, nparts=32):
    os.makedirs(d, exist_ok=True)
    rng.shuffle(rows)
    for k in range(nparts):
        part = rows[k::nparts]
        if part:
            pq.write_table(pa.Table.from_pylist(part, schema=CHAT_SCHEMA), f"{d}/part_{k:05d}.parquet", row_group_size=256)


# ---- A. chat language following ----
rep = {}
ok3, _ = passed_ids("s3"); ok1, _ = passed_ids("s1")
s3 = [t for t in kept("s3") if t["id"] in ok3]
by = {}
for t in s3:
    by.setdefault(t["lang"], []).append(t)
per = N_LANG // len(by)
rows = []
for lang, ts in sorted(by.items()):
    rng.shuffle(ts)
    rows += [chat_row("s3", t, lang) for t in ts[:per]]
s1 = [t for t in kept("s1") if t["id"] in ok1]
rng.shuffle(s1)
rows += [chat_row("s1", t, "python") for t in s1[:N_PY]]
write_parts(rows, f"{OUT}/cc_fmt_lang__le8k")
rep["A_chat_lang"] = dict(rows=len(rows), by_lang=dict(Counter(r["language"] for r in rows)),
                          est_tokens_M=round(sum(r["total_tokens"] for r in rows) / 1e6, 2))

# ---- B. DS slot filling (to verify) ----
ok2, ds_done = passed_ids("s2")
s2 = [t for t in kept("s2") if t["id"] in ok2]
rng.shuffle(s2)
s2.sort(key=lambda t: t["id"] in ds_done)  # prefer tasks not yet shown in the DS layout
SLOT = "result = ... # put solution in this variable"


def input_vars(case, sol):
    try:
        ct, st = ast.parse(case), ast.parse(sol)
    except SyntaxError:
        return None
    assigned = []
    for n in ct.body:
        tg = n.targets if isinstance(n, ast.Assign) else ([n.target] if isinstance(n, (ast.AnnAssign, ast.AugAssign)) else [])
        for x in tg:
            for m in ast.walk(x):
                if isinstance(m, ast.Name) and m.id not in assigned:
                    assigned.append(m.id)
    loads = {m.id for m in ast.walk(st) if isinstance(m, ast.Name) and isinstance(m.ctx, ast.Load)}
    stores = {m.id for m in ast.walk(st) if isinstance(m, ast.Name) and isinstance(m.ctx, ast.Store)}
    return [v for v in assigned if v in loads and v != "result"], stores


class Rename(ast.NodeTransformer):
    def __init__(self, vs):
        self.vs = set(vs)

    def visit_Name(self, n):
        if n.id in self.vs:
            n.id = "example_" + n.id
        return n


def split_imports(code):
    imp, rest = [], []
    for l in code.split("\n"):
        (imp if re.match(r"^(import|from)\s+\w", l) else rest).append(l)
    return imp, "\n".join(rest).strip("\n")


def indent(code, k=4):
    return "\n".join((" " * k + l) if l.strip() else l for l in code.split("\n"))


tasks, nb, nf, skip = [], 0, 0, Counter()
for t in s2:
    case1, sol = t["cases"][0].strip("\n"), t["solution"].strip("\n")
    iv = input_vars(case1, sol)
    if not iv:
        skip["parse"] += 1; continue
    vs, stores = iv
    if nb < N_BLOCK:
        text = ("Problem:\n" + t["problem"].strip() + "\n\nA:\n<code>\n" + case1 + "\n</code>\n" + SLOT + "\nBEGIN SOLUTION\n<code>\n"
                + sol + "\n</code>\nEND SOLUTION\n")
        tasks.append(dict(id="fmtds_block_" + t["id"], mode="ds", cases=t["cases"], expected=t["expected"], solution=sol + "\n",
                          copy_solution=case1 + "\n" + sol + "\n", text=text, layout="block"))
        nb += 1; continue
    if nf < N_FUNC:
        if not (1 <= len(vs) <= 3) or set(vs) & stores or re.search(r"^\s*(return|global|nonlocal)\b", sol, re.M) or '"""' in sol or "'''" in sol:
            skip["func_shape"] += 1; continue
        try:
            shown = ast.unparse(Rename(vs).visit(ast.parse(case1)))
        except Exception:
            skip["unparse"] += 1; continue
        imp_c, shown_rest = split_imports(shown)
        imp_s, body = split_imports(sol)
        imps = list(dict.fromkeys(imp_c + imp_s))
        sig = "def f(" + ", ".join(f"{v}=example_{v}" for v in vs) + "):"
        func = (sig + "\n    # return the solution in this function\n    # result = f(" + ", ".join(vs) + ")\n    ### BEGIN SOLUTION\n"
                + indent(body) + "\n    return result\n    ### END SOLUTION")
        text = "Problem:\n" + t["problem"].strip() + "\n\nA:\n<code>\n" + "\n".join(imps) + ("\n\n" if imps else "") + shown_rest + "\n" + func + "\n</code>\n"
        alias = "\n".join(f"example_{v} = {v}" for v in vs)
        call = "result = f(" + ", ".join(vs) + ")\n"
        verify = "\n".join(imps) + "\n" + alias + "\n" + func + "\n" + call
        copy_body = case1 + "\n" + body  # copy mutant: the answer re-creates the example inputs
        copy_func = (sig + "\n    ### BEGIN SOLUTION\n" + indent(copy_body) + "\n    return result\n    ### END SOLUTION")
        copy_verify = "\n".join(imps) + "\n" + alias + "\n" + copy_func + "\n" + call
        tasks.append(dict(id="fmtds_func_" + t["id"], mode="ds", cases=t["cases"], expected=t["expected"], solution=verify,
                          copy_solution=copy_verify, text=text, layout="func"))
        nf += 1; continue
    break
with open(f"{OUT}/ds_tasks.jsonl", "w") as f:
    for x in tasks:
        f.write(json.dumps(x) + "\n")
rep["B_ds_tasks"] = dict(block=nb, func=nf, skipped=dict(skip), already_ds_layout_used=sum(t["id"].split("_", 2)[2] in ds_done for t in tasks))
json.dump(rep, open(f"{OUT}/build.json", "w"), indent=1)
print(json.dumps(rep, indent=1))
