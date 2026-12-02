"""Re-discover the > 1 GB repositories that the fresh-GitHub discovery dropped (code-data session f92a5d38, 2026-11-16).

ghf_discover.py (2026-11-02/03) skipped search results with size > MAX_KB = 1,048,576 KB and kept only their count
(t200 1,344 / t50 2,304 / t10 5,141; t1000 0). Same two query kinds and star floor, plus size:>1048576, anonymous search
API (10 requests/min: one request per 6.5 s), date ranges bisected until a slice has <= 1,000 results.
Writes <out>/repos.jsonl (discover format + kind, star tier) and <out>/slices.jsonl. No token.
usage: bigdisc.py --out DIR [--today YYYY-MM-DD]
"""
import argparse, datetime, json, sys, time, urllib.parse, urllib.request
from pathlib import Path

GAP = 6.5
KINDS = [('created', '2023-09-01', None, ''), ('pushed_old', '2008-01-01', '2023-08-31', ' pushed:>=2025-05-01')]
TIERS = [('t1000', 1000, 10 ** 9), ('t200', 200, 999), ('t50', 50, 199), ('t10', 10, 49)]
_last = [0.0]


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def search(q, page, log):
    url = 'https://api.github.com/search/repositories?' + urllib.parse.urlencode(dict(q=q, per_page=100, page=page, sort='stars', order='desc'))
    back = 60
    for _ in range(12):
        time.sleep(max(0.0, GAP - (time.time() - _last[0])))
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'repo-discovery'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                log(event='throttled', code=e.code, q=q, page=page, wait=back); time.sleep(back); back = min(1800, back * 2); continue
            if e.code == 422:
                log(event='422', q=q, page=page); return None
            log(event='http_error', code=e.code, q=q, page=page); time.sleep(30)
        except Exception as e:
            log(event='net_error', err=repr(e)[:200], q=q, page=page); time.sleep(30)
    sys.exit('giving up on %s page %d' % (q, page))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True); ap.add_argument('--today', default=datetime.date.today().isoformat())
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    fr = open(out / 'repos.jsonl', 'a'); fs = open(out / 'slices.jsonl', 'a'); fl = open(out / 'log.jsonl', 'a')
    log = lambda **k: (fl.write(json.dumps(dict(t=now(), **k)) + '\n'), fl.flush())
    done = {json.loads(l)['key'] for l in open(out / 'slices.jsonl')} if (out / 'slices.jsonl').stat().st_size else set()
    seen = set()
    if (out / 'repos.jsonl').stat().st_size:
        seen = {json.loads(l)['full_name'].lower() for l in open(out / 'repos.jsonl')}
    D = datetime.date.fromisoformat
    for kind, a0, b0, extra in KINDS:
        stack = [(a0, b0 or a.today)]
        while stack:
            x, y = stack.pop()
            q = 'created:%s..%s stars:>=10 size:>1048576 fork:false archived:false is:public%s' % (x, y, extra)
            key = '%s|%s|%s' % (kind, x, y)
            if key in done:
                continue
            d = search(q, 1, log)
            if d is None:
                continue
            tot = d.get('total_count', 0)
            if tot > 1000 and x != y:
                mid = D(x) + (D(y) - D(x)) // 2
                stack += [(x, mid.isoformat()), ((mid + datetime.timedelta(days=1)).isoformat(), y)]
                continue
            items, page = list(d.get('items', [])), 1
            while len(items) < min(tot, 1000) and d and d.get('items'):
                page += 1
                d = search(q, page, log)
                items += (d or {}).get('items', [])
            n_new = 0
            for it in items:
                fn = it['full_name']
                if fn.lower() in seen:
                    continue
                seen.add(fn.lower()); n_new += 1
                stars = it.get('stargazers_count') or 0
                tier = next(t for t, lo, hi in TIERS if lo <= stars <= hi) if stars >= 10 else 'lt10'
                fr.write(json.dumps(dict(id=it.get('id'), full_name=fn, default_branch=it.get('default_branch'), size_kb=it.get('size'),
                                         stars=stars, created_at=it.get('created_at'), pushed_at=it.get('pushed_at'),
                                         language=it.get('language'), license=(it.get('license') or {}).get('spdx_id'),
                                         kind=kind, tier=tier, big=True)) + '\n')
            fr.flush()
            fs.write(json.dumps(dict(key=key, q=q, total_count=tot, enumerated=len(items), new=n_new, truncated=tot > 1000, t=now())) + '\n')
            fs.flush()
    (out / 'done.json').write_text(json.dumps(dict(t=now(), repos=len(seen))))
    print(json.dumps(dict(t=now(), repos=len(seen))))


if __name__ == '__main__':
    main()
