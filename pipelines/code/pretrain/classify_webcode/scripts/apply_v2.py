#!/usr/bin/env python3
"""Apply web_code classifier v2 (fastText + GBM, strict and loose) to every <pre>/<code> page of the pilot crawls:
selected pages, bytes and token estimate per crawl (x1000 for a whole crawl from 100 WARC), plus review samples
(random selected pages per crawl and pages just below the threshold). Code-data session f92a5d38, 2026-11-28."""
import glob, importlib.util, json, pickle, random, sys
import numpy as np
import pyarrow.parquet as pq
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
spec = importlib.util.spec_from_file_location('tv', W + '/code/train_v2.py'); tv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tv)
import fasttext
res = json.load(open(W + '/models/v2/results.json'))
TH = {t: res[t]['gold_pre']['B_gbm']['threshold'] for t in ('strict', 'loose')}
ft = fasttext.load_model(W + '/models/v2/code_ft_v2.bin')
gbm = {t: pickle.load(open(W + '/models/v2/gbm_%s.pkl' % t, 'rb')) for t in ('strict', 'loose')}
rnd = random.Random(11)
out = dict(thresholds=TH, crawls={}); samples = []
for crawl in ('CC-MAIN-2026-47', 'CC-MAIN-2024-30', 'CC-MAIN-2019-30'):
    rows = []
    for f in sorted(glob.glob('%s/extract/%s/*.parquet' % (W, crawl))):
        for r in pq.read_table(f, columns=['url', 'prefilter', 'score', 'lang', 'md']).to_pylist():
            if r['prefilter']:
                rows.append(dict(url=r['url'], score=r['score'], lang=r['lang'], text=r['md']))
    P = tv.ft_probs(ft, rows)
    X = np.hstack([P, np.array([tv.feats(r['text'], r['score']) for r in rows])])
    c = dict(pre_pages=len(rows))
    import pyarrow as pa
    preds = {}
    for t in ('strict', 'loose'):
        p = gbm[t].predict_proba(X)[:, 1]; sel = p >= TH[t]; preds[t] = p
        nb = sum(len(rows[i]['text']) for i in np.nonzero(sel)[0])
        c[t] = dict(pages=int(sel.sum()), md_bytes=int(nb), est_tokens_per_crawl_B=round(nb * 0.25 * 1000 / 1e9, 1))
        if t == 'strict':
            idx = list(np.nonzero(sel)[0]); rnd.shuffle(idx)
            for i in idx[:20]:
                samples.append(dict(kind='selected', crawl=crawl, p=round(float(p[i]), 3), url=rows[i]['url'], lang=rows[i]['lang'], md=rows[i]['text'][:6000]))
            near = [i for i in np.nonzero((p < TH[t]) & (p >= TH[t] * 0.5))[0]]; rnd.shuffle(near)
            for i in near[:6]:
                samples.append(dict(kind='just_below', crawl=crawl, p=round(float(p[i]), 3), url=rows[i]['url'], lang=rows[i]['lang'], md=rows[i]['text'][:6000]))
    pq.write_table(pa.table(dict(url=[r['url'] for r in rows], lang=[r['lang'] for r in rows],
                                 bytes=[len(r['text']) for r in rows], p_strict=preds['strict'], p_loose=preds['loose'])),
                   '%s/models/v2/pred_%s.parquet' % (W, crawl), compression='zstd')
    out['crawls'][crawl] = c
    print(json.dumps({crawl: c}), flush=True)
json.dump(out, open(W + '/models/v2/apply.json', 'w'), indent=1)
json.dump(samples, open(W + '/models/v2/review_samples.json', 'w'), ensure_ascii=False)
