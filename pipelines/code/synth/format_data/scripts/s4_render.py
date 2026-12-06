#!/usr/bin/env python3
"""Render executed S4 stdin problems (Claude 623cf627, 2026-11-28). Input: kept_s4.jsonl (exec_s4.py: solution reproduces the
reference on encode(cases) and the statement sample; single-case tasks also kill the multi-test-template mutant).
Decontamination: statement + solution vs the codesyn 13-gram index of all reported code benchmarks (incl. LiveCodeBench) + exact;
13-grams shared by >= 30 of our own statements are layout boilerplate and are not counted (first run without this dropped
8,243 of 14,562, almost all single-case AtCoder-style statements, on phrases like "The input is given from Standard Input").
Output groups:
  code_fs_stdin        documents in the LiveCodeBench completion layout ("### Question\\n...\\n\\n### Answer\\n\\n<code>"):
                       70 % pairs (one single-case and one multi-case problem, random order, as a one-shot example followed by
                       the target), 30 % single problems with a fenced answer
  cc_fmt_stdin__le8k   no-think chats (user = statement, assistant = fenced solution) for 25 % of the items (L3 chat schema)
Usage: s4_render.py KEPT_JSONL OUT_DIR"""
import ctypes, json, os, random, sys
from collections import Counter
ctypes.CDLL("libc.so.6").prctl(41, 1, 0, 0, 0)
import pyarrow as pa, pyarrow.parquet as pq
sys.path.insert(0, "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_codesyn_20261123/code")
from decontam_render import build_index, norm_tokens, grams

KEPT, OUT = sys.argv[1], sys.argv[2]
rng = random.Random(20261128)
idx, prompts, nfiles = build_index()
st = Counter(); items = []
rows = [json.loads(l) for l in open(KEPT)]
G = [grams(norm_tokens(t["statement"] + "\n" + t["solution"])) for t in rows]
freq = Counter(g for gs in G for g in gs)
BOILER = {g for g, c in freq.items() if c >= 30}  # layout phrases shared by >= 30 of our own statements ("The input is given from
st["boilerplate_grams"] = len(BOILER)            # Standard Input in the following format", ...): not benchmark content
for t, gs in zip(rows, G):
    if " ".join(norm_tokens(t["statement"])) in prompts:
        st["drop_exact"] += 1; continue
    if (gs - BOILER) & idx:
        st["drop_13gram"] += 1; continue
    items.append(t); st["kept_" + t["layout"]] += 1
rng.shuffle(items)
q = lambda t: "### Question\n" + t["statement"].strip() + "\n\n### Answer\n\n"
docs, chats = [], []
single = [t for t in items if t["layout"] == "single"]; multi = [t for t in items if t["layout"] == "multi"]
npair = int(0.35 * len(items))  # 70 % of items end up in pairs
pairs = list(zip(single[: npair], multi[: npair]))
used = set()
for a, b in pairs:
    x, y = (a, b) if rng.random() < 0.5 else (b, a)
    docs.append(dict(text=q(x) + x["solution"].strip() + "\n\n" + q(y) + y["solution"].strip() + "\n", source_uid=f"s4pair_{x['id']}_{y['id']}"))
    used |= {a["id"], b["id"]}; st["pair_" + x["layout"] + "_first"] += 1
rest = [t for t in items if t["id"] not in used]
for t in rest:
    docs.append(dict(text=q(t) + "```python\n" + t["solution"].strip() + "\n```\n", source_uid=f"s4one_{t['id']}")); st["single_doc"] += 1
CHAT = pa.schema([("messages", pa.list_(pa.struct([("role", pa.string()), ("content", pa.string())]))), ("id", pa.string()),
                  ("source", pa.string()), ("subset", pa.string()), ("language", pa.string()), ("thinking", pa.bool_()),
                  ("rehydrated", pa.bool_()), ("prompt_tokens", pa.int32()), ("target_tokens", pa.int32()), ("total_tokens", pa.int32()),
                  ("length_bucket", pa.string()), ("raw_sha256", pa.string())])
for t in rng.sample(items, len(items) // 4):
    u = t["statement"].strip(); a = "```python\n" + t["solution"].strip() + "\n```"
    n = (len(u) + len(a)) // 3
    chats.append(dict(messages=[{"role": "user", "content": u}, {"role": "assistant", "content": a}], id="fmt_stdin:" + t["id"],
                      source="fmt_stdin", subset="fmt_stdin|" + t["layout"], language="python", thinking=False, rehydrated=False,
                      prompt_tokens=len(u) // 3, target_tokens=len(a) // 3, total_tokens=n, length_bucket="le2k" if n <= 2048 else "le8k", raw_sha256=""))


def write(rows, d, schema=None):
    os.makedirs(d, exist_ok=True); rng.shuffle(rows)
    n = max(32, (len(rows) + 1999) // 2000)
    for k in range(n):
        part = rows[k::n]
        if part:
            pq.write_table(pa.Table.from_pylist(part, schema=schema), f"{d}/part_{k:05d}.parquet", row_group_size=256)


write(docs, f"{OUT}/code_fs_stdin"); write(chats, f"{OUT}/cc_fmt_stdin__le8k", CHAT)
rep = dict(index_files=nfiles, stats=dict(st), docs=len(docs), chats=len(chats),
           doc_chars_M=round(sum(len(d["text"]) for d in docs) / 1e6, 2), chat_tokens_M=round(sum(c["total_tokens"] for c in chats) / 1e6, 2))
json.dump(rep, open(f"{OUT}/s4_render.json", "w"), indent=1)
print(json.dumps(rep, indent=1))
