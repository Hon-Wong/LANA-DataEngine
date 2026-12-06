#!/usr/bin/env python3
"""General formatting data, step 1: items + blind verification requests (Claude 623cf627, 2026-11-27;
Han: 「通用的都做一下吧，做好不同模型验证」). Train splits only.
  mcq    ARC-Challenge/Easy (train+validation), OpenBookQA, SciQ, CommonsenseQA, QASC (4 of 8 options kept), MedMCQA (15k)
  hswag  HellaSwag train (15k), presented as in our 5-shot prompt ("Which is the most plausible continuation?")
  gsm    GSM8K train, decontam verdict "clean" in the math benchmark collection (solutions are the human ones)
  math   MATH train (hendrycks_math), verdict "clean"
MCQ decontamination: normalized exact question + any shared 13-token window with the full prompts of our evaluation inputs
(MMLU, ARC-C, HellaSwag, OpenBookQA, SciQ, TruthfulQA, GPQA 5-shot files incl. their exemplars; the prompts/ option files;
MMLU-Pro / GPQA extra holdout). Verification requests: every item is asked blind (no gold) to each verifier model.
Outputs: OUT/gen_items.jsonl, OUT/verify_requests.jsonl, OUT/gen_items.json (counts).
Usage: gen_items.py RAW_DIR OUT_DIR"""
import ctypes, glob, json, os, random, re, sys
from collections import Counter
ctypes.CDLL("libc.so.6").prctl(41, 1, 0, 0, 0)
import pyarrow.parquet as pq
sys.path.insert(0, "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_codesyn_20261123/code")
from decontam_render import norm_tokens, grams

RAW, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
rng = random.Random(20261128)
FS = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/8b/five_shot_212396_20261025/source/data"
PR = "/leonardo_work/EUHPC_E07_125/han/workspace/Megatron-LM/simplex_lta/prompts"
EH = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/math_benchmarks_20261111/extra_holdout"
MB = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/math_benchmarks_20261111"


def strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from strings(v)


idx, exact, nf = set(), set(), 0
files = glob.glob(f"{FS}/*.jsonl") + glob.glob(f"{PR}/*.jsonl") + glob.glob(f"{EH}/**/*.jsonl", recursive=True)
for p in files:
    nf += 1
    for line in open(p, errors="ignore"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        for s in strings(r):
            if 20 <= len(s) <= 50000:
                t = norm_tokens(s)
                idx |= grams(t)
                if len(s) < 2000:
                    exact.add(" ".join(t))
st = Counter()


def clean(q, opts):
    t = norm_tokens(q)
    if " ".join(t) in exact:
        st["drop_exact"] += 1; return False
    if grams(norm_tokens(q + " " + " ".join(opts))) & idx:
        st["drop_13gram"] += 1; return False
    return True


def rd(path):
    return pq.read_table(path).to_pylist()


items = []
L = "ABCDEFGH"


def add_mcq(src, subj, q, opts, gold, typ="mcq"):
    q = q.strip(); opts = [str(o).strip() for o in opts]
    if not q or len(opts) < 3 or any(not o for o in opts) or len(set(opts)) != len(opts):
        st["bad"] += 1; return
    if not clean(q, opts):
        return
    items.append(dict(id=f"{typ}_{src}_{len(items)}", type=typ, src=src, subject=subj, question=q, options=opts, gold=L[gold]))
    st[src] += 1


for cfg in ("ARC-Challenge", "ARC-Easy"):
    for sp in ("train", "validation"):
        for r in rd(glob.glob(f"{RAW}/allenai__ai2_arc/{cfg}/{sp}-*.parquet")[0]):
            labs = r["choices"]["label"]
            if r["answerKey"] in labs:
                add_mcq(cfg.lower().replace("-", "_"), "science", r["question"], r["choices"]["text"], labs.index(r["answerKey"]))
for r in rd(glob.glob(f"{RAW}/allenai__openbookqa/main/train-*.parquet")[0]):
    labs = r["choices"]["label"]
    add_mcq("openbookqa", "science", r["question_stem"], r["choices"]["text"], labs.index(r["answerKey"]))
for r in rd(glob.glob(f"{RAW}/allenai__sciq/data/train-*.parquet")[0]):
    opts = [r["distractor1"], r["distractor2"], r["distractor3"], r["correct_answer"]]
    rng.shuffle(opts)
    add_mcq("sciq", "science", r["question"], opts, opts.index(r["correct_answer"]))
for r in rd(glob.glob(f"{RAW}/tau__commonsense_qa/data/train-*.parquet")[0]):
    labs = r["choices"]["label"]
    add_mcq("commonsense_qa", "commonsense", r["question"], r["choices"]["text"], labs.index(r["answerKey"]))
for r in rd(glob.glob(f"{RAW}/allenai__qasc/data/train-*.parquet")[0]):
    labs, txt = r["choices"]["label"], r["choices"]["text"]
    if r["answerKey"] not in labs:
        continue
    g = labs.index(r["answerKey"]); others = [i for i in range(len(txt)) if i != g]
    keep = sorted(rng.sample(others, 3) + [g])
    add_mcq("qasc", "science", r["question"], [txt[i] for i in keep], keep.index(g))
med = [r for r in rd(glob.glob(f"{RAW}/openlifescienceai__medmcqa/data/train-*.parquet")[0])
       if r.get("choice_type") == "single" and r.get("cop") in (0, 1, 2, 3)]
for r in rng.sample(med, 15000):
    add_mcq("medmcqa", (r.get("subject_name") or "medicine").lower(), r["question"], [r["opa"], r["opb"], r["opc"], r["opd"]], r["cop"])


def hs_pre(t):
    t = t.strip().replace(" [title]", ". ")
    t = re.sub(r"\[.*?\]", "", t)
    return t.replace("  ", " ")


hs = rd(glob.glob(f"{RAW}/Rowan__hellaswag/data/train-*.parquet")[0])
for r in rng.sample(hs, 15000):
    ctx = hs_pre(r["ctx_a"] + " " + r["ctx_b"].capitalize()) if r.get("ctx_b") else hs_pre(r["ctx"])
    q = f"Which is the most plausible continuation?\n{r['activity_label']}: {ctx}"
    add_mcq("hellaswag", "commonsense", q, [hs_pre(e) for e in r["endings"]], int(r["label"]), typ="hswag")
# math (decontam verdicts from the math benchmark collection)
for l in open(f"{MB}/seeds/seed_pool_v1.jsonl"):
    r = json.loads(l)
    if r.get("decontam") != "clean" or not r.get("solution") or r["bench"] not in ("gsm8k", "hendrycks_math"):
        continue
    typ = "gsm" if r["bench"] == "gsm8k" else "math"
    items.append(dict(id=f"{typ}_{r['qhash'][:16]}", type=typ, src=r["bench"], subject=(r.get("extra") or {}).get("type", "") or r.get("config", ""),
                      question=r["question"].strip(), solution=r["solution"].strip(), gold=str(r["answer"]).strip(), level=(r.get("extra") or {}).get("level")))
    st[typ] += 1

MCQ_PROMPT = ("Answer the following multiple-choice question. Reply with only the letter of the correct option.\n\n{q}\n\n{opts}")
MATH_PROMPT = "Solve the following problem. Put the final answer in \\boxed{{}}.\n\n{q}"
with open(f"{OUT}/gen_items.jsonl", "w") as f, open(f"{OUT}/verify_requests.jsonl", "w") as g:
    for it in items:
        f.write(json.dumps(it) + "\n")
        if it["type"] in ("mcq", "hswag"):
            content = MCQ_PROMPT.format(q=it["question"], opts="\n".join(f"{L[i]}. {o}" for i, o in enumerate(it["options"])))
            think = False
        else:
            content = MATH_PROMPT.format(q=it["question"]); think = True
        g.write(json.dumps(dict(id=it["id"], kind=it["type"], think=think, messages=[{"role": "user", "content": content}])) + "\n")
rep = dict(index_files=nf, index_grams=len(idx), items=len(items), by_type=dict(Counter(i["type"] for i in items)), stats=dict(st))
json.dump(rep, open(f"{OUT}/gen_items.json", "w"), indent=1)
print(json.dumps(rep))
