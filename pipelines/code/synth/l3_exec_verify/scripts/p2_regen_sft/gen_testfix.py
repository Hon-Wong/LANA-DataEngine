#!/usr/bin/env python3
"""Claude 2026-10-17. Test-repair requests to the shared Flash-Next fleet (served alias 'teacher').
Same request protocol as Codex's L3 producer: one user message, no system role, thinking on, reasoning_effort medium,
T=0.6 / top_p 0.95 / top_k 20, max_tokens 32768. The model sees the task and the ORIGINAL test only, never a
solution, so a repaired test is independent of the task-only solution it is later executed against."""
import argparse, glob, json, os, threading, time, urllib.request, itertools
from concurrent.futures import ThreadPoolExecutor

PY_RULE = "plain Python 3 `assert` statements (imports allowed)"
CPP_RULE = "a complete C++17 `int main()` that uses `assert` from <cassert>, with every #include it needs"

def prompt(task, test, lang):
    fence = 'python' if lang == 'py' else 'cpp'
    return f"""You are given a programming task and a test suite that was written for it. Some assertions in the test suite may have wrong expected values: the test author may have made arithmetic, off-by-one or logic mistakes.

Produce a corrected test suite.

Rules:
- Work out the correct expected result of every assertion yourself, directly from the task statement. Do not assume the existing expected values are right.
- Keep the same function/class names, signatures and call inputs. Only change expected values that are wrong.
- If the task statement does not determine the correct result of an assertion (ambiguous or unspecified behaviour), delete that assertion instead of guessing.
- Do not write a solution, do not define or redefine the function or class under test, and do not print anything.
- The test suite will be appended after a correct solution and executed, so it must be {PY_RULE if lang == 'py' else CPP_RULE}.
- Output exactly one fenced code block containing the complete corrected test suite, and nothing after it.

Task:
{task}

Test suite:
```{fence}
{test}
```"""

def heads(instances, job):
    out = []
    for p in sorted(glob.glob(instances + '/*.json')):
        try:
            r = json.load(open(p))
            if str(r.get('job')) == job and r.get('model') == 'teacher': out.append(r['base_url'].rstrip('/'))
        except Exception: pass
    return sorted(set(out))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seeds', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--instances', required=True); ap.add_argument('--job', required=True)
    ap.add_argument('--concurrency', type=int, default=512); ap.add_argument('--stop-epoch', type=float, required=True)
    a = ap.parse_args()
    if not os.environ.get('SLURM_JOB_ID'): raise SystemExit('run inside the fleet allocation')
    hs = heads(a.instances, a.job); print('heads', len(hs), flush=True)
    done = set()
    if os.path.exists(a.out):
        for l in open(a.out):
            try: d = json.loads(l); done.add(d['id']) if d.get('finish_reason') else None
            except Exception: pass
    seeds = [json.loads(l) for l in open(a.seeds)]; todo = [s for s in seeds if s['id'] not in done]
    print('todo', len(todo), 'done', len(done), flush=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    lock = threading.Lock(); fo = open(a.out, 'a'); rr = itertools.cycle(hs); cnt = [0]
    def one(s):
        with lock: base = next(rr)
        body = dict(model='teacher', messages=[dict(role='user', content=prompt(s['task'], s['orig_test'], s['lang']))],
                    temperature=0.6, top_p=0.95, top_k=20, max_tokens=32768,
                    chat_template_kwargs=dict(enable_thinking=True, reasoning_effort='medium'))
        t0 = time.time(); rec = dict(id=s['id'], kind=s['kind'], lang=s['lang'], head=base)
        remaining = a.stop_epoch - time.time()
        if remaining < 120: rec.update(error='not_sent_deadline'); return rec
        try:
            req = urllib.request.Request(base + '/chat/completions', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
            with opener.open(req, timeout=min(1800, remaining - 60)) as r: v = json.loads(r.read())
            ch = v['choices'][0]; m = ch['message']
            rec.update(finish_reason=ch.get('finish_reason'), content=m.get('content') or '',
                       reasoning=m.get('reasoning_content') or m.get('reasoning') or '', usage=v.get('usage'))
        except Exception as e:
            rec.update(error=type(e).__name__ + ': ' + str(e)[:300])
        rec['sec'] = round(time.time() - t0, 1)
        with lock:
            fo.write(json.dumps(rec, ensure_ascii=False) + '\n'); fo.flush(); cnt[0] += 1
            if cnt[0] % 100 == 0: print('done', cnt[0], time.strftime('%H:%M:%S'), flush=True)
        return rec
    with ThreadPoolExecutor(a.concurrency) as ex: list(ex.map(one, todo))
    print('GEN_FINISHED', cnt[0], flush=True)

if __name__ == '__main__': main()
