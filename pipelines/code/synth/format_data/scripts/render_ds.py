#!/usr/bin/env python3
"""Render verified DS slot tasks (exec_fmt.py kept) into a text group (Claude 623cf627, 2026-11-27).
The task contents passed the codesyn 13-gram decontamination as S2 items; the DS-1000-style wrapper lines are a layout, not
benchmark content, so they are not re-checked. Output: OUT/code_fmt_ds/part_*.parquet (text, source_uid), >= 32 parts.
Usage: render_ds.py DS_KEPT_JSONL OUT_DIR"""
import json, os, random, sys
from collections import Counter
import pyarrow as pa, pyarrow.parquet as pq
kept, out = sys.argv[1], sys.argv[2]
rows = [json.loads(l) for l in open(kept)]
random.Random(20261127).shuffle(rows)
recs = [dict(text=r["text"], source_uid="fmt_ds_" + r["id"]) for r in rows]
d = os.path.join(out, "code_fmt_ds"); os.makedirs(d, exist_ok=True)
n = max(32, (len(recs) + 1999) // 2000)
for k in range(n):
    part = recs[k::n]
    if part:
        pq.write_table(pa.Table.from_pylist(part), f"{d}/part_{k:05d}.parquet", row_group_size=256)
chars = sum(len(r["text"]) for r in recs)
print(json.dumps(dict(rows=len(recs), layouts=dict(Counter(r["layout"] for r in rows)), chars_M=round(chars / 1e6, 2), parts=n)))
