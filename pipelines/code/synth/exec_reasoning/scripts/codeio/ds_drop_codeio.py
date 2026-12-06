#!/usr/bin/env python3
"""Drop the DS-1000 audit hits (ds_audit_codeio.py hits.jsonl) from both codeio groups (Claude 623cf627, 2026-11-28).
Originals stay untouched. Output OUT/<group>/part_*.parquet: files without hits are hard links to the originals, files with
hits are rewritten with the same schema (incl. metadata), compression and row-group size. Rows are matched by index and the
id/source_uid recorded in the audit is checked. Writes manifest_<group>.tsv, sha256_<group>.txt and summary.json under OUT.
Usage: ds_drop_codeio.py --src DIR --hits FILE --out DIR [--procs 16]"""
import argparse, collections, glob, hashlib, json, os, time
from multiprocessing import get_context

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

GROUPS = (("code_sft_codeio", "id"), ("code_sft_codeio_doc", "source_uid"))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def work(job):
    src, dst, idcol, drop = job
    if os.path.exists(dst):
        os.remove(dst)
    if not drop:
        os.link(src, dst)
        return dict(file=os.path.basename(src), dropped=0, linked=True, sha256=sha(dst), rows=pq.ParquetFile(dst).metadata.num_rows)
    pf = pq.ParquetFile(src)
    t = pf.read()
    ids = t.column(idcol).to_pylist()
    for i, uid in drop.items():
        assert ids[i] == uid, (src, i, ids[i], uid)
    tok = {}
    if "target_tokens" in t.column_names:
        tok = dict(target_tokens=int(sum(t.column("target_tokens")[i].as_py() for i in drop)),
                   total_tokens=int(sum(t.column("total_tokens")[i].as_py() for i in drop)))
    mask = pa.array([i not in drop for i in range(t.num_rows)])
    k = t.filter(mask)
    md = pf.metadata
    rg = md.row_group(0).num_rows
    comp = md.row_group(0).column(0).compression.lower()
    tmp = dst + ".tmp"
    pq.write_table(k.replace_schema_metadata(pf.schema_arrow.metadata), tmp, compression=comp, row_group_size=rg)
    os.replace(tmp, dst); os.chmod(dst, 0o444)
    assert pq.ParquetFile(dst).metadata.num_rows == t.num_rows - len(drop)
    return dict(file=os.path.basename(src), dropped=len(drop), linked=False, sha256=sha(dst), rows=t.num_rows - len(drop),
                row_group=rg, compression=comp, **tok)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True); ap.add_argument("--hits", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--procs", type=int, default=16)
    a = ap.parse_args()
    hits = collections.defaultdict(dict)
    for l in open(a.hits):
        h = json.loads(l)
        hits[h["file"]][h["row"]] = h["source_uid"]
    summ = dict(hits_file=a.hits, hits_sha256=sha(a.hits), hit_rows=sum(len(v) for v in hits.values()), groups={})
    for g, idcol in GROUPS:
        os.makedirs(os.path.join(a.out, g), exist_ok=True)
        fs = sorted(glob.glob(os.path.join(a.src, g, "part_*.parquet")))
        jobs = [(f, os.path.join(a.out, g, os.path.basename(f)), idcol, hits.get(os.path.basename(f), {})) for f in fs]
        with get_context("fork").Pool(a.procs) as pool:
            res = sorted(pool.map(work, jobs, chunksize=1), key=lambda r: r["file"])
        with open(os.path.join(a.out, "manifest_%s.tsv" % g), "w") as f:
            for r in res:
                f.write("%s\t%s\n" % (g, os.path.join(a.out, g, r["file"])))
        with open(os.path.join(a.out, "sha256_%s.txt" % g), "w") as f:
            for r in res:
                f.write("%s  %s\n" % (r["sha256"], os.path.join(a.out, g, r["file"])))
        summ["groups"][g] = dict(files=len(res), rows=sum(r["rows"] for r in res), dropped=sum(r["dropped"] for r in res),
                                 rewritten=sum(not r["linked"] for r in res),
                                 dropped_target_tokens=sum(r.get("target_tokens", 0) for r in res),
                                 dropped_total_tokens=sum(r.get("total_tokens", 0) for r in res),
                                 manifest_sha256=sha(os.path.join(a.out, "manifest_%s.tsv" % g)))
        print(json.dumps({g: summ["groups"][g]}), flush=True)
    summ["utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    json.dump(summ, open(os.path.join(a.out, "summary.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
