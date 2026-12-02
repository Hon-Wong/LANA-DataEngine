#!/usr/bin/env python3
"""Yield per crawl from the gold labels: strict code pages among the unbiased <pre>/<code> stratum, using each page's
full extracted length from the pilot parquet (labels only saw the first 6000 chars)."""
import glob, json
import pyarrow.parquet as pq
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
D = W + '/extract/CC-MAIN-2026-47'
lab = {}
for l in open(W + '/labels/labels.jsonl'):
    r = json.loads(l)
    if r['stratum'] == 'pre':
        L = r['label']; lab[r['url']] = (int(L['code_related']) == 3 and L.get('has_real_code') is True, int(L['code_related']) >= 2)
chars = {}
for f in sorted(glob.glob(D + '/*.parquet')):
    for r in pq.read_table(f, columns=['url', 'prefilter', 'chars']).to_pylist():
        if r['prefilter'] and r['url'] in lab:
            chars[r['url']] = r['chars']
tot = json.load(open(D + '/report.json'))['totals']
n = len(chars)
for name, k in (('strict', 0), ('loose', 1)):
    sel = [chars[u] for u in chars if lab[u][k]]
    frac = len(sel) / n; mean = sum(sel) / max(1, len(sel))
    pages_100 = frac * tot['prefilter']
    tok_crawl = pages_100 * mean * 0.25 * 1000
    print(json.dumps(dict(gold=name, frac=round(frac, 3), mean_chars=int(mean), pages_per_100warc=int(pages_100),
                          est_tokens_per_crawl_B=round(tok_crawl / 1e9, 1))))
