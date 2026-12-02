"""Phase A resolver (code-data session f92a5d38, 2026-11-22; Han: "总github想办法搞下来").

The phase A lists (zero-star repos active since 2025-08, not fetched, not in Stack v3) come from ClickHouse event names
with no fork flag, size or branch. A 900-repo pilot (2026-11-20) found ~27% gone/private and ~9% forks whose clones carry
the upstream history (2-3x the bytes of all sources in the sample). One GraphQL query with 50-100 repository aliases costs
1 point (5000/h on the W-Hhan token; git clones do not count against it), so 63M names take ~5 days.

Per input list SRC (registry v2/list_v5a_NN.jsonl):
  <gqldir>/list_v5a_NN.part.jsonl  one line per input row, {"i": input name, "g": GraphQL result or null}; resumable
  when the part covers SRC, a later call builds
  DST = ghhist full/list_v5a_NN.jsonl  sources only (not fork, not empty), full_name = current nameWithOwner,
        default_branch, size_kb = diskUsage, tier zA, input order (pushes desc) kept
  <gqldir>/list_v5a_NN.forks.jsonl  forks (kept as a record, not queued); <gqldir>/list_v5a_NN.stats.json
A process exits after --max-queries queries (login-node CPU limit is 600 s per process); gql_resolve_loop.sh restarts it.
The token is read from ~/.config/claude_gh/token and never printed.

usage: gql_resolve.py --src-dir DIR --dst-dir DIR --gql-dir DIR [--threads 3] [--max-queries 1500]
"""
import argparse, calendar, concurrent.futures as cf, glob, json, os, re, sys, time, urllib.error, urllib.request
from pathlib import Path

FIELDS = ('nameWithOwner isFork isArchived isEmpty diskUsage stargazerCount createdAt pushedAt '
          'defaultBranchRef { name } primaryLanguage { name } parent { nameWithOwner }')
TOK = open(os.path.expanduser('~/.config/claude_gh/token')).read().strip()
STATE = dict(pause_until=0.0)


def log(**k):
    k['t'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    print(json.dumps(k), flush=True)


def gql(names, depth=0):
    parts = []
    for i, n in enumerate(names):
        o, _, r = n.partition('/')
        parts.append('r%d: repository(owner: %s, name: %s) { %s }' % (i, json.dumps(o), json.dumps(r), FIELDS))
    body = json.dumps({'query': '{ rateLimit { cost remaining resetAt } ' + ' '.join(parts) + ' }'}).encode()
    back, tries = 30, 0
    while True:
        if tries >= 4:  # the same batch keeps failing (bad name, 502 on a heavy batch): split it
            if len(names) == 1:
                log(event='give_up', name=names[0]); return [None], {}
            h = len(names) // 2
            r1, _ = gql(names[:h], depth + 1); r2, rl = gql(names[h:], depth + 1)
            return r1 + r2, rl
        w = STATE['pause_until'] - time.time()
        if w > 0:
            time.sleep(min(w, 60)); continue
        req = urllib.request.Request('https://api.github.com/graphql', data=body, headers={
            'Authorization': 'bearer ' + TOK, 'User-Agent': 'code-data-resolver', 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            txt = e.read()[:300].decode('utf-8', 'replace')
            if e.code in (403, 429) or 'rate limit' in txt.lower():
                ra = e.headers.get('Retry-After'); reset = e.headers.get('X-RateLimit-Reset')
                wait = int(ra) if ra and ra.isdigit() else (max(60, int(reset) - time.time() + 5) if reset and reset.isdigit() else back)
                STATE['pause_until'] = max(STATE['pause_until'], time.time() + wait)
                log(event='throttled', code=e.code, wait=int(wait)); back = min(back * 2, 900)
                try:  # 2026-11-22: any throttle -> the loop drops to one thread for good (protects the clone pipeline's token)
                    (Path(STATE['gqldir']) / 'THREADS').write_text('1\n')
                except (OSError, KeyError):
                    pass
                continue
            if e.code == 401:  # 2026-11-25: transient 401s follow GitHub 'Something went wrong' errors; retry before giving up
                STATE['n401'] = STATE.get('n401', 0) + 1
                log(event='auth_failed', code=401, n=STATE['n401'])
                if STATE['n401'] >= 6:
                    sys.exit(3)
                time.sleep(60 * STATE['n401']); continue
            log(event='http_error', code=e.code, msg=txt[:120]); tries += 1; time.sleep(back); back = min(back * 2, 600); continue
        except Exception as e:  # timeouts, resets
            log(event='net_error', err=repr(e)[:160]); tries += 1; time.sleep(back); back = min(back * 2, 600); continue
        errs = [x for x in (d.get('errors') or []) if x.get('type') != 'NOT_FOUND']
        if errs and not d.get('data'):
            msg = json.dumps(errs)[:200]
            if 'RATE_LIMITED' in msg or 'rate limit' in msg.lower():
                STATE['pause_until'] = max(STATE['pause_until'], time.time() + 300); log(event='rate_limited_body'); continue
            log(event='gql_error', msg=msg); tries += 1; time.sleep(back); back = min(back * 2, 600); continue
        data = d.get('data') or {}
        rl = data.get('rateLimit') or {}
        if rl.get('remaining') is not None and rl['remaining'] < 60:
            reset = calendar.timegm(time.strptime(rl['resetAt'], '%Y-%m-%dT%H:%M:%SZ'))
            STATE['pause_until'] = max(STATE['pause_until'], reset + 5)
            log(event='budget_low', remaining=rl['remaining'], reset=rl['resetAt'])
        return [data.get('r%d' % i) for i in range(len(names))], rl


def complete_lines(p):
    """Line count of p after dropping a trailing partial line (a crash mid-write)."""
    if not p.exists():
        return 0
    with open(p, 'rb+') as f:
        data = f.read()
        if data and not data.endswith(b'\n'):
            cut = data.rfind(b'\n') + 1
            f.truncate(cut); data = data[:cut]
    return data.count(b'\n')


def resolve(src, part, a, budget):
    done = complete_lines(part)
    names = []
    with open(src) as f:
        for k, l in enumerate(f):
            if k >= done:  # rows are written by extend_lists.py phasea with full_name first
                i = l.index('"full_name": "') + 14; names.append(json.loads('"' + l[i:l.index('", "', i)] + '"'))
    if not names:
        return budget, True
    # 2026-11-22: 50 per query. 100 aliases take 8-10 s, at GitHub's 10 s GraphQL limit (502/504 on ~15% of queries);
    # latency is ~0.08 s per repository either way and every query costs 1 point
    batches = [names[i:i + a.batch] for i in range(0, len(names), a.batch)]
    q = 0
    with open(part, 'a') as fo, cf.ThreadPoolExecutor(a.threads) as ex:
        for w in range(0, len(batches), a.threads * 4):
            win = batches[w:w + a.threads * 4]
            for b, (res, rl) in zip(win, ex.map(gql, win)):
                fo.write(''.join(json.dumps(dict(i=n, g=g)) + '\n' for n, g in zip(b, res)))
            fo.flush(); q += len(win); budget -= len(win)
            if q % 200 < len(win):
                log(event='progress', src=src.name, done=done + min(len(names), (w + len(win)) * a.batch), remaining=rl.get('remaining'))
            if budget <= 0:
                return budget, False
    return budget, True


def build(src, part, dst, gqldir):
    stem = src.stem
    st = dict(src=src.name, rows=0, gone=0, fork=0, empty=0, kept=0, renamed=0, archived=0, kept_kb=0, fork_kb=0)
    tmp = dst.with_name(dst.name + '.tmp')
    with open(src) as fs, open(part) as fp, open(tmp, 'w') as fo, open(gqldir / (stem + '.forks.jsonl'), 'w') as ff:
        for ls, lp in zip(fs, fp):
            r, p = json.loads(ls), json.loads(lp)
            assert r['full_name'] == p['i'], (r['full_name'], p['i'])
            st['rows'] += 1; g = p['g']
            if g is None:
                st['gone'] += 1; continue
            if g['isFork']:
                st['fork'] += 1; st['fork_kb'] += g.get('diskUsage') or 0
                ff.write(json.dumps(dict(full_name=g['nameWithOwner'], parent=(g.get('parent') or {}).get('nameWithOwner'),
                                         size_kb=g.get('diskUsage'), pushes_since=r.get('pushes_since'))) + '\n'); continue
            if g.get('isEmpty') or not g.get('defaultBranchRef'):
                st['empty'] += 1; continue
            name = g['nameWithOwner']
            if name.lower() != r['full_name'].lower():
                st['renamed'] += 1
            st['archived'] += bool(g.get('isArchived')); st['kept'] += 1; st['kept_kb'] += g.get('diskUsage') or 0
            fo.write(json.dumps(dict(full_name=name, old_name=r['full_name'] if name != r['full_name'] else None,
                                     default_branch=g['defaultBranchRef']['name'], size_kb=g.get('diskUsage'),
                                     stars=g.get('stargazerCount') or 0, language=(g.get('primaryLanguage') or {}).get('name'),
                                     pushes_since=r.get('pushes_since'), pushed_at=g.get('pushedAt'), created_at=g.get('createdAt'),
                                     tier='zA')) + '\n')
    os.replace(tmp, dst)
    (gqldir / (stem + '.stats.json')).write_text(json.dumps(st, indent=1))
    log(event='built', **st)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src-dir', required=True); ap.add_argument('--dst-dir', required=True); ap.add_argument('--gql-dir', required=True)
    ap.add_argument('--threads', type=int, default=3); ap.add_argument('--max-queries', type=int, default=1500)
    ap.add_argument('--batch', type=int, default=50)
    a = ap.parse_args()
    gqldir = Path(a.gql_dir); gqldir.mkdir(parents=True, exist_ok=True); STATE['gqldir'] = str(gqldir)
    budget = a.max_queries
    for src in sorted(Path(a.src_dir).glob('list_v5a_[0-9][0-9].jsonl')):
        dst = Path(a.dst_dir) / src.name
        if dst.exists():
            continue
        part = gqldir / (src.stem + '.part.jsonl')
        budget, finished = resolve(src, part, a, budget)
        if not finished:
            log(event='exit_budget', src=src.name); return
        with open(src, 'rb') as f:
            n_src = sum(1 for _ in f)
        if complete_lines(part) == n_src:
            build(src, part, dst, gqldir)
            return  # building reads 5M lines; leave the rest to a fresh process (CPU limit)
    (gqldir / 'ALL_DONE').write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + '\n')
    log(event='all_done')


if __name__ == '__main__':
    main()
