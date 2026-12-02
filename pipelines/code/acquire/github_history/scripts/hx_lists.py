"""Input lists for head_export.py (code-data session f92a5d38, 2026-11-17)."""
import glob, hashlib, json, sys
H = '/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115'
G = '/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf'
key = lambda full: hashlib.sha1(full.encode()).hexdigest()[:16]
def ok_records(pattern):
    out = {}
    for f in glob.glob(pattern):
        for l in open(f):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get('ok'):
                out[r['repo']] = r
    return out
# bigh: shallow HEAD clones of repositories > 1 GB
meta = {json.loads(l)['full_name']: json.loads(l) for l in open(H + '/bigdisc/repos.jsonl')}
with open(H + '/hx_bigh.jsonl', 'w') as fo:
    n = 0
    for repo, r in ok_records(H + '/bigshallow/run_*/done.jsonl').items():
        m = meta.get(repo, {}); k = r.get('key') or key(repo)
        fo.write(json.dumps(dict(full_name=repo, tar='%s/bigshallow/bare/%s/%s.tar' % (H, k[:2], k), license=m.get('license'),
                                 stars=m.get('stars'), created_at=m.get('created_at'), pushed_at=m.get('pushed_at'))) + '\n'); n += 1
print('bigh', n)
# bigf: snapshot-fetch skipped_big repositories that ghhist cloned in full
dmeta = {}
for f in glob.glob(G + '/discover/*/repos.jsonl'):
    for l in open(f):
        r = json.loads(l); dmeta[r['full_name']] = r
skipped = set()
for f in glob.glob(G + '/fetch/*/skipped_big.jsonl'):
    for l in open(f):
        try:
            skipped.add(json.loads(l)['repo'])
        except (ValueError, KeyError):
            pass
fetched = set(ok_records(G + '/fetch/*/done.jsonl'))
hist = ok_records(H + '/full/run_*/done.jsonl')
with open(H + '/hx_bigf.jsonl', 'w') as fo:
    n = 0
    for repo in sorted(skipped - fetched):
        r = hist.get(repo)
        if not r:
            continue
        m = dmeta.get(repo, {}); k = r['key']
        fo.write(json.dumps(dict(full_name=repo, tar='%s/full/bare/%s/%s.tar' % (H, k[:2], k), license=m.get('license'),
                                 stars=m.get('stars'), created_at=m.get('created_at'), pushed_at=m.get('pushed_at'))) + '\n'); n += 1
print('bigf', n, 'of skipped', len(skipped - fetched))
