#!/usr/bin/env python3
"""web_code gold-set analysis: label distribution per stratum, precision/recall of the heuristic rule and fastText v1
against the Flash-Next labels. Gold positive (strict) = code_related == 3 and has_real_code; (loose) = code_related >= 2."""
import collections, json, sys
W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
rows = [json.loads(l) for l in open(W + '/labels/labels.jsonl')]
ok = [r for r in rows if 'code_related' in r['label']]
out = dict(labelled=len(rows), parsed=len(ok))
for s in ('pre', 'rule', 'nopre', 'opc'):
    rs = [r for r in ok if r['stratum'] == s]
    if not rs:
        continue
    cr = collections.Counter(int(r['label']['code_related']) for r in rs)
    out[s] = dict(n=len(rs), code_related={k: cr.get(k, 0) for k in range(4)},
                  strict=round(sum(int(r['label']['code_related']) == 3 and r['label'].get('has_real_code') is True for r in rs) / len(rs), 3),
                  loose=round(sum(int(r['label']['code_related']) >= 2 for r in rs) / len(rs), 3),
                  page_type=collections.Counter(r['label'].get('page_type') for r in rs).most_common(6))


def pr(sel, gold, rs):
    tp = sum(sel(r) and gold(r) for r in rs); fp = sum(sel(r) and not gold(r) for r in rs); fn = sum(not sel(r) and gold(r) for r in rs)
    return dict(precision=round(tp / max(1, tp + fp), 3), recall=round(tp / max(1, tp + fn), 3), selected=tp + fp)


strict = lambda r: int(r['label']['code_related']) == 3 and r['label'].get('has_real_code') is True
loose = lambda r: int(r['label']['code_related']) >= 2
pre = [r for r in ok if r['stratum'] == 'pre']  # unbiased sample of <pre>/<code> pages
out['on_pre_pages'] = {'rule_strict': pr(lambda r: r['rule'], strict, pre), 'rule_loose': pr(lambda r: r['rule'], loose, pre)}
for th in (0.5, 0.8, 0.95):
    out['on_pre_pages']['ft_%.2f_strict' % th] = pr(lambda r, t=th: (r['score'] or 0) >= t, strict, pre)
print(json.dumps(out, ensure_ascii=False, indent=1))
json.dump(out, open(W + '/labels/analysis.json', 'w'), ensure_ascii=False, indent=1)
