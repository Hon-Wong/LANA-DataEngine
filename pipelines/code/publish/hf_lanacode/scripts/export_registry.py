#!/usr/bin/env python3
"""Rewrite one bucket of the GitHub repository registry for the HF dataset LANA-Code/github-repo-registry.

Code-data session f92a5d38, 2026-12-06. Han: publish our own raw code data on LANA-Code / LANA-Code-2, public with
manual gated access, in a format the HF dataset viewer can preview.

usage: export_registry.py BUCKET
  reads  <registry>/v2/registry/bBB.parquet (snapshot 2026-11-16, 64 hash buckets)
  writes <stage>/data/bucket-BB.parquet (zstd, ~32 MB row groups, same rows and columns)
         <work>/stats/registry/bBB.json (row count, presence counts, status value counts, star bins)
Refuses to write when a string column contains an internal cluster path or user name.
"""
import json, os, sys

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

SC = '/leonardo_scratch/large/userexternal/hwang004'
SRC = SC + '/claude_repo_registry_20261116/v2/registry'
W = SC + '/claude_hf_lanacode_20261206'
STAGE = W + '/stage/LANA-Code__github-repo-registry'
LEAK = r'/leonardo_(scratch|work)|/userexternal/'  # internal paths only: repo names may legitimately contain any word

b = int(sys.argv[1])
src = f'{SRC}/b{b:02d}.parquet'
dst = f'{STAGE}/data/bucket-{b:02d}.parquet'
os.makedirs(os.path.dirname(dst), exist_ok=True)
os.makedirs(W + '/stats/registry', exist_ok=True)

t = pq.read_table(src)
leaks = {}
NAMES = {'repo', 's3_name', 'swh_url', 'ghf_name', 'hist_name', 'ch_name', 'big_name'}  # GitHub names/URLs: any text
for name in t.column_names:
    if name in NAMES:
        continue
    col = t[name]
    if pa.types.is_string(col.type) or pa.types.is_large_string(col.type):
        m = pc.sum(pc.cast(pc.fill_null(pc.match_substring_regex(col, pattern=LEAK), False), pa.int64())).as_py() or 0
        if m:
            leaks[name] = m
if leaks:
    print('LEAK', b, leaks, flush=True)
    sys.exit(3)

n = t.num_rows
rg = max(10000, int(n * 32e6 / max(os.path.getsize(src), 1)))
tmp = dst + '.tmp'
pq.write_table(t, tmp, compression='zstd', compression_level=3, row_group_size=rg, write_statistics=True)
os.replace(tmp, dst)

st = dict(bucket=b, rows=n, bytes=os.path.getsize(dst), row_group_rows=rg,
          row_groups=pq.ParquetFile(dst).metadata.num_row_groups)
for c in t.column_names:
    if c.startswith('in_'):
        st[c] = pc.sum(pc.cast(pc.fill_null(t[c], False), pa.int64())).as_py() or 0
for c in ('ghf_tier', 'ghf_status', 'hist_status', 'big_kind', 'big_status'):
    if c in t.column_names:
        st['vc_' + c] = {str(x['values']): x['counts'] for x in pc.value_counts(t[c]).to_pylist()}
st['s3_fork'] = pc.sum(pc.cast(pc.fill_null(t['s3_fork'], False), pa.int64())).as_py() or 0
# stars: the largest value any source reports
stars = None
for c in ('s3_stars', 'ghf_stars', 'ch_stars_all_time', 'big_stars'):
    if c in t.column_names:
        v = pc.cast(t[c], pa.int64())
        stars = v if stars is None else pc.max_element_wise(stars, v)
bins = {}
known = pc.fill_null(stars, -1)
for lo, hi, lab in ((-1, -1, 'unknown'), (0, 0, '0'), (1, 9, '1-9'), (10, 99, '10-99'), (100, 999, '100-999'),
                    (1000, 9999, '1k-9.9k'), (10000, 1 << 62, '>=10k')):
    m = pc.and_(pc.greater_equal(known, lo), pc.less_equal(known, hi))
    bins[lab] = pc.sum(pc.cast(m, pa.int64())).as_py() or 0
st['stars_bins'] = bins
json.dump(st, open(f'{W}/stats/registry/b{b:02d}.json', 'w'))
print('OK', b, n, st['bytes'], rg, st['row_groups'], flush=True)
