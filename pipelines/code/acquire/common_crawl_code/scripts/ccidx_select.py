#!/usr/bin/env python3
"""Host-targeted record selection from the Common Crawl columnar index over HTTP range requests (code-data session
f92a5d38, 2026-11-29). For one crawl: read every index file's footer, keep the row groups whose url_surtkey range
overlaps a host SURT prefix of hosts_v1.json, read only the needed columns of those row groups, keep rows whose key starts
with a prefix (status 200, HTML), write ccidx/<crawl>/<part>.parquet (url, surt, warc_filename, offset, length).
--plan only reads the footers and reports how many row groups / bytes the selection would read. Login node (internet).
Resumable (parts that exist are skipped)."""
import argparse, io, json, os, sys, time, urllib.request
import concurrent.futures as cf
import numpy as np
import pyarrow as pa, pyarrow.parquet as pq

W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
BASE = 'https://data.commoncrawl.org/'
COLS2 = ['url_surtkey', 'fetch_status', 'content_mime_detected', 'warc_filename', 'warc_record_offset', 'warc_record_length']


class HttpFile(io.RawIOBase):
    def __init__(self, url):
        self.url, self.pos, self.nreq, self.nbytes = url, 0, 0, 0
        with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=60) as r:
            self.size = int(r.headers['Content-Length'])
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off); return self.pos
    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        if n == 0 or self.pos >= self.size: return b''
        end = min(self.size, self.pos + n) - 1
        for k in range(6):
            try:
                req = urllib.request.Request(self.url, headers={'Range': 'bytes=%d-%d' % (self.pos, end)})
                with urllib.request.urlopen(req, timeout=300) as r:
                    b = r.read()
                break
            except Exception:
                if k == 5: raise
                time.sleep(10 * (k + 1))
        self.pos += len(b); self.nreq += 1; self.nbytes += len(b); return b
    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)


def overlaps(prefixes, lo, hi):
    """prefixes whose key range [p, p+'￿') intersects [lo, hi] (prefixes sorted)."""
    import bisect
    i = bisect.bisect_left(prefixes, lo[:1])  # coarse start
    out = []
    for p in prefixes[max(0, bisect.bisect_left(prefixes, lo) - 50):bisect.bisect_right(prefixes, hi) + 1]:
        if p <= hi and p + '￿' >= lo:
            out.append(p)
    return out


def one(path, prefixes, out_dir, plan):
    name = path.split('/')[-1]
    dst = os.path.join(out_dir, name.replace('.c000.gz.parquet', '.parquet'))
    if not plan and os.path.exists(dst):
        return None
    f = HttpFile(BASE + path)
    pf = pq.ParquetFile(f, pre_buffer=False)  # 2026-11-29: no coalesced buffers held
    md = pf.metadata; ci = md.schema.to_arrow_schema().get_field_index('url_surtkey')
    rgs = []
    for i in range(md.num_row_groups):
        st = md.row_group(i).column(ci).statistics
        ps = overlaps(prefixes, st.min, st.max) if st is not None and st.has_min_max else prefixes
        if ps:
            rgs.append((i, ps))
    st = dict(part=name[:10], row_groups=md.num_row_groups, touched=len(rgs),
              touched_bytes=sum(md.row_group(i).total_byte_size for i, _ in rgs))
    if plan:
        return st
    import pyarrow.compute as pc
    tabs = []
    BS = 262144
    for i, ps in rgs:  # 2026-11-29: streamed in batches (RSS stays small); the url column is not read (surt key suffices)
        hits, off = [], 0
        for bt in pf.iter_batches(batch_size=BS, row_groups=[i], columns=['url_surtkey']):
            k = bt.column(0); m = None
            for p in ps:
                mm = pc.starts_with(k, p); m = mm if m is None else pc.or_(m, mm)
            if m is not None and pc.any(m).as_py():
                hits.append(np.asarray(pc.indices_nonzero(m)) + off)
            off += bt.num_rows
        if not hits:
            continue
        hits = np.concatenate(hits); off = 0
        for bt in pf.iter_batches(batch_size=BS, row_groups=[i], columns=COLS2):
            lo, hi = np.searchsorted(hits, off), np.searchsorted(hits, off + bt.num_rows)
            if hi > lo:
                t = pa.Table.from_batches([bt]).take(pa.array(hits[lo:hi] - off))
                ok = pc.and_(pc.equal(t.column('fetch_status'), 200),
                             pc.or_(pc.starts_with(t.column('content_mime_detected'), 'text/html'),
                                    pc.starts_with(t.column('content_mime_detected'), 'application/xhtml')))
                t = t.filter(pc.fill_null(ok, False)).select(['url_surtkey', 'warc_filename', 'warc_record_offset', 'warc_record_length'])
                if t.num_rows:
                    tabs.append(t)
            off += bt.num_rows
    out = pa.concat_tables(tabs) if tabs else pa.table({'url_surtkey': pa.array([], pa.string())})
    tmp = dst + '.tmp.%d' % os.getpid()
    pq.write_table(out, tmp, compression='zstd'); os.replace(tmp, dst)
    st.update(rows=out.num_rows, record_bytes=int(sum(out.column('warc_record_length').to_pylist())) if out.num_rows else 0,
              http_bytes=f.nbytes, http_requests=f.nreq)
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--crawl', required=True); ap.add_argument('--threads', type=int, default=3)
    ap.add_argument('--plan', action='store_true'); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    prefixes = sorted(json.load(open(W + '/models/v2/hosts_v1.json'))['surt_prefixes'])
    idx_paths = W + '/ccidx/%s.paths' % a.crawl
    os.makedirs(W + '/ccidx/' + a.crawl, exist_ok=True)
    if not os.path.exists(idx_paths):
        import gzip
        raw = urllib.request.urlopen(BASE + 'crawl-data/%s/cc-index-table.paths.gz' % a.crawl, timeout=120).read()
        open(idx_paths, 'w').write('\n'.join(l for l in gzip.decompress(raw).decode().split('\n') if 'subset=warc/' in l))
    paths = [l.strip() for l in open(idx_paths) if l.strip()]
    if a.limit:
        paths = paths[:a.limit]
    tot = dict(files=0, row_groups=0, touched=0, touched_bytes=0, rows=0, record_bytes=0, http_bytes=0)
    log = open(W + '/logs/ccidx_%s%s.jsonl' % (a.crawl, '_plan' if a.plan else ''), 'a')
    with cf.ThreadPoolExecutor(a.threads) as ex:
        for st in ex.map(lambda p: one(p, prefixes, W + '/ccidx/' + a.crawl, a.plan), paths):
            if st is None:
                continue
            log.write(json.dumps(st) + '\n'); log.flush()
            tot['files'] += 1
            for k in ('row_groups', 'touched', 'touched_bytes', 'rows', 'record_bytes', 'http_bytes'):
                tot[k] += st.get(k, 0)
    print(json.dumps(dict(crawl=a.crawl, plan=a.plan, prefixes=len(prefixes), **tot)), flush=True)


if __name__ == '__main__':
    main()
