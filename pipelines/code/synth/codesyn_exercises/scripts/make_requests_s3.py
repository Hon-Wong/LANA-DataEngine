#!/usr/bin/env python3
"""S3 requests (Claude 623cf627, 2026-11-23): sample execution-verified Python L3 exercises (code_ultra_l3_exec,
language == python, >= 3 asserts, < 6000 chars) and ask for a translation into each target language in LANG_N.
Usage: make_requests_s3.py MANIFEST_TXT OUT_JSONL LANG=N[,LANG=N...] [SEED]"""
import json, random, sys

import pyarrow.parquet as pq

from prompts import s3_messages

man, out, spec = sys.argv[1], sys.argv[2], sys.argv[3]
rng = random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 20261123)
want = {kv.split("=")[0]: int(kv.split("=")[1]) for kv in spec.split(",")}
need = sum(want.values())
files = [l.split("\t")[1].strip() for l in open(man) if l.startswith("code_ultra_l3_exec\t")]
rng.shuffle(files)
src = []
for f in files:
    pf = pq.ParquetFile(f)
    for rg in range(pf.num_row_groups):
        meta = pf.read_row_group(rg, columns=["language", "n_assert"]).to_pydict()
        idx = [i for i, (l, n) in enumerate(zip(meta["language"], meta["n_assert"])) if l in ("python", "py") and int(n or 0) >= 3]
        if not idx:
            continue
        cols = pf.read_row_group(rg, columns=["text", "source_uid"]).to_pydict()
        for i in idx:
            if 300 < len(cols["text"][i]) < 6000:
                src.append(dict(text=cols["text"][i], source_uid=cols["source_uid"][i]))
        del cols
        if len(src) >= need * 2:
            break
    if len(src) >= need * 2:
        break
rng.shuffle(src)
rows, i = [], 0
for lang, n in want.items():
    for _ in range(n):
        r = src[i]; i += 1
        rows.append(dict(id="s3_%s_%s" % (lang, r["source_uid"][:18]), kind="s3", messages=s3_messages(lang, r["text"]),
                         meta=dict(lang=lang, source_uid=r["source_uid"])))
with open(out, "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
print(len(rows), "requests from", len(src), "python sources")
