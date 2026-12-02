"""Assemble GH Archive / OpenDigger events into pull-request and issue threads (code-data session f92a5d38, 2026-11-16).

Han (2026-11-16): after the downloads, assemble per PR / issue threads and dedup them against the existing groups.

Input: the event tables written by gharchive.py, <run>/events/<YYYY>/<day>.<family>[.partKofN|.hHH].parquet for the five
families pr, review, review_comment, issue, issue_comment, in any number of run dirs (GH Archive run*, OpenDigger).
Thread key: (repo_id, number) — the GitHub repository id survives renames and transfers; names are kept as a list.

  scatter --out W --runs R1,R2,... [--nb 1024]   every event file -> W/src/<family>/b<XXXX>/part-<file id>.parquet
  gather  --out W [--nb 1024]                    per bucket: events deduplicated by event_id, grouped per thread ->
                                                 W/threads/b<XXXX>.parquet (one row per thread)
  (dedup against code_gh_prs / code_gh_threads / the-stack-v2-pr: separate pass on (lower owner/repo, kind, number) for
   every name in repo_names)

Per thread (row): repo (latest name), repo_names (all names seen, JSON), repo_id, number, kind (pr if any PR event or an
issue event says is_pr), title / body / state and the other header fields from the latest event that carries them (full
PR objects first; after 2025-10 GH Archive PR events lack title and body, so issue / issue_comment events of the same PR
fill them), merged, labels, created / closed times, author hash, and the items as JSON lists sorted by time:
comments (issue_comment; per comment_id the latest version, deleted ones dropped), reviews (per review_id the latest),
review_comments (per comment_id the latest; path, diff_hunk, line, in_reply_to). Plus first / last event time, event
counts per family and the sources (gharchive / opendigger). Nothing is rendered into training text here.
"""
import argparse, glob, hashlib, json, os, re, sys, time
from pathlib import Path


def _no_thp():
    """2026-11-16: no transparent huge pages for this process and its children (prctl PR_SET_THP_DISABLE = 41); on the
    long-running login nodes THP=always made allocations spend most of their time in the kernel (merge 493 s -> 26 s)."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(41, 1, 0, 0, 0)
    except Exception:
        pass


_no_thp()

FAMS = ('pr', 'review', 'review_comment', 'issue', 'issue_comment')
NB = 1024


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def bucket_of_keys(repo_id, number, nb):
    """Stable bucket of (repo_id, number) pairs: numpy, splitmix64 of repo_id * 1e7-ish mix + number."""
    import numpy as np
    r = np.asarray(repo_id, dtype=np.int64).astype(np.uint64)
    n = np.asarray(number, dtype=np.int64).astype(np.uint64)
    with np.errstate(over='ignore'):
        x = r * np.uint64(0x9E3779B97F4A7C15) ^ (n + np.uint64(0x632BE59BD9B4E019))
        x ^= x >> np.uint64(30); x *= np.uint64(0xBF58476D1CE4E5B9)
        x ^= x >> np.uint64(27); x *= np.uint64(0x94D049BB133111EB)
        x ^= x >> np.uint64(31)
    return (x % np.uint64(nb)).astype(np.int64)


def event_files(runs):
    out = []
    for r in runs:
        src = 'opendigger' if 'opendigger' in r else 'gharchive'
        for f in glob.glob(os.path.join(r, 'events', '*', '*.parquet')):
            m = re.match(r'(\d{4}-\d{2}-\d{2})\.([a-z_]+?)(?:\.part\d+of\d+|\.h\d\d)?\.parquet$', os.path.basename(f))
            if m and m.group(2) in FAMS:
                out.append((f, m.group(2), m.group(1), src))
    return sorted(out)


def _scatter_chunk(args):
    """A group of event files (~3 GB of parquet), read in record batches of 200k rows (whole-day OpenDigger tables hold
    > 2 GB of text, so one take() over a whole table overflows 32-bit string offsets). Rows are collected per family and
    bucket in memory and written once per chunk: W/src/<family>/b<XXXX>/part-<chunk id>.parquet; a done marker per chunk."""
    import numpy as np, pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
    pa.set_cpu_count(1); pa.set_io_thread_count(1)
    out, nb, cid, files = args
    done = Path(out) / 'src' / '_done' / ('%s.json' % cid)
    if done.exists():
        return json.loads(done.read_text())
    acc, rows = {}, 0
    for f, fam, day, src in files:
        for rb in pq.ParquetFile(f).iter_batches(batch_size=200_000, use_threads=False):
            t = pa.Table.from_batches([rb])
            t = t.filter(pc.and_(pc.is_valid(t['repo_id']), pc.is_valid(t['number'])))
            if t.num_rows == 0:
                continue
            t = t.append_column('src', pa.array([src] * t.num_rows, pa.string()))
            t = t.append_column('day', pa.array([day] * t.num_rows, pa.string()))
            b = bucket_of_keys(t['repo_id'].to_numpy(), t['number'].to_numpy(), nb)
            order = np.argsort(b, kind='stable')
            t, b = t.take(pa.array(order)), b[order]
            cuts = np.flatnonzero(np.diff(b)) + 1
            for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(b)]):
                acc.setdefault((fam, int(b[lo])), []).append(t.slice(lo, hi - lo))
            rows += t.num_rows
    for (fam, bk), parts in acc.items():
        d = Path(out) / 'src' / fam / ('b%04d' % bk)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / ('.part-%s.parquet.tmp' % cid)
        pq.write_table(pa.concat_tables(parts), tmp, compression='zstd')
        os.replace(tmp, d / ('part-%s.parquet' % cid))
    r = dict(chunk=cid, files=len(files), rows=rows)
    done.parent.mkdir(parents=True, exist_ok=True)
    done.write_text(json.dumps(r))
    return r


def scatter(a):
    import multiprocessing as mp
    files = event_files(a.runs.split(','))
    chunks, cur, size = [], [], 0
    for x in files:  # fixed, sorted grouping by size: the same inputs always give the same chunk ids
        cur.append(x); size += os.path.getsize(x[0])
        if size >= a.chunk_gb * 1e9:
            chunks.append(cur); cur, size = [], 0
    if cur:
        chunks.append(cur)
    tasks = [(a.out, a.nb, hashlib.sha1('\n'.join(f for f, _, _, _ in c).encode()).hexdigest()[:16], c) for c in chunks]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / 'scatter_inputs.json').write_text(json.dumps(dict(t=now(), runs=a.runs, nb=a.nb, files=len(files), chunks=len(chunks))))
    t0, rows = time.time(), 0
    with mp.get_context('fork').Pool(a.procs, maxtasksperchild=4) as pool:
        for r in pool.imap_unordered(_scatter_chunk, tasks):
            rows += r['rows']
    print(json.dumps(dict(t=now(), event='scattered', files=len(files), chunks=len(chunks), rows=rows, sec=round(time.time() - t0, 1))), flush=True)


# ---------------------------------------------------------------------------------------------------------------- gather
def _latest(rows, key):
    """Latest version per id (by created_at), dropping ids whose latest action is 'deleted'."""
    best = {}
    for r in rows:
        k = r.get(key)
        if k is None:
            continue
        if k not in best or (r['created_at'] or '') >= (best[k]['created_at'] or ''):
            best[k] = r
    return [r for r in best.values() if r.get('action') != 'deleted']


def build_thread(ev):
    """ev: dict family -> list of event rows of one thread (already unique by event_id)."""
    allr = [r for fam in FAMS for r in ev.get(fam, [])]
    allr.sort(key=lambda r: r['created_at'] or '')
    names = []
    for r in allr:
        if r['repo'] and r['repo'] not in names:
            names.append(r['repo'])
    is_pr = bool(ev.get('pr') or ev.get('review') or ev.get('review_comment')) or \
        any(r.get('is_pr') for r in ev.get('issue', []) + ev.get('issue_comment', []))
    th = dict(repo=allr[-1]['repo'], repo_names=json.dumps(names), repo_id=allr[-1]['repo_id'], number=allr[-1]['number'],
              kind='pr' if is_pr else 'issue', first_event=allr[0]['created_at'], last_event=allr[-1]['created_at'],
              sources=','.join(sorted({r['src'] for r in allr})), n_events=len(allr))
    for fam in FAMS:
        th['n_' + fam] = len(ev.get(fam, []))
    # header: latest full PR object, then latest PR fields from any PR-family event, then issue fields
    head = dict(title=None, body=None, state=None, author_h=None, created_at=None, closed_at=None, labels=None,
                merged=None, merged_at=None, base_ref=None, head_ref=None, head_sha=None, additions=None, deletions=None,
                changed_files=None, author_association=None, header_from=None)
    prs = sorted(ev.get('pr', []), key=lambda r: r['created_at'] or '')
    full = [r for r in prs if r.get('pr_full')]
    if full:
        r = full[-1]
        head.update(title=r.get('pr_title'), body=r.get('pr_body'), state=r.get('pr_state'), author_h=r.get('pr_author_h'),
                    created_at=r.get('pr_created_at'), closed_at=r.get('closed_at'), labels=r.get('labels'),
                    merged=r.get('merged'), merged_at=r.get('merged_at'), base_ref=r.get('base_ref'), head_ref=r.get('head_ref'),
                    head_sha=r.get('head_sha'), additions=r.get('additions'), deletions=r.get('deletions'),
                    changed_files=r.get('changed_files'), author_association=r.get('author_association'), header_from='pr_full')
    if head['title'] is None:
        for r in reversed(sorted(ev.get('review', []) + ev.get('review_comment', []), key=lambda r: r['created_at'] or '')):
            if r.get('pr_full') and r.get('pr_title') is not None:
                head.update(title=r.get('pr_title'), body=r.get('pr_body'), state=r.get('pr_state'),
                            author_h=r.get('pr_author_h'), base_ref=r.get('base_ref'), head_ref=r.get('head_ref'),
                            head_sha=r.get('head_sha'), header_from='pr_in_review')
                break
    if head['title'] is None:  # issue / issue_comment events: per field the latest non-null value
        iss = sorted(ev.get('issue', []) + ev.get('issue_comment', []), key=lambda r: r['created_at'] or '')
        fmap = dict(title='title', body='issue_body', state='state', author_h='issue_author_h', created_at='issue_created_at',
                    closed_at='closed_at', labels='labels', author_association='issue_author_association')
        got = {}
        for r in iss:
            for hk, ek in fmap.items():
                if r.get(ek) is not None:
                    got[hk] = r[ek]
        if got.get('title') is not None:
            head.update(got); head['header_from'] = 'issue'
    if prs and head['merged'] is None:  # PR events without full objects still say opened / closed / merged? (action only)
        head['state'] = head['state'] or prs[-1].get('action')
    th.update(head)
    com = sorted(_latest(ev.get('issue_comment', []), 'comment_id'), key=lambda r: r.get('comment_created_at') or r['created_at'] or '')
    th['comments'] = json.dumps([dict(id=r['comment_id'], t=r.get('comment_created_at') or r['created_at'], a=r.get('author_h'),
                                      assoc=r.get('author_association'), body=r.get('body')) for r in com], ensure_ascii=False)
    rev = sorted(_latest(ev.get('review', []), 'review_id'), key=lambda r: r.get('submitted_at') or r['created_at'] or '')
    th['reviews'] = json.dumps([dict(id=r['review_id'], t=r.get('submitted_at') or r['created_at'], a=r.get('author_h'),
                                     assoc=r.get('author_association'), state=r.get('review_state'), body=r.get('review_body'),
                                     commit=r.get('commit_id')) for r in rev], ensure_ascii=False)
    rc = sorted(_latest(ev.get('review_comment', []), 'comment_id'), key=lambda r: r.get('comment_created_at') or r['created_at'] or '')
    th['review_comments'] = json.dumps([dict(id=r['comment_id'], t=r.get('comment_created_at') or r['created_at'], a=r.get('author_h'),
                                             assoc=r.get('author_association'), path=r.get('path'), line=r.get('line'),
                                             original_line=r.get('original_line'), in_reply_to=r.get('in_reply_to_id'),
                                             review_id=r.get('review_id'), commit=r.get('commit_id'), diff_hunk=r.get('diff_hunk'),
                                             body=r.get('body')) for r in rc], ensure_ascii=False)
    th['n_comments'], th['n_reviews'], th['n_review_comments'] = len(com), len(rev), len(rc)
    return th


def _thread_schema():
    import pyarrow as pa
    S, I, B, L = pa.large_string(), pa.int64(), pa.bool_(), pa.large_string()
    cols = [('repo', S), ('repo_names', S), ('repo_id', I), ('number', I), ('kind', S), ('first_event', S), ('last_event', S),
            ('sources', S), ('n_events', I)] + [('n_' + f, I) for f in FAMS] + [
            ('title', S), ('body', S), ('state', S), ('author_h', S), ('created_at', S), ('closed_at', S), ('labels', S),
            ('merged', B), ('merged_at', S), ('base_ref', S), ('head_ref', S), ('head_sha', S), ('additions', I),
            ('deletions', I), ('changed_files', I), ('author_association', S), ('header_from', S),
            ('comments', L), ('reviews', L), ('review_comments', L), ('n_comments', I), ('n_reviews', I), ('n_review_comments', I)]
    return pa.schema(cols)


THREAD_SCHEMA = None


def _family_sorted(out, b, fam):
    """All rows of one family in a bucket as an Arrow table: deduplicated by event_id, sorted by (repo_id, number,
    created_at). Stays columnar (the first version turned 5.6M events per bucket into Python dicts: ~50 GB per process)."""
    import numpy as np, pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
    files = sorted(glob.glob(str(Path(out) / 'src' / fam / ('b%04d' % b) / '*.parquet')))
    if not files:
        return None, 0, 0
    t = pa.concat_tables([pq.read_table(f) for f in files], promote_options='default')
    # 64-bit offsets: one family of one OpenDigger bucket holds > 2 GB of comment text (take() overflowed int32 offsets)
    t = t.cast(pa.schema([pa.field(f.name, pa.large_string() if f.type == pa.string() else f.type) for f in t.schema]))
    n_in = t.num_rows
    t = t.take(pc.sort_indices(t, sort_keys=[('event_id', 'ascending')]))
    ev = t['event_id'].combine_chunks()
    keep = np.ones(len(ev), dtype=bool)
    if len(ev) > 1:
        keep[1:] = pc.not_equal(ev.slice(1), ev.slice(0, len(ev) - 1)).to_numpy(zero_copy_only=False)
    t = t.filter(pa.array(keep))
    t = t.take(pc.sort_indices(t, sort_keys=[('repo_id', 'ascending'), ('number', 'ascending'), ('created_at', 'ascending')]))
    return t, n_in, n_in - t.num_rows


def gather_bucket(out, b):
    import numpy as np, pyarrow as pa, pyarrow.parquet as pq
    global THREAD_SCHEMA
    THREAD_SCHEMA = THREAD_SCHEMA or _thread_schema()
    pa.set_cpu_count(1); pa.set_io_thread_count(1)
    dst = Path(out) / 'threads' / ('b%04d.parquet' % b)
    if dst.exists():
        return dict(bucket=b, skipped=True)
    tabs, keys, rows_in, dups = {}, {}, 0, 0
    for fam in FAMS:
        t, n_in, d = _family_sorted(out, b, fam)
        rows_in += n_in; dups += d
        if t is None or t.num_rows == 0:
            continue
        r = t['repo_id'].to_numpy(); n = t['number'].to_numpy()
        tabs[fam] = t
        keys[fam] = (r, n)
    # thread boundaries per family, then a merge over the union of keys in sorted order
    bounds = {}
    allk = []
    for fam, (r, n) in keys.items():
        chg = np.flatnonzero((r[1:] != r[:-1]) | (n[1:] != n[:-1])) + 1
        st = np.r_[0, chg]; en = np.r_[chg, len(r)]
        bounds[fam] = {(int(r[s0]), int(n[s0])): (int(s0), int(e0)) for s0, e0 in zip(st, en)}
        allk.append(np.stack([r[st], n[st]], axis=1))
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name('.%s.%d.tmp' % (dst.name, os.getpid()))  # pid-unique: two gather jobs must not share a tmp
    n_th = n_pr = n_title = 0
    writer, batch = None, []
    def flush():
        nonlocal writer, batch
        if batch:
            tb = pa.Table.from_pylist(batch, schema=THREAD_SCHEMA)
            if writer is None:
                writer = pq.ParquetWriter(str(tmp), THREAD_SCHEMA, compression='zstd')
            writer.write_table(tb)
            batch = []
    if allk:
        uk = np.unique(np.concatenate(allk), axis=0)
        for rid, num in uk:
            key = (int(rid), int(num))
            ev = {}
            for fam, bd in bounds.items():
                se = bd.get(key)
                if se:
                    ev[fam] = tabs[fam].slice(se[0], se[1] - se[0]).to_pylist()
            th = build_thread(ev)
            n_th += 1; n_pr += th['kind'] == 'pr'; n_title += th['title'] is not None
            batch.append(th)
            if len(batch) >= 100_000:
                flush()
    flush()
    if writer is not None:
        writer.close()
        os.replace(tmp, dst)
    else:
        dst.write_bytes(b'')
    return dict(bucket=b, events=rows_in, dup_events=dups, threads=n_th, prs=n_pr, with_title=n_title)


def _gtask(args):
    return gather_bucket(*args)


def gather(a):
    import multiprocessing as mp
    t0, tot = time.time(), {}
    log = open(Path(a.out) / 'gather_log.jsonl', 'a')
    with mp.get_context('fork').Pool(a.procs, maxtasksperchild=8) as pool:
        order = range(a.nb - 1, -1, -1) if a.reverse else range(a.nb)  # a second job from the end meets the first one
        for r in pool.imap_unordered(_gtask, [(a.out, b) for b in order]):
            log.write(json.dumps(r) + '\n'); log.flush()
            for k, v in r.items():
                if k not in ('bucket', 'skipped'):
                    tot[k] = tot.get(k, 0) + v
    print(json.dumps(dict(t=now(), event='gathered', sec=round(time.time() - t0, 1), **tot)), flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('scatter'); s.add_argument('--out', required=True); s.add_argument('--runs', required=True)
    s.add_argument('--nb', type=int, default=NB); s.add_argument('--procs', type=int, default=32)
    s.add_argument('--chunk-gb', type=float, default=3.0)
    g = sub.add_parser('gather'); g.add_argument('--out', required=True); g.add_argument('--nb', type=int, default=NB)
    g.add_argument('--procs', type=int, default=16)
    g.add_argument('--reverse', action='store_true')
    a = ap.parse_args()
    dict(scatter=scatter, gather=gather)[a.cmd](a)


if __name__ == '__main__':
    main()
