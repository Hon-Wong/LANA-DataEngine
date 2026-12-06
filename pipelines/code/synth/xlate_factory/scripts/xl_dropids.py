#!/usr/bin/env python3
"""Remove problems whose question_id is in IDS_FILE from a stage-A dir (problems.jsonl + originals), recording counts in
extract_stats.json (dup_of_prev, kept_new). usage: xl_dropids.py A_DIR IDS_FILE (Claude 623cf627, 2026-11-30)"""
import json, os, sys

A, ids = sys.argv[1], set(x.strip() for x in open(sys.argv[2]))
rows = [json.loads(l) for l in open(f"{A}/problems.jsonl")]
keep = [r for r in rows if r["question_id"] not in ids]
for r in rows:
    if r["question_id"] in ids:
        os.remove(f"{A}/originals/{r['file']}")
open(f"{A}/problems.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in keep))
st = json.load(open(f"{A}/extract_stats.json")); st.update(dup_of_prev=len(rows) - len(keep), kept_new=len(keep))
json.dump(st, open(f"{A}/extract_stats.json", "w"), indent=1)
