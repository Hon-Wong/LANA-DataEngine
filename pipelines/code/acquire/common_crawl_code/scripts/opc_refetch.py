#!/usr/bin/env python3
"""web_code pilot A (code-data session f92a5d38, 2026-11-27): how much code does FineWeb's text extraction lose?
fetch: sample opc_fineweb pages (they keep url + crawl), look each up in the Common Crawl CDX index of its crawl
       (<= 1 request/s), fetch that one WARC record by byte range, append it to refetch/records.warc.gz and its opc
       text + locator to refetch/index.jsonl. Login node (internet). Resumable.
compare: extract every fetched record with webcode_pilot.html_to_md and compare with the opc text (code blocks,
       indented lines, length) -> refetch/compare.json + samples for the local report.
"""
import argparse, glob, gzip, io, json, os, random, re, sys, time, urllib.parse, urllib.request

W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
OPC = '/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix20261031_code8k/code_opc_fineweb'
UA = 'research-crawler-pilot (Common Crawl data access; contact via commoncrawl forum)'


def get(url, headers=None, tries=5):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers=dict({'User-Agent': UA}, **(headers or {})))
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:
            err = e
            time.sleep(5 * (k + 1))
    raise err


def cmd_fetch(a):
    import pyarrow.parquet as pq
    d = os.path.join(W, 'refetch'); os.makedirs(d, exist_ok=True)
    idx_f = os.path.join(d, 'index.jsonl')
    done = set()
    if os.path.exists(idx_f):
        done = {json.loads(l)['url'] for l in open(idx_f)}
    rnd = random.Random(11)
    files = sorted(glob.glob(OPC + '/*.parquet')); rnd.shuffle(files)
    cand = []
    for f in files[:a.files]:
        pf = pq.ParquetFile(f)
        t = pf.read_row_group(rnd.randrange(pf.num_row_groups), columns=['doc_id', 'meta', 'text']).to_pylist()
        rnd.shuffle(t)
        cand += t[:a.n // a.files + 5]
    out = open(os.path.join(d, 'records.warc.gz'), 'ab'); idx = open(idx_f, 'a')
    n = 0
    for r in cand:
        if n >= a.n:
            break
        meta = json.loads(r['meta']); url = meta['url']; crawl = meta['dump']
        if url in done:
            continue
        q = 'https://index.commoncrawl.org/%s-index?%s' % (crawl, urllib.parse.urlencode(
            dict(url=url, output='json', limit=1, filter='status:200')))
        t0 = time.time()
        try:
            hit = json.loads(get(q).decode().splitlines()[0])
            off, ln = int(hit['offset']), int(hit['length'])
            rec = get('https://data.commoncrawl.org/' + hit['filename'], {'Range': 'bytes=%d-%d' % (off, off + ln - 1)})
        except Exception as e:
            idx.write(json.dumps(dict(url=url, crawl=crawl, ok=False, error=str(e)[:200])) + '\n'); idx.flush()
            time.sleep(max(0, 1.0 - (time.time() - t0)))
            continue
        pos = out.tell(); out.write(rec); out.flush()
        idx.write(json.dumps(dict(url=url, crawl=crawl, ok=True, filename=hit['filename'], offset=off, length=ln,
                                  pos=pos, opc_text=r['text'])) + '\n'); idx.flush()
        n += 1
        time.sleep(max(0, 1.0 - (time.time() - t0)))
    print(json.dumps(dict(event='fetch_end', fetched=n)), flush=True)


INDENT = re.compile(r'^(?: {2,}|\t)\S', re.M)


def cmd_compare(a):
    import importlib.util
    from warcio.archiveiterator import ArchiveIterator
    spec = importlib.util.spec_from_file_location('wp', os.path.join(W, 'code', 'webcode_pilot.py'))
    wp = importlib.util.module_from_spec(spec); spec.loader.exec_module(wp)
    d = os.path.join(W, 'refetch')
    idx = {}
    for l in open(os.path.join(d, 'index.jsonl')):
        r = json.loads(l)
        if r.get('ok'):
            idx[r['pos']] = r
    rows = []
    with open(os.path.join(d, 'records.warc.gz'), 'rb') as fh:
        it = ArchiveIterator(fh)
        for rec in it:
            if rec.rec_type != 'response':
                continue
            raw = rec.content_stream().read()  # before get_record_offset(): it reads the record to its end
            pos = it.get_record_offset()
            if pos not in idx:
                continue
            r = idx[pos]
            ct = rec.http_headers.get_header('Content-Type') or '' if rec.http_headers else ''
            m = re.search(r'charset=([\w-]+)', ct, re.I)
            try:
                md, nb, cc = wp.html_to_md(raw, m.group(1) if m else None)
            except Exception as e:
                md, nb, cc = '', 0, 0
            o = r['opc_text']
            rows.append(dict(url=r['url'], crawl=r['crawl'], ours_chars=len(md), opc_chars=len(o), ours_blocks=nb,
                             ours_code_chars=cc, ours_indented=len(INDENT.findall(md)), opc_indented=len(INDENT.findall(o)),
                             ours=md[:5000], opc=o[:5000]))
    n = len(rows)
    summ = dict(pages=n,
                with_code_block_ours=sum(r['ours_blocks'] > 0 for r in rows),
                indented_lines_ours=sum(r['ours_indented'] for r in rows),
                indented_lines_opc=sum(r['opc_indented'] for r in rows),
                pages_indent_ours_gt_opc=sum(r['ours_indented'] > r['opc_indented'] for r in rows),
                pages_indent_opc_zero_ours_pos=sum(r['opc_indented'] == 0 and r['ours_indented'] > 0 for r in rows),
                chars_ours=sum(r['ours_chars'] for r in rows), chars_opc=sum(r['opc_chars'] for r in rows),
                code_chars_ours=sum(r['ours_code_chars'] for r in rows))
    json.dump(summ, open(os.path.join(d, 'compare.json'), 'w'), indent=1)
    rnd = random.Random(3)
    pick = [r for r in rows if r['ours_blocks'] > 0]; rnd.shuffle(pick)
    json.dump(pick[:30], open(os.path.join(d, 'compare_samples.json'), 'w'))
    print(json.dumps(summ), flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    f = sub.add_parser('fetch'); f.add_argument('--n', type=int, default=1000); f.add_argument('--files', type=int, default=20)
    sub.add_parser('compare')
    a = ap.parse_args()
    dict(fetch=cmd_fetch, compare=cmd_compare)[a.cmd](a)
