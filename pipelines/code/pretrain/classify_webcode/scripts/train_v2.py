#!/usr/bin/env python3
"""web_code classifier v2 (code-data session f92a5d38, 2026-11-28). Trained on our own extraction with Flash-Next
labels (round 2, labels2/), evaluated on the round-1 gold set (labels/, never used for training or thresholds).

Model A: fastText, 3 classes (strict = code_related 3 + real code; loose = code_related 2-3 otherwise; no).
Model B: HistGradientBoosting on out-of-fold fastText-A probabilities + page features (code blocks, code-like
characters, quote lines, programming vocabulary density, length, v1 score).
Thresholds are chosen on a validation split (P >= 0.8 with the highest recall, else best F1); test metrics are on the
gold <pre>/<code> stratum (unbiased sample of the pages the pipeline sees) and on all gold pages."""
import json, os, random, re, sys, pickle
import numpy as np

W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
WS = re.compile(r'\s+')
BLK = re.compile(r'```\n(.*?)\n```', re.S)
CODE_LINE = re.compile(r'[{}();=<>\[\]]|^\s*(def|class|import|from|function|var|let|const|return|if|elif|else|for|while|'
                       r'#include|public|private|static|void|int|SELECT|INSERT|CREATE|<\?php|\$ |sudo |pip |npm |git |cd |echo )\b')
VOCAB = set('''function method class variable compile compiler runtime api sdk library package module install
installation configure configuration command terminal shell bash script python java javascript typescript golang rust
ruby php perl kotlin swift scala haskell sql database query server client http https json yaml xml html css docker
kubernetes git github repository commit branch merge build debug debugger error exception stack trace bug fix patch
version release deploy deployment framework plugin extension parameter argument return value type string integer array
list dict object instance interface implementation algorithm thread process memory pointer syntax code source example
tutorial documentation reference linux windows macos npm pip maven gradle cargo cmake makefile regex endpoint request
response token authentication oauth cli gui ide vscode editor test unittest pytest assert lambda async await callback
loop iterate recursion struct enum macro header binary file directory path environment'''.split())


def labels_of(L):
    cr = int(L.get('code_related', 0)); real = L.get('has_real_code') is True
    if cr == 3 and real:
        return 'strict'
    return 'loose' if cr >= 2 else 'no'


def norm(t, n=10000):
    return WS.sub(' ', t).lower()[:n]


def feats(text, score):
    blocks = BLK.findall(text)
    n = max(1, len(text))
    cl = 0; quote = 0
    for b in blocks:
        ls = [l for l in b.split('\n') if l.strip()]
        if ls and not (len(ls) < 2 and len(b) < 40) and sum(bool(CODE_LINE.search(l)) for l in ls) / len(ls) >= 0.5:
            cl += len(b)
    lines = text.split('\n')
    quote = sum(l.startswith('>') for l in lines) / max(1, len(lines))
    prose = BLK.sub(' ', text).lower()
    words = re.findall(r'[a-z][a-z+#]*', prose)
    voc = sum(w in VOCAB for w in words) / max(1, len(words))
    cc = sum(len(b) for b in blocks)
    return [len(text), len(blocks), cc / n, cl / n, float(cl >= 200 and cl / n >= 0.05), quote, voc, len(words),
            float(score or 0.0), float('wrote:' in prose or 'schrieb:' in prose)]


def load(lab_f, in_f, strata=None):
    text = {}
    for l in open(in_f):
        r = json.loads(l); text[r['id']] = r
    out = []
    for l in open(lab_f):
        r = json.loads(l)
        if 'code_related' not in r['label']:
            continue
        x = text[r['id']]
        if strata and x['stratum'] not in strata:
            continue
        out.append(dict(y=labels_of(r['label']), text=x['text'], score=x.get('score'), stratum=x['stratum'], url=x['url'],
                        crawl=x.get('crawl')))
    return out


def ft_train(rows, path):
    import fasttext
    with open(path + '.txt', 'w') as f:
        for r in rows:
            f.write('__label__%s %s\n' % (r['y'], norm(r['text'])))
    m = fasttext.train_supervised(input=path + '.txt', epoch=8, lr=0.3, wordNgrams=2, dim=64, minCount=3, thread=30,
                                  loss='softmax')
    return m


def ft_probs(m, rows):
    out = np.zeros((len(rows), 3))
    idx = {'__label__strict': 0, '__label__loose': 1, '__label__no': 2}
    for i, r in enumerate(rows):
        for p, lab in m.f.predict(norm(r['text']), 3, 0.0, 'strict'):
            if lab in idx:
                out[i, idx[lab]] = p
    return out


def choose(p, y, target_p=0.8):
    best = None
    for t in np.unique(np.round(p, 3)):
        sel = p >= t; tp = (sel & y).sum(); fp = (sel & ~y).sum(); fn = (~sel & y).sum()
        P = tp / max(1, tp + fp); R = tp / max(1, tp + fn); F = 2 * P * R / max(1e-9, P + R)
        key = (P >= target_p, R if P >= target_p else F)
        if best is None or key > best[0]:
            best = (key, float(t), P, R, F)
    return best[1:]


def metrics(p, y, t):
    sel = p >= t; tp = (sel & y).sum(); fp = (sel & ~y).sum(); fn = (~sel & y).sum()
    P = tp / max(1, tp + fp); R = tp / max(1, tp + fn)
    return dict(threshold=round(t, 3), precision=round(float(P), 3), recall=round(float(R), 3),
                f1=round(float(2 * P * R / max(1e-9, P + R)), 3), selected=int(sel.sum()), positives=int(y.sum()), n=len(y))


def main():
    from sklearn.ensemble import HistGradientBoostingClassifier
    rnd = random.Random(7)
    pool = load(W + '/labels2/labels.jsonl', W + '/labels2/input.jsonl')
    rnd.shuffle(pool)
    nv = len(pool) // 10
    valid, train = pool[:nv], pool[nv:]
    gold_all = load(W + '/labels/labels.jsonl', W + '/labels/input.jsonl')
    gold_pre = [r for r in gold_all if r['stratum'] == 'pre']
    os.makedirs(W + '/models/v2', exist_ok=True)
    # out-of-fold fastText probabilities for the GBM
    K = 3; folds = [train[i::K] for i in range(K)]; oof = np.zeros((len(train), 3)); order = []
    for k in range(K):
        tr = [r for j in range(K) if j != k for r in folds[j]]
        m = ft_train(tr, W + '/models/v2/ft_fold%d' % k)
        pk = ft_probs(m, folds[k]); order.append(pk)
    oof = np.vstack(order); train_o = [r for k in range(K) for r in folds[k]]
    ftm = ft_train(train, W + '/models/v2/code_ft_v2'); ftm.save_model(W + '/models/v2/code_ft_v2.bin')
    X = lambda rows, P: np.hstack([P, np.array([feats(r['text'], r['score']) for r in rows])])
    Xtr = X(train_o, oof); Xva = X(valid, ft_probs(ftm, valid))
    res = dict(n_train=len(train), n_valid=len(valid), n_gold=len(gold_all), n_gold_pre=len(gold_pre),
               train_dist={c: sum(r['y'] == c for r in train) for c in ('strict', 'loose', 'no')})
    for target in ('strict', 'loose'):
        ytr = np.array([(r['y'] == 'strict') if target == 'strict' else (r['y'] != 'no') for r in train_o])
        yva = np.array([(r['y'] == 'strict') if target == 'strict' else (r['y'] != 'no') for r in valid])
        gbm = HistGradientBoostingClassifier(max_iter=400, learning_rate=0.06, max_leaf_nodes=31, l2_regularization=1.0,
                                             random_state=0).fit(Xtr, ytr)
        pickle.dump(gbm, open(W + '/models/v2/gbm_%s.pkl' % target, 'wb'))
        # model A alone: p(strict) or p(strict)+p(loose)
        pa_va = Xva[:, 0] if target == 'strict' else Xva[:, 0] + Xva[:, 1]
        pb_va = gbm.predict_proba(Xva)[:, 1]
        tA = choose(pa_va, yva)[0]; tB = choose(pb_va, yva)[0]
        out = {}
        for gname, g in (('gold_pre', gold_pre), ('gold_all', gold_all)):
            Xg = X(g, ft_probs(ftm, g))
            yg = np.array([(r['y'] == 'strict') if target == 'strict' else (r['y'] != 'no') for r in g])
            pa = Xg[:, 0] if target == 'strict' else Xg[:, 0] + Xg[:, 1]
            out[gname] = dict(A_fasttext=metrics(pa, yg, tA), B_gbm=metrics(gbm.predict_proba(Xg)[:, 1], yg, tB),
                              rule=metrics(Xg[:, 7], yg, 0.5))
        out['valid'] = dict(A_fasttext=metrics(pa_va, yva, tA), B_gbm=metrics(pb_va, yva, tB))
        res[target] = out
    json.dump(res, open(W + '/models/v2/results.json', 'w'), indent=1)
    print(json.dumps(res, indent=1), flush=True)


if __name__ == '__main__':
    main()
