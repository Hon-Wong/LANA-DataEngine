"""Latency of GraphQL repository batches by field set and batch size (code-data session f92a5d38, 2026-11-22)."""
import json, os, sys, time, urllib.request
TOK = open(os.path.expanduser('~/.config/claude_gh/token')).read().strip()
F = {'full': 'nameWithOwner isFork isArchived isEmpty diskUsage stargazerCount createdAt pushedAt defaultBranchRef { name } primaryLanguage { name } parent { nameWithOwner }',
     'min': 'nameWithOwner isFork isEmpty diskUsage defaultBranchRef { name }'}
names = []
with open(sys.argv[1]) as f:
    f.seek(int(sys.argv[2]))
    f.readline()
    for _ in range(1200):
        l = f.readline(); i = l.index('"full_name": "') + 14; names.append(l[i:l.index('"', i)])
k = 0
for fs in ('min', 'full'):
    for bs in (100, 50, 25):
        ts = []
        for rep in range(3):
            b = names[k:k + bs]; k += bs
            parts = ['r%d: repository(owner: %s, name: %s) { %s }' % (i, json.dumps(n.split('/')[0]), json.dumps(n.split('/', 1)[1]), F[fs]) for i, n in enumerate(b)]
            req = urllib.request.Request('https://api.github.com/graphql', data=json.dumps({'query': '{ rateLimit { cost remaining } ' + ' '.join(parts) + ' }'}).encode(),
                                         headers={'Authorization': 'bearer ' + TOK, 'User-Agent': 'code-data-timing'})
            t = time.time()
            try:
                with urllib.request.urlopen(req, timeout=90) as r:
                    d = json.loads(r.read()); ok = (d.get('data') or {}).get('rateLimit')
            except Exception as e:
                ok = repr(e)[:40]
            ts.append((round(time.time() - t, 1), ok))
        print(fs, bs, ts, flush=True)
