#!/usr/bin/env python3
"""Heuristic code-page rule on pilot pages (no classifier): blocks whose lines mostly look like code."""
import glob, json, re, sys, random, collections
import pyarrow.parquet as pq
D = sys.argv[1]
CODE_LINE = re.compile(r'[{}();=<>\[\]]|^\s*(def|class|import|from|function|var|let|const|return|if|elif|else|for|while|'
                       r'#include|public|private|static|void|int|SELECT|INSERT|CREATE|<\?php|\$ |sudo |pip |npm |git |cd |echo )\b')
BLK = re.compile(r'```\n(.*?)\n```', re.S)
def codelike(b):
    ls = [l for l in b.split('\n') if l.strip()]
    if not ls or (len(ls) < 2 and len(b) < 40):
        return False
    return sum(bool(CODE_LINE.search(l)) for l in ls) / len(ls) >= 0.5
rows = []
for f in sorted(glob.glob(D + '/*.parquet')):
    t = pq.read_table(f, columns=['url', 'prefilter', 'score', 'lang', 'md']).to_pylist()
    for r in t:
        if not r.get('prefilter'):
            continue
        cc = sum(len(b) for b in BLK.findall(r['md']) if codelike(b))
        rows.append((r['url'], r['lang'], r['score'], len(r['md']), cc, r['md']))
keep = [r for r in rows if r[4] >= 200 and r[4] / max(1, r[3]) >= 0.05]
nb = sum(r[3] for r in keep)
dom = collections.Counter(re.sub(r'^https?://([^/]+).*$', r'\1', r[0]).lower() for r in keep)
out = dict(prefilter_pages=len(rows), rule_pages=len(keep), rule_md_bytes=nb, est_tokens=int(nb * 0.25),
           est_tokens_per_crawl=int(nb * 0.25 * 1000), lang=collections.Counter(r[1] for r in keep).most_common(10),
           domains=dom.most_common(30), with_score_ge_08=sum(r[2] >= 0.8 for r in keep))
print(json.dumps(out))
rnd = random.Random(1); rnd.shuffle(keep)
json.dump([dict(url=r[0], lang=r[1], score=round(r[2], 3), code_chars=r[4], md=r[5][:6000]) for r in keep[:40]],
          open(D + '/rule_samples.json', 'w'))
