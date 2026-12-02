#!/usr/bin/env python3
"""web_code labelling round 2 (code-data session f92a5d38, 2026-11-28; Han: "做吧，扩大标注训第二版").
Training pool for classifier v2: pages of our own extraction from three crawls, the round-1 gold pages excluded (they
stay the held-out test set). labels2/input.jsonl: id, stratum (pre = has <pre>/<code>, nopre = sampled page without),
crawl, url, text (first 6000 chars), rule (heuristic code rule), score (fastText v1)."""
import collections, glob, json, os, random, re
import pyarrow.parquet as pq
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
PLAN = {'CC-MAIN-2026-47': 16000, 'CC-MAIN-2024-30': 17000, 'CC-MAIN-2019-30': 17000}
NOPRE = 500
CODE_LINE = re.compile(r'[{}();=<>\[\]]|^\s*(def|class|import|from|function|var|let|const|return|if|elif|else|for|while|'
                       r'#include|public|private|static|void|int|SELECT|INSERT|CREATE|<\?php|\$ |sudo |pip |npm |git |cd |echo )\b')
BLK = re.compile(r'```\n(.*?)\n```', re.S)


def rule(md):
    cc = 0
    for b in BLK.findall(md):
        ls = [l for l in b.split('\n') if l.strip()]
        if ls and not (len(ls) < 2 and len(b) < 40) and sum(bool(CODE_LINE.search(l)) for l in ls) / len(ls) >= 0.5:
            cc += len(b)
    return cc >= 200 and cc / max(1, len(md)) >= 0.05


gold = {json.loads(l)['url'] for l in open(W + '/labels/input.jsonl')}
rnd = random.Random(20261128 + 2)
rows = []
for crawl, n in PLAN.items():
    pre, nopre = [], []
    for f in sorted(glob.glob('%s/extract/%s/*.parquet' % (W, crawl))):
        for r in pq.read_table(f, columns=['url', 'prefilter', 'score', 'md']).to_pylist():
            if r['url'] in gold:
                continue
            (pre if r['prefilter'] else nopre).append(r)
    rnd.shuffle(pre); rnd.shuffle(nopre)
    for stratum, pool, k in (('pre', pre, n), ('nopre', nopre, NOPRE)):
        for r in pool[:k]:
            rows.append(dict(stratum=stratum, crawl=crawl, url=r['url'], score=r['score'], rule=rule(r['md']), text=r['md'][:6000]))
    print(json.dumps(dict(crawl=crawl, pre_pool=len(pre), nopre_pool=len(nopre))), flush=True)
seen, out = set(), []
for r in rows:
    if r['url'] in seen:
        continue
    seen.add(r['url']); r['id'] = len(out); out.append(r)
os.makedirs(W + '/labels2', exist_ok=True)
with open(W + '/labels2/input.jsonl', 'w') as f:
    for r in out:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')
print(json.dumps(dict(n=len(out), by=collections.Counter("%s/%s" % (r["crawl"], r["stratum"]) for r in out))), flush=True)
