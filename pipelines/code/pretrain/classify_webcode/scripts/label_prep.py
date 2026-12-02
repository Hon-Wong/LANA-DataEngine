#!/usr/bin/env python3
"""web_code gold set (code-data session f92a5d38, 2026-11-28; Han: Flash-Next labelling "你做就做呗").
Stratified sample of pilot pages (our extraction) -> labels/input.jsonl with id, stratum, url, text (first 6000 chars).
Strata: pre = random pages with <pre>/<code> (1200); rule = pages the heuristic code rule keeps (800);
nopre = random pages without code tags (600); opc = opc_fineweb pages re-extracted by us (400)."""
import glob, json, random, re, sys
import pyarrow.parquet as pq
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
D = W + '/extract/CC-MAIN-2026-47'
sys.path.insert(0, W + '/code')
CODE_LINE = re.compile(r'[{}();=<>\[\]]|^\s*(def|class|import|from|function|var|let|const|return|if|elif|else|for|while|'
                       r'#include|public|private|static|void|int|SELECT|INSERT|CREATE|<\?php|\$ |sudo |pip |npm |git |cd |echo )\b')
BLK = re.compile(r'```\n(.*?)\n```', re.S)


def codelike(b):
    ls = [l for l in b.split('\n') if l.strip()]
    if not ls or (len(ls) < 2 and len(b) < 40):
        return False
    return sum(bool(CODE_LINE.search(l)) for l in ls) / len(ls) >= 0.5


def rule(md):
    cc = sum(len(b) for b in BLK.findall(md) if codelike(b))
    return cc >= 200 and cc / max(1, len(md)) >= 0.05


rnd = random.Random(20261128)
pre, nopre, rul = [], [], []
for f in sorted(glob.glob(D + '/*.parquet')):
    for r in pq.read_table(f, columns=['url', 'prefilter', 'score', 'md']).to_pylist():
        x = dict(url=r['url'], score=r['score'], text=r['md'][:6000], rule=rule(r['md']))
        (pre if r['prefilter'] else nopre).append(x)
        if r['prefilter'] and x['rule']:
            rul.append(x)
rows = []
for name, pool, n in (('pre', pre, 1200), ('rule', rul, 800), ('nopre', nopre, 600)):
    rnd.shuffle(pool)
    rows += [dict(stratum=name, **x) for x in pool[:n]]
# opc stratum: re-extract the refetched opc records with the same extractor
import importlib.util
from warcio.archiveiterator import ArchiveIterator
spec = importlib.util.spec_from_file_location('wp', W + '/code/webcode_pilot.py'); wp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wp)
idx = {}
for l in open(W + '/refetch/index.jsonl'):
    r = json.loads(l)
    if r.get('ok'):
        idx[r['pos']] = r['url']
ops = []
with open(W + '/refetch/records.warc.gz', 'rb') as fh:
    it = ArchiveIterator(fh)
    for rec in it:
        if rec.rec_type != 'response':
            continue
        raw = rec.content_stream().read(); pos = it.get_record_offset()
        if pos not in idx:
            continue
        try:
            md, nb, cc = wp.html_to_md(raw, None)
        except Exception:
            continue
        if len(md) >= 200:
            ops.append(dict(url=idx[pos], score=None, text=md[:6000], rule=rule(md)))
rnd.shuffle(ops)
rows += [dict(stratum='opc', **x) for x in ops[:400]]
seen, out = set(), []
for r in rows:
    if r['url'] in seen:
        continue
    seen.add(r['url']); r['id'] = len(out); out.append(r)
import os
os.makedirs(W + '/labels', exist_ok=True)
with open(W + '/labels/input.jsonl', 'w') as f:
    for r in out:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')
import collections
print(json.dumps(dict(n=len(out), strata=collections.Counter(r['stratum'] for r in out))))
