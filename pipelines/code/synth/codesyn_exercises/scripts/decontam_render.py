#!/usr/bin/env python3
"""Decontaminate kept synthetic tasks against every code benchmark we report, then render training documents
(Claude 623cf627, 2026-11-23). Text only; no generated code runs here.

Benchmark index: prompts (CB/inputs/*.jsonl raw_prompt, E0a R/inputs/*.jsonl) and references (CB/refs/*.jsonl, any string
field) of BigCodeBench, HumanEval-X, LBPP, LiveCodeBench, DS-1000, HumanEval/MBPP (EvalPlus), MBPP 3-shot, CRUXEval and
MultiPL-E. Normalisation drops import/include/using lines, "Requirements:" lists and lines that are a single library name,
lowercases, and keeps [a-z0-9_]+ tokens. A task is dropped when it shares any 13-token window with the index or when its
normalised prompt equals a benchmark prompt (rule v1/v2 of the math pools, applied to code).

Rendering (plain documents, no chat template): S1 = solution file + tests; S2 = alternating StackOverflow-style
"Problem / A:" layout and a Markdown question/answer layout; S3 = solution (with its doc comment) + tests.
Output: OUT_DIR/{s1,s2,s3}/part_*.parquet (>= 32 parts each; columns text, source_uid); OUT_DIR/decontam.json.
Usage: decontam_render.py OUT_DIR KIND=KEPT_JSONL[,KEPT_JSONL...] [KIND=...]"""
import glob, hashlib, json, os, re, sys

import pyarrow as pa
import pyarrow.parquet as pq

CB = "/leonardo_scratch/large/userexternal/hwang004/claude_codebench_20261120"
E0A = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112/inputs"
N = 13
DROP = re.compile(r"^\s*(import\s|from\s+[\w\.]+\s+import\s|#\s*include|using\s+[\w\.]+\s*;|requirements:|-\s*[\w\.]+\s*$)", re.I)


def norm_tokens(text):
    keep = [l for l in (text or "").splitlines() if not DROP.match(l)]
    return re.findall(r"[a-z0-9_]+", "\n".join(keep).lower())


def grams(tokens):
    return {hash(" ".join(tokens[i:i + N])) for i in range(len(tokens) - N + 1)}


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def build_index():
    idx, prompts, nfiles = set(), set(), 0
    for path in sorted(glob.glob(CB + "/inputs/*.jsonl") + glob.glob(E0A + "/*.jsonl") + glob.glob(CB + "/refs/*.jsonl")):
        nfiles += 1
        for l in open(path, errors="replace"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            for s in strings(r):
                if len(s) < 40 or len(s) > 20000:
                    continue
                t = norm_tokens(s)
                idx |= grams(t)
                if "prompt" in path or "inputs" in path:
                    prompts.add(" ".join(t))
    return idx, prompts, nfiles


def task_text(kind, t):
    if kind == "s1":
        return t["prompt"] + "\n" + t["solution"] + "\n" + t["tests"], t["prompt"]
    if kind == "s2":
        return t["problem"] + "\n" + "\n".join(t["cases"]) + "\n" + t["solution"] + "\n" + t["expected"], t["problem"]
    return t["prompt"] + "\n" + t["solution"] + "\n" + t["tests"], t["prompt"]


def render(kind, t, i):
    if kind == "s1":
        return t["solution"].rstrip() + "\n\n\n" + t["tests"].rstrip() + "\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n"
    if kind == "s2":
        lib = (t.get("meta") or {}).get("lib", "python")
        if i % 2 == 0:
            return ("Problem:\n" + t["problem"].strip() + "\n\nA:\n<code>\n" + t["cases"][0].strip() + "\n</code>\n"
                    "BEGIN SOLUTION\n<code>\n" + t["solution"].strip() + "\n</code>\n")
        return ("### Question (" + lib + ")\n\n" + t["problem"].strip() + "\n\n```python\n" + t["cases"][0].strip() + "\n```\n\n"
                "### Answer\n\n```python\n" + t["solution"].strip() + "\n```\n")
    return render_s3(t)


HOIST = {"java": r"^\s*import\s", "csharp": r"^\s*using\s+[\w\.]+\s*;", "cpp": r"^\s*#\s*include\s"}
TEST_FILE = {"go": ("cand.go", "cand_test.go")}


def render_s3(t):
    """Each rendered document must itself be valid source: the same assembly the executor compiled."""
    lang, sol, tests = t["lang"], t["solution"].rstrip(), t["tests"].rstrip()
    if lang == "go":  # two files of one package, as `go test` saw them
        a, b = TEST_FILE["go"]
        return "// " + a + "\n" + sol + "\n\n// " + b + "\n" + tests + "\n"
    if lang == "java":  # same single-file assembly as the executor: only Main stays public
        sol = re.sub(r"^(\s*)public\s+((?:final\s+|abstract\s+)*(?:class|interface|enum)\s+(?!Main\b)\w+)", r"\1\2", sol, flags=re.M)
    if lang in HOIST:
        head, body = [], []
        for part in (sol, tests):
            for l in part.splitlines():
                (head if re.match(HOIST[lang], l) else body).append(l)
        return "\n".join(dict.fromkeys(head)) + "\n\n" + "\n".join(body).strip() + "\n"
    if lang == "php":
        return sol + "\n\n" + re.sub(r"^\s*<\?php\s*", "", tests) + "\n"
    return sol + "\n\n" + tests + "\n"


def main():
    out = sys.argv[1]
    specs = [a.split("=", 1) for a in sys.argv[2:]]
    os.makedirs(out, exist_ok=True)
    idx, prompts, nfiles = build_index()
    rep = dict(index_files=nfiles, index_grams=len(idx), index_prompts=len(prompts), kinds={})
    for kind, paths in specs:
        rows, drop_gram, drop_exact, n = [], 0, 0, 0
        for p in paths.split(","):
            for l in open(p):
                t = json.loads(l); n += 1
                full, prompt = task_text(kind, t)
                if " ".join(norm_tokens(prompt)) in prompts:
                    drop_exact += 1; continue
                if grams(norm_tokens(full)) & idx:
                    drop_gram += 1; continue
                rows.append(dict(text=render(kind, t, len(rows)), source_uid="codesyn_%s_%s" % (kind, t["id"])))
        os.makedirs(os.path.join(out, kind), exist_ok=True)
        nparts = max(32, (len(rows) + 1999) // 2000)  # the training stream reads whole files per rank: many small parts
        for k in range(nparts):
            part = rows[k::nparts]
            if part:
                pq.write_table(pa.Table.from_pylist(part), os.path.join(out, kind, "part_%05d.parquet" % k), row_group_size=512)
        toks = sum(len(r["text"]) for r in rows) / 3.3
        rep["kinds"][kind] = dict(kept_in=n, drop_exact_prompt=drop_exact, drop_13gram=drop_gram, written=len(rows),
                                  est_tokens_M=round(toks / 1e6, 2))
    json.dump(rep, open(os.path.join(out, "decontam.json"), "w"), indent=1)
    print(json.dumps(rep))


if __name__ == "__main__":
    main()
