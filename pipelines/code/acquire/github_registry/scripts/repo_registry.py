"""GitHub repository registry: one row per repository across every source we hold (code-data session f92a5d38, 2026-11-16).

Han (2026-11-16): keep one big map of all GitHub repositories, indexed by repo name, to see duplicates and gaps.

Key: lower-case "owner/name" (GitHub names are case-insensitive), with the GitHub numeric repo id where a source has it.
Partitioned by a stable 64-bit hash of the key into NB buckets (numpy, identical for every source).

  scatter SRC   read one source, write <out>/src/<SRC>/b<XX>/part-<chunk>.parquet (columns: repo, + SRC_ fields)
  gather        per bucket: aggregate each source per repo, full outer join on repo, write <out>/registry/b<XX>.parquet
  report        counts per source, pairwise overlaps, gap counts -> <out>/report.json

Sources (v1): s3 (Stack v3 full metadata, crawl 2025-08-07), swh (SWH 2026-06-04 github.com origins), ghf (our snapshot
fetch: discovery tiers + fetch status), hist (ghhist phase-1 clones), cc (CommitChronicle), v2pr (the-stack-v2-pr before
subsampling), agpr (GitHub-Agentic-PR), locus (Locus commit pool), ch (ClickHouse GH Archive activity since 2025-08-07).
"""
import argparse, glob, json, os, re, sys, time
from pathlib import Path

NB = 64
SC = '/leonardo_scratch/large/userexternal/hwang004'
PATHS = dict(
    s3=SC + '/lana/stack_v3_full_20261020/files/metadata/*.parquet',
    swh=SC + '/claude_swh_20261115/x2026-06-04/mirror/graph/2026-06-04/orc/origin/*.orc',
    ghf=SC + '/claude_codedl_20261031/ghf',
    hist=SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
    cc=SC + '/claude_bulk_20261115/mirror/hf/JetBrains-Research/commit-chronicle/**/*.parquet',
    v2pr=SC + '/claude_bulk_20261115/mirror/hf/jordangong/the-stack-v2-pr-before-subsampling/**/*.parquet',
    agpr=SC + '/claude_bulk_20261115/mirror/hf/mabujadallah/GitHub-Agentic-PR-Dataset/**/all_pull_requests.parquet',  # other files: commits, patches, reviews
    locus=SC + '/claude_bulk_20261115/mirror/hf/ahnaftaz/locus-commit-pool-v1/**/*.jsonl',
    ch=SC + '/claude_repo_registry_20261116/inputs/ch_active_since_20250807.tsv.gz',
    big=SC + '/claude_ghhist_20261115',
)
NAME_RE = r'^[a-z0-9_.-]+/[a-z0-9_.-]+$'


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


# ---------------------------------------------------------------- key helpers
def norm(arr):
    """pyarrow string array -> lower-case owner/name; anything that is not a plain owner/name becomes null."""
    import pyarrow as pa, pyarrow.compute as pc
    a = pc.utf8_lower(pc.utf8_trim_whitespace(pc.cast(arr, pa.string())))
    a = pc.replace_substring_regex(a, pattern=r'\.git$', replacement='')
    a = pc.replace_substring_regex(a, pattern=r'/+$', replacement='')
    ok = pc.match_substring_regex(a, pattern=NAME_RE)
    return pc.if_else(pc.fill_null(ok, False), a, pa.scalar(None, pa.string()))


_POW = None


def bucket_of(arr, nb=NB):
    """Stable 64-bit polynomial hash of the UTF-8 bytes of each (non-null) string, mixed, mod nb. numpy only."""
    import numpy as np, pyarrow as pa
    global _POW
    a = arr.combine_chunks() if isinstance(arr, pa.ChunkedArray) else arr
    a = pa.array(a, pa.string()) if a.type != pa.string() else a
    n = len(a)
    if n == 0:
        return np.zeros(0, dtype=np.int64)
    offs = np.frombuffer(a.buffers()[1], dtype=np.int32)[a.offset:a.offset + n + 1].astype(np.int64)
    data = np.frombuffer(a.buffers()[2], dtype=np.uint8) if a.buffers()[2] is not None else np.zeros(0, np.uint8)
    lo, hi = offs[0], offs[-1]
    data = data[lo:hi].astype(np.uint64)
    starts, lens = offs[:-1] - lo, np.diff(offs)
    maxlen = int(lens.max()) if n else 0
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
            h[nz] = np.add.reduceat(vals, starts[nz]) if len(vals) else 0
        h ^= h >> np.uint64(33)
        h *= np.uint64(0xff51afd7ed558ccd)
        h ^= h >> np.uint64(33)
    return (h % np.uint64(nb)).astype(np.int64)


def write_buckets(out, src, chunk, t):
    """t has column 'repo' (normalized, may contain nulls); write one file per bucket present."""
    import numpy as np, pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
    t = t.filter(pc.is_valid(t['repo']))
    if t.num_rows == 0:
        return 0
    b = bucket_of(t['repo'])
    order = np.argsort(b, kind='stable')
    t, b = t.take(pa.array(order)), b[order]
    cuts = np.flatnonzero(np.diff(b)) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(b)]):
        d = Path(out) / 'src' / src / ('b%02d' % b[lo])
        d.mkdir(parents=True, exist_ok=True)
        f = d / ('part-%05d.parquet' % chunk)
        tmp = d / ('.part-%05d.parquet.tmp' % chunk)
        pq.write_table(t.slice(lo, hi - lo), tmp, compression='zstd')
        os.replace(tmp, f)
    return t.num_rows


# ---------------------------------------------------------------- scatter, one function per source (chunk of input files)
def sc_s3(files):
    import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
    ts = []
    for f in files:
        t = pq.read_table(f, columns=['repo_id', 'repo_path', 'commit_id', 'github_metadata', 'num_files'])
        gm = t['github_metadata'].combine_chunks()
        ts.append(pa.table(dict(
            repo=norm(t['repo_path']), s3_name=t['repo_path'], s3_repo_id=t['repo_id'], s3_commit=t['commit_id'],
            s3_stars=pc.struct_field(gm, 'stars'), s3_created=pc.struct_field(gm, 'repo_created_at'),
            s3_fork=pc.struct_field(gm, 'is_fork'), s3_files=t['num_files'])))
    return pa.concat_tables(ts)


def sc_swh(files):
    import pyarrow as pa, pyarrow.compute as pc, pyarrow.orc as orc
    ts = []
    for f in files:
        t = orc.ORCFile(f).read(columns=['url'])
        u = t['url']
        gh = pc.starts_with(pc.utf8_lower(u), 'https://github.com/')
        u = pc.filter(u, gh)
        name = pc.utf8_slice_codeunits(u, start=len('https://github.com/'))
        ts.append(pa.table(dict(repo=norm(name), swh_url=u)))
    return pa.concat_tables(ts)


def _jsonl(path):
    with open(path) as fh:
        for l in fh:
            if l.strip():
                try:
                    yield json.loads(l)
                except ValueError:
                    pass


def sc_ghf(files):
    import pyarrow as pa
    G = Path(files[0])
    rows = {}
    for tier in ('t1000', 't200', 't50', 't10'):
        p = G / 'discover' / tier / 'repos.jsonl'
        if not p.exists():
            continue
        for r in _jsonl(p):
            k = r['full_name']
            if k not in rows:
                rows[k] = dict(ghf_name=k, ghf_repo_id=r.get('id'), ghf_tier=tier, ghf_stars=r.get('stars'),
                               ghf_created=r.get('created_at'), ghf_pushed=r.get('pushed_at'), ghf_size_kb=r.get('size_kb'),
                               ghf_status='pending')
        rank = dict(ok=3, big=2, fail=1, pending=0)
        for fn, kind in (('done.jsonl', None), ('skipped_big.jsonl', 'big')):
            p = G / 'fetch' / tier / fn
            if not p.exists():
                continue
            for r in _jsonl(p):
                k = r.get('repo')
                if k not in rows:
                    continue
                s = kind or ('ok' if r.get('ok') else ('big' if 'big_pass_over_cap' in str(r.get('err')) else 'fail'))
                if rank[s] > rank[rows[k]['ghf_status']]:
                    rows[k]['ghf_status'] = s
    names = list(rows)
    cols = {c: [rows[n][c] for n in names] for c in rows[names[0]]} if names else {}
    t = pa.table(cols)
    return t.append_column('repo', norm(t['ghf_name']))


def sc_hist(files):
    import pyarrow as pa
    st = {}
    rank = dict(ok=3, skipped=2, fail=1)
    for f in files:
        for r in _jsonl(f):
            k = r.get('repo')
            if not k:
                continue
            s = 'ok' if r.get('ok') else ('skipped' if r.get('skipped') else 'fail')
            if k not in st or rank[s] > rank[st[k]['hist_status']]:
                st[k] = dict(hist_name=k, hist_status=s, hist_head=r.get('head'), hist_pr_refs=r.get('n_pr_refs'),
                             hist_tar_bytes=r.get('tar_bytes'), hist_t=r.get('t'))
    names = list(st)
    if not names:
        return pa.table(dict(repo=pa.array([], pa.string())))
    t = pa.table({c: [st[n][c] for n in names] for c in st[names[0]]})
    return t.append_column('repo', norm(t['hist_name']))


def _count(names, col):
    import pyarrow as pa
    t = pa.table(dict(repo=norm(names)))
    g = t.group_by('repo').aggregate([([], 'count_all')])
    return g.rename_columns(['repo', col])


def sc_cc(files):
    import pyarrow as pa, pyarrow.parquet as pq
    return _count(pa.concat_arrays([pq.read_table(f, columns=['repo'])['repo'].combine_chunks() for f in files]), 'cc_commits')


def sc_v2pr(files):
    import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
    g = pa.concat_arrays([pq.read_table(f, columns=['pull_request.guid'])['pull_request.guid'].combine_chunks() for f in files])
    return _count(pc.replace_substring_regex(g, pattern=r'/pull/\d+$', replacement=''), 'v2pr_prs')


def sc_agpr(files):
    import pyarrow as pa, pyarrow.parquet as pq
    t = pa.concat_tables([pq.read_table(f, columns=['repo_name', 'repo_id', 'is_agent']) for f in files])
    t = pa.table(dict(repo=norm(t['repo_name']), agpr_repo_id=t['repo_id'], agpr_agent=t['is_agent']))
    import pyarrow.compute as pc
    t = t.append_column('agpr_human', pc.invert(pc.fill_null(t['agpr_agent'], False)).cast(pa.int64()))
    g = t.group_by('repo').aggregate([([], 'count_all'), ('agpr_repo_id', 'max'), ('agpr_human', 'sum')])
    return g.rename_columns([{'count_all': 'agpr_prs', 'agpr_repo_id_max': 'agpr_repo_id', 'agpr_human_sum': 'agpr_human_prs'}.get(c, c)
                             for c in g.column_names])


def sc_locus(files):
    """Locus JSONL lines are very long (full before-contents): grep ran out of memory. Stream 64 MB chunks and regex the
    record id "id":"commit-doc:github.com/<owner>/<name>@<sha>" (escaped quotes inside JSON strings cannot match)."""
    import pyarrow as pa
    rx = re.compile(rb'"id": ?"commit-doc:github\.com/([^"@]{1,300})')
    names = []
    for f in files:
        tail = b''
        with open(f, 'rb') as fh:
            while True:
                buf = fh.read(64 << 20)
                if not buf:
                    break
                data = tail + buf
                cut = max(0, len(data) - 400)  # a match starting in the last 400 bytes is handled with the next chunk
                for m in rx.finditer(data, 0, len(data)):
                    if m.start() >= cut and buf:
                        break
                    names.append(m.group(1).decode('utf-8', 'replace'))
                tail = data[cut:]
            for m in rx.finditer(tail):
                names.append(m.group(1).decode('utf-8', 'replace'))
    return _count(pa.array(names, pa.string()), 'locus_commits')


def sc_ch(files):
    import pyarrow as pa, pyarrow.csv as pcsv
    t = pcsv.read_csv(files[0], parse_options=pcsv.ParseOptions(delimiter='\t'),
                      read_options=pcsv.ReadOptions(autogenerate_column_names=False))
    t = t.rename_columns(['ch_' + c if c != 'repo_name' else 'ch_name' for c in t.column_names])
    return t.append_column('repo', norm(t['ch_name']))


def sc_big(files):
    """Repositories > 1 GB re-discovered by bigdisc.py, with the status of their shallow HEAD clone."""
    import pyarrow as pa
    H = Path(files[0])
    st = {}
    for f in glob.glob(str(H / 'bigshallow' / 'run_*' / 'done.jsonl')):
        for r in _jsonl(f):
            if r.get('repo') and (r['repo'] not in st or r.get('ok')):
                st[r['repo']] = 'ok' if r.get('ok') else 'fail'
    rows = [dict(big_name=r['full_name'], big_repo_id=r.get('id'), big_size_kb=r.get('size_kb'), big_stars=r.get('stars'),
                 big_kind=r.get('kind'), big_status=st.get(r['full_name'], 'pending'))
            for r in _jsonl(H / 'bigdisc' / 'repos.jsonl')]
    t = pa.table({c: [r[c] for r in rows] for c in rows[0]})
    return t.append_column('repo', norm(t['big_name']))


SCATTER = dict(s3=sc_s3, swh=sc_swh, ghf=sc_ghf, hist=sc_hist, cc=sc_cc, v2pr=sc_v2pr, agpr=sc_agpr, locus=sc_locus, ch=sc_ch,
               big=sc_big)
CHUNK = dict(s3=32, swh=4, ghf=1, hist=1000, cc=100, v2pr=8, agpr=100, locus=8, ch=1, big=1)


def _task(args):
    out, src, i, files = args
    t0 = time.time()
    t = SCATTER[src](files)
    n = write_buckets(out, src, i, t)
    return dict(src=src, chunk=i, files=len(files), rows=n, sec=round(time.time() - t0, 1))


def scatter(a):
    import multiprocessing as mp
    for src in a.src.split(','):
        pat = a.path or PATHS[src]
        files = [pat] if src in ('ghf', 'big') else sorted(glob.glob(pat, recursive=True))
        files = [f for f in files if not f.endswith('.receipt.json')]
        if not files:
            print(json.dumps(dict(t=now(), src=src, error='no input files', pattern=pat)), flush=True)
            continue
        d = Path(a.out) / 'src' / src
        if d.exists():
            sys.exit('refusing to overwrite %s' % d)
        k = CHUNK[src]
        tasks = [(a.out, src, i, files[j:j + k]) for i, j in enumerate(range(0, len(files), k))]
        t0, rows = time.time(), 0
        with mp.get_context('fork').Pool(min(a.procs, len(tasks))) as pool:
            for r in pool.imap_unordered(_task, tasks):
                rows += r['rows']
        print(json.dumps(dict(t=now(), src=src, files=len(files), chunks=len(tasks), rows=rows, sec=round(time.time() - t0, 1))),
              flush=True)


# ---------------------------------------------------------------- gather
AGG = dict(  # per source: how duplicate rows of one repo collapse (count_all -> <src>_rows)
    s3=[('s3_name', 'first'), ('s3_repo_id', 'first'), ('s3_commit', 'first'), ('s3_stars', 'max'), ('s3_created', 'first'),
        ('s3_fork', 'first'), ('s3_files', 'max')],
    swh=[('swh_url', 'first')],
    ghf=[('ghf_name', 'first'), ('ghf_repo_id', 'first'), ('ghf_tier', 'first'), ('ghf_stars', 'max'), ('ghf_created', 'first'),
         ('ghf_pushed', 'max'), ('ghf_size_kb', 'max'), ('ghf_status', 'first')],
    hist=[('hist_name', 'first'), ('hist_status', 'first'), ('hist_head', 'first'), ('hist_pr_refs', 'max'),
          ('hist_tar_bytes', 'max'), ('hist_t', 'max')],
    cc=[('cc_commits', 'sum')], v2pr=[('v2pr_prs', 'sum')],
    agpr=[('agpr_prs', 'sum'), ('agpr_repo_id', 'max'), ('agpr_human_prs', 'sum')],
    locus=[('locus_commits', 'sum')],
    ch=[('ch_name', 'first'), ('ch_pushes_since', 'sum'), ('ch_first_push', 'min'), ('ch_last_push', 'max'),
        ('ch_stars_since', 'sum'), ('ch_first_seen_any', 'min'), ('ch_stars_all_time', 'max')],
    big=[('big_name', 'first'), ('big_repo_id', 'first'), ('big_size_kb', 'max'), ('big_stars', 'max'), ('big_kind', 'first'),
         ('big_status', 'first')],
)


def gather_bucket(out, b, srcs):
    import pyarrow as pa, pyarrow.parquet as pq
    reg = None
    for src in srcs:
        files = sorted(glob.glob(str(Path(out) / 'src' / src / ('b%02d' % b) / '*.parquet')))
        if not files:
            continue
        t = pa.concat_tables([pq.read_table(f) for f in files], promote_options='default')
        for c in t.column_names:  # an all-null column (in a part or a whole source) has type null: no aggregation kernel
            if t[c].type == pa.null():
                t = t.set_column(t.column_names.index(c), c, t[c].cast(pa.string()))
        spec = AGG.get(src) or [(c, 'first') for c in t.column_names if c != 'repo']
        spec = [(c, f) for c, f in spec if c in t.column_names]
        g = t.group_by('repo', use_threads=False).aggregate([([], 'count_all')] + spec)
        names = ['%s_rows' % src if c == 'count_all' else re.sub(r'_(first|max|min|sum)$', '', c) for c in g.column_names]
        g = g.rename_columns(names)
        g = g.append_column('in_' + src, pa.array([True] * g.num_rows, pa.bool_()))
        reg = g if reg is None else reg.join(g, keys='repo', join_type='full outer', use_threads=False)
    if reg is None:
        return 0
    import pyarrow.compute as pc
    for src in srcs:
        c = 'in_' + src
        if c in reg.column_names:
            reg = reg.set_column(reg.column_names.index(c), c, pc.fill_null(reg[c], False))
        else:
            reg = reg.append_column(c, pa.array([False] * reg.num_rows, pa.bool_()))
    reg = reg.sort_by('repo')
    d = Path(out) / 'registry'
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ('.b%02d.parquet.tmp' % b)
    pq.write_table(reg, tmp, compression='zstd')
    os.replace(tmp, d / ('b%02d.parquet' % b))
    return reg.num_rows


def _gtask(args):
    out, b, srcs = args
    return b, gather_bucket(out, b, srcs)


def gather(a):
    import multiprocessing as mp
    srcs = [s for s in a.src.split(',') if (Path(a.out) / 'src' / s).exists()]
    t0, total = time.time(), 0
    with mp.get_context('fork').Pool(a.procs) as pool:
        for b, n in pool.imap_unordered(_gtask, [(a.out, b, srcs) for b in range(NB)]):
            total += n
    print(json.dumps(dict(t=now(), event='gathered', sources=srcs, repos=total, sec=round(time.time() - t0, 1))), flush=True)


# ---------------------------------------------------------------- report
def _rtask(args):
    import pyarrow.compute as pc, pyarrow.parquet as pq
    f, srcs = args
    t = pq.read_table(f)
    inn = {s: t['in_' + s] for s in srcs if 'in_' + s in t.column_names}
    r = dict(repos=t.num_rows, per=dict(), pair=dict(), only=dict(), gaps=dict())
    for s, c in inn.items():
        r['per'][s] = pc.sum(c).as_py() or 0
    ks = list(inn)
    for i, s in enumerate(ks):
        others = None
        for j, u in enumerate(ks):
            if j > i:
                r['pair']['%s&%s' % (s, u)] = pc.sum(pc.and_(inn[s], inn[u])).as_py() or 0
            if u != s:
                others = inn[u] if others is None else pc.or_(others, inn[u])
        r['only'][s] = pc.sum(pc.and_(inn[s], pc.invert(others))).as_py() if others is not None else r['per'][s]
    if 'ch' in inn:  # active since the Stack v3 crawl but not snapshotted by us after it
        act = inn['ch']
        nos3 = pc.invert(inn.get('s3', pc.scalar(False)))
        noghf = pc.invert(inn['ghf']) if 'ghf' in inn else None
        r['gaps']['active_not_ghf'] = pc.sum(pc.and_(act, noghf)).as_py() if noghf is not None else None
        r['gaps']['active_not_s3_not_ghf'] = pc.sum(pc.and_(pc.and_(act, nos3), noghf)).as_py() if noghf is not None else None
        r['gaps']['active_in_s3_stale'] = pc.sum(pc.and_(act, inn['s3'])).as_py() if 's3' in inn else None
        if 'ch_stars_all_time' in t.column_names and noghf is not None:
            st1 = pc.greater_equal(pc.fill_null(t['ch_stars_all_time'], 0), 1)
            r['gaps']['active_star1_not_ghf'] = pc.sum(pc.and_(pc.and_(act, st1), noghf)).as_py() or 0
    if 'ghf' in inn and 'ghf_status' in t.column_names:
        for s in ('ok', 'big', 'fail', 'pending'):
            r['gaps']['ghf_' + s] = pc.sum(pc.equal(t['ghf_status'], s)).as_py() or 0
    if 'hist_status' in t.column_names:
        r['gaps']['hist_ok'] = pc.sum(pc.equal(t['hist_status'], 'ok')).as_py() or 0
    if 'hist' in inn and 'ghf' in inn:  # every bucket, also those without any hist row
        r['gaps']['ghf_not_hist_yet'] = pc.sum(pc.and_(inn['ghf'], pc.invert(inn['hist']))).as_py() or 0
    return r


def report(a):
    import multiprocessing as mp
    files = sorted(glob.glob(str(Path(a.out) / 'registry' / 'b*.parquet')))
    srcs = list(SCATTER)
    tot = dict(repos=0, per={}, pair={}, only={}, gaps={})
    with mp.get_context('fork').Pool(a.procs) as pool:
        for r in pool.imap_unordered(_rtask, [(f, srcs) for f in files]):
            tot['repos'] += r['repos']
            for k in ('per', 'pair', 'only', 'gaps'):
                for x, v in r[k].items():
                    if v is not None:
                        tot[k][x] = tot[k].get(x, 0) + v
    tot['t'] = now(); tot['buckets'] = len(files)
    (Path(a.out) / 'report.json').write_text(json.dumps(tot, indent=1))
    print(json.dumps(tot, indent=1))


def _ctask(args):
    import pyarrow.compute as pc, pyarrow.parquet as pq
    f, min_stars = args
    t = pq.read_table(f)
    if 'in_ch' not in t.column_names or 'ch_stars_all_time' not in t.column_names:
        return []
    m = pc.and_(t['in_ch'], pc.greater_equal(pc.fill_null(t['ch_stars_all_time'], 0), min_stars))
    for c in ('in_ghf', 'in_big'):
        if c in t.column_names:
            m = pc.and_(m, pc.invert(t[c]))
    t = t.filter(m)
    keep = ['repo', 'ch_name', 'ch_stars_all_time', 'ch_pushes_since', 'ch_last_push', 'ch_first_seen_any', 'in_s3', 'in_swh']
    t = t.select([c for c in keep if c in t.column_names])
    return t.to_pylist()


def candidates(a):
    """Snapshot-fetch list: active since 2025-08-07 (ClickHouse), >= --min-stars, not in our discovery tiers or bigdisc.
    Ordered by stars, then pushes; written in the discover format that ghf_fetch.py reads (codeload /tar.gz/HEAD)."""
    import multiprocessing as mp
    files = sorted(glob.glob(str(Path(a.out) / 'registry' / 'b*.parquet')))
    rows = []
    with mp.get_context('fork').Pool(a.procs) as pool:
        for r in pool.imap_unordered(_ctask, [(f, a.min_stars) for f in files]):
            rows += r
    rows.sort(key=lambda r: (-(r.get('ch_stars_all_time') or 0), -(r.get('ch_pushes_since') or 0), r['repo']))
    p = Path(a.dst)
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w') as fo:
        for r in rows:
            fo.write(json.dumps(dict(full_name=r.get('ch_name') or r['repo'], stars=r.get('ch_stars_all_time'),
                                     pushes_since=r.get('ch_pushes_since'), pushed_at=str(r.get('ch_last_push')),
                                     created_at=str(r.get('ch_first_seen_any')), in_s3=r.get('in_s3'), in_swh=r.get('in_swh'),
                                     default_branch=None, size_kb=None, source='clickhouse_active_since_20250807')) + '\n')
    hist = {}
    for r in rows:
        s_ = r.get('ch_stars_all_time') or 0
        k = '1-4' if s_ < 5 else ('5-9' if s_ < 10 else '10+')
        hist[k] = hist.get(k, 0) + 1
    print(json.dumps(dict(t=now(), candidates=len(rows), by_stars=hist, in_s3=sum(1 for r in rows if r.get('in_s3')), dst=str(p))))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('scatter'); s.add_argument('--out', required=True); s.add_argument('--src', required=True)
    s.add_argument('--path', default=None); s.add_argument('--procs', type=int, default=32)
    g = sub.add_parser('gather'); g.add_argument('--out', required=True); g.add_argument('--src', default=','.join(SCATTER))
    g.add_argument('--procs', type=int, default=16)
    r = sub.add_parser('report'); r.add_argument('--out', required=True); r.add_argument('--procs', type=int, default=16)
    c = sub.add_parser('candidates'); c.add_argument('--out', required=True); c.add_argument('--dst', required=True)
    c.add_argument('--min-stars', type=int, default=1); c.add_argument('--procs', type=int, default=16)
    a = ap.parse_args()
    dict(scatter=scatter, gather=gather, report=report, candidates=candidates)[a.cmd](a)


if __name__ == '__main__':
    main()
