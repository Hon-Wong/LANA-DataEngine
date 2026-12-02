"""Resolve candidate repository names to their current GitHub name (code-data session f92a5d38, 2026-11-16).

GH Archive / ClickHouse record events under the name at event time; many active repositories were renamed or
transferred since (61% of the top 300 candidates: facebook/react -> react/react), and some are gone. codeload serves old
names without a redirect, so renames cannot be seen while fetching. One anonymous HEAD request to github.com/<name>
(redirects not followed) gives: 200 current name, 301 + Location new name, 404 gone, 451 DMCA.

usage: resolve.py --cand candidates.jsonl --out DIR --part K/N [--threads 4]
Takes lines whose index % N == K in file order (= star order), appends DIR/resolve_partK.jsonl, resumable. Pauses on
429 / 403 with exponential back-off; 8 in a row -> DIR/STOP. No token.
"""
import argparse, concurrent.futures as cf, json, os, re, sys, threading, time, urllib.request
from pathlib import Path


class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OP = urllib.request.build_opener(NoRedir)
LOCK = threading.Lock()
STATE = dict(pause_until=0.0, back=60, throttled=0, stop=False)


def head(name):
    while True:
        w = STATE['pause_until'] - time.time()
        if w > 0:
            time.sleep(min(w, 30)); continue
        req = urllib.request.Request('https://github.com/' + name, method='HEAD', headers={'User-Agent': 'repo-resolver'})
        try:
            r = OP.open(req, timeout=30)
            st, loc = r.status, None
        except urllib.error.HTTPError as e:
            st, loc = e.code, e.headers.get('Location')
        except Exception as e:
            st, loc = -1, repr(e)[:120]
        if st in (429, 403):
            with LOCK:
                STATE['throttled'] += 1
                if STATE['throttled'] >= 8:
                    STATE['stop'] = True
                    return dict(name=name, status=-2, new=None, loc='throttled', t=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
                STATE['pause_until'] = time.time() + STATE['back']
                STATE['back'] = min(STATE['back'] * 2, 1800)
            continue
        with LOCK:
            STATE['throttled'], STATE['back'] = 0, 60
        new = None
        if st == 301 and loc:
            m = re.match(r'https://github\.com/([^/?#]+/[^/?#]+)', loc)
            new = m.group(1) if m else None
        return dict(name=name, status=st, new=new, loc=loc if st not in (200, 301, 404, 451) else None,
                    t=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cand', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--part', required=True); ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--cpu-exit', type=float, default=400)
    a = ap.parse_args()
    k, n = (int(x) for x in a.part.split('/'))
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    f_out = out / ('resolve_part%d.jsonl' % k)
    done = set()
    if f_out.exists():
        for l in open(f_out):
            try:
                done.add(json.loads(l)['name'])
            except ValueError:
                pass
    names = []
    with open(a.cand) as fh:
        for i, l in enumerate(fh):
            if i % n == k:
                nm = json.loads(l)['full_name']
                if nm not in done:
                    names.append(nm)
    print(json.dumps(dict(event='start', part=a.part, todo=len(names), done=len(done))), flush=True)
    t0, cnt = time.time(), 0
    with open(f_out, 'a') as fo, cf.ThreadPoolExecutor(a.threads) as pool:
        for i in range(0, len(names), 2000):
            if (out / 'STOP').exists():
                break
            for r in pool.map(head, names[i:i + 2000]):
                if r['status'] != -2:  # a throttle-stop reply is not a result; the name is retried after restart
                    fo.write(json.dumps(r) + '\n')
                    cnt += 1
            fo.flush()
            if STATE['stop']:
                (out / 'STOP').write_text('8 consecutive throttled replies on part %s\n' % a.part)
                break
            if sum(os.times()[:2]) > a.cpu_exit:  # login-node limit: 600 s CPU per process; the loop restarts us
                break
    if not STATE['stop'] and cnt == len(names):
        (out / ('DONE_part%d' % k)).write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + '\n')
    print(json.dumps(dict(event='end', part=a.part, resolved=cnt, sec=round(time.time() - t0, 1))), flush=True)


if __name__ == '__main__':
    main()
