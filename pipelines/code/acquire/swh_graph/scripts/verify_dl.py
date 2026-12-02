"""Verify mirrored files (code-data session f92a5d38, 2026-11-16).

  hash --root R --plan P [--out F]   every plan item with a sha256 (HF LFS, ModelScope) or md5 (Zenodo) is hashed from
                                     R/mirror/<key> and compared; items without a published checksum get a size check.
  orc  --root R [--out F]            every .orc object of R/plan.jsonl: size, footer (rows, stripes), and the first column
                                     of the first and last stripe are read with pyarrow.

Output: one JSON line per file (ok, want, got / rows, stripes, error) and a summary line on stdout.
"""
import argparse, hashlib, json, os, sys, time
from pathlib import Path


def _hash(args):
    root, it = args
    p = Path(root) / 'mirror' / it['key']
    r = dict(key=it['key'], size=it['size'])
    try:
        sz = p.stat().st_size
        if sz != it['size']:
            return dict(r, ok=False, error='size %d != %d' % (sz, it['size']))
        algo = 'sha256' if it.get('sha256') else ('md5' if it.get('md5') else None)
        if algo is None:
            return dict(r, ok=True, check='size')
        h = hashlib.new(algo)
        with open(p, 'rb') as fh:
            while True:
                b = fh.read(16 << 20)
                if not b:
                    break
                h.update(b)
        got, want = h.hexdigest(), it[algo]
        return dict(r, ok=got == want, check=algo, want=want, got=got)
    except Exception as e:
        return dict(r, ok=False, error='%s: %s' % (type(e).__name__, e))


def _orc(args):
    root, it = args
    import pyarrow.orc as orc
    p = Path(root) / 'mirror' / it['key']
    r = dict(key=it['key'], size=it['size'])
    try:
        sz = p.stat().st_size
        if sz != it['size']:
            return dict(r, ok=False, error='size %d != %d' % (sz, it['size']))
        f = orc.ORCFile(str(p))
        col = f.schema.names[0]
        n = f.nstripes
        rows = 0
        for s in sorted({0, n - 1}) if n else []:
            rows += f.read_stripe(s, columns=[col]).num_rows
        return dict(r, ok=True, rows=f.nrows, stripes=n, sampled_rows=rows)
    except Exception as e:
        return dict(r, ok=False, error='%s: %s' % (type(e).__name__, str(e)[:300]))


def main():
    import multiprocessing as mp
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hash', 'orc'])
    ap.add_argument('--root', required=True); ap.add_argument('--plan', default=None)
    ap.add_argument('--out', required=True); ap.add_argument('--procs', type=int, default=32)
    a = ap.parse_args()
    plan = a.plan or str(Path(a.root) / 'plan.jsonl')
    items = [json.loads(l) for l in open(plan) if l.strip()]
    if a.mode == 'orc':
        items = [it for it in items if it['key'].endswith('.orc')]
    items.sort(key=lambda it: -it['size'])  # big files first: better packing across workers
    t0, n, bad, nbytes, kinds = time.time(), 0, 0, 0, {}
    fn = _hash if a.mode == 'hash' else _orc
    with open(a.out, 'w') as fo, mp.get_context('fork').Pool(a.procs) as pool:
        for r in pool.imap_unordered(fn, [(a.root, it) for it in items], chunksize=1):
            fo.write(json.dumps(r) + '\n')
            n += 1; bad += not r['ok']; nbytes += r['size']
            k = r.get('check', 'orc' if a.mode == 'orc' else 'error')
            kinds[k] = kinds.get(k, 0) + 1
    print(json.dumps(dict(t=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), mode=a.mode, root=a.root, files=n, bad=bad,
                          tb=round(nbytes / 1e12, 3), checks=kinds, sec=round(time.time() - t0, 1))), flush=True)


if __name__ == '__main__':
    main()
