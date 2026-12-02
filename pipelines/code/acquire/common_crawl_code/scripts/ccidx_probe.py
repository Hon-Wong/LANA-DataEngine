#!/usr/bin/env python3
"""Probe the Common Crawl columnar index over HTTP range requests (no full download): footer metadata, row groups,
url_surtkey min/max per row group (is the index host-sorted and prunable?). Code-data session f92a5d38, 2026-11-29."""
import io, json, sys, urllib.request
import pyarrow.parquet as pq

class HttpFile(io.RawIOBase):
    def __init__(self, url):
        self.url = url; self.pos = 0
        req = urllib.request.Request(url, method='HEAD')
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers['Content-Length'])
        self.nreq = 0; self.nbytes = 0
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off); return self.pos
    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        if n == 0 or self.pos >= self.size: return b''
        end = min(self.size, self.pos + n) - 1
        req = urllib.request.Request(self.url, headers={'Range': 'bytes=%d-%d' % (self.pos, end)})
        with urllib.request.urlopen(req, timeout=120) as r:
            b = r.read()
        self.pos += len(b); self.nreq += 1; self.nbytes += len(b); return b
    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)

base = 'https://data.commoncrawl.org/'
paths = [l.strip() for l in open(sys.argv[1]) if 'subset=warc/' in l][:int(sys.argv[2])]
for p in paths:
    f = HttpFile(base + p)
    md = pq.ParquetFile(f).metadata
    sch = md.schema.to_arrow_schema()
    ci = sch.get_field_index('url_surtkey')
    rgs = []
    for i in range(md.num_row_groups):
        rg = md.row_group(i); st = rg.column(ci).statistics
        rgs.append(dict(rows=rg.num_rows, bytes=rg.total_byte_size, smin=st.min[:60] if st else None, smax=st.max[:60] if st else None))
    print(json.dumps(dict(file=p.split('/')[-1][:12], size_GB=round(f.size / 1e9, 2), rows=md.num_rows, row_groups=md.num_row_groups,
                          http_requests=f.nreq, http_bytes=f.nbytes, first=rgs[0], last=rgs[-1])))
    if p == paths[0]:
        print('columns:', sch.names)
        print('rg sample:', [ (r['smin'][:30], r['smax'][:30]) for r in rgs[:4]])
