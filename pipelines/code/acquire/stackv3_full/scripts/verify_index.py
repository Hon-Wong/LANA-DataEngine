#!/usr/bin/env python3
"""Verify the Stack v3 full index (code-data session f92a5d38, 2026-11-27): every metadata part has an index part with
rows == sum(num_files) (no zero-file repos expected; counted separately), every contents part has an index part with
rows == source rows. Writes <out>/VERIFY.json and prints a summary."""
import glob, json, os, sys, time
import multiprocessing as mp
import pyarrow.parquet as pq, pyarrow.compute as pc
S = '/leonardo_scratch/large/userexternal/hwang004/lana/stack_v3_full_20261020/files'
OUT = sys.argv[1]

def chk_files(src):
    dst = os.path.join(OUT, 'files', os.path.basename(src))
    if not os.path.exists(dst):
        return ('files', src, 'missing', 0, 0, 0, 0)
    nf = pq.read_table(src, columns=['num_files'])['num_files']
    want = pc.sum(nf).as_py() + pc.sum(pc.equal(nf, 0)).as_py()
    got = pq.ParquetFile(dst).metadata.num_rows
    return ('files', src, 'ok' if got == want else 'mismatch', want, got, len(nf), os.path.getsize(dst))

def chk_contents(rel):
    src = os.path.join(S, 'contents', rel); dst = os.path.join(OUT, 'contents', rel)
    if not os.path.exists(dst):
        return ('contents', rel, 'missing', 0, 0, 0, 0)
    want = pq.ParquetFile(src).metadata.num_rows; got = pq.ParquetFile(dst).metadata.num_rows
    return ('contents', rel, 'ok' if got == want else 'mismatch', want, got, 0, os.path.getsize(dst))

if __name__ == '__main__':
    mf = sorted(glob.glob(S + '/metadata/*.parquet'))
    cf = [os.path.join(d, f) for d in sorted(os.listdir(S + '/contents')) for f in sorted(os.listdir(os.path.join(S, 'contents', d))) if f.endswith('.parquet')]
    with mp.get_context('fork').Pool(int(os.environ.get('PROCS', '30'))) as p:
        res = p.map(chk_files, mf, chunksize=8) + p.map(chk_contents, cf, chunksize=64)
    summ = {}
    for kind in ('files', 'contents'):
        r = [x for x in res if x[0] == kind]
        summ[kind] = dict(parts=len(r), ok=sum(x[2] == 'ok' for x in r), missing=[x[1] for x in r if x[2] == 'missing'][:20],
                          mismatch=[x[1:5] for x in r if x[2] == 'mismatch'][:20], rows=sum(x[4] for x in r),
                          repos=sum(x[5] for x in r), bytes=sum(x[6] for x in r))
    summ['t'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    json.dump(summ, open(os.path.join(OUT, 'VERIFY.json'), 'w'), indent=1)
    print(json.dumps(summ))
