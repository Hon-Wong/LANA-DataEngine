"""How much of GitHub is in the SWH 2026-06-04 export, and how fresh is it? (Claude 623cf627, 2026-11-15)

Reference list: the repositories our own GitHub discovery found (tiers t1000/t200/t50/t10: created 2023-09..2026-10 with
>= 10 stars, plus older repositories pushed since 2025-05). For each: is https://github.com/<owner>/<name> an SWH origin,
and when was its last successful full visit (origin_visit_status, status 'full' with a snapshot)?
Also: exact number of github.com origins. Streams the ORC files with 32 processes; reads only the needed columns.
usage: swh_coverage.py OUT_JSON
"""
import glob, json, os, sys, time, collections
from multiprocessing import Pool

ORC = '/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/x2026-06-04/mirror/graph/2026-06-04/orc'
GHF = '/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf'
REF = {}


def norm(url):
    u = url.strip().lower()
    for p in ('https://', 'http://', 'git://'):
        if u.startswith(p):
            u = u[len(p):]
    if u.endswith('.git'):
        u = u[:-4]
    return u.rstrip('/')


def load_ref():
    ref = {}
    for tier in ('t1000', 't200', 't50', 't10'):
        with open('%s/discover/%s/repos.jsonl' % (GHF, tier)) as f:
            for line in f:
                r = json.loads(line)
                ref['github.com/' + r['full_name'].lower()] = (tier, r.get('created_at'), r.get('pushed_at'), r.get('kind'))
    return ref


def scan_origin(path):
    import pyarrow.orc as orc
    t = orc.ORCFile(path).read(columns=['url'])
    n_gh = 0; found = []
    for u in t.column('url').to_pylist():
        k = norm(u)
        if k.startswith('github.com/'):
            n_gh += 1
            if k in REF:
                found.append(k)
    return n_gh, found


def scan_visits(path):
    import pyarrow.orc as orc
    f = orc.ORCFile(path)
    cols = [c for c in ('origin', 'date', 'status', 'snapshot', 'type') if c in f.schema.names]
    t = f.read(columns=cols)
    last = {}
    o = t.column('origin').to_pylist(); d = t.column('date').to_pylist(); s = t.column('status').to_pylist()
    snap = t.column('snapshot').to_pylist() if 'snapshot' in cols else [b'x'] * len(o)
    for i in range(len(o)):
        k = norm(o[i])
        if k in REF and s[i] == 'full' and snap[i]:
            v = d[i].isoformat() if hasattr(d[i], 'isoformat') else str(d[i])
            if v > last.get(k, ''):
                last[k] = v
    return last


def init(ref):
    global REF
    REF = ref


def main():
    t0 = time.time()
    ref = load_ref()
    print('reference repos', len(ref), flush=True)
    with Pool(32, initializer=init, initargs=(ref,)) as pool:
        n_gh = 0; found = set()
        for a, b in pool.imap_unordered(scan_origin, sorted(glob.glob(ORC + '/origin/*.orc'))):
            n_gh += a; found.update(b)
        print('github origins', n_gh, 'found', len(found), 'sec %.0f' % (time.time() - t0), flush=True)
        last = {}
        for part in pool.imap_unordered(scan_visits, sorted(glob.glob(ORC + '/origin_visit_status/*.orc'))):
            for k, v in part.items():
                if v > last.get(k, ''):
                    last[k] = v
    by = collections.defaultdict(lambda: collections.Counter())
    for k, (tier, created, pushed, kind) in ref.items():
        c = by[(tier, kind)]
        c['n'] += 1
        if k in found:
            c['origin'] += 1
        v = last.get(k)
        if v:
            c['visited_full'] += 1
            if pushed and v[:19] >= pushed[:19]:
                c['visit_after_last_push'] += 1
            c['visit_' + v[:7]] += 1
    out = dict(github_origins=n_gh, reference=len(ref), found=len(found), visited_full=len(last),
               by_tier={'%s/%s' % k: dict(v) for k, v in by.items()}, seconds=round(time.time() - t0))
    open(sys.argv[1], 'w').write(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != 'by_tier'}))


if __name__ == '__main__':
    main()
