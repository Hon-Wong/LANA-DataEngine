#!/usr/bin/env python3
"""Rewrite cc_fmt_lang__le8k parts with the exact L3 chat schema (field order role, content; int32 counts); rows unchanged.
Usage: fix_chat_schema.py GROUP_DIR"""
import glob, sys
import pyarrow as pa, pyarrow.parquet as pq
sys.path.insert(0, "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_fmtdata_20261127/code")
S = pa.schema([("messages", pa.list_(pa.struct([("role", pa.string()), ("content", pa.string())]))), ("id", pa.string()),
               ("source", pa.string()), ("subset", pa.string()), ("language", pa.string()), ("thinking", pa.bool_()),
               ("rehydrated", pa.bool_()), ("prompt_tokens", pa.int32()), ("target_tokens", pa.int32()), ("total_tokens", pa.int32()),
               ("length_bucket", pa.string()), ("raw_sha256", pa.string())])
n = 0
for f in sorted(glob.glob(sys.argv[1] + "/part_*.parquet")):
    rows = pq.read_table(f).to_pylist()
    for r in rows:
        r["messages"] = [{"role": m["role"], "content": m["content"]} for m in r["messages"]]
    pq.write_table(pa.Table.from_pylist(rows, schema=S), f + ".tmp", row_group_size=256)
    import os; os.replace(f + ".tmp", f); n += len(rows)
print("rows", n, pq.ParquetFile(sorted(glob.glob(sys.argv[1] + "/part_*.parquet"))[0]).schema_arrow.field("messages").type)
