"""Build a new snapshot-fetch tier from resolved registry candidates (code-data session f92a5d38, 2026-11-16).

usage: build_tier.py --cand v2/candidates_star1.jsonl --resolve v2/resolve --ghf GHF --tier c5 --min-stars 5 [--max-stars N]
For candidates with min <= stars <= max (file order = stars desc): 200 -> fetch the name; 301 -> fetch the new name
unless it is already covered; 404 / 451 / errors -> dropped. Covered = in any ghf discover list (t*, c*), or seen earlier
in this tier (case-insensitive). Refuses to write if any candidate in the range is not resolved yet. Writes
GHF/discover/<tier>/repos.jsonl + done.json (the chain starts the tier when done.json exists) and prints counts.
"""
import argparse, collections, glob, hashlib, json, sys, time
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cand', required=True); ap.add_argument('--resolve', required=True); ap.add_argument('--ghf', required=True)
    ap.add_argument('--tier', required=True); ap.add_argument('--min-stars', type=int, required=True)
    ap.add_argument('--max-stars', type=int, default=10 ** 9)
    ap.add_argument('--allow-unresolved', action='store_true', help='keep unresolved candidates under their recorded name')
    ap.add_argument('--part', default=None, help='K/N: keep names whose sha1 (of the final lower-case name) %% N == K')
    a = ap.parse_args()
    d = Path(a.ghf) / 'discover' / a.tier
    if (d / 'repos.jsonl').exists():
        sys.exit('refusing to overwrite %s' % d)
    res = {}
    for f in glob.glob(str(Path(a.resolve) / 'resolve_part*.jsonl')):
        for l in open(f):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            res[r['name']] = r
    covered = set()
    for f in glob.glob(str(Path(a.ghf) / 'discover' / '*' / 'repos.jsonl')):
        for l in open(f):
            covered.add(json.loads(l)['full_name'].lower())
    out, cnt, missing = [], collections.Counter(), 0
    for l in open(a.cand):
        c = json.loads(l)
        s = c.get('stars') or 0
        if s > a.max_stars:
            continue
        if s < a.min_stars:
            break  # file is sorted by stars desc
        r = res.get(c['full_name'])
        if r is None:
            if not a.allow_unresolved:
                missing += 1; continue
            r = dict(status=200, unresolved=True)  # 2026-11-17: low-star tiers do not wait for the resolver
            cnt['unresolved'] += 1
        st = r['status']
        if st == 200:
            name = c['full_name']
        elif st == 301 and r.get('new'):
            name = r['new']
        else:
            cnt['dropped_%s' % st] += 1; continue
        if a.part:
            k_, n_ = (int(x) for x in a.part.split('/'))
            if int(hashlib.sha1(name.lower().encode()).hexdigest(), 16) % n_ != k_:
                continue
        if name.lower() in covered:
            cnt['dup_renamed' if st == 301 else 'dup'] += 1; continue
        covered.add(name.lower())
        cnt['keep_renamed' if st == 301 else 'keep'] += 1
        out.append(dict(full_name=name, old_name=c['full_name'] if st == 301 else None, stars=s, pushed_at=c.get('pushed_at'),
                        created_at=c.get('created_at'), pushes_since=c.get('pushes_since'), in_s3=c.get('in_s3'),
                        default_branch=None, size_kb=None, source='registry_v2_clickhouse_resolved', tier=a.tier))
    if missing:
        sys.exit('%d candidates in the range are not resolved yet; counts so far %s' % (missing, dict(cnt)))
    d.mkdir(parents=True, exist_ok=True)
    (d / 'repos.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in out))
    info = dict(tier=a.tier, part=a.part, min_stars=a.min_stars, max_stars=a.max_stars, repos=len(out), counts=dict(cnt),
                made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), source=a.cand)
    (d / 'done.json').write_text(json.dumps(info))
    print(json.dumps(info))


if __name__ == '__main__':
    main()
