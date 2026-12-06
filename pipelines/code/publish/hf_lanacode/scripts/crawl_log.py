#!/usr/bin/env python3
"""Consolidate the git-history crawl log (ghhist run_*/done.jsonl) for LANA-Code/github-git-crawl-log and as the index
of the raw git datasets. Code-data session f92a5d38, 2026-12-06.

  crawl_log.py plan                      snapshot the current size of every done.jsonl, split into ~1.5 GB byte ranges
                                         -> <work>/crawl/plan.json
  crawl_log.py part I                    parse range I (complete lines only) -> <work>/crawl/parts/<pp>/r<I>.parquet
  crawl_log.py gather PP                 merge prefix PP (first two hex digits of the repo key), sort by key and time,
                                         add source_ref / in_e0c_reserved / latest_ok -> <stage>/data/prefix-PP.parquet
Each step is a separate process (login nodes cap a process at 600 CPU-s). Host names and auth flags are dropped.
"""
import glob, io, json, os, re, sys

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.json as pj
import pyarrow.parquet as pq

SC = '/leonardo_scratch/large/userexternal/hwang004'
H = SC + '/claude_ghhist_20261115/full'
W = SC + '/claude_hf_lanacode_20261206'
C = W + '/crawl'
STAGE = W + '/stage/LANA-Code__github-git-crawl-log'
RESERVED = ('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/'
            'heldout_code_20261115/exclude/reserved_repos.txt')
SCHEMA = pa.schema([
    ('repo', pa.string()), ('key', pa.string()), ('ok', pa.bool_()), ('t', pa.string()),
    ('head', pa.string()), ('branch', pa.string()), ('n_pr_remote', pa.int64()), ('n_pr_refs', pa.int64()),
    ('pack_bytes', pa.int64()), ('tar_bytes', pa.int64()), ('raw', pa.bool_()), ('skipped', pa.string()),
    ('error', pa.string()), ('throttled', pa.bool_()), ('tier', pa.string()), ('stars', pa.int64()),
    ('size_kb', pa.int64()), ('clone_sec', pa.float64()), ('pr_fetch_sec', pa.float64()), ('sec', pa.float64()),
])
CHUNK = 1_500_000_000


def plan():
    files = sorted(glob.glob(H + '/run_*/done.jsonl'))
    ranges = []
    for f in files:
        size = os.path.getsize(f)
        s = 0
        while s < size:
            ranges.append(dict(file=f, start=s, end=min(size, s + CHUNK)))
            s += CHUNK
    os.makedirs(C, exist_ok=True)
    json.dump(dict(files={f: os.path.getsize(f) for f in files}, ranges=ranges), open(C + '/plan.json', 'w'), indent=1)
    print('plan', len(files), 'files', len(ranges), 'ranges')


def part(i):
    r = json.load(open(C + '/plan.json'))['ranges'][i]
    with open(r['file'], 'rb') as f:
        f.seek(r['start'])
        buf = f.read(r['end'] - r['start'])
        if r['start']:  # skip the partial first line: it belongs to the previous range
            nl = buf.find(b'\n')
            buf = buf[nl + 1:] if nl >= 0 else b''
        if r['end'] < os.path.getsize(r['file']):  # finish the last line from the next range
            f.seek(r['end'])
            tail = b''
            while True:
                chunk = f.read(1 << 16)
                if not chunk:
                    break
                k = chunk.find(b'\n')
                if k >= 0:
                    tail += chunk[:k + 1]
                    break
                tail += chunk
            buf += tail
    nl = buf.rfind(b'\n')  # the very end of a live file may hold a half-written line
    buf = buf[:nl + 1]
    buf = re.sub(rb'"skipped": (true|false)', rb'"skipped": "\1"', buf)  # skipped is a bool or a reason string
    t = pj.read_json(io.BytesIO(buf), read_options=pj.ReadOptions(block_size=64 << 20),
                     parse_options=pj.ParseOptions(explicit_schema=SCHEMA, unexpected_field_behavior='ignore'))
    t = t.filter(pc.is_valid(t['key']))
    pp = pc.utf8_slice_codeunits(t['key'], 0, 2)
    for p in pc.unique(pp).to_pylist():
        sub = t.filter(pc.equal(pp, p))
        os.makedirs(f'{C}/parts/{p}', exist_ok=True)
        pq.write_table(sub, f'{C}/parts/{p}/r{i:04d}.parquet.tmp', compression='zstd')
        os.replace(f'{C}/parts/{p}/r{i:04d}.parquet.tmp', f'{C}/parts/{p}/r{i:04d}.parquet')
    print('part', i, t.num_rows)


def gather(p):
    t = pa.concat_tables([pq.read_table(f) for f in sorted(glob.glob(f'{C}/parts/{p}/r*.parquet'))])
    t = t.sort_by([('key', 'ascending'), ('t', 'ascending')])
    reserved = pa.array(sorted({l.strip().lower() for l in open(RESERVED) if l.strip()}), pa.string())
    ref = pc.if_else(pc.and_(pc.fill_null(t['ok'], False), pc.is_valid(t['head'])),
                     pc.binary_join_element_wise('github://', t['repo'], '@', t['head'], ''), pa.scalar(None, pa.string()))
    t = t.append_column('source_ref', ref)
    t = t.append_column('in_e0c_reserved', pc.fill_null(pc.is_in(pc.utf8_lower(t['repo']), value_set=reserved), False))
    # latest_ok: the newest successful attempt of each key (the one whose archive the raw datasets hold)
    keys = t['key'].to_pylist()
    ok = pc.fill_null(t['ok'], False).to_pylist()
    latest = [False] * len(keys)
    seen = set()
    for j in range(len(keys) - 1, -1, -1):
        if ok[j] and keys[j] not in seen:
            latest[j] = True
            seen.add(keys[j])
    t = t.append_column('latest_ok', pa.array(latest))
    os.makedirs(STAGE + '/data', exist_ok=True)
    out = f'{STAGE}/data/prefix-{p}.parquet'
    rg = max(20000, int(t.num_rows * 32e6 / max(t.nbytes / 4, 1)))
    pq.write_table(t, out + '.tmp', compression='zstd', compression_level=3, row_group_size=rg)
    os.replace(out + '.tmp', out)
    st = dict(prefix=p, rows=t.num_rows, keys=len(set(keys)), ok_keys=len(seen), bytes=os.path.getsize(out),
              e0c=pc.sum(pc.cast(t['in_e0c_reserved'], pa.int64())).as_py() or 0,
              errors={str(x['values'])[:60]: x['counts'] for x in pc.value_counts(
                  pc.utf8_slice_codeunits(pc.fill_null(t['error'], 'ok'), 0, 60)).to_pylist()[:40]},
              tiers={str(x['values']): x['counts'] for x in pc.value_counts(t['tier']).to_pylist()},
              t_min=pc.min(t['t']).as_py(), t_max=pc.max(t['t']).as_py(),
              tar_bytes=pc.sum(pc.if_else(pa.array(latest), pc.fill_null(t['tar_bytes'], 0), 0)).as_py() or 0)
    os.makedirs(W + '/stats/crawl', exist_ok=True)
    json.dump(st, open(f'{W}/stats/crawl/p{p}.json', 'w'))
    print('gather', p, t.num_rows, len(seen))


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'plan':
        plan()
    elif cmd == 'part':
        part(int(sys.argv[2]))
    elif cmd == 'gather':
        gather(sys.argv[2])
