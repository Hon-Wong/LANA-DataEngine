#!/usr/bin/env python3
"""web_code coverage planning (code-data session f92a5d38, 2026-11-29): how concentrated are classifier-v2 pages by
domain, how much of a crawl would a domain-targeted fetch need, and how much do crawls overlap by URL."""
import collections, glob, json, re
import pyarrow.parquet as pq
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
res = json.load(open(W + '/models/v2/results.json'))
TH = res['strict']['gold_pre']['B_gbm']['threshold']
host = lambda u: re.sub(r'^https?://([^/:]+).*$', r'\1', u).lower()
nurl = lambda u: re.sub(r'^https?://(www\.)?', '', u).rstrip('/').lower()
out = {}; sel_urls = {}; sel_hosts = {}
for crawl in ('CC-MAIN-2026-47', 'CC-MAIN-2024-30', 'CC-MAIN-2019-30'):
    p = pq.read_table('%s/models/v2/pred_%s.parquet' % (W, crawl)).to_pylist()
    rep = json.load(open('%s/extract/%s/report.json' % (W, crawl)))
    html_total = rep['totals']['html']
    # pages per host among all HTML pages: <pre>/<code> pages exactly + pages without code tags from the 1 % sample x100
    pages = collections.Counter(host(r['url']) for r in p)
    for f in glob.glob('%s/extract/%s/*.parquet' % (W, crawl)):
        for r in pq.read_table(f, columns=['url', 'prefilter']).to_pylist():
            if not r['prefilter']:
                pages[host(r['url'])] += 100
    sel = [r for r in p if r['p_strict'] >= TH]
    sh = collections.Counter(host(r['url']) for r in sel)
    pre_h = collections.Counter(host(r['url']) for r in p)
    heavy = {h for h, n in pre_h.items() if n >= 3 and sh.get(h, 0) / n >= 0.5}
    top = [h for h, _ in sh.most_common()]
    cov = lambda hs: sum(sh[h] for h in hs) / max(1, len(sel))
    out[crawl] = dict(selected=len(sel), hosts=len(sh), top100_share=round(cov(top[:100]), 3), top1000_share=round(cov(top[:1000]), 3),
                      single_page_hosts=sum(1 for n in sh.values() if n == 1),
                      heavy_hosts=len(heavy), heavy_share_of_selected=round(cov(heavy), 3),
                      heavy_share_of_all_pages=round(sum(pages[h] for h in heavy) / max(1, html_total), 4),
                      top_hosts=sh.most_common(15))
    sel_urls[crawl] = {nurl(r['url']) for r in sel}; sel_hosts[crawl] = set(sh)
cs = list(sel_urls)
out['url_overlap'] = {'%s & %s' % (a[8:], b[8:]): len(sel_urls[a] & sel_urls[b]) for i, a in enumerate(cs) for b in cs[i + 1:]}
out['host_overlap'] = {'%s & %s' % (a[8:], b[8:]): round(len(sel_hosts[a] & sel_hosts[b]) / max(1, len(sel_hosts[a])), 3) for i, a in enumerate(cs) for b in cs[i + 1:]}
json.dump(out, open(W + '/models/v2/domain_analysis.json', 'w'), indent=1)
print(json.dumps(out, indent=1))
