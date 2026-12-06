#!/usr/bin/env python3
"""General few-shot formatting documents from cross-model-verified items (Claude 623cf627, 2026-11-27).
Every kept item is the final problem of one document; its k exemplars are other kept items of the same type (same source
when possible, as the MMLU 5-shot uses same-subject shots). One layout per document; the document ends after the answer.
  gen_fs_mcq  (mcq + hswag, k 0..5): 40 % our 5-shot layout ("The following are multiple choice questions (with answers)
              [about <subject>]." / "Question:" / " A. ..." / "Answer: X"), 60 % three other layouts;
  gen_fs_gsm  (k 1..8): 50 % CoT layout of our GSM8K 8-shot prompt (one paragraph, "The answer is N."), 50 % "#### N";
  gen_fs_math (k 1..4): 50 % Minerva layout ("Final Answer: The final answer is $X$. I hope it is correct."), 50 % \\boxed.
GSM solutions are the human GSM8K ones (calculator annotations removed); MATH solutions are the MATH ones.
Usage: gen_render.py KEPT_JSONL OUT_DIR"""
import json, os, random, re, sys
from collections import Counter, defaultdict
import pyarrow as pa, pyarrow.parquet as pq

KEPT, OUT = sys.argv[1], sys.argv[2]
rng = random.Random(20261129)
items = [json.loads(l) for l in open(KEPT)]
L = "ABCDEFGH"


def mcq_block(it, lay):
    q, o, g = it["question"], it["options"], it["gold"]
    if lay == "eval":
        return "Question: " + q + "\n" + "\n".join(f" {L[i]}. {x}" for i, x in enumerate(o)) + f"\nAnswer: {g}"
    if lay == "paren":
        return "Q: " + q + "\n" + " ".join(f"({L[i]}) {x}" for i, x in enumerate(o)) + f"\nA: ({g})"
    if lay == "options":
        return "Question: " + q + "\nOptions:\n" + "\n".join(f"{L[i]}) {x}" for i, x in enumerate(o)) + f"\nThe answer is {g}."
    return "**Question:** " + q + "\n\n" + "\n".join(f"- {L[i]}. {x}" for i, x in enumerate(o)) + f"\n\n**Answer:** {g}"


def gsm_parts(it):
    sol = re.sub(r"<<[^>]*>>", "", it["solution"]).strip()
    lines = [l.strip() for l in sol.split("\n") if l.strip() and not l.strip().startswith("####")]
    return lines, it["gold"]


def gsm_block(it, lay):
    lines, a = gsm_parts(it)
    if lay == "eval":
        para = " ".join(lines)
        return f"Question: {it['question']}\nAnswer: {para} The answer is {a}."
    return f"Question: {it['question']}\nAnswer: " + "\n".join(lines) + f"\n#### {a}"


def math_block(it, lay):
    sol = it["solution"].strip()
    if lay == "minerva":
        return f"Problem:\n{it['question']}\n\nSolution:\n{sol}\nFinal Answer: The final answer is ${it['gold']}$. I hope it is correct."
    return f"Problem: {it['question']}\nSolution: {sol}"


pools = defaultdict(list)
for it in items:
    pools[("mcq" if it["type"] in ("mcq", "hswag") else it["type"], it["type"], it["src"])].append(it)
by_type = defaultdict(list)
for it in items:
    by_type[it["type"]].append(it)
rows = defaultdict(list); stat = Counter()
for it in items:
    t = it["type"]
    same = pools[("mcq" if t in ("mcq", "hswag") else t, t, it["src"])]
    pool = same if len(same) > 20 else by_type[t]
    if t in ("mcq", "hswag"):
        g, k = "gen_fs_mcq", rng.choices([0, 1, 2, 3, 4, 5], [0.1, 0.15, 0.15, 0.2, 0.15, 0.25])[0]
        lay = rng.choices(["eval", "paren", "options", "md"], [0.4, 0.2, 0.2, 0.2])[0]
    elif t == "gsm":
        g, k = "gen_fs_gsm", rng.choices([1, 2, 3, 4, 5, 6, 7, 8], [0.05, 0.05, 0.1, 0.15, 0.1, 0.1, 0.1, 0.35])[0]
        lay = rng.choice(["eval", "hash"])
    else:
        g, k = "gen_fs_math", rng.choices([1, 2, 3, 4], [0.2, 0.2, 0.2, 0.4])[0]
        lay = rng.choice(["minerva", "boxed"])
    ex = []
    while len(ex) < k:
        c = pool[rng.randrange(len(pool))]
        if c is not it and c not in ex:
            ex.append(c)
    blk = {"gen_fs_mcq": mcq_block, "gen_fs_gsm": gsm_block, "gen_fs_math": math_block}[g]
    text = "\n\n".join(blk(x, lay) for x in ex + [it])
    if g == "gen_fs_mcq" and lay == "eval":
        subj = it.get("subject") or ""
        head = "The following are multiple choice questions (with answers)" + (f" about {subj}." if subj and rng.random() < 0.5 else ".")
        text = head + "\n\n" + text
    rows[g].append(dict(text=text + "\n", source_uid=f"{g}_{lay}_k{k}_{it['id']}"))
    stat[f"{g}:{lay}"] += 1
rep = {}
for g, rs in rows.items():
    d = os.path.join(OUT, g); os.makedirs(d, exist_ok=True)
    rng.shuffle(rs)
    n = max(32, (len(rs) + 1999) // 2000)
    for j in range(n):
        part = rs[j::n]
        if part:
            pq.write_table(pa.Table.from_pylist(part), f"{d}/part_{j:05d}.parquet", row_group_size=256)
    rep[g] = dict(docs=len(rs), chars_M=round(sum(len(r["text"]) for r in rs) / 1e6, 2), parts=n)
rep["layouts"] = dict(sorted(stat.items()))
json.dump(rep, open(os.path.join(OUT, "gen_render.json"), "w"), indent=1)
print(json.dumps(rep, indent=1))
