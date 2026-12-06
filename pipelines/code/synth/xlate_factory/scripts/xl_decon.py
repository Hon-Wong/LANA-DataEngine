#!/usr/bin/env python3
"""Translation factory stage A1 (Claude 623cf627, 2026-11-30): problem-level decontamination before any teacher call.
Uses the benchmark index of rewrite/decontam_render.py unchanged (prompts and references of BigCodeBench, HumanEval-X,
LBPP, LiveCodeBench, DS-1000, EvalPlus HumanEval/MBPP, MBPP 3-shot, CRUXEval, MultiPL-E; 13-token windows after its
normalisation, plus exact normalised-prompt match). A problem is dropped if its statement, its Python reference or its test
expressions share any 13-token window with the index, or its normalised statement equals a benchmark prompt.
Raw KodCode is read here (the 11-14 decontamination applied only to the rendered KodCode chat group).
usage: xl_decon.py DECONTAM_RENDER_PY STAGE_A_DIR [STAGE_A_DIR ...]  -> <dir>/decon_keep.txt, <dir>/decon.json"""
import importlib.util, json, sys

spec = importlib.util.spec_from_file_location("dr", sys.argv[1])
dr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dr)
idx, prompts, nfiles = dr.build_index()
print(json.dumps(dict(index_files=nfiles, grams=len(idx), prompts=len(prompts))), flush=True)
for A in sys.argv[2:]:
    st = {"problems": 0, "kept": 0, "gram_hit": 0, "prompt_equal": 0}
    keep = []
    for l in open(f"{A}/problems.jsonl"):
        p = json.loads(l)
        st["problems"] += 1
        q = "\n".join(x[4:] if x.startswith("    ") else x for x in p["doc"].split("\n"))
        qt = dr.norm_tokens(q)
        if " ".join(qt) in prompts:
            st["prompt_equal"] += 1
            continue
        text = q + "\n" + p["sig"] + "\n" + p["canon"] + "\n" + "\n".join(f"{p['fn']}({', '.join(c['args'])}) == {c['want']}" for c in p["cases"])
        if dr.grams(dr.norm_tokens(text)) & idx:
            st["gram_hit"] += 1
            continue
        st["kept"] += 1
        keep.append(p["file"][:-3])
    open(f"{A}/decon_keep.txt", "w").write("".join(n + "\n" for n in keep))
    json.dump(st, open(f"{A}/decon.json", "w"), indent=1)
    print(A, json.dumps(st), flush=True)
