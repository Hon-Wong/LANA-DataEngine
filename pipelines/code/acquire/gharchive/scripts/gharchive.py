"""GH Archive -> pull-request and issue text (Claude 623cf627, 2026-11-15).

Han (2026-11-15): "第二步去做吧" = download GH Archive and extract PR / issue text (titles, descriptions, reviews,
review comments with their diff hunks, issue threads). No GitHub token or API is used: data.gharchive.org serves one
gzip JSON file per hour.

Probe (2026-11-15, one hour per sample year): up to about 2025-09 PullRequestEvent carries the full pull_request object
(title, body, merged, merged_at, base/head sha, additions ...). In 2025-11 and 2026-10 it is cut to {base, head, id,
number, url}: titles and descriptions of later PRs are not in GH Archive. Review comments (body, diff_hunk, path),
reviews and issues keep their text. 2026-10 hours hold ~3k events instead of ~150k (coverage collapsed; no PushEvent).

  worker  one UTC day: for each hour download -> stream -> keep the five event families -> delete the hour file;
          then write <out>/events/<YYYY>/<YYYY-MM-DD>.<family>.parquet (zstd) and print one JSON stats line.
  driver  a list of days, N workers as separate processes (login-node CPU limit is per process), resumable via
          done.jsonl, STOP file honoured.
  days    writes a day list in the priority order chosen for this run.

Personal data: user logins, emails and names are not kept. The event actor and the comment / PR author are kept only
as a salted hash (to tell the PR author from reviewers inside one thread) plus author_association.
"""
import argparse, datetime, gzip, hashlib, json, os, subprocess, sys, time
from pathlib import Path

FAMILIES = {
    'PullRequestEvent': 'pr',
    'PullRequestReviewEvent': 'review',
    'PullRequestReviewCommentEvent': 'review_comment',
    'IssuesEvent': 'issue',
    'IssueCommentEvent': 'issue_comment',
}
SALT = b'claude_gharchive_20261115'
TEXT_CAP = 200_000
# GHA_URL: another archive with the same hourly file names, e.g. OpenDigger's mirror (2026-11-15)
URL = os.environ.get('GHA_URL', 'https://data.gharchive.org/%s-%d.json.gz')


def _no_thp():
    """2026-11-16: disable transparent huge pages for this process and its children (prctl PR_SET_THP_DISABLE = 41,
    inherited across fork and execve). The login nodes run THP=always after ~11 days of uptime; allocations there spent
    most of their time in the kernel: one GH Archive pr merge took 493 s wall / 342 s sys with THP and 26 s / 6 s without."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(41, 1, 0, 0, 0)
    except Exception:
        pass


_no_thp()


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def uh(user):
    if not isinstance(user, dict):
        return None
    if user.get('id') is None:  # 2012-2014 timeline events carry logins, not ids (v8)
        return hashlib.sha256(SALT + b'login:' + str(user['login']).encode()).hexdigest()[:16] if user.get('login') else None
    return hashlib.sha256(SALT + str(user['id']).encode()).hexdigest()[:16]


def normalize_old(ev):
    """v8 (2026-11-17): GH Archive 2011-2014 (GitHub timeline API) -> the modern shape extract() reads.
    2012-2014: 'repository' {owner, name, id} instead of 'repo', 'actor' is a login string, no event id;
    IssuesEvent / IssueCommentEvent carry only ids (no text); PR objects and review comments keep their text."""
    if 'repo' not in ev and isinstance(ev.get('repository'), dict):
        r = ev['repository']
        name = r.get('full_name') or ('%s/%s' % (r.get('owner'), r.get('name')) if r.get('owner') and r.get('name') else None)
        ev['repo'] = dict(name=name, id=r.get('id'))
    if isinstance(ev.get('actor'), str):
        ev['actor'] = dict(login=ev['actor'], id=None)
    if ev.get('id') is None:
        ev['id'] = 'h' + hashlib.sha1(json.dumps(ev, sort_keys=True, default=str).encode()).hexdigest()[:20]
    pl = ev.get('payload')
    if isinstance(pl, dict):
        for k in ('issue', 'comment', 'pull_request', 'review'):
            if k in pl and not isinstance(pl[k], dict):
                pl[k + '_ref'] = pl.pop(k)
    return ev


def cap(s):
    if not isinstance(s, str):
        return None
    return s[:TEXT_CAP]


def labels(x):
    try:
        return json.dumps([l.get('name') for l in (x or []) if isinstance(l, dict)])
    except Exception:
        return None


def g(d, *ks):
    for k in ks:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def extract(ev):
    t = ev.get('type')
    fam = FAMILIES.get(t)
    if not fam:
        return None, None
    ev = normalize_old(ev)
    pl = ev.get('payload') or {}
    base = dict(event_id=str(ev.get('id')), created_at=ev.get('created_at'), repo=g(ev, 'repo', 'name'),
                repo_id=g(ev, 'repo', 'id'), actor_h=uh(ev.get('actor')), action=pl.get('action'))
    if fam in ('pr', 'review', 'review_comment'):
        pr = pl.get('pull_request') or {}
        base.update(number=pl.get('number') or pr.get('number'), pr_id=pr.get('id'),
                    pr_title=cap(pr.get('title')), pr_body=cap(pr.get('body')), pr_state=pr.get('state'),
                    pr_author_h=uh(pr.get('user')), base_ref=g(pr, 'base', 'ref'), base_sha=g(pr, 'base', 'sha'),
                    head_ref=g(pr, 'head', 'ref'), head_sha=g(pr, 'head', 'sha'), head_repo=g(pr, 'head', 'repo', 'full_name'),
                    pr_full=('title' in pr))
    if fam == 'pr':
        pr = pl.get('pull_request') or {}
        base.update(merged=pr.get('merged'), merged_at=pr.get('merged_at'), pr_created_at=pr.get('created_at'),
                    closed_at=pr.get('closed_at'), merge_commit_sha=pr.get('merge_commit_sha'), draft=pr.get('draft'),
                    additions=pr.get('additions'), deletions=pr.get('deletions'), changed_files=pr.get('changed_files'),
                    commits=pr.get('commits'), comments=pr.get('comments'), review_comments=pr.get('review_comments'),
                    author_association=pr.get('author_association'), labels=labels(pr.get('labels')))
    elif fam == 'review':
        rv = pl.get('review') or {}
        base.update(review_id=rv.get('id'), review_state=rv.get('state'), review_body=cap(rv.get('body')),
                    commit_id=rv.get('commit_id'), submitted_at=rv.get('submitted_at'), author_h=uh(rv.get('user')),
                    author_association=rv.get('author_association'))
    elif fam == 'review_comment':
        cm = pl.get('comment') or {}
        if base.get('number') is None:  # timeline events (< 2015): the PR number only appears in the comment's PR link
            import re as _re
            link = cm.get('pull_request_url') or g(cm, '_links', 'pull_request', 'href') or ''
            m = _re.search(r'/pulls?/(\d+)', link)
            base['number'] = int(m.group(1)) if m else None
        base.update(comment_id=cm.get('id'), body=cap(cm.get('body')), diff_hunk=cap(cm.get('diff_hunk')), path=cm.get('path'),
                    commit_id=cm.get('commit_id'), original_commit_id=cm.get('original_commit_id'), line=cm.get('line'),
                    original_line=cm.get('original_line'), position=cm.get('position'),
                    original_position=cm.get('original_position'), in_reply_to_id=cm.get('in_reply_to_id'),
                    review_id=cm.get('pull_request_review_id'), comment_created_at=cm.get('created_at'),
                    author_h=uh(cm.get('user')), author_association=cm.get('author_association'))
    elif fam in ('issue', 'issue_comment'):
        iss = pl.get('issue') or {}
        base.update(number=iss.get('number') or pl.get('number'), issue_id=iss.get('id') or pl.get('issue_ref') or pl.get('issue_id'), title=cap(iss.get('title')), issue_body=cap(iss.get('body')),
                    state=iss.get('state'), state_reason=iss.get('state_reason'), is_pr=('pull_request' in iss),
                    issue_author_h=uh(iss.get('user')), issue_created_at=iss.get('created_at'), closed_at=iss.get('closed_at'),
                    comments=iss.get('comments'), labels=labels(iss.get('labels')),
                    issue_author_association=iss.get('author_association'))
        if fam == 'issue_comment':
            cm = pl.get('comment') or {}
            base.update(comment_id=cm.get('id'), body=cap(cm.get('body')), comment_created_at=cm.get('created_at'),
                        author_h=uh(cm.get('user')), author_association=cm.get('author_association'))
    return fam, base


def download(url, dst):
    for attempt in range(4):
        r = subprocess.run(['curl', '-sS', '-f', '-L', '--max-time', '900', '--retry', '2', '-o', str(dst), '-w', '%{http_code}', url],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
        code = r.stdout.decode().strip()
        if r.returncode == 0:
            return 'ok', code
        if code == '404':
            return 'missing', code
        time.sleep(10 * (attempt + 1))
    return 'failed', code + ' ' + r.stderr.decode('utf-8', 'replace').strip()[-200:]


S_STR, S_INT, S_BOOL = 'string', 'int64', 'bool'
COMMON = [('event_id', S_STR), ('created_at', S_STR), ('repo', S_STR), ('repo_id', S_INT), ('actor_h', S_STR), ('action', S_STR)]
PRB = [('number', S_INT), ('pr_id', S_INT), ('pr_title', S_STR), ('pr_body', S_STR), ('pr_state', S_STR), ('pr_author_h', S_STR),
       ('base_ref', S_STR), ('base_sha', S_STR), ('head_ref', S_STR), ('head_sha', S_STR), ('head_repo', S_STR), ('pr_full', S_BOOL)]
ISB = [('number', S_INT), ('issue_id', S_INT), ('title', S_STR), ('issue_body', S_STR), ('state', S_STR), ('state_reason', S_STR),
       ('is_pr', S_BOOL), ('issue_author_h', S_STR), ('issue_created_at', S_STR), ('closed_at', S_STR), ('comments', S_INT),
       ('labels', S_STR), ('issue_author_association', S_STR)]
SCHEMA = {
    'pr': COMMON + PRB + [('merged', S_BOOL), ('merged_at', S_STR), ('pr_created_at', S_STR), ('closed_at', S_STR),
                          ('merge_commit_sha', S_STR), ('draft', S_BOOL), ('additions', S_INT), ('deletions', S_INT),
                          ('changed_files', S_INT), ('commits', S_INT), ('comments', S_INT), ('review_comments', S_INT),
                          ('author_association', S_STR), ('labels', S_STR)],
    'review': COMMON + PRB + [('review_id', S_INT), ('review_state', S_STR), ('review_body', S_STR), ('commit_id', S_STR),
                              ('submitted_at', S_STR), ('author_h', S_STR), ('author_association', S_STR)],
    'review_comment': COMMON + PRB + [('comment_id', S_INT), ('body', S_STR), ('diff_hunk', S_STR), ('path', S_STR),
                                      ('commit_id', S_STR), ('original_commit_id', S_STR), ('line', S_INT),
                                      ('original_line', S_INT), ('position', S_INT), ('original_position', S_INT),
                                      ('in_reply_to_id', S_INT), ('review_id', S_INT), ('comment_created_at', S_STR),
                                      ('author_h', S_STR), ('author_association', S_STR)],
    'issue': COMMON + ISB,
    'issue_comment': COMMON + ISB + [('comment_id', S_INT), ('body', S_STR), ('comment_created_at', S_STR), ('author_h', S_STR),
                                     ('author_association', S_STR)],
}


def arrow_schema(fam):
    import pyarrow as pa
    T = {S_STR: pa.string(), S_INT: pa.int64(), S_BOOL: pa.bool_()}
    return pa.schema([(k, T[v]) for k, v in SCHEMA[fam]])


def coerce(row, fam):
    out = {}
    for k, t in SCHEMA[fam]:
        v = row.get(k)
        if v is None:
            out[k] = None
        elif t == S_INT:
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                out[k] = None
        elif t == S_BOOL:
            out[k] = bool(v)
        else:
            out[k] = v if isinstance(v, str) else str(v)
    return out


def hour(a):
    """One hour in its own process (the login node's CPU limit is per process): download, parse, write hour tables."""
    import io, pyarrow as pa, pyarrow.parquet as pq
    pa.set_cpu_count(1); pa.set_io_thread_count(1)  # v7a (2026-11-16): one thread, as merge() since v6
    t0 = time.time()
    tmp = Path(a.out) / 'tmp' / a.day
    tmp.mkdir(parents=True, exist_ok=True)
    f = tmp / ('%02d.json.gz' % a.h)
    st = dict(day=a.day, h=a.h, ok=False, events=0, kept=0, gz_bytes=0, bad_lines=0)
    res, code = download(URL % (a.day, a.h), f)
    if res != 'ok':
        st['result'] = res; st['code'] = code
        return st
    st['gz_bytes'] = f.stat().st_size
    rows = {x: [] for x in FAMILIES.values()}
    old_fmt = a.day < '2015-01-01'
    try:
        zp = subprocess.Popen(['gzip', '-dc', str(f)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
        with io.TextIOWrapper(zp.stdout, encoding='utf-8', errors='replace') as fh:
            for line in fh:
                st['events'] += 1
                head = line if old_fmt else line[:120]  # timeline events (< 2015) put "type" at the end of the line
                if '"type":"PullRequest' not in head and '"type":"Issue' not in head:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    st['bad_lines'] += 1; continue
                fam, row = extract(ev)
                if fam:
                    rows[fam].append(coerce(row, fam)); st['kept'] += 1
        if zp.wait() != 0:
            st['result'] = 'failed'; st['code'] = 'gzip rc=%d %s' % (zp.returncode, zp.stderr.read().decode('utf-8', 'replace')[-100:])
            return st
        for fam, rs in rows.items():
            t = pa.Table.from_pylist(rs, schema=arrow_schema(fam))
            tmpf = tmp / ('.%02d.%s.parquet.tmp' % (a.h, fam))
            pq.write_table(t, tmpf, compression='zstd')
            os.replace(tmpf, tmp / ('%02d.%s.parquet' % (a.h, fam)))
        st['ok'] = True; st['result'] = 'ok'
        C_tmp = tmp / ('.%02d.stats.json.tmp' % a.h)
        C_tmp.write_text(json.dumps(st))
        os.replace(C_tmp, tmp / ('%02d.stats.json' % a.h))
    finally:
        f.unlink(missing_ok=True)
        st['sec'] = round(time.time() - t0, 1)
        st['cpu_sec'] = round(sum(os.times()[:2]), 1)
    return st


def worker(a):
    """One UTC day: 24 hour processes in sequence, then one table per family."""
    import pyarrow as pa, pyarrow.parquet as pq
    t0 = time.time()
    root = Path(a.out)
    day = a.day
    outdir = root / 'events' / day[:4]
    outdir.mkdir(parents=True, exist_ok=True)
    tmp = root / 'tmp' / day
    fams = list(FAMILIES.values())
    if tmp.exists():  # leftovers of a killed attempt: keep finished hour tables (written atomically), drop the rest
        import re as _re
        keep = _re.compile(r'\d\d\.(%s|stats)\.(parquet|json)$' % '|'.join(fams))
        for f in tmp.glob('*'):
            if not keep.fullmatch(f.name):
                f.unlink()
    tmp.mkdir(parents=True, exist_ok=True)
    st = dict(day=day, ok=False, hours_ok=0, hours_missing=[], hours_failed=[], events=0, kept=0, gz_bytes=0,
              bad_lines=0, max_hour_cpu=0.0, t=now(), version=2)
    me, py = os.path.abspath(__file__), sys.executable
    iso = [] if os.environ.get('GHA_NO_ISOLATE') == '1' else ['-I']
    try:
        for h in range(a.hours):  # 24 except in tests
            if all((tmp / ('%02d.%s.parquet' % (h, fam))).exists() for fam in fams):
                hs = {}
                sf = tmp / ('%02d.stats.json' % h)
                if sf.exists():
                    hs = json.loads(sf.read_text())
                st['hours_ok'] += 1
                st['hours_reused'] = st.get('hours_reused', 0) + 1
                for k in ('events', 'kept', 'gz_bytes', 'bad_lines'):
                    st[k] += hs.get(k, 0)
                continue
            r = subprocess.run([py] + iso + [me, 'hour', '--out', str(root), '--day', day, '--h', str(h)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=3600)
            try:
                hs = json.loads(r.stdout.decode('utf-8', 'replace').strip().split('\n')[-1])
            except Exception:
                hs = dict(ok=False, result='failed', code='rc=%s %s' % (r.returncode, r.stderr.decode('utf-8', 'replace')[-200:]))
            if hs.get('result') == 'missing':
                st['hours_missing'].append(h); continue
            if not hs.get('ok'):
                st['hours_failed'].append([h, hs.get('code')]); continue
            st['hours_ok'] += 1
            for k in ('events', 'kept', 'gz_bytes', 'bad_lines'):
                st[k] += hs.get(k, 0)
            st['max_hour_cpu'] = max(st['max_hour_cpu'], hs.get('cpu_sec', 0))
        if st['hours_failed']:
            st['error'] = 'hours failed; day not written'
            return st
        counts, split = {}, {}
        hours_only = (root / 'MERGE_HOURS').exists()  # v7c: OpenDigger days are too big to merge on loaded login nodes
        for fam in fams:  # each family merged in its own process (CPU limit per process; OpenDigger days are large)
            ms = dict(ok=False, error='MERGE_HOURS') if hours_only else run_merge(py, iso, me, root, day, fam, None)
            if not ms.get('ok') and hours_only:
                pr = [dict(ok=False, error='MERGE_HOURS')]
            elif not ms.get('ok'):  # v6: retry as N_SPLIT hour-range part files, each in its own process
                pr = [run_merge(py, iso, me, root, day, fam, '%d/%d' % (k, N_SPLIT)) for k in range(N_SPLIT)]
            if not ms.get('ok'):
                first_err = ms.get('error')
                bad = [x.get('error') for x in pr if not x.get('ok')]
                if bad:  # v7b: last resort without CPU: the hour tables themselves become the day's part files
                    for f in list(outdir.glob('%s.%s.part*of*.parquet' % (day, fam))) + [outdir / ('%s.%s.parquet' % (day, fam))]:
                        if f.exists():
                            f.unlink()  # parts of the failed split / a whole-day file of an earlier attempt
                    n_rows = 0
                    import pyarrow.parquet as pq
                    for hf in sorted(tmp.glob('[0-9][0-9].%s.parquet' % fam)):
                        n_rows += pq.ParquetFile(hf).metadata.num_rows
                        os.replace(hf, outdir / ('%s.%s.h%s.parquet' % (day, fam, hf.name[:2])))
                    ms = dict(ok=True, rows=n_rows)
                    split[fam] = dict(n='hours', first_error=first_err, split_error=bad[0])
                else:
                    ms = dict(ok=True, rows=sum(x['rows'] for x in pr))
                    split[fam] = dict(n=N_SPLIT, first_error=first_err)
            else:
                for f in list(outdir.glob('%s.%s.part*of*.parquet' % (day, fam))) + list(outdir.glob('%s.%s.h[0-9][0-9].parquet' % (day, fam))):
                    f.unlink()  # stale parts / hour files of an earlier attempt
            counts[fam] = ms['rows']
        st['counts'] = counts
        if split:
            st['split'] = split
        st['ok'] = True
    except Exception as e:
        st['error'] = '%s: %s' % (type(e).__name__, str(e)[:300])
    finally:
        if st['ok']:  # v6: a failed day keeps its finished hour tables for the rerun
            try:
                for f in tmp.glob('*'):
                    f.unlink()
                tmp.rmdir()
            except Exception:
                pass
        st['sec'] = round(time.time() - t0, 1)
        st['cpu_sec_self'] = round(sum(os.times()[:2]), 1)
        st['code_version'] = 'v6'
    return st


N_SPLIT = 4


def run_merge(py, iso, me, root, day, fam, part):
    cmd = [py] + iso + [me, 'merge', '--out', str(root), '--day', day, '--family', fam]
    if part:
        cmd += ['--part', part]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=3600)
    try:
        return json.loads(r.stdout.decode('utf-8', 'replace').strip().split('\n')[-1])
    except Exception:
        return dict(ok=False, error='rc=%s %s' % (r.returncode, r.stderr.decode('utf-8', 'replace')[-200:]))


TEXT_COLS = {'pr_title', 'pr_body', 'title', 'issue_body', 'review_body', 'body', 'diff_hunk'}


def merge(a):
    """Concatenate the hour tables of one family of one day into the day table (own process).

    v6 (2026-11-16): one pyarrow thread (128-core login nodes start ~100 threads, all counted against the per-process
    600 s CPU limit), no dictionary encoding of long text columns, optional --part k/n: hours split into n contiguous
    ranges, written as <day>.<family>.part<k>of<n>.parquet (used when the single-file merge is killed)."""
    import pyarrow as pa, pyarrow.parquet as pq
    pa.set_cpu_count(1); pa.set_io_thread_count(1)
    root = Path(a.out); tmp = root / 'tmp' / a.day
    outdir = root / 'events' / a.day[:4]
    outdir.mkdir(parents=True, exist_ok=True)
    parts = sorted(tmp.glob('[0-9][0-9].%s.parquet' % a.family))
    name = '%s.%s' % (a.day, a.family)
    if a.part:
        k, n = (int(x) for x in a.part.split('/'))
        parts = [x for x in parts if int(x.name[:2]) * n // 24 == k]
        name += '.part%dof%d' % (k, n)
    dst = outdir / (name + '.parquet')
    tmpf = outdir / ('.%s.parquet.tmp' % name)
    sch = arrow_schema(a.family)
    dict_cols = [f.name for f in sch if f.name not in TEXT_COLS]
    rows = 0
    with pq.ParquetWriter(str(tmpf), sch, compression='zstd', use_dictionary=dict_cols) as w:  # one hour table in memory
        for x in parts:
            t = pq.read_table(x, schema=sch, use_threads=False)
            rows += t.num_rows
            if t.num_rows:
                w.write_table(t)
    os.replace(tmpf, dst)
    return dict(ok=True, family=a.family, rows=rows, parts=len(parts), out=dst.name, cpu_sec=round(sum(os.times()[:2]), 1))


def ok_days(G):
    """Days with an ok record in any run dir under G (run, run_p*, run_q*)."""
    s = set()
    for f in Path(G).glob('run*/done.jsonl'):
        for l in f.read_text().splitlines():
            try:
                d = json.loads(l)
            except Exception:
                continue
            if d.get('ok'):
                s.add(d['day'])
    return s


def claim(claims, day, info):
    try:
        fd = os.open(str(Path(claims) / day), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)  # atomic on Lustre (MDS)
    except FileExistsError:
        return False
    os.write(fd, (json.dumps(info) + '\n').encode()); os.close(fd)
    return True


def preclaim(a):
    """Claim every day an older driver has touched (any done record, or a tmp dir = running / kept hours)."""
    G = Path(a.base); claims = Path(a.claims); claims.mkdir(parents=True, exist_ok=True)
    n = 0
    for r in sorted(G.glob('run*')):
        days = set()
        f = r / 'done.jsonl'
        if f.exists():
            for l in f.read_text().splitlines():
                try:
                    days.add(json.loads(l)['day'])
                except Exception:
                    pass
        if (r / 'tmp').exists():
            days |= {x.name for x in (r / 'tmp').iterdir() if x.is_dir()}
        for d in sorted(days):
            n += claim(claims, d, dict(pre=str(r), t=now()))
    print(json.dumps(dict(t=now(), event='preclaim', new_claims=n, total=len(list(claims.iterdir())))))


def qdriver(a):
    """v7 (2026-11-16): work-sharing driver. Every host runs one with its own run dir; days come from one global order
    file and are taken with an O_EXCL claim file in a shared dir, so a fast host keeps taking days a slow host has not
    reached. Failed days keep their claim (rerun later in the same run dir to reuse kept hour tables). Exits after
    --cpu-exit s of own CPU (login-node limit 600 s); gha_qloop.sh restarts it."""
    root = Path(a.out); G = root.parent
    (root / 'logs').mkdir(parents=True, exist_ok=True)
    claims = Path(a.claims)
    if not claims.is_dir():
        sys.exit('claims dir missing (run preclaim first): %s' % claims)
    order = [d.strip() for d in Path(a.order).read_text().splitlines() if d.strip()]
    done_f = root / 'done.jsonl'
    stops = [root / 'STOP', claims / 'STOP']
    host = os.uname().nodename
    done, done_t = ok_days(G), time.time()
    pos = 0
    print(json.dumps(dict(t=now(), event='start', host=host, pid=os.getpid(), order=len(order), ok=len(done), conc=a.conc)),
          flush=True)
    running, last = {}, 0.0
    me, py = os.path.abspath(__file__), sys.executable
    iso = [] if os.environ.get('GHA_NO_ISOLATE') == '1' else ['-I']
    fails = 0
    with open(done_f, 'a') as df:
        while True:
            for day, (p, t0) in list(running.items()):
                if p.poll() is None:
                    continue
                out = p.stdout.read().decode('utf-8', 'replace').strip().split('\n')[-1] if p.stdout else ''
                del running[day]
                try:
                    st = json.loads(out)
                except Exception:
                    st = dict(day=day, ok=False, error='worker output: ' + out[-200:], rc=p.returncode)
                st['host'] = host
                df.write(json.dumps(st) + '\n'); df.flush()
                fails = 0 if st.get('ok') else fails + 1
                if fails >= 10:
                    (root / 'STOP').write_text(json.dumps(dict(t=now(), reason='10 consecutive failed days')))
            cpu = sum(os.times()[:2])
            halt = any(x.exists() for x in stops) or cpu > a.cpu_exit
            if halt or pos >= len(order):
                if not running:
                    break
                time.sleep(2); continue
            if len(running) < a.conc and time.time() - last >= a.gap:
                if time.time() - done_t > 600:
                    done, done_t = ok_days(G), time.time()
                day = None
                while pos < len(order):
                    d = order[pos]; pos += 1
                    if d not in done and claim(claims, d, dict(host=host, pid=os.getpid(), out=str(root), t=now())):
                        day = d; break
                if day is None:
                    continue
                cmd = ['nice', '-n', '10', py] + iso + [me, 'worker', '--out', str(root), '--day', day]
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=open(root / 'logs' / 'worker_stderr.log', 'ab'),
                                     stdin=subprocess.DEVNULL)
                running[day] = (p, time.time()); last = time.time()
            else:
                time.sleep(0.5)
    left = sum(1 for d in order[pos:] if d not in done)
    print(json.dumps(dict(t=now(), event='end', left_unscanned=left, halt=[str(x) for x in stops if x.exists()],
                          cpu=round(sum(os.times()[:2]), 1))), flush=True)
    if pos >= len(order) and not any(x.exists() for x in stops):
        (root / 'QDONE').write_text(now() + '\n')


def driver(a):
    root = Path(a.out)
    (root / 'logs').mkdir(parents=True, exist_ok=True)
    done_f = root / 'done.jsonl'
    done = set()
    if done_f.exists():
        for l in done_f.read_text().splitlines():
            try:
                d = json.loads(l)
                if d.get('ok'):
                    done.add(d['day'])
            except Exception:
                pass
    todo = [d.strip() for d in Path(a.list).read_text().splitlines() if d.strip() and d.strip() not in done]
    print(json.dumps(dict(t=now(), event='start', todo=len(todo), done=len(done), conc=a.conc)), flush=True)
    stop_f = root / 'STOP'
    deadline = time.time() + a.deadline_min * 60
    running, last = {}, 0.0
    me, py = os.path.abspath(__file__), sys.executable
    iso = [] if os.environ.get('GHA_NO_ISOLATE') == '1' else ['-I']
    fails = 0
    with open(done_f, 'a') as df:
        while todo or running:
            for day, (p, t0) in list(running.items()):
                if p.poll() is None:
                    continue
                out = p.stdout.read().decode('utf-8', 'replace').strip().split('\n')[-1] if p.stdout else ''
                del running[day]
                try:
                    st = json.loads(out)
                except Exception:
                    st = dict(day=day, ok=False, error='worker output: ' + out[-200:], rc=p.returncode)
                df.write(json.dumps(st) + '\n'); df.flush()
                fails = 0 if st.get('ok') else fails + 1
                if fails >= 10:
                    stop_f.write_text(json.dumps(dict(t=now(), reason='10 consecutive failed days')))
            if stop_f.exists() or time.time() > deadline:
                if not running:
                    break
                time.sleep(2); continue
            if todo and len(running) < a.conc and time.time() - last >= a.gap:
                day = todo.pop(0)
                cmd = ['nice', '-n', '10', py] + iso + [me, 'worker', '--out', str(root), '--day', day]
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=open(root / 'logs' / 'worker_stderr.log', 'ab'),
                                     stdin=subprocess.DEVNULL)
                running[day] = (p, time.time()); last = time.time()
            else:
                time.sleep(0.5)
    print(json.dumps(dict(t=now(), event='end', left=len(todo), stop=stop_f.exists())), flush=True)


def days(a):
    D = lambda s: datetime.date.fromisoformat(s)
    def rng(x, y, step=1):
        d = D(x); e = D(y); out = []
        while (d <= e) if step > 0 else (d >= e):
            out.append(d.isoformat()); d += datetime.timedelta(days=step)
        return out
    # priority: the period of the fresh-GitHub repositories with full PR objects, then the cut-down period, then backfill
    order = rng('2023-09-01', '2025-10-31') + rng('2025-11-01', a.last) + rng('2023-08-31', '2015-01-01', -1)
    p = Path(a.out_list)
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    p.write_text('\n'.join(order) + '\n')
    print('wrote %d days to %s' % (len(order), p))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('worker'); w.add_argument('--out', required=True); w.add_argument('--day', required=True)
    w.add_argument('--hours', type=int, default=24)
    hp = sub.add_parser('hour'); hp.add_argument('--out', required=True); hp.add_argument('--day', required=True)
    mp = sub.add_parser('merge'); mp.add_argument('--out', required=True); mp.add_argument('--day', required=True)
    mp.add_argument('--family', required=True)
    mp.add_argument('--part', default=None, help='k/n: hours with h*n//24 == k only')
    hp.add_argument('--h', type=int, required=True)
    qd = sub.add_parser('qdriver'); qd.add_argument('--out', required=True); qd.add_argument('--order', required=True)
    qd.add_argument('--claims', required=True); qd.add_argument('--conc', type=int, default=4)
    qd.add_argument('--gap', type=float, default=2.0); qd.add_argument('--cpu-exit', type=float, default=400)
    pc = sub.add_parser('preclaim'); pc.add_argument('--base', required=True); pc.add_argument('--claims', required=True)
    d = sub.add_parser('driver'); d.add_argument('--out', required=True); d.add_argument('--list', required=True)
    d.add_argument('--conc', type=int, default=4); d.add_argument('--gap', type=float, default=2.0)
    d.add_argument('--deadline-min', type=float, default=100000)
    s = sub.add_parser('days'); s.add_argument('--out-list', required=True); s.add_argument('--last', required=True)
    a = ap.parse_args()
    if a.cmd == 'hour':
        print(json.dumps(hour(a)), flush=True)
    elif a.cmd == 'merge':
        print(json.dumps(merge(a)), flush=True)
    elif a.cmd == 'worker':
        print(json.dumps(worker(a)), flush=True)
    elif a.cmd == 'qdriver':
        qdriver(a)
    elif a.cmd == 'preclaim':
        preclaim(a)
    elif a.cmd == 'driver':
        driver(a)
    else:
        days(a)


if __name__ == '__main__':
    main()
