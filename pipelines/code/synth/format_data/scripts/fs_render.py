#!/usr/bin/env python3
"""Few-shot formatting data, step 2: compose k-shot documents from verified items (Claude 623cf627, 2026-11-27).
Every item kept by exec_code.py serves once as the final (target) problem; its k exemplars are other kept items of the same
kind. One layout per document (exemplars and target share it):
  mbpp (k = 1..4): 40 % "[BEGIN]/[DONE]" layout of the MBPP 3-shot prompt, 30 % markdown sections, 30 % plain "Problem/Solution";
  crux (k = 1..3): 50 % [PYTHON]/[ANSWER] blocks (half with a paraphrased instruction header), 50 % "Code / Call / Returns".
The document ends right after the target's answer. Output: OUT/code_fs_mbpp/, OUT/code_fs_crux/ (text, source_uid; >= 32 parts).
Usage: fs_render.py ITEMS_JSONL KEPT_DIR OUT_DIR"""
import glob, json, os, random, sys
from collections import Counter
import pyarrow as pa, pyarrow.parquet as pq

ITEMS, KEPT, OUT = sys.argv[1:4]
rng = random.Random(20261128)
ok = set()
for p in glob.glob(f"{KEPT}/shard_*/kept.jsonl"):
    ok |= {json.loads(l)["id"] for l in open(p)}
items = [x for x in (json.loads(l) for l in open(ITEMS)) if x["id"] in ok]
by = {"mbpp": [x for x in items if x["kind"] == "mbpp"], "crux": [x for x in items if x["kind"] == "crux"]}


def mbpp_block(it, lay):
    a = "\n".join(it["asserts"]); s = it["solution"].strip("\n")
    if lay == "exact":
        return (f"You are an expert Python programmer, and here is your task: {it['desc']} Your code should pass these tests:\n\n"
                f"{a}\n[BEGIN]\n{s}\n[DONE]")
    if lay == "md":
        return f"### Task\n{it['desc']}\n\n### Tests\n```python\n{a}\n```\n\n### Solution\n```python\n{s}\n```"
    return f"Problem: {it['desc']}\nYour solution must pass these tests:\n{a}\n\nSolution:\n```python\n{s}\n```"


HEAD = ["Predict the return value of each function call. Answer with the full assertion, using a literal value.",
        "For each snippet, complete the assertion with the exact value the call returns.",
        "Fill in ?? with the literal output of the function for the given input."]


def crux_block(it, lay):
    c = it["code"].strip("\n")
    if lay == "tags":
        return f"[PYTHON]\n{c}\nassert {it['call']} == ??\n[/PYTHON]\n[ANSWER]\nassert {it['call']} == {it['out']}\n[/ANSWER]"
    return f"Code:\n```python\n{c}\n```\nCall: {it['call']}\nReturns: {it['out']}"


rows = {"code_fs_mbpp": [], "code_fs_crux": []}
stat = Counter()
for kind, pool in by.items():
    for i, tgt in enumerate(pool):
        if kind == "mbpp":
            k = rng.choices([1, 2, 3, 4], [0.2, 0.3, 0.35, 0.15])[0]
            lay = rng.choices(["exact", "md", "plain"], [0.4, 0.3, 0.3])[0]
        else:
            k = rng.choices([1, 2, 3], [0.3, 0.3, 0.4])[0]
            lay = rng.choice(["tags", "plain"])
        ex = []
        while len(ex) < k:
            c = pool[rng.randrange(len(pool))]
            if c is not tgt and c not in ex:
                ex.append(c)
        blocks = [(mbpp_block if kind == "mbpp" else crux_block)(x, lay) for x in ex + [tgt]]
        text = "\n\n".join(blocks) + "\n"
        if kind == "crux" and lay == "tags" and rng.random() < 0.5:
            text = rng.choice(HEAD) + "\n\n" + text
        rows["code_fs_" + kind].append(dict(text=text, source_uid=f"fs_{kind}_{lay}_k{k}_{tgt['id']}"))
        stat[f"{kind}:{lay}:k{k}"] += 1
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
json.dump(rep, open(f"{OUT}/fs_render.json", "w"), indent=1)
print(json.dumps(rep, indent=1))
