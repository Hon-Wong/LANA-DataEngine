#!/usr/bin/env python3
"""Consolidate the git-history phase-2 tables for LANA-Code/github-commits and LANA-Code/github-pr-diffs.

Code-data session f92a5d38, 2026-12-06. Source: SC/claude_ghhist_20261115/full/proc/<pp>/<key>/{commits,prs}.parquet,
done.json, limits.json (one directory per repository processed from its raw bare repository).

usage: export_phase2.py I     (I = 0..4095, unit = '%03x' % I: repositories whose key starts with those 3 hex digits;
                              a 2-digit prefix holds ~66k repository directories, too many for one 30-min debug task)
  -> <stage>/LANA-Code__github-commits/data/prefix-PPP.parquet and .../LANA-Code__github-pr-diffs/data/prefix-PPP.parquet
Adds: key, source_ref (github://<owner>/<name>/commit/<sha> | /pull/<n>), fetched_at and clone_head (the clone the rows were
extracted from, from the crawl log), processed_at, caps (limits tag), in_e0c_reserved, secret_hits, secret_types.
Needs the crawl-log stage file of the prefix. Stats: <work>/stats/phase2/pPPP.json. Rows published as-is (Han 2026-12-06).
"""
import ctypes, json, os, sys, time

try:  # transparent huge pages make pyarrow allocations spend most time in the kernel on Leonardo login nodes
    ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)  # PR_SET_THP_DISABLE
except Exception:
    pass
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from secrets_scan import scan  # noqa: E402

SC = '/leonardo_scratch/large/userexternal/hwang004'
P = SC + '/claude_ghhist_20261115/full/proc'
W = SC + '/claude_hf_lanacode_20261206'
CRAWL = W + '/stage/LANA-Code__github-git-crawl-log/data'
OUT = dict(commits=W + '/stage/LANA-Code__github-commits/data', prs=W + '/stage/LANA-Code__github-pr-diffs/data')
RESERVED = ('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/'
            'heldout_code_20261115/exclude/reserved_repos.txt')
TEXT = dict(commits=['message', 'diff'], prs=['messages', 'diff'])


def main(i):
    ppp = '%03x' % i
    pp = ppp[:2]
    st_path = f'{W}/stats/phase2/p{ppp}.json'
    if os.path.exists(st_path):
        return
    crawl = pq.read_table(f'{CRAWL}/prefix-{pp}.parquet', columns=['key', 't', 'head', 'latest_ok'])
    crawl = crawl.filter(pc.and_(crawl['latest_ok'], pc.starts_with(crawl['key'], ppp)))
    fetched = dict(zip(crawl['key'].to_pylist(), zip(crawl['t'].to_pylist(), crawl['head'].to_pylist())))
    parts = dict(commits=[], prs=[])
    meta = []
    unreadable = []
    n_dirs = 0
    for key in sorted(k for k in os.listdir(f'{P}/{pp}') if k.startswith(ppp)):
        d = f'{P}/{pp}/{key}'
        try:
            done = json.load(open(d + '/done.json'))
        except (OSError, ValueError):
            continue  # not finished
        if not done.get('ok'):
            continue
        n_dirs += 1
        try:
            caps = json.load(open(d + '/limits.json')).get('tag')
        except (OSError, ValueError):
            caps = None
        ft, head = fetched.get(key, (None, None))
        meta.append((key, done.get('t'), caps, ft, head))
        for k in ('commits', 'prs'):
            f = f'{d}/{k}.parquet'
            if os.path.exists(f):
                try:
                    t = pq.read_table(f)
                except (pa.ArrowInvalid, OSError) as e:  # e.g. truncated by a killed extraction job
                    unreadable.append(f'{key}/{k}.parquet: {str(e)[:120]}')
                    continue
                if t.num_rows:
                    n = t.num_rows
                    t = (t.append_column('key', pa.array([key] * n, pa.string()))
                          .append_column('fetched_at', pa.array([ft] * n, pa.string()))
                          .append_column('clone_head', pa.array([head] * n, pa.string()))
                          .append_column('processed_at', pa.array([done.get('t')] * n, pa.string()))
                          .append_column('caps', pa.array([caps] * n, pa.string())))
                    parts[k].append(t)
    reserved = pa.array(sorted({l.strip().lower() for l in open(RESERVED) if l.strip()}), pa.string())
    st = dict(prefix=ppp, repos=n_dirs, no_fetch_record=sum(1 for m in meta if m[3] is None), unreadable=unreadable,
              t=time.strftime('%FT%TZ', time.gmtime()))
    for k, ts in parts.items():
        out = f'{OUT[k]}/prefix-{ppp}.parquet'
        os.makedirs(OUT[k], exist_ok=True)
        if not ts:
            st[k] = dict(rows=0)
            continue
        big = pa.schema([pa.field(f.name, pa.large_string() if pa.types.is_string(f.type) else f.type)
                         for f in ts[0].schema])
        t = pa.concat_tables([x.cast(big) for x in ts], promote_options='default')  # >2 GB text per column
        repo = pc.cast(t['repo'], pa.string())
        if k == 'commits':
            ref = pc.binary_join_element_wise('github://', repo, '/commit/', pc.cast(t['sha'], pa.string()), '')
        else:
            ref = pc.binary_join_element_wise('github://', repo, '/pull/', pc.cast(t['number'], pa.string()), '')
        hits, types = scan(t, TEXT[k])
        t = (t.append_column('source_ref', ref)
              .append_column('in_e0c_reserved', pc.fill_null(pc.is_in(pc.utf8_lower(repo), value_set=reserved), False))
              .append_column('secret_hits', hits).append_column('secret_types', types))
        tb = sum(x.nbytes for x in ts) / max(t.num_rows, 1)
        rg = max(500, int(32e6 * 4 / max(tb, 1)))  # ~4x zstd compression on code text
        pq.write_table(t, out + '.tmp', compression='zstd', compression_level=3, row_group_size=rg,
                       write_statistics=True)
        os.replace(out + '.tmp', out)
        hit = t.filter(pc.greater(t['secret_hits'], 0))
        tf = pc.list_flatten(hit['secret_types']) if hit.num_rows else pa.array([], pa.string())
        sk = dict(rows=t.num_rows, bytes=os.path.getsize(out), repos=pc.count_distinct(t['key']).as_py(),
                  secret_rows=hit.num_rows, e0c=pc.sum(pc.cast(t['in_e0c_reserved'], pa.int64())).as_py() or 0,
                  secret_types={str(x['values']): x['counts'] for x in pc.value_counts(tf).to_pylist()},
                  diff_capped=pc.sum(pc.cast(pc.fill_null(t['diff_capped'], False), pa.int64())).as_py() or 0,
                  diff_bytes=pc.sum(t['diff_bytes']).as_py() or 0,
                  years={str(x['values']): x['counts'] for x in pc.value_counts(
                      pc.utf8_slice_codeunits(pc.cast(t['date'], pa.string()), 0, 4)).to_pylist()} if k == 'commits' else {})
        if k == 'commits':
            sk['code_commits'] = pc.sum(pc.cast(pc.invert(pc.equal(t['n_files'], 0)), pa.int64())).as_py() or 0
        else:
            sk['merged_proxy'] = pc.sum(pc.cast(pc.fill_null(t['merged_proxy'], False), pa.int64())).as_py() or 0
        st[k] = sk
    os.makedirs(os.path.dirname(st_path), exist_ok=True)
    json.dump(st, open(st_path, 'w'))
    print('OK', ppp, n_dirs, st['commits'].get('rows'), st['prs'].get('rows'), flush=True)


if __name__ == '__main__':
    for a in sys.argv[1:]:
        main(int(a))
