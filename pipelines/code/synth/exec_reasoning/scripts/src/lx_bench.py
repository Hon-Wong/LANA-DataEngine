"""Build the decontamination reference set for the LANA-code execution data (Claude claude_lx_, 2026-11-14).

Read-only on benchmark files. Writes OUT/bench_refs.json with
  texts: [{bench, item, field, text}]  -> 13-word shingles (prompt / canonical solution / CRUXEval code + io)
  funcs: [{bench, item, code, fname}]  -> canonical AST forms + normalized exact text
Usage: lx_bench.py OUT_DIR
"""
import ast
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lx_common as C  # noqa: E402

S = Path("/leonardo_scratch/large/userexternal/hwang004")
CM = Path("/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029")
CRUX = S / "claude_code8b_qwenproto_20261112/data/raw/cruxeval_official/data/cruxeval.jsonl"
QP = S / "claude_code8b_qwenproto_20261112"
REFS = CM / "code_merge/bench/code_bench_refs.jsonl"  # HumanEval(+test), MBPP+(378), LiveCodeBench(1055), OJBench
MBPP_FULL = QP / "data/raw/mbpp_orig/mbpp.jsonl"     # all 974 MBPP problems
BCB = S / "claude_code8b_eval_20261107/bigcode/private/bigcodebench_v014.jsonl"


def jl(p):
    return [json.loads(l) for l in open(p) if l.strip()]


def top_funcs(code):
    try:
        t = ast.parse(code)
    except Exception:
        return []
    return [st.name for st in t.body if isinstance(st, ast.FunctionDef)]


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    texts, funcs, src = [], [], {}
    # CRUXEval: code, the input-prediction / output-prediction assertion
    rows = jl(CRUX)
    src["cruxeval"] = {"path": str(CRUX), "n": len(rows)}
    for r in rows:
        texts.append({"bench": "cruxeval", "item": r["id"], "field": "code", "text": r["code"]})
        texts.append({"bench": "cruxeval", "item": r["id"], "field": "io",
                      "text": "assert f(%s) == %s" % (r["input"], r["output"])})
        funcs.append({"bench": "cruxeval", "item": r["id"], "code": r["code"], "fname": "f"})
    # HumanEval / MBPP+ / LCB / OJBench from the existing code_merge reference file
    rows = jl(REFS)
    src["code_bench_refs"] = {"path": str(REFS), "n": len(rows)}
    he = {}
    for r in rows:
        texts.append({"bench": r["bench"], "item": str(r["item"]), "field": r["field"], "text": r["text"]})
        if r["bench"] == "humaneval" and r["field"] in ("prompt", "solution"):
            he.setdefault(str(r["item"]), {})[r["field"]] = r["text"]
        if r["bench"] == "mbpp" and r["field"] == "solution":
            for fn in top_funcs(r["text"]):
                funcs.append({"bench": "mbppplus", "item": str(r["item"]), "code": r["text"], "fname": fn})
    for it, d in he.items():
        code = d.get("prompt", "") + d.get("solution", "")
        for fn in top_funcs(code):
            funcs.append({"bench": "humaneval", "item": it, "code": code, "fname": fn})
    # MBPP full 974 (prompt text, code, test asserts are all shown in the MBPP prompt)
    rows = jl(MBPP_FULL)
    src["mbpp_full"] = {"path": str(MBPP_FULL), "n": len(rows)}
    for r in rows:
        it = str(r["task_id"])
        tl = r["test_list"] if isinstance(r["test_list"], list) else ast.literal_eval(r["test_list"])
        texts.append({"bench": "mbpp_full", "item": it, "field": "prompt", "text": r["text"]})
        texts.append({"bench": "mbpp_full", "item": it, "field": "solution", "text": r["code"]})
        texts.append({"bench": "mbpp_full", "item": it, "field": "test", "text": "\n".join(tl)})
        for fn in top_funcs(r["code"]):
            funcs.append({"bench": "mbpp_full", "item": it, "code": r["code"], "fname": fn})
    # MultiPL-E (HumanEval translations, 8 languages as evaluated): prompts + tests
    n = 0
    for p in sorted((QP / "inputs").glob("mple_*.jsonl")):
        for r in jl(p):
            texts.append({"bench": "multipl_e", "item": r["id"], "field": "prompt", "text": r["raw_prompt"]})
            n += 1
    for p in sorted((QP / "refs").glob("mple_*.jsonl")):
        for r in jl(p):
            texts.append({"bench": "multipl_e", "item": r["id"], "field": "test", "text": r.get("test", "")})
    src["multipl_e"] = {"path": str(QP / "inputs/mple_*.jsonl"), "n": n}
    # BigCodeBench v0.1.4 (1140): prompts + canonical solution
    rows = jl(BCB)
    src["bigcodebench"] = {"path": str(BCB), "n": len(rows)}
    for r in rows:
        it = r["task_id"]
        for fld in ("complete_prompt", "instruct_prompt", "canonical_solution"):
            texts.append({"bench": "bigcodebench", "item": it, "field": fld, "text": r[fld]})
        code = r["code_prompt"] + r["canonical_solution"]
        funcs.append({"bench": "bigcodebench", "item": it, "code": code, "fname": r["entry_point"]})
    # canonical forms
    nform = 0
    for fr in funcs:
        cf = C.canon_forms(fr["code"], fr["fname"])
        fr["canon"] = list(cf) if cf else None
        nform += cf is not None
        # normalized text of just that function (for the "contains a benchmark function exactly" rule)
        try:
            t = ast.parse(fr["code"])
            node = [st for st in t.body if isinstance(st, ast.FunctionDef) and st.name == fr["fname"]][0]
            seg = ast.get_source_segment(fr["code"], node) or ""
        except Exception:
            seg = ""
        fr["norm"] = " ".join(C.norm_words(seg))
        # same function after OUR normalization (docstrings/annotations stripped, renamed to f, ast.unparse)
        try:
            node2 = C._Normalizer(fr["fname"]).visit(ast.parse(seg).body[0])
            unp = ast.unparse(node2)
        except Exception:
            unp = ""
        fr["norm_f"] = " ".join(C.norm_words(unp))
        if unp:
            texts.append({"bench": fr["bench"], "item": fr["item"], "field": "func_unparsed_f", "text": unp})
    json.dump({"texts": texts, "funcs": funcs, "sources": src}, open(out / "bench_refs.json", "w"))
    by = {}
    for t in texts:
        by[t["bench"]] = by.get(t["bench"], 0) + 1
    short = sum(1 for f in funcs for k in ("norm", "norm_f") if 0 < len(f[k].split()) < C.N_GRAM)
    print(json.dumps({"texts": len(texts), "by_bench": by, "funcs": len(funcs), "canon_ok": nform,
                      "short_funcs_lt13words": short, "sources": src}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
