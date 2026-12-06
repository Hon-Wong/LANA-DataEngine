#!/usr/bin/env python3
"""Export the GitHub HEAD-snapshot file tables for LANA-Code/github-code-snapshots (code-data session f92a5d38, 2026-12-06).

Source: LANA's codeload fetch (`/tar.gz/HEAD` per repository), parsed into one row per kept file; tiers t1000..t10 (star
search), c* (low-star registry tiers), z100* (zero-star active), bigf/bigh (large repositories, HEAD only).

  export_snapshots.py plan    list every input parquet -> <work>/snap/plan.json
  export_snapshots.py I       rewrite input I -> <stage>/data/<tier>/<batch>.parquet, adding
      tier, batch, collected_at (UTC time the batch file was written, within hours of the fetch),
      blob_sha1_git / swhid (git blob id of the exact bytes; null if the text is not the original bytes),
      source_ref (github://<owner>/<name>@HEAD/<path>), in_e0c_reserved, secret_hits, secret_types
  and writes <work>/stats/snap/iIIIII.json. Rows are published as-is (Han 2026-12-06), secrets only flagged.
"""
import glob, hashlib, json, os, sys, time

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from secrets_scan import scan  # noqa: E402

SC = '/leonardo_scratch/large/userexternal/hwang004'
G = SC + '/claude_codedl_20261031/ghf'
W = SC + '/claude_hf_lanacode_20261206'
STAGE = W + '/stage/LANA-Code__github-code-snapshots'
RESERVED = ('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/'
            'heldout_code_20261115/exclude/reserved_repos.txt')
LEAK = r'/leonardo_(scratch|work)|/userexternal/'


def plan():
    files = sorted(glob.glob(G + '/raw/*/*.parquet')) + sorted(glob.glob(G + '/shards/*/*.parquet'))
    os.makedirs(W + '/snap', exist_ok=True)
    json.dump(files, open(W + '/snap/plan.json', 'w'))
    print('plan', len(files))


def one(i):
    st_path = f'{W}/stats/snap/i{i:06d}.json'
    if os.path.exists(st_path):
        return
    src = json.load(open(W + '/snap/plan.json'))[i]
    tier = src.split('/')[-2]
    batch = os.path.basename(src)[:-len('.parquet')]
    t = pq.read_table(src)
    if 'nbytes' not in t.column_names:  # early shards (t1000, t200 first pass) predate the key/nbytes columns
        nb_ = [len(x.encode('utf-8', 'surrogatepass')) if x is not None else None for x in t['text'].to_pylist()]
        t = pa.table({'text': pc.cast(t['text'], pa.large_string()), **{c: t[c] for c in t.column_names if c != 'text'},
                      'key_hi': pa.nulls(t.num_rows, pa.uint64()), 'key_lo': pa.nulls(t.num_rows, pa.uint64()),
                      'nbytes': pa.array(nb_, pa.int64())})
    for name in ('language', 'license'):  # repo names and file paths are user text and may contain any word
        if pc.any(pc.fill_null(pc.match_substring_regex(pc.cast(t[name], pa.string()), pattern=LEAK), False)).as_py():
            raise SystemExit(f'LEAK {src} {name}')
    n = t.num_rows
    collected = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(os.path.getmtime(src)))
    sha, swh = [], []
    texts, nb = t['text'].to_pylist(), t['nbytes'].to_pylist()
    for x, k in zip(texts, nb):
        b = x.encode('utf-8', 'surrogatepass') if x is not None else None
        if b is None or (k is not None and len(b) != k):
            sha.append(None); swh.append(None)
            continue
        h = hashlib.sha1(b'blob %d\x00' % len(b) + b).hexdigest()
        sha.append(h); swh.append('swh:1:cnt:' + h)
    del texts
    ref = pc.binary_join_element_wise('github://', pc.cast(t['repo'], pa.string()), '@HEAD/',
                                      pc.cast(t['rel_path'], pa.string()), '')
    reserved = pa.array(sorted({l.strip().lower() for l in open(RESERVED) if l.strip()}), pa.string())
    hits, types = scan(t, ['text'])
    t = (t.append_column('tier', pa.array([tier] * n, pa.string()))
          .append_column('batch', pa.array([batch] * n, pa.string()))
          .append_column('collected_at', pa.array([collected] * n, pa.string()))
          .append_column('blob_sha1_git', pa.array(sha, pa.string()))
          .append_column('swhid', pa.array(swh, pa.string()))
          .append_column('source_ref', ref)
          .append_column('in_e0c_reserved', pc.fill_null(pc.is_in(pc.utf8_lower(pc.cast(t['repo'], pa.string())),
                                                                  value_set=reserved), False))
          .append_column('secret_hits', hits).append_column('secret_types', types))
    out = f'{STAGE}/data/{tier}/{batch}.parquet'
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rg = max(1000, int(n * 32e6 / max(os.path.getsize(src), 1)))
    pq.write_table(t, out + '.tmp', compression='zstd', compression_level=3, row_group_size=rg, write_statistics=True)
    os.replace(out + '.tmp', out)
    tf = pc.list_flatten(t.filter(pc.greater(t['secret_hits'], 0))['secret_types'])
    st = dict(i=i, tier=tier, batch=batch, rows=n, bytes=os.path.getsize(out), text_bytes=sum(k or 0 for k in nb),
              repos=pc.count_distinct(t['repo']).as_py(), no_sha=sum(1 for x in sha if x is None),
              e0c=pc.sum(pc.cast(t['in_e0c_reserved'], pa.int64())).as_py() or 0,
              secret_rows=pc.sum(pc.cast(pc.greater(t['secret_hits'], 0), pa.int64())).as_py() or 0,
              secret_types={str(x['values']): x['counts'] for x in pc.value_counts(tf).to_pylist()} if len(tf) else {},
              languages={str(x['values']): x['counts'] for x in pc.value_counts(t['language']).to_pylist()},
              licenses={str(x['values']): x['counts'] for x in pc.value_counts(t['license']).to_pylist()},
              collected_at=collected)
    os.makedirs(os.path.dirname(st_path), exist_ok=True)
    json.dump(st, open(st_path, 'w'))
    print('OK', i, tier, n, st['no_sha'], st['secret_rows'], flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'plan':
        plan()
    else:
        for a in sys.argv[1:]:
            one(int(a))
