"""Phase A pilot (code-data session f92a5d38, 2026-11-20): fork share / size / gone rate of zero-star active repos.
GraphQL, 100 repository aliases per query (cost 1 point), W-Hhan token from ~/.config/claude_gh/token (never printed).
usage: gql_pilot.py LIST [LIST ...] --n N   (random N lines per list via reservoir on byte offsets)"""
import json, os, random, sys, urllib.request, collections

def sample(path, n, seed=7):
    sz = os.path.getsize(path); rnd = random.Random(seed); out = []
    with open(path, 'rb') as f:
        for _ in range(n):
            f.seek(rnd.randrange(sz)); f.readline(); l = f.readline()
            if l:
                out.append(json.loads(l))
    return out

def query(names, tok):
    parts = []
    for i, n in enumerate(names):
        o, r = n.split('/', 1)
        parts.append('r%d: repository(owner: %s, name: %s) { nameWithOwner isFork isArchived diskUsage stargazerCount '
                     'defaultBranchRef { name } primaryLanguage { name } parent { nameWithOwner } }' % (i, json.dumps(o), json.dumps(r)))
    q = '{ rateLimit { cost remaining resetAt } ' + ' '.join(parts) + ' }'
    req = urllib.request.Request('https://api.github.com/graphql', data=json.dumps({'query': q}).encode(),
                                 headers={'Authorization': 'bearer ' + tok, 'User-Agent': 'code-data-pilot'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())

def main():
    args = sys.argv[1:]; n = int(args[args.index('--n') + 1]); lists = [a for a in args if a.endswith('.jsonl')]
    tok = open(os.path.expanduser('~/.config/claude_gh/token')).read().strip()
    for L in lists:
        rows = sample(L, n); res = []
        for k in range(0, len(rows), 100):
            names = [r['full_name'] for r in rows[k:k + 100]]
            d = query(names, tok); data = d.get('data') or {}
            for i, nm in enumerate(names):
                res.append((rows[k + i], data.get('r%d' % i)))
            rl = data.get('rateLimit')
        c = collections.Counter(); sizes = []; parents = collections.Counter(); fsizes = []; langs = collections.Counter()
        for row, g in res:
            if g is None:
                c['gone_or_private'] += 1; continue
            c['fork' if g['isFork'] else 'source'] += 1
            if g['isFork']:
                fsizes.append(g['diskUsage'] or 0); parents[(g['parent'] or {}).get('nameWithOwner')] += 1
            else:
                sizes.append(g['diskUsage'] or 0); langs[(g['primaryLanguage'] or {}).get('name')] += 1
            if g['stargazerCount']:
                c['now_starred'] += 1
            if (g['defaultBranchRef'] or {}).get('name') not in ('main', None):
                c['branch_not_main'] += 1
            if g['defaultBranchRef'] is None:
                c['empty_repo'] += 1
        q = lambda v, p: sorted(v)[int(p * (len(v) - 1))] if v else None
        print(json.dumps(dict(list=os.path.basename(L), n=len(res), counts=dict(c), rate=rl,
                              source_kb=dict(p50=q(sizes, .5), p90=q(sizes, .9), p99=q(sizes, .99), sum_mb=sum(sizes) // 1024),
                              fork_kb=dict(p50=q(fsizes, .5), p90=q(fsizes, .9), sum_mb=sum(fsizes) // 1024),
                              top_parents=parents.most_common(5), top_langs=langs.most_common(8))))

main()
