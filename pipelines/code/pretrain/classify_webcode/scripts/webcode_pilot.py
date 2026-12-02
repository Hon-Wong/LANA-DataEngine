#!/usr/bin/env python3
"""web_code pilot (code-data session f92a5d38, 2026-11-27; Han: "先做1-3步").

Goal: measure how much organic code-related web text Common Crawl yields when pages are taken from the original HTML
with code blocks preserved, and how good it looks. Nothing here is a training deliverable.

Subcommands
  sample   fastText training data: positives = opc_fineweb (FineWeb code pages) + code_se_qa (Stack Exchange
           programming Q&A); negatives = Nemotron-CC-v2 High/Medium-Quality (organic web).
  train    fastText classifier __label__code vs __label__other; held-out precision/recall.
  extract  WARC files -> pages with <pre>/<code> (prefilter) extracted to markdown with code fences, language id,
           classifier score; 1 % of pages without code tags are also extracted (prefilter recall estimate).
  opcurls  sorted uint64 hashes of every opc_fineweb URL (novelty of the pilot pages).
  report   yield at score thresholds, languages, domains, URL overlap with opc, samples -> report.json + report.html.
Writes only under --work. No node /tmp.
"""
import argparse, glob, gzip, hashlib, html as htmlmod, io, json, os, random, re, socket, sys, time
import multiprocessing as mp

WORK = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
OPC = '/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix20261031_code8k/code_opc_fineweb'
SEQA = '/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix20261031_code8k/code_se_qa'
NEMO = '/leonardo_work/EUHPC_E07_125/han/data/nemotron/Nemotron-CC-v2'
TOK_PER_BYTE = 0.25  # rough estimate for reporting only

# ----------------------------------------------------------------------------------------------------------- extract
PREFILTER = re.compile(rb'<(?:pre|code)[\s>]', re.I)
DROP_TAGS = ('script', 'style', 'noscript', 'nav', 'footer', 'aside', 'form', 'iframe', 'svg', 'button', 'select',
             'option', 'template', 'canvas', 'object', 'embed', 'input', 'textarea', 'label', 'menu', 'dialog')
BLOCK = {'p', 'div', 'section', 'article', 'main', 'li', 'ul', 'ol', 'table', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
         'blockquote', 'dl', 'dt', 'dd', 'figure', 'figcaption', 'hr', 'thead', 'tbody', 'tfoot', 'caption', 'details',
         'summary', 'address', 'header'}
PRUNE = {'div', 'ul', 'ol', 'table', 'section', 'header', 'p', 'td', 'dl', 'span'}
BOILER = re.compile(r'(^|[-_ ])(nav|navbar|navigation|menu|footer|sidebar|side-bar|breadcrumbs?|cookie|banner|share|'
                    r'social|advert|ads|promo|subscribe|newsletter|related|signup|login|pagination)([-_ ]|$)', re.I)
MARK = '\ue000CODE%d\ue001'  # private-use chars (XML-valid) as code placeholders
MARK_RE = re.compile('\ue000CODE(\\d+)\ue001')
WS = re.compile(r'[ \t\r\f\v ]+')


def html_to_md(raw, charset=None):
    """HTML bytes -> (markdown text, n_code_blocks, code_chars). Code blocks (<pre>, multi-line <code>) keep their
    whitespace inside ``` fences; inline <code> becomes `x`; link-dense and boilerplate-named blocks are dropped."""
    from lxml import etree, html as LH
    doc = None
    if charset:
        try:
            doc = LH.document_fromstring(raw.decode(charset, 'replace'))
        except Exception:
            doc = None
    if doc is None:
        doc = LH.document_fromstring(raw)
    title = (doc.findtext('.//title') or '').strip()
    body = doc.find('body')
    if body is None:
        body = doc
    etree.strip_elements(body, etree.Comment, *DROP_TAGS, with_tail=False)
    codes = []

    def code_text(el):
        for br in el.iter('br'):
            br.tail = '\n' + (br.tail or '')
        return ''.join(el.itertext())

    def replace(el, text):
        new = etree.Element('p' if text.startswith('\ue000') else 'span')
        new.text = text
        new.tail = el.tail
        el.getparent().replace(el, new)

    for pre in list(body.iter('pre')):
        if pre.getparent() is None or any(a.tag == 'pre' for a in pre.iterancestors()):
            continue
        t = code_text(pre).strip('\n')
        if t.strip():
            codes.append(t); replace(pre, MARK % (len(codes) - 1))
    for c in list(body.iter('code')):
        if c.getparent() is None:
            continue
        t = code_text(c)
        if '\n' in t.strip() and len(t) > 80:
            codes.append(t.strip('\n')); replace(c, MARK % (len(codes) - 1))
        elif t.strip():
            replace(c, '`' + WS.sub(' ', t.strip()) + '`')
    # bottom-up text and link lengths; prune link-dense / boilerplate blocks that hold no code
    stats = {}
    for el in reversed(list(body.iter())):
        if not isinstance(el.tag, str):
            continue
        n = len(el.text or '')
        lk = n if el.tag == 'a' else 0
        hc = bool(el.text and '\ue000CODE' in el.text)
        for ch in el:
            if not isinstance(ch.tag, str):
                continue
            cn, cl, chc = stats.get(ch, (0, 0, False))
            n += cn + len(ch.tail or ''); lk += cl if el.tag != 'a' else 0; hc = hc or chc
            if el.tag == 'a':
                lk = n
        stats[el] = (n, lk, hc)
    drop = []
    for el, (n, lk, hc) in stats.items():
        if hc or el.tag not in PRUNE or el is body:
            continue
        cls = (el.get('class') or '') + ' ' + (el.get('id') or '')
        if (n and lk / n > 0.5 and n < 3000) or (cls.strip() and BOILER.search(cls) and n < 5000):
            drop.append(el)
    for el in drop:
        p = el.getparent()
        if p is not None:
            if el.tail:
                prev = el.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or '') + el.tail
                else:
                    p.text = (p.text or '') + el.tail
            p.remove(el)
    out = []
    for ev, el in etree.iterwalk(body, events=('start', 'end')):
        tag = el.tag if isinstance(el.tag, str) else ''
        if ev == 'start':
            if tag in BLOCK or tag == 'br':
                out.append('\n')
            if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
                out.append('#' * int(tag[1]) + ' ')
            elif tag == 'li':
                out.append('- ')
            elif tag in ('td', 'th'):
                out.append(' ')
            if el.text:
                out.append(el.text if '\ue000CODE' in el.text else WS.sub(' ', el.text))
        else:
            if tag in BLOCK:
                out.append('\n')
            if el.tail and el is not body:
                out.append(WS.sub(' ', el.tail))
    lines, blank = [], 0
    for ln in ''.join(out).split('\n'):
        ln = ln.strip()
        if not ln:
            blank += 1
            if blank == 1 and lines:
                lines.append('')
            continue
        blank = 0
        lines.append(ln)
    text = '\n'.join(lines).strip()
    if title and not text.startswith('#') and title.lower() not in text[:300].lower():
        text = '# ' + WS.sub(' ', title) + '\n\n' + text

    def fence(m):
        k = int(m.group(1))
        if k >= len(codes):  # the page itself contained a marker-like string
            return ''
        c = codes[k]
        c = '\n'.join(l.rstrip() for l in c.split('\n'))
        return '\n```\n' + c + '\n```\n'
    text = MARK_RE.sub(fence, text)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    return text, len(codes), sum(len(c) for c in codes)


def ft_predict(m, text, k=1):
    """fasttext-wheel's predict() calls np.array(copy=False), which numpy 2 rejects; use the C++ binding directly."""
    pairs = m.f.predict(text, k, 0.0, 'strict')
    return [lab for _, lab in pairs], [float(p) for p, _ in pairs]


def norm(text, n=10000):
    return WS.sub(' ', text.replace('\n', ' ')).lower()[:n]


def prose(text):
    return re.sub(r'```.*?```', ' ', text, flags=re.S)


# ------------------------------------------------------------------------------------------------------------ sample
def read_texts(pattern, col, n, seed):
    import pyarrow.parquet as pq
    files = sorted(glob.glob(pattern))
    rnd = random.Random(seed); rnd.shuffle(files)
    out = []
    for f in files:
        pf = pq.ParquetFile(f)
        g = rnd.randrange(pf.num_row_groups)
        t = pf.read_row_group(g, columns=[col])[col].to_pylist()
        rnd.shuffle(t)
        out += [x for x in t[:max(1, n // 25)] if x and len(x) > 200]
        if len(out) >= n:
            break
    return out[:n]


def cmd_sample(a):
    os.makedirs(a.work + '/models', exist_ok=True)
    pos = read_texts(OPC + '/*.parquet', 'text', a.n_opc, 1) + read_texts(SEQA + '/*.parquet', 'text', a.n_se, 2)
    neg = read_texts(NEMO + '/High-Quality/*.parquet', 'text', a.n_neg // 2, 3) + \
        read_texts(NEMO + '/Medium-Quality/*.parquet', 'text', a.n_neg // 2, 4)
    rows = [('__label__code', t) for t in pos] + [('__label__other', t) for t in neg]
    random.Random(5).shuffle(rows)
    nv = len(rows) // 20
    for name, part in (('valid', rows[:nv]), ('train', rows[nv:])):
        with open('%s/models/ft_%s.txt' % (a.work, name), 'w') as f:
            for lab, t in part:
                f.write(lab + ' ' + norm(t) + '\n')
    print(json.dumps(dict(event='sample', pos=len(pos), neg=len(neg), valid=nv)), flush=True)


def cmd_train(a):
    import fasttext
    mp_ = a.work + '/models/code_ft.bin'
    if os.path.exists(mp_):  # trained already (validation used to crash on numpy 2)
        m = fasttext.load_model(mp_)
    else:
        m = fasttext.train_supervised(input=a.work + '/models/ft_train.txt', epoch=4, lr=0.5, wordNgrams=2, dim=64,
                                      minCount=5, thread=a.procs, loss='softmax')
        m.save_model(mp_)
    tp = fp = fn = tn = 0
    for l in open(a.work + '/models/ft_valid.txt'):
        lab, txt = l.split(' ', 1)
        p = ft_predict(m, txt.strip())[0][0]
        tp += p == '__label__code' and lab == '__label__code'; fp += p == '__label__code' and lab != '__label__code'
        fn += p != '__label__code' and lab == '__label__code'; tn += p != '__label__code' and lab != '__label__code'
    r = dict(event='train', precision=round(tp / max(1, tp + fp), 4), recall=round(tp / max(1, tp + fn), 4),
             tp=tp, fp=fp, fn=fn, tn=tn)
    json.dump(r, open(a.work + '/models/code_ft_valid.json', 'w'))
    print(json.dumps(r), flush=True)


# ----------------------------------------------------------------------------------------------------------- extract
_M = {}


def models(work):
    if not _M:
        import fasttext
        fasttext.FastText.eprint = lambda *x: None
        _M['code'] = fasttext.load_model(work + '/models/code_ft.bin')
        _M['lid'] = fasttext.load_model(work + '/models/lid.176.ftz')
    return _M


def score(work, text):
    m = models(work)
    labs, probs = ft_predict(m['code'], norm(text), k=2)
    sc = dict(zip(labs, probs)).get('__label__code', 0.0)
    p = norm(prose(text), 2000)
    ll, lp = ft_predict(m['lid'], p if p.strip() else norm(text, 2000))
    if not ll:  # 2026-11-28: fastText returns no label for some inputs (crashed the 2024-30 extraction)
        return float(sc), 'und', 0.0
    return float(sc), ll[0].replace('__label__', ''), float(lp[0])


def one_warc(args):
    path, out_dir, work, nopre_rate = args
    import pyarrow as pa, pyarrow.parquet as pq
    from warcio.archiveiterator import ArchiveIterator
    base = os.path.basename(path).replace('.warc.gz', '')
    dst = os.path.join(out_dir, base + '.parquet')
    if os.path.exists(dst):
        return None
    t0 = time.time()
    st = dict(warc=base, responses=0, html=0, prefilter=0, extracted=0, errors=0, nopre_sampled=0)
    rows = []
    rnd = random.Random(base)
    with open(path, 'rb') as fh:
        it = ArchiveIterator(fh)
        for rec in it:
            if rec.rec_type != 'response':
                continue
            st['responses'] += 1
            ct = (rec.http_headers.get_header('Content-Type') or '') if rec.http_headers else ''
            if 'html' not in ct.lower():
                continue
            st['html'] += 1
            raw = rec.content_stream().read()
            has = bool(PREFILTER.search(raw))
            st['prefilter'] += has
            if not has:
                if rnd.random() >= nopre_rate:
                    continue
                st['nopre_sampled'] += 1
            url = rec.rec_headers.get_header('WARC-Target-URI')
            m = re.search(r'charset=([\w-]+)', ct, re.I)
            try:
                md, nb, cc = html_to_md(raw, m.group(1) if m else None)
                if len(md) < 200:
                    continue
                sc, lang, lp = score(work, md)
            except Exception:  # one bad page must not stop the WARC (or the pool)
                st['errors'] += 1
                continue
            st['extracted'] += 1
            rows.append(dict(url=url, warc=base, offset=it.get_record_offset(), prefilter=has, score=sc, lang=lang,
                             lang_prob=lp, n_code=nb, code_chars=cc, chars=len(md), html_bytes=len(raw), md=md))
    tmp = dst + '.tmp.%d' % os.getpid()
    pq.write_table(pa.Table.from_pylist(rows) if rows else pa.table({'url': pa.array([], pa.string())}), tmp,
                   compression='zstd')
    os.replace(tmp, dst)
    st['sec'] = round(time.time() - t0, 1)
    with open(dst.replace('.parquet', '.stats.json'), 'w') as f:
        json.dump(st, f)
    return st


def cmd_extract(a):
    out_dir = os.path.join(a.work, 'extract', a.tag)
    os.makedirs(out_dir, exist_ok=True)
    files = sorted(glob.glob(a.warcs))
    args = [(f, out_dir, a.work, a.nopre_rate) for f in files]
    n = 0
    with mp.get_context('fork').Pool(a.procs, maxtasksperchild=4) as p:
        for st in p.imap_unordered(one_warc, args):
            if st:
                n += 1
                print(json.dumps(st), flush=True)
    print(json.dumps(dict(event='extract_end', files=len(files), done=n)), flush=True)


# ----------------------------------------------------------------------------------------------------------- report
def h64(s):
    return int.from_bytes(hashlib.blake2b(s.encode('utf-8', 'replace'), digest_size=8).digest(), 'little')


def _opc_part(f):
    import numpy as np, pyarrow.parquet as pq
    return np.array([h64(u) for u in pq.read_table(f, columns=['doc_id'])['doc_id'].to_pylist() if u], dtype=np.uint64)


def cmd_opcurls(a):
    import numpy as np
    files = sorted(glob.glob(OPC + '/*.parquet'))
    with mp.get_context('fork').Pool(a.procs) as p:
        arr = np.unique(np.concatenate(p.map(_opc_part, files)))
    np.save(a.work + '/models/opc_url_h64.npy', arr)
    print(json.dumps(dict(event='opcurls', urls=int(len(arr)))), flush=True)


def cmd_report(a):
    import numpy as np, pyarrow.parquet as pq, collections
    d = os.path.join(a.work, 'extract', a.tag)
    sts = [json.load(open(f)) for f in sorted(glob.glob(d + '/*.stats.json'))]
    tot = {k: sum(s[k] for s in sts) for k in ('responses', 'html', 'prefilter', 'extracted', 'errors', 'nopre_sampled')}
    cols = ['url', 'prefilter', 'score', 'lang', 'n_code', 'code_chars', 'chars']
    t = pq.read_table(sorted(glob.glob(d + '/*.parquet')), columns=cols) if sts else None
    opc = np.load(a.work + '/models/opc_url_h64.npy') if os.path.exists(a.work + '/models/opc_url_h64.npy') else None
    sc = np.array(t['score'].to_pylist()); pf = np.array(t['prefilter'].to_pylist()); ch = np.array(t['chars'].to_pylist())
    ncode = np.array(t['n_code'].to_pylist()); urls = t['url'].to_pylist(); langs = t['lang'].to_pylist()
    rep = dict(tag=a.tag, warcs=len(sts), totals=tot, thresholds=[])
    for th in (0.5, 0.7, 0.8, 0.9, 0.95):
        k = pf & (sc >= th)
        kc = k & (ncode > 0)
        row = dict(threshold=th, pages=int(k.sum()), pages_with_code_block=int(kc.sum()), md_bytes=int(ch[k].sum()),
                   est_tokens=int(ch[k].sum() * TOK_PER_BYTE),
                   est_tokens_per_crawl=int(ch[k].sum() * TOK_PER_BYTE * 100000 / max(1, len(sts))))
        if opc is not None and k.sum():
            hs = np.array([h64(urls[i]) for i in np.nonzero(k)[0]], dtype=np.uint64)
            pos = np.searchsorted(opc, hs); pos[pos >= len(opc)] = 0
            row['url_in_opc'] = round(float((opc[pos] == hs).mean()), 4)
        kn = (~pf) & (sc >= th)
        row['nopre_sample_positive_rate'] = round(float(kn.sum() / max(1, (~pf).sum())), 4)
        rep['thresholds'].append(row)
    k = pf & (sc >= 0.8)
    rep['lang_top'] = collections.Counter(langs[i] for i in np.nonzero(k)[0]).most_common(15)
    dom = collections.Counter(re.sub(r'^https?://([^/]+).*$', r'\1', urls[i]).lower() for i in np.nonzero(k)[0])
    rep['domains_top'] = dom.most_common(40)
    rep['score_hist'] = np.histogram(sc[pf], bins=10, range=(0, 1))[0].tolist()
    json.dump(rep, open(os.path.join(d, 'report.json'), 'w'), indent=1)
    # samples: 8 per score band from the prefilter pages
    full = pq.read_table(sorted(glob.glob(d + '/*.parquet')), columns=['url', 'score', 'lang', 'prefilter', 'md'])
    rnd = random.Random(7)
    bands = [(0.95, 1.01), (0.8, 0.95), (0.5, 0.8), (0.0, 0.5)]
    sm = []
    fs = np.array(full['score'].to_pylist()); fp_ = np.array(full['prefilter'].to_pylist())
    for lo, hi in bands:
        idx = list(np.nonzero(fp_ & (fs >= lo) & (fs < hi))[0]); rnd.shuffle(idx)
        for i in idx[:8]:
            r = full.slice(int(i), 1).to_pylist()[0]
            sm.append(dict(band='%.2f-%.2f' % (lo, min(hi, 1.0)), url=r['url'], score=round(r['score'], 3),
                           lang=r['lang'], md=r['md'][:6000]))
    json.dump(sm, open(os.path.join(d, 'samples.json'), 'w'))
    print(json.dumps(rep)[:3000], flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('sample', 'train', 'extract', 'opcurls', 'report'):
        s = sub.add_parser(name)
        s.add_argument('--work', default=WORK); s.add_argument('--procs', type=int, default=30)
        if name == 'sample':
            s.add_argument('--n-opc', type=int, default=150000); s.add_argument('--n-se', type=int, default=100000)
            s.add_argument('--n-neg', type=int, default=300000)
        if name in ('extract', 'report'):
            s.add_argument('--tag', required=True)
        if name == 'extract':
            s.add_argument('--warcs', required=True); s.add_argument('--nopre-rate', type=float, default=0.01)
    a = ap.parse_args()
    dict(sample=cmd_sample, train=cmd_train, extract=cmd_extract, opcurls=cmd_opcurls, report=cmd_report)[a.cmd](a)


if __name__ == '__main__':
    main()
