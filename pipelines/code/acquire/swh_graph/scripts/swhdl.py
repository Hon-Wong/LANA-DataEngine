"""Mirror a Software Heritage graph export from its public S3 bucket (Claude 623cf627, 2026-11-15).

Han (2026-11-15): "先把 Software Heritage ... 这个下载了吧". The bucket s3://softwareheritage is world-readable over https
(no account; checked 2026-11-15: listing and anonymous GETs work). Throughput from Leonardo login nodes was about
25 MB/s per stream and scaled linearly to 4 streams (~100 MB/s), so objects are fetched as many parallel byte ranges.

Design (login nodes: 600 s CPU per process):
  - no data passes through Python: each range is `curl -r a-b URL | dd of=FILE.part seek=a conv=notrunc`, two short-lived
    processes; the response headers go to a small file and must say 206 with the right Content-Range;
  - completed ranges are appended to FILE.part.ranges; a restart skips them;
  - when every range is done and the size matches the listing, FILE.part is renamed to FILE and FILE.receipt.json written;
  - the driver exits by itself when its own CPU time passes --max-cpu (default 400 s); run it inside a shell loop
    (`run.sh`) that restarts it until DONE exists. The loop costs no CPU.

  plan    list the export (keys, sizes, ETags) and write plan.jsonl in priority order
  driver  download the plan with N concurrent ranges
  status  progress summary
"""
import argparse, json, os, re, subprocess, sys, time, urllib.request
from pathlib import Path

BUCKET = 'https://softwareheritage.s3.amazonaws.com/'
RANGE = int(os.environ.get('SWHDL_RANGE', 1 << 30))  # 1 GiB per range (smaller only in tests)

# priority groups of an export (first match wins); everything else last
PRIORITY = [
    ('meta', r'/meta/'),
    ('history', r'/orc/(origin|origin_visit|origin_visit_status|snapshot|snapshot_branch|release|revision|revision_history)/'),
    ('content', r'/orc/(content|skipped_content|directory)/'),
    ('graph_small', r'/compressed/(?!graph-labelled\.labels|graph-transposed-labelled\.labels)'),
    ('graph_labels', r'/compressed/'),
    ('directory_entry', r'/orc/directory_entry/'),
    ('revision_extra_headers', r'/orc/revision_extra_headers/'),
]


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def listing(prefix):
    tok, out = None, []
    while True:
        u = BUCKET + '?list-type=2&prefix=' + urllib.request.quote(prefix) + (
            '&continuation-token=' + urllib.request.quote(tok) if tok else '')
        x = urllib.request.urlopen(u, timeout=120).read().decode()
        for blk in re.findall(r'<Contents>(.*?)</Contents>', x, re.S):
            k = re.search(r'<Key>([^<]+)</Key>', blk).group(1)
            s = int(re.search(r'<Size>(\d+)</Size>', blk).group(1))
            e = re.search(r'<ETag>([^<]+)</ETag>', blk)
            lm = re.search(r'<LastModified>([^<]+)</LastModified>', blk)
            out.append(dict(key=k, size=s, etag=(e.group(1).replace('&quot;', '') if e else None),
                            last_modified=lm.group(1) if lm else None))
        m = re.search(r'<NextContinuationToken>([^<]+)</NextContinuationToken>', x)
        if not m:
            return out
        tok = m.group(1)


def plan(a):
    items = listing('graph/%s/' % a.export)
    for it in items:
        it['group'] = next((g for g, rx in PRIORITY if re.search(rx, it['key'])), 'other')
    order = {g: i for i, (g, _) in enumerate(PRIORITY)}
    items.sort(key=lambda it: (order.get(it['group'], 99), it['key']))
    p = Path(a.out) / 'plan.jsonl'
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(''.join(json.dumps(it) + '\n' for it in items))
    tot = {}
    for it in items:
        tot[it['group']] = tot.get(it['group'], 0) + it['size']
    print(json.dumps(dict(objects=len(items), bytes=sum(tot.values()), by_group=tot)))


def plan_write(out, items):
    p = Path(out) / 'plan.jsonl'
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(''.join(json.dumps(it) + '\n' for it in items))
    print(json.dumps(dict(objects=len(items), bytes=sum(it['size'] for it in items))))


def plan_hf(a):
    """Every file of a Hugging Face dataset repository (anonymous tree API, paginated); key = hf/<repo>/<path>."""
    items, url = [], 'https://huggingface.co/api/datasets/%s/tree/%s?recursive=true&expand=true' % (a.repo, a.revision)
    while url:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'dataset-mirror'}), timeout=120)
        for e in json.loads(r.read().decode()):
            if e.get('type') != 'file':
                continue
            size = (e.get('lfs') or {}).get('size', e.get('size'))
            items.append(dict(key='hf/%s/%s' % (a.repo, e['path']), size=int(size), etag=e.get('oid'),
                              last_modified=(e.get('lastCommit') or {}).get('date'), group='hf',
                              url='https://huggingface.co/datasets/%s/resolve/%s/%s' % (a.repo, a.revision, urllib.request.quote(e['path']))))
        m = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get('Link', '') or '')
        url = m.group(1) if m else None
    plan_write(a.out, items)


def plan_s3(a):
    """Every object under an S3 prefix of the SWH bucket; key = the object key."""
    items = listing(a.prefix)
    for it in items:
        it['group'] = a.group
    plan_write(a.out, items)


def dst_of(root, key):
    return Path(root) / 'mirror' / key


def done_ranges(part):
    f = Path(str(part) + '.ranges')
    if not f.exists():
        return set()
    return set(int(x) for x in f.read_text().split() if x.strip().isdigit())


def driver(a):
    import collections
    import socket
    root = Path(a.out)
    logs = root / ('logs_' + socket.gethostname().split('.')[0])  # one log dir per login node
    logs.mkdir(parents=True, exist_ok=True)
    items = [json.loads(l) for l in (root / 'plan.jsonl').read_text().splitlines() if l.strip()]
    if a.groups:
        keep = set(a.groups.split(','))
        items = [it for it in items if it['group'] in keep]
    if a.part:  # 'i/n': this driver takes the objects whose key hashes to i mod n (several nodes share one group)
        import hashlib
        pi, pn = (int(x) for x in a.part.split('/'))
        items = [it for it in items if int(hashlib.sha1(it['key'].encode()).hexdigest(), 16) % pn == pi]
    nranges = lambda it: max(1, (it['size'] + RANGE - 1) // RANGE)
    work = collections.deque()          # (object, range index, not_before)
    have = {}                           # key -> completed range count
    per_obj = []
    for it in items:
        dst = dst_of(root, it['key'])
        if dst.exists() and dst.stat().st_size == it['size']:
            continue
        got = done_ranges(Path(str(dst) + '.part'))
        have[it['key']] = len(got)
        per_obj.append(collections.deque((it, i, 0.0) for i in range(nranges(it)) if i not in got))
    # 2026-11-15: interleave ranges across objects (round robin). With all streams on one object, 16 writers shared one
    # file whose PFL layout has only 4 stripes past 100 GB, and throughput fell to ~80 MB/s per file.
    while any(per_obj):
        for lst in per_obj:
            if lst:
                work.append(lst.popleft())
    ev = open(logs / 'events.jsonl', 'a')
    def log(**k):
        ev.write(json.dumps(dict(t=now(), **k)) + '\n'); ev.flush()
    log(event='driver_start', pid=os.getpid(), ranges_todo=len(work), conc=a.conc, groups=a.groups or 'all')
    running, fails, seq = {}, {}, 0
    stop = root / 'STOP'
    while work or running:
        for rk, (pc, pd, it, i, hdr, t0) in list(running.items()):
            if pc.poll() is None or pd.poll() is None:
                if time.time() - t0 > a.range_timeout + 120:
                    pc.kill(); pd.kill()
                continue
            del running[rk]
            dst = dst_of(root, it['key'])
            part = Path(str(dst) + '.part')
            lo = i * RANGE
            hi = min(it['size'], lo + RANGE) - 1
            ok, why = (pc.returncode == 0 and pd.returncode == 0), None
            if not ok:
                why = 'rc curl=%s dd=%s' % (pc.returncode, pd.returncode)
            else:
                try:
                    h = Path(hdr).read_text(errors='replace')
                    status = re.findall(r'^HTTP/\S+ (\d+)', h, re.M)
                    cr = re.search(r'^content-range: bytes (\d+)-(\d+)/(\d+)', h, re.M | re.I)
                    cls = re.findall(r'^content-length: (\d+)', h, re.M | re.I)
                    whole = (nranges(it) == 1 and status and status[-1] == '200' and cls and int(cls[-1]) == it['size'])
                    if it['size'] == 0:
                        ok = bool(status) and status[-1] in ('200', '206')
                    elif whole:  # single-range object served whole (small non-LFS files on Hugging Face)
                        ok = True
                    elif not status or status[-1] != '206' or not cr or \
                            (int(cr.group(1)), int(cr.group(2)), int(cr.group(3))) != (lo, hi, it['size']):
                        ok, why = False, 'bad response %s %s' % (status[-1:], cr.group(0) if cr else None)
                except Exception as e:
                    ok, why = False, 'header: %s' % e
            Path(hdr).unlink(missing_ok=True)
            if ok:
                with open(str(part) + '.ranges', 'a') as f:
                    f.write('%d\n' % i)
                have[it['key']] = have.get(it['key'], 0) + 1
                if have[it['key']] >= nranges(it):
                    got = done_ranges(part)
                    if len(got) != nranges(it) or part.stat().st_size != it['size']:
                        log(event='finish_check_failed', key=it['key'], ranges=len(got), want_ranges=nranges(it),
                            have=part.stat().st_size, want=it['size'])
                    else:
                        os.replace(part, dst)
                        Path(str(part) + '.ranges').unlink()
                        Path(str(dst) + '.receipt.json').write_text(json.dumps(dict(
                            key=it['key'], size=it['size'], etag=it['etag'], last_modified=it['last_modified'], completed=now())))
                        log(event='object_done', key=it['key'], size=it['size'])
            else:
                n = fails[(it['key'], i)] = fails.get((it['key'], i), 0) + 1
                log(event='range_failed', key=it['key'], range=i, why=why, attempt=n)
                if n < 8:
                    work.append((it, i, time.time() + min(600, 15 * n)))
        if stop.exists() or sum(os.times()[:2]) > a.max_cpu:
            if not running:
                log(event='driver_exit', reason='STOP' if stop.exists() else 'cpu', cpu=round(sum(os.times()[:2]), 1),
                    ranges_left=len(work))
                return 0
            time.sleep(1); continue
        tries = len(work)
        while work and len(running) < a.conc and tries > 0:
            it, i, nb = work.popleft(); tries -= 1
            if nb > time.time():
                work.append((it, i, nb)); continue
            dst = dst_of(root, it['key'])
            dst.parent.mkdir(parents=True, exist_ok=True)
            part = Path(str(dst) + '.part')
            if not part.exists():
                # wide Lustre striping for big objects (the default layout has 4 stripes past 100 GB)
                sc = 32 if it['size'] > 10 ** 12 else (8 if it['size'] > 2 * 10 ** 10 else 0)
                if sc:
                    subprocess.run(['lfs', 'setstripe', '-c', str(sc), '-S', '4M', str(part)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
                if not part.exists():
                    part.touch()
            lo = i * RANGE
            hi = min(it['size'], lo + RANGE) - 1
            seq += 1
            hdr = str(logs / ('hdr_%d_%d.txt' % (os.getpid(), seq)))
            curl = ['curl', '-sS', '-f', '-L', '--max-time', str(a.range_timeout), '--connect-timeout', '30', '-D', hdr, '-o', '-']
            if it['size'] > 0:
                curl += ['-r', '%d-%d' % (lo, hi)]
            pc = subprocess.Popen(curl + [it.get('url') or (BUCKET + it['key'])], stdout=subprocess.PIPE,
                                  stderr=open(logs / 'curl_stderr.log', 'ab'), stdin=subprocess.DEVNULL)
            pd = subprocess.Popen(['dd', 'of=%s' % part, 'bs=4M', 'seek=%d' % lo, 'oflag=seek_bytes', 'conv=notrunc',
                                   'iflag=fullblock', 'status=none'], stdin=pc.stdout, stderr=open(logs / 'dd_stderr.log', 'ab'))
            pc.stdout.close()
            running[(it['key'], i)] = (pc, pd, it, i, hdr, time.time())
        time.sleep(0.5)
    log(event='driver_end', left=len(work))
    (root / ('DONE_' + (a.groups or 'all').replace(',', '_') + (('_part' + a.part.replace('/', 'of')) if a.part else ''))).write_text(now() + '\n')
    return 0


def status(a):
    root = Path(a.out)
    items = [json.loads(l) for l in (root / 'plan.jsonl').read_text().splitlines() if l.strip()]
    by = {}
    for it in items:
        g = by.setdefault(it['group'], dict(objects=0, bytes=0, done_objects=0, done_bytes=0))
        g['objects'] += 1; g['bytes'] += it['size']
        dst = dst_of(root, it['key'])
        if dst.exists() and dst.stat().st_size == it['size']:
            g['done_objects'] += 1; g['done_bytes'] += it['size']
        else:
            part = Path(str(dst) + '.part')
            if part.exists():
                g['done_bytes'] += min(it['size'], len(done_ranges(part)) * RANGE)
    for g, v in by.items():
        print('%-24s %5d/%5d objects  %9.1f / %9.1f GB  (%.1f%%)' % (g, v['done_objects'], v['objects'], v['done_bytes'] / 1e9,
                                                                  v['bytes'] / 1e9, 100 * v['done_bytes'] / max(1, v['bytes'])))
    tb = sum(v['bytes'] for v in by.values()); db = sum(v['done_bytes'] for v in by.values())
    print('TOTAL %.2f / %.2f TB (%.1f%%)' % (db / 1e12, tb / 1e12, 100 * db / max(1, tb)))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('plan'); p.add_argument('--out', required=True); p.add_argument('--export', required=True)
    d = sub.add_parser('driver'); d.add_argument('--out', required=True); d.add_argument('--conc', type=int, default=16)
    d.add_argument('--groups', default=''); d.add_argument('--max-cpu', type=float, default=400)
    d.add_argument('--range-timeout', type=int, default=1800)
    d.add_argument('--part', default='', help="'i/n': only objects whose key hashes to i mod n")
    s = sub.add_parser('status'); s.add_argument('--out', required=True)
    h = sub.add_parser('plan-hf'); h.add_argument('--out', required=True); h.add_argument('--repo', required=True)
    h.add_argument('--revision', default='main')
    q = sub.add_parser('plan-s3'); q.add_argument('--out', required=True); q.add_argument('--prefix', required=True)
    q.add_argument('--group', default='s3')
    a = ap.parse_args()
    if a.cmd == 'plan':
        plan(a)
    elif a.cmd == 'plan-hf':
        plan_hf(a)
    elif a.cmd == 'plan-s3':
        plan_s3(a)
    elif a.cmd == 'driver':
        sys.exit(driver(a))
    else:
        status(a)


if __name__ == '__main__':
    main()
