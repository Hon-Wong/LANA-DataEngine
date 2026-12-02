"""HEAD files of repositories we hold only as git tars -> snapshot-fetch raw batches (code-data session f92a5d38,
2026-11-17). Runs on compute nodes (no internet); scratch in /dev/shm only.

Inputs: big repositories (> 1 GB) cloned shallow with blobs <= 100 kB (bigshallow/bare), and repositories the codeload
fetch skipped as too big but ghhist cloned in full (full/bare). Files come from `git ls-tree -r HEAD` and
`git cat-file --batch`: no `git archive`, which would try to fetch blobs missing from a partial clone. The file rules,
the L2 key and the batch writer are the snapshot fetch's own (ghf_fetch.py: gh_pilot PATH_RE / VENDOR_RE / BIN_EXT /
BYTE_CAP, UTF-8, no NUL, not blank; xd_common key; write_batch) so the rows join the same downstream dedup.
usage: head_export.py --tier bigh|bigf --list repos.jsonl --procs 16 [--batch-mb 400]
  repos.jsonl lines: {"full_name", "tar", "license", "stars", "created_at", "pushed_at"}
"""
import argparse, collections, json, os, shutil, subprocess, sys, time
from pathlib import Path

CM8 = '/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k/scripts'
F = None  # ghf_fetch module (X = xd_common, GP = gh_pilot, write_batch)


def git(args, cwd, inp=None, timeout=1800):
    env = dict(os.environ, GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0', LC_ALL='C')
    return subprocess.run(['git', '-c', 'pack.threads=2'] + args, cwd=cwd, input=inp, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, env=env)


def head_rows(gitdir, filt):
    """(rows, counts) for the HEAD tree of a bare repository; filt = (VENDOR_RE, PATH_RE, BIN_EXT, BYTE_CAP, key_fn, lang_fn)."""
    VENDOR_RE, PATH_RE, BIN_EXT, BYTE_CAP, key_fn, lang_fn = filt
    cnt = collections.Counter()
    r = git(['ls-tree', '-r', '-z', '--full-tree', 'HEAD'], gitdir)
    if r.returncode != 0:
        raise RuntimeError('ls-tree: ' + r.stderr.decode('utf-8', 'replace')[-200:])
    cand = []
    for ent in r.stdout.split(b'\x00'):
        if not ent:
            continue
        meta, path = ent.split(b'\t', 1)
        mode, typ, sha = meta.split()
        if typ != b'blob' or mode == b'120000':  # files only (no symlinks / submodules)
            continue
        rel = path.decode('utf-8', 'surrogateescape')
        cnt['files'] += 1
        ext = rel.rsplit('.', 1)[-1].lower() if '.' in rel.rsplit('/', 1)[-1] else ''
        if VENDOR_RE.search('/' + rel):
            cnt['vendor'] += 1; continue
        if PATH_RE.search('/' + rel.lower()):
            cnt['path_rule'] += 1; continue
        if ext in BIN_EXT:
            cnt['binary_ext'] += 1; continue
        cand.append((sha.decode(), rel))
    if not cand:
        return [], cnt
    chk = git(['cat-file', '--batch-check=%(objectname) %(objecttype) %(objectsize)'], gitdir,
              inp=''.join(s + '\n' for s, _ in cand).encode())
    sizes = {}
    for line in chk.stdout.decode().splitlines():
        p = line.split()
        if len(p) == 3 and p[1] == 'blob':
            sizes[p[0]] = int(p[2])
    keep = []
    for sha, rel in cand:
        sz = sizes.get(sha)
        if sz is None:
            cnt['missing_blob'] += 1; continue  # not in a partial clone (> 100 kB at clone time)
        if sz == 0:
            cnt['empty'] += 1; continue
        if sz > BYTE_CAP:
            cnt['over_100kB'] += 1; continue
        keep.append((sha, rel, sz))
    rows = []
    if keep:
        out = git(['cat-file', '--batch'], gitdir, inp=''.join(s + '\n' for s, _, _ in keep).encode()).stdout
        pos = 0
        for sha, rel, sz in keep:
            nl = out.index(b'\n', pos)
            hdr = out[pos:nl].split()
            n = int(hdr[2]); b = out[nl + 1:nl + 1 + n]; pos = nl + 1 + n + 1
            if b'\x00' in b:
                cnt['nul'] += 1; continue
            try:
                s = b.decode('utf-8')
            except UnicodeDecodeError:
                cnt['bad_utf8'] += 1; continue
            if not s.strip():
                cnt['blank'] += 1; continue
            hi, lo = key_fn(b)
            rows.append((s, rel, lang_fn(rel), hi, lo, len(b)))
            cnt['eligible'] += 1; cnt['eligible_bytes'] += len(b)
    return rows, cnt


def _filt():
    X, GP = F.X, F.GP
    def key_fn(b):
        dg = X.key_bytes(b)
        return int.from_bytes(dg[:8], 'big'), int.from_bytes(dg[8:16], 'big')
    return (GP.VENDOR_RE, GP.PATH_RE, GP.BIN_EXT, GP.BYTE_CAP, key_fn, lambda rel: X.CANON[X.canon_id(rel)])


def one(rec):
    t0 = time.time()
    shm = Path(os.environ.get('HX_SHM', '/dev/shm')) / ('hx_%d' % os.getpid())
    d = shm / 'r'
    st = dict(repo=rec['full_name'], ok=False)
    try:
        shutil.rmtree(shm, ignore_errors=True); d.mkdir(parents=True)
        r = subprocess.run(['tar', '-xf', rec['tar'], '-C', str(d)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
        if r.returncode != 0:
            st['err'] = 'untar: ' + r.stderr.decode('utf-8', 'replace')[-200:]; return st, None
        rows, cnt = head_rows(str(d), _filt())
        st.update(ok=True, counts=dict(cnt), sec=round(time.time() - t0, 1))
        meta = {k: rec.get(k) for k in ('license', 'stars', 'created_at', 'pushed_at')}
        return st, dict(repo=rec['full_name'], ok=True, rows=rows, meta=meta)
    except Exception as e:
        st['err'] = '%s: %s' % (type(e).__name__, str(e)[:200]); return st, None
    finally:
        shutil.rmtree(shm, ignore_errors=True)


def main():
    global F
    import multiprocessing as mp
    ap = argparse.ArgumentParser()
    ap.add_argument('--tier', required=True); ap.add_argument('--list', required=True)
    ap.add_argument('--procs', type=int, default=16); ap.add_argument('--batch-mb', type=float, default=400)
    a = ap.parse_args()
    sys.path.insert(0, CM8)
    sys.argv = [sys.argv[0]]
    import ghf_fetch as _F  # noqa: E402  (S = GHF_S or the production ghf root)
    F = _F
    fd = F.S / 'fetch' / a.tier
    fd.mkdir(parents=True, exist_ok=True)
    done = set()
    if (fd / 'done.jsonl').exists():
        done = {json.loads(l)['repo'] for l in open(fd / 'done.jsonl')}
    recs = [json.loads(l) for l in open(a.list) if l.strip()]
    recs = [r for r in recs if r['full_name'] not in done and os.path.exists(r['tar'])]
    job = os.environ.get('SLURM_JOB_ID', 'hx%d' % os.getpid())
    print(json.dumps(dict(event='start', tier=a.tier, todo=len(recs), done_before=len(done))), flush=True)
    flog = open(fd / 'done.jsonl', 'a')
    batch, bbytes, nb, n_ok = [], 0, 0, 0
    def flush():
        nonlocal batch, bbytes, nb
        if not batch:
            return
        path, rows = F.write_batch(a.tier, job, nb, batch)
        for r in batch:
            flog.write(json.dumps(dict(repo=r['repo'], ok=True, batch=path, counts=r['counts'])) + '\n')
        flog.flush()
        nb += 1; batch, bbytes = [], 0
    with mp.get_context('fork').Pool(a.procs, maxtasksperchild=20) as pool:
        for st, res in pool.imap_unordered(one, recs, chunksize=1):
            if res is None:
                flog.write(json.dumps(st) + '\n'); flog.flush(); continue
            res['counts'] = st['counts']
            batch.append(res); bbytes += st['counts'].get('eligible_bytes', 0); n_ok += 1
            if bbytes >= a.batch_mb * 1e6:
                flush()
    flush()
    print(json.dumps(dict(event='end', ok=n_ok, batches=nb)), flush=True)


if __name__ == '__main__':
    main()
