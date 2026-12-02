"""Does an authenticated git clone avoid GitHub's anonymous 401 limit? (code-data session f92a5d38, 2026-11-17)
Re-clones (depth 1, bare, into /dev/shm, deleted at once) repositories this host already fetched, so the pipeline is not
touched. Token: ~/.config/claude_gh/token (mode 600), passed to git through GIT_CONFIG_* environment variables only
(not argv, not URLs, not logs). usage: gh_auth_pilot.py DONE_JSONL N CONC [anon]"""
import base64, json, os, random, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
done_f, n, conc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
anon = len(sys.argv) > 4 and sys.argv[4] == 'anon'
names = []
with open(done_f, 'rb') as fh:
    fh.seek(0, 2); fh.seek(max(0, fh.tell() - 4_000_000)); fh.readline()
    for l in fh:
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get('ok') and (r.get('size_kb') or 1e9) < 3000:
            names.append(r['repo'])
random.Random(7).shuffle(names); names = names[:n]
env = dict(os.environ, GIT_TERMINAL_PROMPT='0', LC_ALL='C')
if not anon:
    tok = open(os.path.expanduser('~/.config/claude_gh/token')).read().strip()
    env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
               GIT_CONFIG_VALUE_0='AUTHORIZATION: basic ' + base64.b64encode(('x-access-token:' + tok).encode()).decode())
    del tok
root = '/dev/shm/claude_ghpilot_%d' % os.getpid()
os.makedirs(root)
def one(i):
    d = '%s/%d' % (root, i); t0 = time.time()
    r = subprocess.run(['git', 'clone', '-q', '--bare', '--depth', '1', 'https://github.com/%s.git' % names[i], d],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=300)
    shutil.rmtree(d, ignore_errors=True)
    err = r.stderr.decode('utf-8', 'replace')
    return ('ok' if r.returncode == 0 else '401' if ' 401' in err else '403' if ' 403' in err else '429' if '429' in err else 'other'), time.time() - t0
t0 = time.time(); res = {}
with ThreadPoolExecutor(conc) as ex:
    for k, s in ex.map(one, range(len(names))):
        res[k] = res.get(k, 0) + 1
shutil.rmtree(root, ignore_errors=True)
el = time.time() - t0
print(json.dumps(dict(mode='anon' if anon else 'auth', host=os.uname()[1].split('.')[0], n=len(names), conc=conc, sec=round(el),
                      per_hour=round(len(names) / el * 3600), result=res)))
