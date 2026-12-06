#!/usr/bin/env python3
"""Claude 2026-10-18. L3 test-repair production generation (pilot_v1 protocol, unchanged prompt from gen_testfix.py).
Walks prod_v1/seeds_*.jsonl in order, picking up shards the builder is still writing, and writes gen_<k>.jsonl next
to each (resume by id; a shard is closed with gen_<k>.done once every seed has a final record). Concurrency is
read every 30 s from <out>/concurrency.json {"per_head": N} so the split with Codex's L3 producer can change live.
Requests: one user message, no system role, thinking on, reasoning_effort medium, T 0.6 / top_p 0.95 / top_k 20,
max_tokens 32768 -- the same protocol as Codex's L3 producer. The model never sees a solution."""
import argparse, fcntl, getpass, glob, json, os, re, subprocess, sys, threading, time, urllib.request, itertools
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_testfix import prompt
# Claude 10-18: --kind l2 = Codex's L2 source->exercise protocol (code_single_user_medium_20261011_v1): the frozen
# improved_v2 user prompt (no system role), thinking medium, T 0.6/0.95/20, max_tokens 32768. Prompt text comes from
# Codex's own legacy_prompt_definition.py (imported read-only), so it is byte-identical to his 227k admitted rows.
import importlib.util as _ilu
_L2 = '/leonardo_scratch/large/userexternal/hwang004/codex_mathcode_takeover_20261011/code_curated_66_v1/persistent_client_v5/releases/client_v8_successor/legacy_prompt_definition.py'
_L2MOD = []
def l2_messages(s):
    if not _L2MOD:
        spec = _ilu.spec_from_file_location('slf_l2_legacy_prompt', _L2); mod = _ilu.module_from_spec(spec); spec.loader.exec_module(mod)
        _L2MOD.append(mod)
    m = _L2MOD[0].messages('improved_v2', s['lang'], s['raw_content'])
    assert [x['role'] for x in m] == ['system', 'user']
    return [dict(m[1])]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', required=True)
    ap.add_argument('--kind', choices=('testfix', 'l2'), default='testfix')
    ap.add_argument('--fleet-root', default='/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/math_retry_20261016/fleet')
    ap.add_argument('--instances'); ap.add_argument('--job')   # legacy, ignored: heads come from every running fleet
    ap.add_argument('--stop-epoch', type=float, required=True); ap.add_argument('--max-threads', type=int, default=8192)
    a = ap.parse_args()
    if not os.environ.get('SLURM_JOB_ID'): raise SystemExit('run inside a Slurm allocation')
    # Claude 10-18: singleton across allocations (bprod fleet and lprod fleet may both start one)
    lockf = open(os.path.join(a.dir, 'gen.lock'), 'a')
    try: fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: print('GEN_ALREADY_RUNNING', flush=True); return
    threading.stack_size(1 << 20)
    flock = threading.Lock()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    ctl = os.path.join(a.dir, 'concurrency.json')
    # Claude 10-18: only healthy heads (GET /v1/models) are used; re-probed every 60 s, because with
    # --kill-on-bad-exit=0 one failed TP8 pair stays down while the other pairs keep serving.
    live = dict(heads=[], i=0)
    def probe(base):
        try:
            with opener.open(base + '/models', timeout=5) as r: return r.status == 200
        except Exception: return False
    def running_jobs():
        try:
            out = subprocess.check_output(['squeue', '-u', getpass.getuser(), '-h', '-t', 'R', '-o', '%i'], text=True, timeout=30)
            return set(out.split())
        except Exception:
            return None
    def healthy():
        # every registered 'teacher' head of any RUNNING fleet allocation under fleet_root (bprod + lprod + successors)
        jobs = running_jobs(); regs = set()
        for inst in glob.glob(os.path.join(a.fleet_root, '*', 'instances', '*.json')):
            try: r = json.load(open(inst))
            except Exception: continue
            if r.get('model') != 'teacher' or (jobs is not None and str(r.get('job')) not in jobs): continue
            regs.add(r['base_url'].rstrip('/'))
        with ThreadPoolExecutor(32) as ex: ok = list(ex.map(probe, sorted(regs)))
        return [b for b, good in zip(sorted(regs), ok) if good]
    live['heads'] = healthy(); print('heads', len(live['heads']), flush=True)
    state = dict(limit=96 * len(live['heads']), active=0, sent=0, done=0, err=0, heads=len(live['heads'])); cv = threading.Condition()
    def refresh():
        while True:
            try:
                hs = healthy()
                if hs: live['heads'] = hs
                n = int(json.load(open(ctl))['per_head']) * len(hs)
                with cv: state['limit'] = max(0, n); state['heads'] = len(hs); cv.notify_all()
            except Exception: pass
            time.sleep(60)
    threading.Thread(target=refresh, daemon=True).start()
    inflight = {}
    def next_head():
        # Claude 10-18: least-in-flight head (round-robin piled requests onto slow heads: 150 + queue vs 75)
        while not live['heads']: time.sleep(5)
        with flock:
            hs = live['heads']; live['i'] += 1
            b = min(hs, key=lambda h: (inflight.get(h, 0), (hash(h) + live['i']) % 997))
            inflight[b] = inflight.get(b, 0) + 1
            return b
    def release_head(b):
        with flock: inflight[b] = max(0, inflight.get(b, 0) - 1)
    files = {}; shard = {}   # k -> dict(total, ok)
    def out_for(k):
        with flock:
            if k not in files: files[k] = open(os.path.join(a.dir, f'gen_{k}.jsonl'), 'a')
            return files[k]
    def one(k, s):
        with cv:
            while state['active'] >= state['limit']: cv.wait(5)
            state['active'] += 1
        rec = dict(id=s['id'], kind=s['kind'], lang=s['lang'])
        try:
            remaining = a.stop_epoch - time.time()
            if remaining < 120: rec['error'] = 'not_sent_deadline'; return rec
            base = next_head()
            msgs = l2_messages(s) if a.kind == 'l2' else [dict(role='user', content=prompt(s['task'], s['orig_test'], s['lang']))]
            body = dict(model='teacher', messages=msgs,
                        temperature=0.6, top_p=0.95, top_k=20, max_tokens=32768,
                        chat_template_kwargs=dict(enable_thinking=True, reasoning_effort='medium'))
            t0 = time.time()
            # Claude 10-18: transport failures (connection refused/reset, e.g. a head that just died) are retried on
            # another live head up to 3 times; only then is an error recorded. HTTP 4xx are final.
            for attempt in range(4):
                rec['head'] = base; rec.pop('error', None)
                try:
                    req = urllib.request.Request(base + '/chat/completions', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
                    try:
                        with opener.open(req, timeout=min(1800, max(60, a.stop_epoch - time.time() - 60))) as r: v = json.loads(r.read())
                    finally:
                        release_head(base)
                    ch = v['choices'][0]; m = ch['message']
                    rec.update(finish_reason=ch.get('finish_reason'), content=m.get('content') or '',
                               reasoning=m.get('reasoning_content') or m.get('reasoning') or '', usage=v.get('usage'))
                    break
                except urllib.error.HTTPError as e:
                    rec['error'] = type(e).__name__ + ': ' + str(e)[:300]; break
                except Exception as e:
                    rec['error'] = type(e).__name__ + ': ' + str(e)[:300]
                    if 'timed out' in str(e) or attempt == 3: break
                    time.sleep(10 * (attempt + 1)); base = next_head()
            rec['sec'] = round(time.time() - t0, 1)
            return rec
        finally:
            with cv: state['active'] -= 1; cv.notify_all()
            fo = out_for(k)
            with flock:
                fo.write(json.dumps(rec, ensure_ascii=False) + '\n'); fo.flush()
                state['done'] += 1; state['err'] += 'error' in rec
                if rec.get('finish_reason'):
                    shard[k]['ok'] += 1
                    if shard[k]['ok'] >= shard[k]['total']:
                        open(os.path.join(a.dir, f'gen_{k}.done'), 'w').write(str(shard[k]['ok']))
    def report():
        while True:
            time.sleep(300); print(time.strftime('%H:%M:%S'), dict(state), flush=True)
    threading.Thread(target=report, daemon=True).start()
    spawn = threading.BoundedSemaphore(a.max_threads)
    def run(k, s):
        try: one(k, s)
        finally: spawn.release()
    started = set()
    while time.time() < a.stop_epoch - 120:
        shards = sorted(glob.glob(os.path.join(a.dir, 'seeds_*.jsonl')))
        builder_done = 'BUILD_DONE' in open(os.path.join(a.dir, 'build.log')).read()[-2000:]
        progressed = False
        for p in shards:
            k = re.search(r'seeds_(\d+)\.jsonl$', p).group(1)
            if k in started or os.path.exists(os.path.join(a.dir, f'gen_{k}.done')): continue
            done = set()
            g = os.path.join(a.dir, f'gen_{k}.jsonl')
            if os.path.exists(g):
                for l in open(g):
                    try:
                        d = json.loads(l)
                        if d.get('finish_reason'): done.add(d['id'])
                    except Exception: pass
            seeds = [json.loads(l) for l in open(p)]
            todo = [s for s in seeds if s['id'] not in done]
            with flock: shard[k] = dict(total=len({s['id'] for s in seeds}), ok=len(done))
            if not todo:
                open(os.path.join(a.dir, f'gen_{k}.done'), 'w').write(str(len(done))); started.add(k); continue
            started.add(k); progressed = True
            print('shard', k, 'todo', len(todo), 'done', len(done), flush=True)
            for s in todo:
                if time.time() >= a.stop_epoch - 120:
                    break
                spawn.acquire()      # bounds live threads; the cv gate inside one() bounds live requests
                threading.Thread(target=run, args=(k, s), daemon=True).start()
        if not progressed:
            if builder_done and all(k in started for k in (re.search(r'seeds_(\d+)\.jsonl$', p).group(1) for p in shards)): break
            time.sleep(60)
    for _ in range(a.max_threads):   # wait for every live thread to finish (or the hard stop)
        if not spawn.acquire(timeout=max(1, a.stop_epoch - time.time())): break
    print('GEN_PROD_EXIT', dict(state), flush=True)

if __name__ == '__main__': main()
