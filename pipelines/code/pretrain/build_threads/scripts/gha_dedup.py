"""Mark assembled threads that already exist in our PR / issue groups (code-data session f92a5d38, 2026-11-16).

Key: "<lower owner/repo>|<number>" (PRs and issues share one number space per repository). A thread matches if any name in
its repo_names (renames) gives a key present in a reference set:
  gh_prs      F8/code_gh_prs        doc_id "owner/repo/pull/N"                          (8.74M docs)
  gh_threads  F8/code_gh_threads    doc_id "https://github.com/owner/repo/(pull|issues)/N" (73.9M docs)
  v2pr        the-stack-v2-pr before subsampling, pull_request.guid "owner/repo/pull/N" (18M PRs, superset of gh_prs)

  refs    --out D [--nb 256]          reference keys -> D/src/<set>/b<XX>/part-*.parquet
  threads --out D --threads T         thread keys (one row per name) -> D/src/th/b<XX>/part-*.parquet
  join    --out D                     per bucket -> D/flags/b<XX>.parquet (thread_id, in_<set>...) and D/report.json
"""
import argparse, glob, json, os, re, sys, time
from pathlib import Path

CM = '/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029'
SC = '/leonardo_scratch/large/userexternal/hwang004'
REFS = dict(
    gh_prs=(CM + '/data_mix20261031_code8k/code_gh_prs/*.parquet', 'doc_id'),
    gh_threads=(CM + '/data_mix20261031_code8k/code_gh_threads/*.parquet', 'doc_id'),
    v2pr=(SC + '/claude_bulk_20261115/mirror/hf/jordangong/the-stack-v2-pr-before-subsampling/**/*.parquet', 'pull_request.guid'),
)
NB = 256
_POW = None


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def bucket_of(arr, nb):
    """Same stable string hash as repo_registry.bucket_of (numpy polynomial over UTF-8 bytes, mixed, mod nb)."""
    import numpy as np, pyarrow as pa
    global _POW
    a = arr.combine_chunks() if isinstance(arr, pa.ChunkedArray) else arr
    n = len(a)
    if n == 0:
        return np.zeros(0, dtype=np.int64)
    offs = np.frombuffer(a.buffers()[1], dtype=np.int32)[a.offset:a.offset + n + 1].astype(np.int64)
    data = np.frombuffer(a.buffers()[2], dtype=np.uint8)[offs[0]:offs[-1]].astype(np.uint64)
    starts, lens = offs[:-1] - offs[0], np.diff(offs)
    maxlen = int(lens.max())
    if _POW is None or len(_POW) < maxlen + 1:
        with np.errstate(over='ignore'):
            p = np.ones(max(maxlen + 1, 256), dtype=np.uint64)
            for i in range(1, len(p)):
                p[i] = p[i - 1] * np.uint64(1099511628211)
        _POW = p
    pos = np.arange(len(data), dtype=np.int64) - np.repeat(starts, lens)
    with np.errstate(over='ignore'):
        vals = (data + np.uint64(1)) * _POW[pos]
        h = np.zeros(n, dtype=np.uint64)
        nz = lens > 0
        if nz.any():
            h[nz] = np.add.reduceat(vals, starts[nz])
        h ^= h >> np.uint64(33); h *= np.uint64(0xff51afd7ed558ccd); h ^= h >> np.uint64(33)
    return (h % np.uint64(nb)).astype(np.int64)


def write_buckets(out, name, chunk, t, nb):
    import numpy as np, pyarrow as pa, pyarrow.parquet as pq
    if t.num_rows == 0:
        return 0
    b = bucket_of(t['key'], nb)
    order = np.argsort(b, kind='stable')
    t, b = t.take(pa.array(order)), b[order]
    cuts = np.flatnonzero(np.diff(b)) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(b)]):
        d = Path(out) / 'src' / name / ('b%02d' % b[lo])
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / ('.part-%05d.parquet.tmp' % chunk)
        pq.write_table(t.slice(lo, hi - lo), tmp, compression='zstd')
        os.replace(tmp, d / ('part-%05d.parquet' % chunk))
    return t.num_rows


KEY_RE = re.compile(r'^(?:https?://github\.com/)?([^/]+/[^/]+)/(?:pull|issues)/(\d+)/?$', re.I)


def _ref_task(args):
    import pyarrow as pa, pyarrow.parquet as pq
    out, name, i, files, col, nb = args
    keys = []
    for f in files:
        for x in pq.read_table(f, columns=[col])[col].to_pylist():
            m = KEY_RE.match(x or '')
            if m:
                keys.append('%s|%d' % (m.group(1).lower(), int(m.group(2))))
    return write_buckets(out, name, i, pa.table(dict(key=pa.array(keys, pa.string()))), nb)


def refs(a):
    import multiprocessing as mp
    for name, (pat, col) in REFS.items():
        if (Path(a.out) / 'src' / name).exists():
            print('skip existing', name); continue
        files = sorted(glob.glob(pat, recursive=True))
        tasks = [(a.out, name, i, files[j:j + 4], col, a.nb) for i, j in enumerate(range(0, len(files), 4))]
        with mp.get_context('fork').Pool(a.procs) as pool:
            n = sum(pool.imap_unordered(_ref_task, tasks))
        print(json.dumps(dict(t=now(), set=name, files=len(files), keys=n)), flush=True)


def _th_task(args):
    import pyarrow as pa, pyarrow.parquet as pq
    out, i, f, nb = args
    if os.path.getsize(f) == 0:
        return 0
    t = pq.read_table(f, columns=['repo_id', 'number', 'repo_names', 'kind'])
    keys, tid, kinds = [], [], []
    for rid, num, names, kind in zip(*(t[c].to_pylist() for c in ('repo_id', 'number', 'repo_names', 'kind'))):
        for nm in {n.lower() for n in json.loads(names)}:
            keys.append('%s|%d' % (nm, num)); tid.append('%d:%d' % (rid, num)); kinds.append(kind)
    return write_buckets(out, 'th', i, pa.table(dict(key=pa.array(keys, pa.string()), thread=tid, kind=kinds)), nb)


def threads(a):
    import multiprocessing as mp
    files = sorted(glob.glob(os.path.join(a.threads, 'threads', 'b*.parquet')))
    with mp.get_context('fork').Pool(a.procs) as pool:
        n = sum(pool.imap_unordered(_th_task, [(a.out, i, f, a.nb) for i, f in enumerate(files)]))
    print(json.dumps(dict(t=now(), event='thread_keys', files=len(files), keys=n)), flush=True)


def _join_task(args):
    import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
    out, b = args
    def load(name):
        fs = glob.glob(str(Path(out) / 'src' / name / ('b%02d' % b) / '*.parquet'))
        return pa.concat_tables([pq.read_table(f) for f in fs]) if fs else None
    th = load('th')
    if th is None:
        return {}
    flags = {}
    for name in REFS:
        r = load(name)
        hit = pc.is_in(th['key'], value_set=pc.unique(r['key'])) if r is not None else pa.array([False] * th.num_rows)
        flags[name] = hit
    t = pa.table(dict(thread=th['thread'], kind=th['kind'], **{'in_' + k: v for k, v in flags.items()}))
    g = t.group_by(['thread', 'kind']).aggregate([('in_' + k, 'max') for k in REFS])
    g = g.rename_columns([c.replace('_max', '') for c in g.column_names])
    d = Path(out) / 'flags'; d.mkdir(parents=True, exist_ok=True)
    pq.write_table(g, d / ('b%02d.parquet' % b), compression='zstd')
    rep = {'threads': g.num_rows}
    for kind in ('pr', 'issue'):
        m = pc.equal(g['kind'], kind)
        rep['%s_threads' % kind] = pc.sum(m).as_py() or 0
        anyref = None
        for k in REFS:
            x = pc.and_(m, g['in_' + k])
            rep['%s_in_%s' % (kind, k)] = pc.sum(x).as_py() or 0
            anyref = g['in_' + k] if anyref is None else pc.or_(anyref, g['in_' + k])
        rep['%s_new' % kind] = pc.sum(pc.and_(m, pc.invert(anyref))).as_py() or 0
    return rep


def join(a):
    import multiprocessing as mp
    tot = {}
    with mp.get_context('fork').Pool(a.procs) as pool:
        for r in pool.imap_unordered(_join_task, [(a.out, b) for b in range(a.nb)]):
            for k, v in r.items():
                tot[k] = tot.get(k, 0) + v
    tot['t'] = now()
    (Path(a.out) / 'report.json').write_text(json.dumps(tot, indent=1))
    print(json.dumps(tot), flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    for c in ('refs', 'threads', 'join'):
        p = sub.add_parser(c); p.add_argument('--out', required=True); p.add_argument('--nb', type=int, default=NB)
        p.add_argument('--procs', type=int, default=24)
        if c == 'threads':
            p.add_argument('--threads', required=True)
    a = ap.parse_args()
    dict(refs=refs, threads=threads, join=join)[a.cmd](a)


if __name__ == '__main__':
    main()
