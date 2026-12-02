"""Extension lists after the current queues (code-data session f92a5d38, 2026-11-17; Han: "能做尽量做吧").

  history  Stack v3 full metadata -> non-fork repositories with more than --min-commits commits, not in the ghhist list
           (case-insensitive), ordered by commit count desc -> ghhist list format (full_name, default_branch, stars, tier)
  zero     repo registry v2 -> active since 2025-08-07 (ClickHouse) with 0 stars and >= --min-pushes pushes, not in our
           snapshot tiers or bigdisc, ordered by pushes desc -> candidates format for build_tier.py --allow-unresolved
  phasea   zero list -> ghhist lists (tier zA) of repos not in any snapshot tier, bigdisc, ghhist list or Stack v3
  history_b Stack v3 small repos (2..100 commits, <= 10 stars) -> ghhist lists list_v7b_NNN (tier s3b), most commits first
  nos3     licence-search results (claude_copyleft_20261122/search_enum.py) -> ghhist list of repos Stack v3 lacks (tier ns3)
"""
import argparse, glob, json, os, sys
from pathlib import Path

SC = '/leonardo_scratch/large/userexternal/hwang004'


def _s3_task(args):
    import pyarrow.compute as pc, pyarrow.parquet as pq
    f, min_commits, max_commits, min_stars = args
    t = pq.read_table(f, columns=['repo_id', 'repo_path', 'github_metadata'])
    gm = t['github_metadata'].combine_chunks()
    cc = pc.struct_field(gm, 'commit_count'); fk = pc.struct_field(gm, 'is_fork')
    m = pc.and_(pc.greater(pc.fill_null(cc, 0), min_commits), pc.invert(pc.fill_null(fk, False)))
    if max_commits is not None:  # 2026-11-18: list_v4 = small (<= 100 commits) but starred repos
        m = pc.and_(m, pc.less_equal(pc.fill_null(cc, 0), max_commits))
    if min_stars:
        m = pc.and_(m, pc.greater_equal(pc.fill_null(pc.struct_field(gm, 'stars'), 0), min_stars))
    out = []
    for rid, name, c, br, st in zip(pc.filter(t['repo_id'], m).to_pylist(), pc.filter(t['repo_path'], m).to_pylist(), pc.filter(cc, m).to_pylist(),
                                    pc.filter(pc.struct_field(gm, 'branch'), m).to_pylist(), pc.filter(pc.struct_field(gm, 'stars'), m).to_pylist()):
        out.append((rid, name, c, br, st))
    return out


def history(a):
    import multiprocessing as mp
    have, have_ids = set(), set()
    for lst in a.ghhist_list.split(','):  # 2026-11-18: several lists (list_v1 + list_v2 when building list_v3)
        for l in open(lst):
            have.add(json.loads(l)['full_name'].lower())
    for f in glob.glob(SC + '/claude_codedl_20261031/ghf/discover/t*/repos.jsonl'):  # ids: renames since 2025-08
        for l in open(f):
            r = json.loads(l)
            if r.get('id') is not None:
                have_ids.add(int(r['id']))
    files = sorted(glob.glob(SC + '/lana/stack_v3_full_20261020/files/metadata/*.parquet'))
    rows = []
    with mp.get_context('fork').Pool(a.procs) as pool:
        for r in pool.imap_unordered(_s3_task, [(f, a.min_commits, a.max_commits, a.min_stars) for f in files]):
            rows += r
    seen, out, by_id = set(), [], 0
    rows = [r for r in rows if (r[2] or 0) <= 1_000_000]  # joke repositories with 1e7-1e8 generated commits
    for rid, name, c, br, st in sorted(rows, key=lambda x: (-(x[4] or 0), -(x[2] or 0))):  # stars, then commits
        k = name.lower()
        if k in have or k in seen:
            continue
        if rid is not None and int(rid) in have_ids:
            by_id += 1; continue
        seen.add(k)
        out.append(dict(full_name=name, repo_id=rid, default_branch=br, size_kb=None, stars=st, commit_count=c, tier=a.tier or ('s3h%d' % a.min_commits)))
    Path(a.out).write_text(''.join(json.dumps(r) + '\n' for r in out))
    print(json.dumps(dict(event='history', candidates=len(rows), new=len(out), excluded_by_repo_id=by_id, out=a.out)))


def _z_task(args):
    import pyarrow.compute as pc, pyarrow.parquet as pq
    f, min_pushes = args
    t = pq.read_table(f)
    if 'in_ch' not in t.column_names:
        return []
    m = pc.and_(t['in_ch'], pc.equal(pc.fill_null(t['ch_stars_all_time'], 0), 0))
    m = pc.and_(m, pc.greater_equal(pc.fill_null(t['ch_pushes_since'], 0), min_pushes))
    for c in ('in_ghf', 'in_big'):
        if c in t.column_names:
            m = pc.and_(m, pc.invert(t[c]))
    t = t.filter(m).select([c for c in ('repo', 'ch_name', 'ch_pushes_since', 'ch_last_push', 'ch_first_seen_any', 'in_s3', 'in_swh') if c in t.column_names])
    return t.to_pylist()


def zero(a):
    import multiprocessing as mp
    files = sorted(glob.glob(SC + '/claude_repo_registry_20261116/v2/registry/b*.parquet'))
    rows = []
    with mp.get_context('fork').Pool(a.procs) as pool:
        for r in pool.imap_unordered(_z_task, [(f, a.min_pushes) for f in files]):
            rows += r
    rows.sort(key=lambda r: -(r.get('ch_pushes_since') or 0))
    with open(a.out, 'w') as fo:
        for r in rows:
            fo.write(json.dumps(dict(full_name=r.get('ch_name') or r['repo'], stars=0, pushes_since=r.get('ch_pushes_since'),
                                     pushed_at=str(r.get('ch_last_push')), created_at=str(r.get('ch_first_seen_any')),
                                     in_s3=r.get('in_s3'), in_swh=r.get('in_swh'), default_branch=None, size_kb=None,
                                     source='clickhouse_active_zero_star')) + '\n')
    print(json.dumps(dict(event='zero', repos=len(rows), min_pushes=a.min_pushes, out=a.out)))


def phasea(a):
    """2026-11-20 (Han: "总github想办法搞下来"): phase A = zero-star repos active since 2025-08 that we have not fetched and
    that Stack v3 does not hold. Streams the zero list (already pushes desc), drops names in any snapshot tier (incl. old
    names), bigdisc and the ghhist lists; in_s3 rows go to a side file, not queued. Output: ghhist lists of --split rows."""
    import re
    G = SC + '/claude_codedl_20261031/ghf'; H = SC + '/claude_ghhist_20261115'
    have_tier, have_hist = set(), set()
    for f in glob.glob(G + '/discover/*/repos.jsonl') + [H + '/bigdisc/repos.jsonl']:
        for l in open(f):
            r = json.loads(l)
            for k in ('full_name', 'old_name'):
                if r.get(k):
                    have_tier.add(r[k].lower())
    for f in a.ghhist_lists.split(','):
        for l in open(f):
            i = l.find('"full_name": "'); have_hist.add(l[i + 14:l.index('"', i + 14)].lower())
    st = dict(event='phasea', total=0, in_tier=0, in_ghhist=0, in_s3=0, kept=0, files=[], kept_by_pushes={})
    buckets = [(100, '>=100'), (30, '30-99'), (10, '10-29'), (5, '5-9'), (2, '2-4'), (1, '1')]
    out_i, n_in, fo = 0, 0, None
    side = open(a.out_prefix + '_in_s3.jsonl', 'w')
    for l in open(a.zero_list):
        st['total'] += 1
        r = json.loads(l); k = r['full_name'].lower()
        if k in have_tier:
            st['in_tier'] += 1; continue
        if k in have_hist:
            st['in_ghhist'] += 1; continue
        if r.get('in_s3'):
            st['in_s3'] += 1; side.write(l); continue
        if fo is None or n_in >= a.split:
            if fo:
                fo.close()
            out_i += 1; n_in = 0
            fo = open('%s_%02d.jsonl' % (a.out_prefix, out_i), 'w'); st['files'].append(fo.name)
        p = r.get('pushes_since') or 0
        b = next(lab for lo, lab in buckets if p >= lo) if p >= 1 else '0'
        st['kept_by_pushes'][b] = st['kept_by_pushes'].get(b, 0) + 1
        fo.write(json.dumps(dict(full_name=r['full_name'], default_branch=None, size_kb=None, stars=0, pushes_since=p,
                                 pushed_at=r.get('pushed_at'), created_at=r.get('created_at'), tier=a.tier)) + '\n')
        n_in += 1; st['kept'] += 1
    if fo:
        fo.close()
    side.close()
    st['have_tier'] = len(have_tier); st['have_hist'] = len(have_hist)
    Path(a.out_prefix + '_stats.json').write_text(json.dumps(st, indent=1))
    print(json.dumps(st))


def nos3(a):
    """2026-11-22 (Han: "Stack v3 没收的老仓库...去做", "不用管许可，全都下载"): repos found by licence search (search_enum.py)
    that Stack v3 lacks. Drops forks / empty repos, names already in a snapshot tier, bigdisc, a ghhist list or a phase A
    list, and Stack v3 repos (by lower-case name or by repo id, so renames match). Ordered by stars, then last push."""
    import pyarrow.parquet as pq, ctypes
    try:
        ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)  # THP off (login-type nodes: allocation time in the kernel)
    except Exception:
        pass
    G = SC + '/claude_codedl_20261031/ghf'; H = SC + '/claude_ghhist_20261115'
    st = dict(event='nos3', read=0, dup=0, fork=0, empty=0, by_lic={})
    cand, ids = {}, {}
    lic_files = []
    for lic in a.licenses.split(','):  # 2026-11-22: plus parallel streams of the same licence (<lic>__rev.repos.jsonl)
        lic_files += [(lic, f) for f in [Path(a.enum_dir) / (lic + '.repos.jsonl')] + sorted(Path(a.enum_dir).glob(lic + '__*.repos.jsonl')) if f.exists()]
    for lic, f in lic_files:
        for l in open(f):
            try:
                g = json.loads(l)
            except ValueError:
                continue
            st['read'] += 1
            k = g['nameWithOwner'].lower()
            if k in cand:
                st['dup'] += 1; continue
            if g.get('isFork'):  # search excludes forks; the field is absent in name/stars/size-only results
                st['fork'] += 1; continue
            if g.get('isEmpty') or ('defaultBranchRef' in g and not g['defaultBranchRef']):
                st['empty'] += 1; continue
            g['_lic'] = lic; cand[k] = g
            if g.get('databaseId'):
                ids[int(g['databaseId'])] = k
    st['candidates'] = len(cand)
    drop = {}

    def mark(k, why):
        if k in cand and k not in drop:
            drop[k] = why
    for f in glob.glob(G + '/discover/*/repos.jsonl') + [H + '/bigdisc/repos.jsonl']:
        for l in open(f):
            r = json.loads(l)
            for kk in ('full_name', 'old_name'):
                if r.get(kk):
                    mark(r[kk].lower(), 'tier')
    for f in a.ghhist_lists.split(',') + sorted(glob.glob(SC + '/claude_repo_registry_20261116/v2/list_v5a_[0-9]*.jsonl')):
        for l in open(f):
            i = l.find('"full_name": "'); mark(l[i + 14:l.index('"', i + 14)].lower(), 'list')
    for f in sorted(glob.glob(SC + '/claude_repo_registry_20261116/v2/registry/b*.parquet')):
        t = pq.read_table(f, columns=['repo', 'in_s3', 's3_repo_id'])
        for k, ins3, rid in zip(t['repo'].to_pylist(), t['in_s3'].to_pylist(), t['s3_repo_id'].to_pylist()):
            if not ins3:
                continue
            if k in cand:
                mark(k, 's3')
            if rid is not None and int(rid) in ids:
                mark(ids[int(rid)], 's3_id')
    for why in drop.values():
        st['drop_' + why] = st.get('drop_' + why, 0) + 1
    keep = [g for k, g in cand.items() if k not in drop]
    keep.sort(key=lambda g: str(g.get('pushedAt') or ''), reverse=True)  # recent pushes first within a star count
    keep.sort(key=lambda g: -(g.get('stargazerCount') or 0))
    with open(a.out + '.tmp', 'w') as fo:
        for g in keep:
            st['by_lic'][g['_lic']] = st['by_lic'].get(g['_lic'], 0) + 1
            fo.write(json.dumps(dict(full_name=g['nameWithOwner'], repo_id=g.get('databaseId'), default_branch=(g.get('defaultBranchRef') or {}).get('name'),
                                     size_kb=g.get('diskUsage'), stars=g.get('stargazerCount') or 0,
                                     language=(g.get('primaryLanguage') or {}).get('name'), license=(g.get('licenseInfo') or {}).get('spdxId'),
                                     archived=g.get('isArchived'), pushed_at=g.get('pushedAt'), created_at=g.get('createdAt'), tier=a.tier)) + '\n')
    os.replace(a.out + '.tmp', a.out)
    st['kept'] = len(keep); st['kept_kb'] = sum(g.get('diskUsage') or 0 for g in keep)
    Path(a.out + '.stats.json').write_text(json.dumps(st, indent=1))
    print(json.dumps(st))


def _b_task(args):
    """One Stack v3 metadata file -> tmp jsonl of non-fork repos with min_commits < commits <= max_commits, stars <= max_stars."""
    import pyarrow.compute as pc, pyarrow.parquet as pq
    f, min_commits, max_commits, max_stars, tmpdir = args
    out = Path(tmpdir) / (Path(f).stem + '.jsonl')
    if out.exists():
        return str(out), -1
    t = pq.read_table(f, columns=['repo_id', 'repo_path', 'github_metadata'])
    gm = t['github_metadata'].combine_chunks()
    cc = pc.fill_null(pc.struct_field(gm, 'commit_count'), 0)
    m = pc.and_(pc.greater(cc, min_commits), pc.less_equal(cc, max_commits))
    m = pc.and_(m, pc.invert(pc.fill_null(pc.struct_field(gm, 'is_fork'), False)))
    m = pc.and_(m, pc.less_equal(pc.fill_null(pc.struct_field(gm, 'stars'), 0), max_stars))
    n = 0
    with open(str(out) + '.tmp', 'w') as fo:
        for rid, name, c, br, st in zip(pc.filter(t['repo_id'], m).to_pylist(), pc.filter(t['repo_path'], m).to_pylist(),
                                        pc.filter(cc, m).to_pylist(), pc.filter(pc.struct_field(gm, 'branch'), m).to_pylist(),
                                        pc.filter(pc.struct_field(gm, 'stars'), m).to_pylist()):
            fo.write(json.dumps(dict(full_name=name, repo_id=rid, default_branch=br, size_kb=None, stars=st, commit_count=c)) + '\n')
            n += 1
    os.replace(str(out) + '.tmp', out)
    return str(out), n


def history_b(a):
    """2026-11-25 (Han: "补历史要 2-3 个月 也要做"): B = commit / PR history of the small Stack v3 repos whose HEAD Stack v3
    already holds: non-fork, min_commits < commits <= max_commits (default 2..100; a 1-commit repo's only diff is its HEAD),
    stars <= max_stars, not in a ghhist list (by name) or the t tiers (by repo id). Streams: per-file tmp jsonl (resumable)
    -> one bin per commit count -> lists of --split rows, most commits first (tier s3b)."""
    import multiprocessing as mp
    have, have_ids = set(), set()
    for lst in a.ghhist_list.split(','):
        for l in open(lst):
            i = l.find('"full_name": "'); have.add(l[i + 14:l.index('"', i + 14)].lower())
    for f in glob.glob(SC + '/claude_codedl_20261031/ghf/discover/t*/repos.jsonl'):
        for l in open(f):
            r = json.loads(l)
            if r.get('id') is not None:
                have_ids.add(int(r['id']))
    out = Path(a.out_dir); tmp = out / 'tmp'; bins = out / 'bins'
    tmp.mkdir(parents=True, exist_ok=True); bins.mkdir(exist_ok=True)
    files = sorted(glob.glob(SC + '/lana/stack_v3_full_20261020/files/metadata/*.parquet'))
    st = dict(event='history_b', files=len(files), rows=0, in_list=0, by_id=0, kept=0, by_commits={})
    with mp.get_context('fork').Pool(a.procs) as pool:
        tmpfiles = [r[0] for r in pool.imap_unordered(_b_task, [(f, a.min_commits, a.max_commits, a.max_stars, str(tmp)) for f in files])]
    fh = {}
    for tf in sorted(tmpfiles):
        for l in open(tf):
            st['rows'] += 1
            i = l.find('"full_name": "'); name = l[i + 14:l.index('"', i + 14)]
            if name.lower() in have:
                st['in_list'] += 1; continue
            j = l.find('"repo_id": ')
            try:
                rid = int(l[j + 11:l.index(',', j + 11)])
            except ValueError:
                rid = None
            if rid is not None and rid in have_ids:
                st['by_id'] += 1; continue
            k = l.rfind('"commit_count": '); c = int(l[k + 16:l.index('}', k + 16)])
            if c not in fh:
                fh[c] = open(bins / ('c%03d.jsonl' % c), 'w')
            fh[c].write(l[:-2] + ', "tier": "%s"}\n' % a.tier)
            st['kept'] += 1; st['by_commits'][c] = st['by_commits'].get(c, 0) + 1
    for f in fh.values():
        f.close()
    n_out, n_in, fo = 0, 0, None
    for c in sorted(fh, reverse=True):
        for l in open(bins / ('c%03d.jsonl' % c)):
            if fo is None or n_in >= a.split:
                if fo:
                    fo.close(); os.replace(fo.name, fo.name[:-4])
                n_out += 1; n_in = 0
                fo = open(str(out / ('list_v7b_%03d.jsonl.tmp' % n_out)), 'w')
            fo.write(l); n_in += 1
    if fo:
        fo.close(); os.replace(fo.name, fo.name[:-4])
    st['lists'] = n_out
    (out / 'stats.json').write_text(json.dumps(st, indent=1))
    print(json.dumps({k: v for k, v in st.items() if k != 'by_commits'}))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    h = sub.add_parser('history'); h.add_argument('--ghhist-list', required=True); h.add_argument('--min-commits', type=int, default=1000)
    h.add_argument('--max-commits', type=int, default=None); h.add_argument('--min-stars', type=int, default=0); h.add_argument('--tier', default=None)
    h.add_argument('--out', required=True); h.add_argument('--procs', type=int, default=32)
    z = sub.add_parser('zero'); z.add_argument('--min-pushes', type=int, default=100); z.add_argument('--out', required=True)
    z.add_argument('--procs', type=int, default=16)
    pa = sub.add_parser('phasea'); pa.add_argument('--zero-list', required=True); pa.add_argument('--ghhist-lists', required=True)
    pa.add_argument('--out-prefix', required=True); pa.add_argument('--split', type=int, default=5_000_000); pa.add_argument('--tier', default='zA')
    ns = sub.add_parser('nos3'); ns.add_argument('--enum-dir', required=True); ns.add_argument('--licenses', required=True)
    ns.add_argument('--ghhist-lists', required=True); ns.add_argument('--out', required=True); ns.add_argument('--tier', default='ns3')
    hb = sub.add_parser('history_b'); hb.add_argument('--ghhist-list', required=True); hb.add_argument('--out-dir', required=True)
    hb.add_argument('--min-commits', type=int, default=1); hb.add_argument('--max-commits', type=int, default=100)
    hb.add_argument('--max-stars', type=int, default=10); hb.add_argument('--split', type=int, default=5_000_000)
    hb.add_argument('--tier', default='s3b'); hb.add_argument('--procs', type=int, default=32)
    a = ap.parse_args()
    dict(history=history, zero=zero, phasea=phasea, nos3=nos3, history_b=history_b)[a.cmd](a)


if __name__ == '__main__':
    main()
