#!/usr/bin/env python3
"""Translation factory stage D (Claude 623cf627, 2026-11-29): teacher output -> MultiPL-E program -> execution.
Per generated row (gen_client_rw.py output, status ok):
  1. take the first fenced code block; the block must start with the stage-B prompt (line by line, trailing whitespace
     ignored), otherwise 'prefix_mismatch';
  2. completion = the rest, truncated at the first MultiPL-E stop token of the language (same rule as the benchmark, so
     helper code after the function is cut and then fails to compile);
  3. hard-coding check: string expected outputs / string inputs (>= 3 chars) of the test cases that appear as quoted
     literals in the completion; >= 2 such cases -> 'hardcoded';
  4. program = process_test(lang, prompt, prompt + completion, tests) (copy of score_exec_v2.process_test), executed
     in the MultiPL-E container by the evaluation's own mple_exec.py (10 s per check).
Compute node only (executes generated code). Writes OUT/results.jsonl, OUT/kept.jsonl, OUT/summary.json.
usage: xl_exec.py GEN.jsonl STAGE_A_DIR STAGE_B_DIR OUT_DIR [--workers 16]"""
import ast, collections, json, os, re, shutil, subprocess, sys, zlib
from pathlib import Path

R = Path("/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112")
SIF = R / "containers/multipl_e_eval.sif"
JAR = R / "data/raw/ref_qwencoder/qc/qwencoder-eval/base/benchmarks/multiple-eval/javatuples-1.2.jar"
MPLE_EXEC = R / "code/mple_exec.py"
IMPORT_HELPER_CPP = ["#include<stdlib.h>", "#include<algorithm>", "#include<math.h>", "#include<stdio.h>",
                     "#include<vector>", "#include<string>", "#include<climits>", "#include<cstring>",
                     "#include<iostream>", "#include<cassert>"]
IMPORT_HELPER_CS = ["using System.Numerics;", "using System.Diagnostics;", "using System.Collections.Generic;",
                    "using System.Linq;", "using System.Text;", "using System.Security.Cryptography;", "using System.Collections.Generic;"]


def process_test(lang, prompt, code, test):  # copy of score_exec_v2.process_test (Qwen process_humaneval_test)
    if lang == "cpp":
        setup = "".join(s + "\n" for s in IMPORT_HELPER_CPP if s not in prompt)
        return setup + "\n" + code + "\n" + test
    if lang == "java":
        return code + "\n" + test
    if lang == "cs":
        return "".join(s + "\n" for s in IMPORT_HELPER_CS) + "\n" + code + "\n" + test
    if lang in ("js", "ts", "sh"):
        return code + "\n" + test
    if lang == "php":
        if code[:5] != "<?php":
            code = "<?php\n" + code
        return code + "\n" + test + "?>"
    raise ValueError(lang)


def block(text):
    m = re.search(r"```[A-Za-z0-9_+#-]*\n(.*?)```", text or "", re.S)
    return m.group(1) if m else None


def split_prefix(code, prompt):
    pl = prompt.rstrip("\n").split("\n")
    cl = code.split("\n")
    if len(cl) < len(pl):
        return None
    for a, b in zip(pl, cl):
        if a.rstrip() != b.rstrip():
            return None
    return "\n".join(cl[len(pl):])


def split_anchor(code, prompt):
    """Text after the prompt's last non-empty line (the signature), which must occur exactly once in the code."""
    sig = [l for l in prompt.rstrip("\n").split("\n") if l.strip()][-1].rstrip()
    cl = code.split("\n")
    hits = [i for i, l in enumerate(cl) if l.rstrip() == sig]
    if len(hits) != 1:
        return None
    return "\n".join(cl[hits[0] + 1:])


def truncate(s, stops):
    cut = len(s)
    for t in stops:
        i = s.find(t)
        if i != -1:
            cut = min(cut, i)
    return s[:cut]


COMMENT_RX = {"sh": re.compile(r"^\s*#(.*)$", re.M), "php": re.compile(r"^\s*(?://|#)(.*)$|/\*(.*?)\*/", re.M | re.S)}
C_LIKE = re.compile(r"//(.*)$|/\*(.*?)\*/", re.M | re.S)
BAD_COMMENT = re.compile(r"python|reference (solution|implementation|code)|original (code|solution)|translat|\bwait\b|\bhmm\b|"
                         r"\bactually\b|\bi think\b|not sure|might be wrong|is wrong|incorrect|flawed|\btodo\b|\bfixme\b|\bxxx\b", re.I)


def comment_check(lang, comp):
    rx = COMMENT_RX.get(lang, C_LIKE)
    texts = [" ".join(g for g in m.groups() if g) for m in rx.finditer(comp)]
    if any(BAD_COMMENT.search(t) for t in texts):
        return "bad_comment"
    lines = [l for l in comp.split("\n") if l.strip()]
    clines = [l for l in lines if re.match(r"\s*(//|#|/\*|\*)", l)]
    if len(clines) > 3 and len(clines) > 0.4 * len(lines):
        return "comment_heavy"
    return None


def quoted_hits(completion, cases):
    hits = 0
    for c in cases:
        vals = []
        for src in [c["want"]] + list(c["args"]):
            try:
                v = ast.literal_eval(src)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(v, str) and len(v) >= 3:
                vals.append(v)
        if any(('"' + v + '"') in completion or ("'" + v + "'") in completion for v in vals):
            hits += 1
    return hits


def r_problem_text(p):
    return p.get("doc") or ""


def main():
    argv = sys.argv[1:]
    nw = 16
    if "--workers" in argv:
        i = argv.index("--workers"); nw = int(argv[i + 1]); del argv[i:i + 2]
    si, sn = 0, 1  # --shard i/N: this process handles rows whose crc32(id) % N == i
    if "--shard" in argv:
        i = argv.index("--shard"); si, sn = map(int, argv[i + 1].split("/")); del argv[i:i + 2]
    gen, A, B, out = argv
    assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "executes generated code: compute only"
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    probs = {json.loads(l)["file"][:-3]: json.loads(l) for l in open(f"{A}/problems.jsonl")}
    tb = {}
    for f in Path(B).glob("*.jsonl"):
        for l in open(f):
            r = json.loads(l); tb[(r["name"], r["lang"])] = r
    st = collections.defaultdict(collections.Counter)
    rows, tasks = {}, []
    for l in open(gen):
        g = json.loads(l)
        if sn > 1 and zlib.crc32(g["id"].encode()) % sn != si:
            continue
        name, lang = g["id"].split("|")
        s = st[lang]; s["requests"] += 1
        if g.get("status") != "ok":
            s["gen_failed"] += 1; continue
        if (g.get("content") or "").strip().upper().startswith("SKIP"):
            s["teacher_skip"] += 1; continue
        code = block(g.get("content"))
        if code is None:
            s["no_block"] += 1; continue
        b = tb[(name, lang)]
        rest = split_prefix(code, b["prompt"])
        if rest is None:  # pilot 2: the teacher often drops the doc-comment lines; anchor on the signature line instead
            rest = split_anchor(code, b["prompt"])
            if rest is None:
                s["prefix_mismatch"] += 1; continue
            s["anchored"] += 1
        comp = truncate("\n" + rest if not rest.startswith("\n") else rest, b["stop_tokens"])
        if not comp.strip():
            s["empty_completion"] += 1; continue
        if quoted_hits(comp, probs[name]["cases"]) >= 2:
            s["hardcoded"] += 1; continue
        cc = comment_check(lang, comp)
        if cc:
            s[cc] += 1; continue
        prompt = b["prompt"].rstrip("\n")
        program = process_test(lang, prompt, prompt + comp, b["tests"])
        try:  # 2026-11-30: a lone surrogate in one row (65570220 OCIBL) made mple_exec crash for the whole shard -> drop the row
            (program + comp + r_problem_text(probs[name])).encode("utf-8")
        except UnicodeEncodeError:
            s["bad_unicode"] += 1; continue
        key = g["id"]
        rows[key] = dict(id=key, name=name, lang=lang, prompt=prompt, completion=comp, tests=b["tests"],
                         finish_reason=g.get("finish_reason"), usage=g.get("usage"))
        tasks.append(dict(key=key, lang=lang, task_id=name, test_code=program))
        s["executed"] += 1
    # 2026-11-30 fix: include a hash of the output dir; concurrent executions of different problem shards on one node used the
    # same work dir (job, shard index) and one run's cleanup deleted the other's files (65562311 KodCodeI lost all rows)
    wd = Path(f"/dev/shm/claude_xlx_{os.environ['SLURM_JOB_ID']}_{si}_{zlib.crc32(str(out.resolve()).encode()):08x}")
    shutil.rmtree(wd, ignore_errors=True); wd.mkdir(parents=True)
    (wd / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    shutil.copy(JAR, wd / "javatuples-1.2.jar"); shutil.copy(MPLE_EXEC, wd / "mple_exec.py")
    subprocess.run(["singularity", "exec", "--containall", "--cleanenv", "--workdir", str(wd), "-B", f"{wd}:/work", str(SIF),
                    "python3", "/work/mple_exec.py", "/work/tasks.jsonl", "/work/results.jsonl", "/work/tmp",
                    "/work/javatuples-1.2.jar", str(nw)], check=True)
    res = {json.loads(l)["key"]: json.loads(l) for l in open(wd / "results.jsonl")}
    with open(out / "results.jsonl", "w") as fr, open(out / "kept.jsonl", "w") as fk:
        for k, r in rows.items():
            x = res.get(k, {"result": "missing", "passed": False})
            r.update(result=str(x.get("result"))[:400], passed=bool(x.get("passed")))
            fr.write(json.dumps(r) + "\n")
            if r["passed"]:
                st[r["lang"]]["passed"] += 1
                p = probs[r["name"]]
                fk.write(json.dumps(dict(r, question_id=p["question_id"], python_sig=p["sig"], python_canon=p["canon"],
                                         problem=p["doc"])) + "\n")
    shutil.rmtree(wd, ignore_errors=True)
    summ = {lang: dict(c, pass_rate_of_requests=round(c["passed"] / max(1, c["requests"]), 3),
                       pass_rate_of_executed=round(c["passed"] / max(1, c["executed"]), 3)) for lang, c in st.items()}
    json.dump(summ, open(out / "summary.json", "w"), indent=1)
    for lang, c in summ.items():
        print(lang, json.dumps(c))


if __name__ == "__main__":
    main()
