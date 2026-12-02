#!/usr/bin/env python3
"""web_code host list v1 for the host-targeted Common Crawl fetch (code-data session f92a5d38, 2026-11-29; Han "做呗").
Hosts: code-heavy hosts of the three pilot crawls (>= 3 <pre>/<code> pages, >= 50 % selected by classifier v2), plus
SURT-prefix families that are code sites as a whole. Repository hosts (github.com, gitlab.com, ...) are excluded: their
code comes from the repository downloads. Output: hosts_v1.json {surt_prefixes: [...], hosts: {...}}."""
import collections, json, re
import pyarrow.parquet as pq
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
TH = json.load(open(W + '/models/v2/results.json'))['strict']['gold_pre']['B_gbm']['threshold']
EXCLUDE = {'github.com', 'gist.github.com', 'gitlab.com', 'bitbucket.org', 'raw.githubusercontent.com', 'sourceforge.net'}
FAMILIES = ['io,readthedocs,', 'org,readthedocs,', 'com,stackexchange,', 'com,stackoverflow)', 'com,stackoverflow,',
            'com,superuser)', 'com,serverfault)', 'com,askubuntu)', 'net,mathoverflow)', 'org,python,docs)',
            'org,mozilla,developer)', 'com,microsoft,learn)', 'com,microsoft,docs)', 'com,google,cloud', 'com,google,developers)',
            'com,amazon,aws,docs)', 'com,oracle,docs)', 'org,apache,', 'org,rust-lang,doc)', 'rs,docs)', 'dev,go,pkg)',
            'org,cran,', 'org,r-project,cran)', 'org,kernel,', 'org,gnu,lists)', 'org,freebsd,', 'org,debian,lists)']
host = lambda u: re.sub(r'^https?://([^/:]+).*$', r'\1', u).lower()


def surt_host(h):
    parts = h.split('.')
    if parts and parts[0] == 'www':
        parts = parts[1:]
    return ','.join(reversed(parts)) + ')'


pre = collections.Counter(); sel = collections.Counter()
for crawl in ('CC-MAIN-2026-47', 'CC-MAIN-2024-30', 'CC-MAIN-2019-30'):
    for r in pq.read_table('%s/models/v2/pred_%s.parquet' % (W, crawl), columns=['url', 'p_strict']).to_pylist():
        h = host(r['url']); pre[h] += 1; sel[h] += r['p_strict'] >= TH
heavy = {h: dict(pre=pre[h], sel=sel[h]) for h in pre if pre[h] >= 3 and sel[h] / pre[h] >= 0.5 and h not in EXCLUDE}
prefixes = sorted(set(FAMILIES) | {surt_host(h) for h in heavy})
# drop prefixes covered by a shorter family prefix
fam = [p for p in FAMILIES if p.endswith(',')]
prefixes = [p for p in prefixes if not any(p != f and p.startswith(f) for f in fam)]
json.dump(dict(surt_prefixes=prefixes, heavy_hosts=heavy, families=FAMILIES, threshold=TH),
          open(W + '/models/v2/hosts_v1.json', 'w'), indent=1)
print(json.dumps(dict(heavy_hosts=len(heavy), prefixes=len(prefixes), sample=prefixes[:8])))
