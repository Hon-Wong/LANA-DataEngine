#!/usr/bin/env python3
"""DS-1000 audit for the codeio groups (Claude 623cf627, 2026-11-28). lc_build_cio.py decontaminated codeio against the
13 lc_common benchmarks only; this scans code_sft_codeio_doc (row-aligned with code_sft_codeio) with the doc_ingest Bench
(13 benchmarks + DS-1000, same 13-gram rules) and records every hit. Read-only on inputs; writes only under --out.
Usage: PYTHONHASHSEED=0 ds_audit_codeio.py --doc-dir DIR --chat-dir DIR --out DIR [--procs 30]"""
import argparse, collections, glob, json, os, sys, time
from multiprocessing import get_context

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doc_ingest as DI  # noqa: E402

_G = {}


def scan(job):
    path, out = job
    js = os.path.join(out, "work", os.path.basename(path) + ".json")
    if os.path.exists(js):
        return json.load(open(js))
    t0 = time.time()
    C, B = _G["C"], _G["B"]
    t = pq.read_table(path, columns=["text", "source_uid"])
    texts, uids = t.column("text").to_pylist(), t.column("source_uid").to_pylist()
    am = np.zeros(len(texts), np.uint16)
    for s0 in range(0, len(texts), 512):
        a1, _, _ = B.scan(texts[s0:s0 + 512])
        am[s0:s0 + 512] = a1
    by = collections.Counter()
    hits = []
    for i in np.nonzero(am)[0]:
        bs = [k for k in C.BENCHES if int(am[i]) & C.BIT[k]]
        by.update(bs)
        hits.append(dict(row=int(i), source_uid=uids[i], benches=bs, head=texts[i][:400]))
    res = dict(path=path, rows=len(texts), hit_rows=len(hits), by_bench=dict(by), hits=hits, seconds=round(time.time() - t0, 1))
    tmp = js + ".tmp"; json.dump(res, open(tmp, "w")); os.replace(tmp, js)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc-dir", required=True); ap.add_argument("--chat-dir", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--procs", type=int, default=30)
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "work"), exist_ok=True)
    fs = sorted(glob.glob(os.path.join(a.doc_dir, "part_*.parquet")))
    cs = sorted(glob.glob(os.path.join(a.chat_dir, "part_*.parquet")))
    assert fs and [os.path.basename(x) for x in fs] == [os.path.basename(x) for x in cs]
    C, B = DI.build_bench()
    _G.update(C=C, B=B)
    tot = collections.Counter(); by = collections.Counter(); allhits = []
    with get_context("fork").Pool(a.procs) as pool:
        for k, r in enumerate(pool.imap_unordered(scan, [(f, a.out) for f in fs], chunksize=1)):
            tot["rows"] += r["rows"]; tot["hit_rows"] += r["hit_rows"]; by.update(r["by_bench"])
            for h in r["hits"]:
                allhits.append(dict(file=os.path.basename(r["path"]), **h))
            print(json.dumps(dict(event="scan", done=k + 1, of=len(fs), hit_rows=tot["hit_rows"])), flush=True)
    allhits.sort(key=lambda h: (h["file"], h["row"]))
    with open(os.path.join(a.out, "hits.jsonl"), "w") as f:
        for h in allhits:
            f.write(json.dumps(h) + "\n")
    # row alignment check between doc and chat groups (counts per file)
    align = all(pq.ParquetFile(x).metadata.num_rows == pq.ParquetFile(y).metadata.num_rows for x, y in zip(fs, cs))
    res = dict(files=len(fs), rows=tot["rows"], hit_rows=tot["hit_rows"], by_bench=dict(by), ds1000_rows=by.get("ds1000", 0),
               doc_chat_rowcount_aligned=align, benches=C.BENCHES, bench=B.summary(), utc=DI.now())
    json.dump(res, open(os.path.join(a.out, "result.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "bench"}))


if __name__ == "__main__":
    main()
