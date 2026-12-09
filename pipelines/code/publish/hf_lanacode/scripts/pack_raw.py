#!/usr/bin/env python3
"""Pack LANA's raw bare-repository archives into shards for <org>/github-git-raw-<band>-<H> (org: raw_orgs.tsv).

Code-data session f92a5d38, 2026-12-06. Han: raw git packs published unchanged, gated with manual approval.
Source: SC/claude_ghhist_20261115/full/bare/<pp>/<key>.tar (one tar of the bare repository per repository: full default-
branch history plus refs/pull/*), described by the crawl log (LANA-Code/github-git-crawl-log, latest_ok rows).
The whole crawl is ~1.2 PB, so repositories are published by star band, most-starred first (Han: "能传多少传多少"):
band s100 = at least 100 stars, s10 = 10..99, s1 = 1..9 (stars as recorded in the crawl list). One HF repo per band
and first hex digit H of the key.

  pack_raw.py plan BAND H      select the band's latest_ok archives with key H*, cut into ~SHARD_GB shards
                               -> <work>/raw/plan_<BAND>_<H>.json
  pack_raw.py shard BAND H S   write raw/<BAND>-<H>-SSSS.tar (members <key>.tar, bytes unchanged) + index part
  pack_raw.py index BAND H     merge the index parts -> index/<BAND>-<H>.parquet (viewer table)
Every member's sha256, the offset of its data inside the shard and its size are recorded, so one repository can be read
with a single HTTP range request. Archives are not modified, scanned or filtered.
"""
import ctypes, hashlib, json, os, sys, tarfile, time

try:  # 2026-12-09: THP=always on the login nodes made the index step spend >100 s in the kernel; one was killed at 600 CPU-s
    ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)  # PR_SET_THP_DISABLE for this process
except Exception:
    pass

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

SC = '/leonardo_scratch/large/userexternal/hwang004'
BARE = SC + '/claude_ghhist_20261115/full/bare'
W = SC + '/claude_hf_lanacode_20261206'
CRAWL = W + '/stage/LANA-Code__github-git-crawl-log/data'
RESERVED = ('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/'
            'heldout_code_20261115/exclude/reserved_repos.txt')
SHARD = int(float(os.environ.get('SHARD_GB', '8')) * 1e9)
BANDS = dict(s100=(100, 1 << 62), s10=(10, 99), s1=(1, 9))
CCOLS = ['key', 'repo', 'head', 'branch', 't', 'n_pr_refs', 'n_pr_remote', 'pack_bytes', 'tar_bytes', 'tier', 'stars',
         'size_kb', 'latest_ok']


ORGS = dict(x.split()[:2] for x in open(W + '/code/raw_orgs.tsv') if x.strip() and x[0] != '#')


def repo_dir(band, h):  # KeyError = part not assigned to an organisation yet
    org = ORGS[f'{band}-{h}']
    return f"{W}/{'stage' if org == 'LANA-Code' else 'stage2'}/{org}__github-git-raw-{band}-{h}"


def prefixes(h):
    """Crawl-log files (2-hex key prefixes) of a part: one hex digit = 16 prefixes (s100); two hex digits XY = the 4
    prefixes XY..XY+3 (s10 and lower bands, ~1 TB parts that fit the space left in an organisation; 2026-12-09)."""
    if len(h) == 1:
        return [f'{h}{i:x}' for i in range(16)]
    return [f'{int(h, 16) + j:02x}' for j in range(4)]


def crawl_rows(band, h):
    lo, hi = BANDS[band]
    ts = []
    for pre in prefixes(h):
        t = pq.read_table(f'{CRAWL}/prefix-{pre}.parquet', columns=CCOLS)
        s = pc.fill_null(t['stars'], -1)
        t = t.filter(pc.and_(t['latest_ok'], pc.and_(pc.greater_equal(s, lo), pc.less_equal(s, hi))))
        ts.append(t.drop(['latest_ok']))
    return pa.concat_tables(ts)


def plan(band, h):
    t = crawl_rows(band, h)
    files = []
    for k in sorted(t['key'].to_pylist()):
        try:
            files.append((k, os.stat(f'{BARE}/{k[:2]}/{k}.tar').st_size))
        except FileNotFoundError:
            pass
    shards, cur, size = [], [], 0
    for k, s in files:
        if cur and size + s > SHARD:
            shards.append(cur); cur, size = [], 0
        cur.append([k, s]); size += s
    if cur:
        shards.append(cur)
    os.makedirs(W + '/raw', exist_ok=True)
    json.dump(dict(band=band, h=h, t=time.strftime('%FT%TZ', time.gmtime()), selected=t.num_rows, shards=shards),
              open(f'{W}/raw/plan_{band}_{h}.json', 'w'))
    print('plan', band, h, t.num_rows, 'selected', len(files), 'archives', len(shards), 'shards',
          sum(s for _, s in files), flush=True)


def shard(band, h, si):
    p = json.load(open(f'{W}/raw/plan_{band}_{h}.json'))
    name = f'{band}-{h}-{si:04d}.tar'
    out = f'{repo_dir(band, h)}/raw/{name}'
    part = f'{W}/raw/index_parts/{band}-{h}/s{si:04d}.json'
    if os.path.exists(part):
        return
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rows = []
    with tarfile.open(out + '.tmp', 'w', format=tarfile.PAX_FORMAT) as tf:
        for key, _ in p['shards'][si]:
            src = f'{BARE}/{key[:2]}/{key}.tar'
            try:
                st = os.stat(src)
            except FileNotFoundError:
                continue
            ti = tarfile.TarInfo(f'{key}.tar')
            ti.size, ti.mtime, ti.mode = st.st_size, int(st.st_mtime), 0o644
            h_ = hashlib.sha256()

            class Tee:
                def __init__(self, f):
                    self.f = f

                def read(self, n=-1):
                    b = self.f.read(n)
                    h_.update(b)
                    return b
            with open(src, 'rb') as f:
                tf.addfile(ti, Tee(f))
            m = tf.members[-1]
            rows.append(dict(key=key, member=f'{key}.tar', shard=f'raw/{name}', offset=m.offset_data, size=st.st_size,
                             sha256=h_.hexdigest(),
                             archived_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(st.st_mtime))))
            tf.members.clear()
    os.replace(out + '.tmp', out)
    os.makedirs(os.path.dirname(part), exist_ok=True)
    json.dump(rows, open(part + '.tmp', 'w'))
    os.replace(part + '.tmp', part)
    print('shard', band, h, si, len(rows), os.path.getsize(out), flush=True)


def index(band, h):
    p = json.load(open(f'{W}/raw/plan_{band}_{h}.json'))
    rows = []
    for si in range(len(p['shards'])):
        rows += json.load(open(f'{W}/raw/index_parts/{band}-{h}/s{si:04d}.json'))
    t = pa.Table.from_pylist(rows)
    c = crawl_rows(band, h).rename_columns(['key', 'repo', 'head', 'branch', 'fetched_at', 'n_pr_refs', 'n_pr_remote',
                                            'pack_bytes', 'crawl_tar_bytes', 'tier', 'stars', 'size_kb'])
    t = t.join(c, 'key', join_type='left outer')
    reserved = pa.array(sorted({l.strip().lower() for l in open(RESERVED) if l.strip()}), pa.string())
    t = t.append_column('source_ref', pc.binary_join_element_wise('github://', t['repo'], '@', t['head'], ''))
    t = t.append_column('in_e0c_reserved',
                        pc.fill_null(pc.is_in(pc.utf8_lower(t['repo']), value_set=reserved), False))
    t = t.sort_by('key').select(['repo', 'key', 'source_ref', 'head', 'branch', 'fetched_at', 'archived_at', 'n_pr_refs',
                                 'n_pr_remote', 'pack_bytes', 'size', 'crawl_tar_bytes', 'sha256', 'shard', 'member',
                                 'offset', 'tier', 'stars', 'size_kb', 'in_e0c_reserved'])
    out = f'{repo_dir(band, h)}/index/{band}-{h}.parquet'
    os.makedirs(os.path.dirname(out), exist_ok=True)
    pq.write_table(t, out + '.tmp', compression='zstd', row_group_size=100000)
    os.replace(out + '.tmp', out)
    st = dict(band=band, h=h, archives=t.num_rows, bytes=pc.sum(t['size']).as_py() or 0, shards=len(p['shards']),
              selected=p['selected'], pr_refs=pc.sum(t['n_pr_refs']).as_py() or 0,
              e0c=pc.sum(pc.cast(t['in_e0c_reserved'], pa.int64())).as_py() or 0,
              size_mismatch=pc.sum(pc.cast(pc.not_equal(t['size'], pc.fill_null(t['crawl_tar_bytes'], -1)),
                                           pa.int64())).as_py() or 0,
              plan_t=p['t'], t_min=pc.min(t['fetched_at']).as_py(), t_max=pc.max(t['fetched_at']).as_py())
    os.makedirs(W + '/stats/raw', exist_ok=True)
    json.dump(st, open(f'{W}/stats/raw/{band}-{h}.json', 'w'))
    print('index', st, flush=True)


if __name__ == '__main__':
    cmd, band, h = sys.argv[1], sys.argv[2], sys.argv[3]
    ok = (len(h) == 1 and h in '0123456789abcdef') or (len(h) == 2 and int(h, 16) % 4 == 0 and h == h.lower())
    assert band in BANDS and ok, (band, h)
    if cmd == 'plan':
        plan(band, h)
    elif cmd == 'shard':
        shard(band, h, int(sys.argv[4]))
    elif cmd == 'index':
        index(band, h)
