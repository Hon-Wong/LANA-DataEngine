#!/usr/bin/env python3
"""Export one bucket of the GH Archive + OpenDigger thread table for LANA-Code/github-pr-threads and github-issue-threads.

Code-data session f92a5d38, 2026-12-06. Source: threads_all_v1 (1024 buckets; GH Archive 2011-02-12..2026-11 plus
OpenDigger 2026-09-06..11-12, latest state per repository/number, authors already pseudonymised as 16-hex hashes).

usage: export_threads.py BUCKET [BUCKET ...]
Per bucket: split by kind (pr / issue), add
  source_ref        github://<owner>/<name>/pull/<n> or /issues/<n>
  in_e0c_reserved   repository is in the E0c reserved list (held-out evaluation repos; flag only, nothing removed)
  secret_hits       credential-pattern matches in title/body/comments/reviews/review_comments (secrets_scan.py)
  secret_types      pattern names that matched
Han 2026-12-06: rows with credential matches are published as-is ("原样上传"); the two secret columns flag them.
Writes <work>/stats/threads/bBBBB.json (format v2). Refuses buckets whose strings contain an internal cluster path.
"""
import json, os, sys, time

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from secrets_scan import scan  # noqa: E402

SC = '/leonardo_scratch/large/userexternal/hwang004'
SRC = SC + '/claude_gharchive_20261115/threads_all_v1/threads'
W = SC + '/claude_hf_lanacode_20261206'
RESERVED = ('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/'
            'heldout_code_20261115/exclude/reserved_repos.txt')
LEAK = r'/leonardo_(scratch|work)|/userexternal/'
TEXT = ['title', 'body', 'comments', 'reviews', 'review_comments']
OUT = dict(pr=W + '/stage/LANA-Code__github-pr-threads', issue=W + '/stage/LANA-Code__github-issue-threads')
reserved = pa.array(sorted({l.strip().lower() for l in open(RESERVED) if l.strip()}), pa.string())


def write(t, path, src_bytes_per_row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rg = max(2000, int(32e6 / max(src_bytes_per_row, 1)))
    pq.write_table(t, path + '.tmp', compression='zstd', compression_level=3, row_group_size=rg, write_statistics=True)
    os.replace(path + '.tmp', path)
    return rg


def one(b):
    st_path = f'{W}/stats/threads/b{b:04d}.json'
    try:
        if '"v": 2' in open(st_path).read():
            return
    except OSError:
        pass
    src = f'{SRC}/b{b:04d}.parquet'
    t = pq.read_table(src)
    for name in t.column_names:  # user-written text may legitimately quote cluster paths; check our own fields only
        if name in TEXT:
            continue
        if pa.types.is_string(t[name].type) or pa.types.is_large_string(t[name].type):
            if pc.any(pc.fill_null(pc.match_substring_regex(t[name], pattern=LEAK), False)).as_py():
                raise SystemExit(f'LEAK bucket {b} column {name}')
    bpr = os.path.getsize(src) / max(t.num_rows, 1)
    kind = pc.if_else(pc.equal(t['kind'], 'pr'), 'pull', 'issues')
    ref = pc.binary_join_element_wise('github://', pc.cast(t['repo'], pa.string()), '/', kind, '/',
                                     pc.cast(t['number'], pa.string()), '')
    hits, types = scan(t, TEXT)
    held = pc.is_in(pc.utf8_lower(pc.cast(t['repo'], pa.string())), value_set=reserved)
    t = t.append_column('source_ref', ref).append_column('in_e0c_reserved', pc.fill_null(held, False))
    t = t.append_column('secret_hits', hits).append_column('secret_types', types)
    st = dict(v=2, bucket=b, rows=t.num_rows, src_bytes=os.path.getsize(src), t=time.strftime('%FT%TZ', time.gmtime()))
    for k in ('pr', 'issue'):
        pub = t.filter(pc.equal(t['kind'], k))
        rg = write(pub, f'{OUT[k]}/data/bucket-{b:04d}.parquet', bpr)
        year = pc.utf8_slice_codeunits(pc.fill_null(pub['created_at'], pub['first_event']), 0, 4)
        hit = pub.filter(pc.greater(pub['secret_hits'], 0))
        sk = dict(rows=pub.num_rows, secret_rows=hit.num_rows,
                  bytes=os.path.getsize(f'{OUT[k]}/data/bucket-{b:04d}.parquet'),
                  row_group_rows=rg, e0c=pc.sum(pc.cast(pub['in_e0c_reserved'], pa.int64())).as_py() or 0,
                  years={str(x['values']): x['counts'] for x in pc.value_counts(year).to_pylist()},
                  sources={str(x['values']): x['counts'] for x in pc.value_counts(pub['sources']).to_pylist()},
                  states={str(x['values']): x['counts'] for x in pc.value_counts(pub['state']).to_pylist()},
                  with_title=pc.sum(pc.cast(pc.is_valid(pub['title']), pa.int64())).as_py() or 0,
                  comments=pc.sum(pub['n_comments']).as_py() or 0,
                  reviews=pc.sum(pub['n_reviews']).as_py() or 0,
                  review_comments=pc.sum(pub['n_review_comments']).as_py() or 0)
        if k == 'pr':
            sk['merged'] = pc.sum(pc.cast(pc.fill_null(pub['merged'], False), pa.int64())).as_py() or 0
        types_flat = pc.list_flatten(hit['secret_types']) if hit.num_rows else pa.array([], pa.string())
        sk['secret_types'] = {str(x['values']): x['counts'] for x in pc.value_counts(types_flat).to_pylist()}
        st[k] = sk
    os.makedirs(os.path.dirname(st_path), exist_ok=True)
    json.dump(st, open(st_path, 'w'))
    print('OK', b, st['rows'], st['pr']['rows'], st['issue']['rows'], st['pr']['secret_rows'] + st['issue']['secret_rows'],
          flush=True)


if __name__ == '__main__':
    for a in sys.argv[1:]:
        one(int(a))
