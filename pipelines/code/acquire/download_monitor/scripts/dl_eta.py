"""Download / extraction progress with ETA (Claude 623cf627, 2026-11-15; Han: "下载进度写一下ETA").

Each call appends one sample per item to <state>/eta_history.jsonl and reports, per item: done / total, the rate over the
last >= 20 minutes of samples (or over this call's own 90 s double sample when no older sample exists), and the ETA at
that rate. Items:
  swhdl roots (plan.jsonl + mirror/; bytes done = finished files + completed 1 GiB ranges of .part files), optionally
  split into named group sets that run on different login nodes;
  GH Archive style runs (done.jsonl of days with "ok": true against the day list).
Light on the login node: stats files, reads small JSON; no data is read.
usage: dl_eta.py STATE_DIR
"""
import glob, hashlib, json, os, pickle, sys, time
from pathlib import Path

RANGE = 1 << 30
SC = '/leonardo_scratch/large/userexternal/hwang004'
SWHDL = [
    # (name, root, groups or None for all)
    ('SWH graph: commits, repos, file index, graph core (login02)', SC + '/claude_swh_20261115/x2026-06-04', {'meta', 'history', 'content', 'graph_small'}),
    ('SWH graph: 2 label files + extra headers (login07)', SC + '/claude_swh_20261115/x2026-06-04', {'graph_labels', 'revision_extra_headers'}),
    ('SWH graph: directory_entry (login07 + login01 + login05)', SC + '/claude_swh_20261115/x2026-06-04', {'directory_entry'}),
    ('SWH contents table', SC + '/claude_swh_20261115/x2026-06-04-derived', None),
    ('HF commits/PRs (Locus, stack-v2-pr, Agentic-PR, CommitChronicle)', SC + '/claude_bulk_20261115', None),
    ('Extra sets (AIDev ASSERT SWE-rebench gh-code-2025 Gitee daVinci AgentPack MCMD COPPeR)', SC + '/claude_bulk2_20261116', None),
]
DAYRUNS = [
    ('GH Archive 2015-2026', sorted(glob.glob(SC + '/claude_gharchive_20261115/run*/')),  # run, run_p*, run_q* (v7 work sharing)
     SC + '/claude_gharchive_20261115/run/days_v1.txt'),
    ('OpenDigger 2026-09-06..11-12', SC + '/claude_gharchive_20261115/opendigger', SC + '/claude_gharchive_20261115/opendigger/days_od.txt'),
    ('GH Archive 2011-02-12..2014-12-31 (timeline format)', sorted(glob.glob(SC + '/claude_gharchive_20261115/run_qold*/')), SC + '/claude_gharchive_20261115/days_old.txt'),
]


# (name, done.jsonl glob, total: int or a JSONL file whose line count is the total). Distinct "repo" values count as done.
REPORUNS = [
    ('GitHub snapshot fetch t10 (codeload, serial job)', SC + '/claude_codedl_20261031/ghf/fetch/t10/done.jsonl', 766002),
    ('Snapshot fetch, registry tiers c* (low-star, renames resolved)', SC + '/claude_codedl_20261031/ghf/fetch/c*/done.jsonl',
     SC + '/claude_codedl_20261031/ghf/discover/c*/repos.jsonl'),
    # 2026-11-20: zero-star repos active since 2025-08 with >= 100 pushes (z100 serial + z100_1..4 login runners)
    ('Snapshot fetch, zero-star active tiers z100*', SC + '/claude_codedl_20261031/ghf/fetch/z100*/done.jsonl',
     SC + '/claude_codedl_20261031/ghf/discover/z100*/repos.jsonl'),
    ('ghhist phase 1: bare clones + PR refs (login nodes)', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/full/list_v1.jsonl', (None, ('"tier": "s3h1000"', '"tier": "s3s10"', '"tier": "s3h100"', '"tier": "zA"', '"tier": "ns3"', '"tier": "s3b"'))),
    # 2026-11-18: list_v2 (Stack v3 repos with > 1000 commits, tier s3h1000) runs in the same run dirs after list_v1
    ('ghhist list_v2: history of Stack v3 repos > 1000 commits', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/full/list_v2_s3h1000.jsonl', ('"tier": "s3h1000"', None)),
    # list_v4 (<= 100 commits, > 10 stars) runs mixed with list_v2 by stars (list_v24_mixed); list_v3 (> 100 commits) after
    ('ghhist list_v4: history of starred repos <= 100 commits', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/full/list_v4_s3s10.jsonl', ('"tier": "s3s10"', None)),
    ('ghhist list_v3: history of Stack v3 repos > 100 commits', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/full/list_v3_s3h100.jsonl', ('"tier": "s3h100"', None)),
    # 2026-11-22 repos Stack v3 lacks, found by licence search (copyleft first; Han: "Stack v3 没收的老仓库去做"); total = the
    # partial copyleft list until list_v6a/v6b are built
    ('ghhist copyleft repos Stack v3 lacks (list_v6a, 4.68M)', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/full/list_v6a_copyleft.jsonl', ('"tier": "ns3"', None)),
    # 2026-11-20 phase A (Han: "总github想办法搞下来"): zero-star repos active since 2025-08, not fetched, not in Stack v3;
    # 5M-row lists list_v5a_NN chained after list_v234_mixed on every login node (queue_next.sh ghseqm)
    ('ghhist phase A: zero-star repos active since 2025-08 (list_v5a_*)', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/full/list_v5a_[0-9]*.jsonl', ('"tier": "zA"', None)),
    # 2026-11-25 B: history of the small Stack v3 repos (2..100 commits, <= 10 stars), after phase A; total fixed (32 lists)
    ('ghhist B: history of small Stack v3 repos (list_v7b_*)', SC + '/claude_ghhist_20261115/full/run_*/done.jsonl',
     159249941, ('"tier": "s3b"', None)),
    ('Big repos > 1 GB: shallow HEAD clones (login05)', SC + '/claude_ghhist_20261115/bigshallow/run_*/done.jsonl',
     SC + '/claude_ghhist_20261115/bigdisc/repos.jsonl'),
]


_TOTALS = {}
STATE_DIR = '.'
COMPLETE = {}  # 2026-11-22: snapshot tiers whose every fetch dir has complete.json (rest = skipped big / 404)


def repo_progress(pattern, total, filt=(None, None)):
    must, must_not = filt
    seen = set()
    for f in glob.glob(pattern):
        for line in open(f):
            if must and must not in line:
                continue
            if must_not and any(x in line for x in ((must_not,) if isinstance(must_not, str) else must_not)):
                continue
            i = line.find('"repo": "')
            if i >= 0:
                seen.add(line[i + 9:line.index('"', i + 9)])
    if not isinstance(total, int):  # a file or a glob of files: their line count
        n = 0
        for f in glob.glob(total):
            st = os.stat(f)
            c = _TOTALS.get(f)
            if c and c[0] == st.st_size and c[1] == st.st_mtime:  # 2026-11-19: list files are static; cache counts
                n += c[2]; continue
            with open(f) as fh:
                k = sum(1 for _ in fh)
            _TOTALS[f] = [st.st_size, st.st_mtime, k]; n += k
        total = n
    return len(seen), total


def swhdl_progress(root, groups):
    done = tot = 0
    for line in open(os.path.join(root, 'plan.jsonl')):
        it = json.loads(line)
        if groups and it.get('group') not in groups:
            continue
        tot += it['size']
        dst = os.path.join(root, 'mirror', it['key'])
        try:
            if os.path.getsize(dst) == it['size']:
                done += it['size']; continue
        except OSError:
            pass
        rf = dst + '.part.ranges'
        if os.path.exists(rf):
            n = len(set(x for x in open(rf).read().split() if x.isdigit()))
            done += min(it['size'], n * RANGE)
    return done, tot


def day_progress(runs, days):
    want = [d.strip() for d in open(days) if d.strip()]
    ok = set()
    for run in ([runs] if isinstance(runs, str) else runs):
        f = os.path.join(run, 'done.jsonl')
        if not os.path.exists(f):
            continue
        for line in open(f):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get('ok'):
                ok.add(d['day'])
    return len(ok & set(want)), len(want)


def sample():
    out = {}
    for name, root, groups in SWHDL:
        if os.path.exists(os.path.join(root, 'plan.jsonl')):
            # 2026-11-24: finished mirrors are not re-stat'ed (tens of thousands of stats took minutes on a busy Lustre)
            ck = 'swhdl|%s|%s' % (root, ','.join(sorted(groups)) if groups else '*')
            c = _TOTALS.get(ck)
            if c and c[0] == c[1]:
                out[name] = (c[0], c[1]); continue
            out[name] = swhdl_progress(root, groups)
            _TOTALS[ck] = list(out[name])
    for name, run, days in DAYRUNS:
        if os.path.exists(days):
            out[name] = day_progress(run, days)
    # 2026-11-18: one pass per done.jsonl glob for all entries sharing it. 2026-11-22: incremental — per glob, the byte offset
    # read in each file and the distinct repos seen per entry (8-byte name hashes) persist in STATE_DIR, so a call reads only
    # new lines (full re-reads of millions of done lines pushed check.sh past its 300 s timeout)
    groups = {}
    for name, pattern, total, *filt in REPORUNS:
        groups.setdefault(pattern, []).append((name, total, filt[0] if filt else (None, None)))
    for pattern, ents in groups.items():
        files = glob.glob(pattern)
        if not files:
            continue
        nots = [(m, (mn,) if isinstance(mn, str) else (mn or ())) for _, _, (m, mn) in ents]
        sig = hashlib.sha1((pattern + '|' + json.dumps(nots)).encode()).hexdigest()[:16]
        # 2026-11-24: the seen-hash state lives in /dev/shm of the node that runs dl_eta (check.sh: login02); scratch I/O of
        # a ~100 MB pickle took minutes when Lustre was busy. Lost on reboot -> rebuilt once from the done files.
        shm = Path('/dev/shm/claude_eta_seen')
        try:
            shm.mkdir(exist_ok=True); sdir = shm
        except OSError:
            sdir = Path(STATE_DIR)
        sf = sdir / ('seen_%s.pkl' % sig)
        try:
            with open(sf, 'rb') as fh:
                stt = pickle.load(fh)
            if len(stt['seen']) != len(ents):
                raise ValueError
        except Exception:
            stt = dict(off={}, seen=[set() for _ in ents])
        for f in files:
            try:
                size = os.path.getsize(f)
            except OSError:
                continue
            off = stt['off'].get(f, 0)
            if size < off:  # truncated / replaced: start this glob over next call
                stt = dict(off={}, seen=[set() for _ in ents]); off = 0
            if size == off:
                continue
            with open(f, 'rb') as fh:
                fh.seek(off); data = fh.read(size - off)
            cut = data.rfind(b'\n') + 1
            stt['off'][f] = off + cut
            for line in data[:cut].decode('utf-8', 'replace').splitlines():
                i = line.find('"repo": "')
                if i < 0:
                    continue
                h = None
                for k, (must, mnot) in enumerate(nots):
                    if (must and must not in line) or any(x in line for x in mnot):
                        continue
                    if h is None:
                        h = int.from_bytes(hashlib.blake2b(line[i + 9:line.index('"', i + 9)].encode(), digest_size=8).digest(), 'little')
                    stt['seen'][k].add(h)
        tmp = sf.with_name(sf.name + '.tmp')
        with open(tmp, 'wb') as fh:
            pickle.dump(stt, fh, protocol=4)
        os.replace(tmp, sf)
        for k, (name, total, _) in enumerate(ents):
            out[name] = (len(stt['seen'][k]), repo_progress('/nonexistent', total)[1])
            if '/ghf/fetch/' in pattern:
                COMPLETE[name] = all(os.path.exists(os.path.join(os.path.dirname(f), 'complete.json')) for f in files)
    return out


def fmt_eta(sec):
    if sec is None:
        return 'ETA unknown (no progress in the window)'
    t = time.gmtime(time.time() + sec)
    h = sec / 3600
    return 'ETA %s (in %s)' % (time.strftime('%m-%d %H:%MZ', t), ('%.1f h' % h) if h < 48 else ('%.1f d' % (h / 24)))


def main():
    global STATE_DIR
    state = Path(sys.argv[1]); state.mkdir(parents=True, exist_ok=True); STATE_DIR = str(state)
    hist_f = state / 'eta_history.jsonl'
    hist = [json.loads(l) for l in hist_f.read_text().splitlines()] if hist_f.exists() else []
    tc = state / 'totals_cache.json'
    try:
        _TOTALS.update(json.loads(tc.read_text()))
    except (OSError, ValueError):
        pass
    now = time.time()
    cur = sample()
    old = [h for h in hist if now - h['t'] >= 20 * 60]
    ref = old[-1] if old else None
    if ref is None:  # first call: a second sample 90 s later gives a short-window rate
        time.sleep(90)
        ref = {'t': now, 'v': cur}
        now = time.time(); cur = sample()
    with open(hist_f, 'a') as f:
        f.write(json.dumps({'t': now, 'v': cur}) + '\n')
    win = now - ref['t']
    import builtins
    lines = []

    def print(s):  # noqa: A001 — also keep the report for the dashboard (2026-11-18: it re-ran dl_eta and timed out)
        lines.append(s); builtins.print(s)
    for name, (d, tot) in cur.items():
        d0 = (ref['v'].get(name) or [d, tot])[0]
        rate = (d - d0) / win if win > 0 else 0
        is_days = name.startswith(('GH Archive', 'OpenDigger'))
        is_repos = name in {r[0] for r in REPORUNS}
        left = tot - d
        eta = 0 if left <= 0 else (left / rate if rate > 0 else None)
        if is_repos:
            print('%-66s %7d / %7d repos (%5.1f%%) %6.0f repos/h over %.0f min  %s' % (
                name, d, tot, 100 * d / max(1, tot), rate * 3600, win / 60,
                'queued (list not built yet)' if tot == 0 else 'done' if left <= 0 else
                'complete (rest skipped big / gone)' if COMPLETE.get(name) else fmt_eta(eta)))
        elif is_days:
            print('%-66s %5d / %5d days (%5.1f%%)  %5.1f days/h over %.0f min  %s' % (
                name, d, tot, 100 * d / max(1, tot), rate * 3600, win / 60, 'done' if left <= 0 else fmt_eta(eta)))
        else:
            print('%-66s %7.2f / %7.2f TB (%5.1f%%)  %6.0f MB/s over %.0f min  %s' % (
                name, d / 1e12, tot / 1e12, 100 * d / max(1, tot), rate / 1e6, win / 60, 'done' if left <= 0 else fmt_eta(eta)))
    try:
        (state / 'totals_cache.json.tmp').write_text(json.dumps(_TOTALS)); os.replace(state / 'totals_cache.json.tmp', tc)
    except OSError:
        pass
    tmp = state / 'last_report.txt.tmp'
    tmp.write_text(''.join(l + '\n' for l in lines))
    os.replace(tmp, state / 'last_report.txt')


if __name__ == '__main__':
    main()
