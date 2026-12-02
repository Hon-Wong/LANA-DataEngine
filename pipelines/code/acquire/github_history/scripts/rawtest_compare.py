"""2026-11-30 raw-mode validation (code-data session f92a5d38): for each repo, fetch with the old clone path and the raw
smart-HTTP path into separate test dirs, rebuild the raw one as phase 2 does, run commits()/prs() on both, compare."""
import hashlib, json, os, shutil, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ghhist as G

T = Path(sys.argv[1]); repos = sys.argv[2:]
py = sys.executable; me = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ghhist.py')
for spec in repos:
    full, branch = (spec.split('@') + ['main'])[:2]
    res = {}
    for mode in ('old', 'raw'):
        out = T / mode
        cmd = [py, '-I', me, 'fetch', '--out', str(out), '--repo', full, '--branch', branch] + (['--raw'] if mode == 'raw' else [])
        t = time.time(); p = subprocess.run(cmd, capture_output=True, text=True)
        st = json.loads(p.stdout.strip().split('\n')[-1])
        res[mode] = dict(st=st, wall=round(time.time() - t, 1))
        if not st.get('ok'):
            continue
        tar = out / 'bare' / st['key'][:2] / (st['key'] + '.tar')
        tmp = T / ('x_' + mode); shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
        subprocess.run(['tar', '-xf', str(tar), '-C', str(tmp)], check=True)
        br = st.get('branch') or 'HEAD'
        t = time.time()
        if (tmp / 'refs.json').exists():
            br = G.raw_restore(tmp)['branch']
        res[mode]['restore_sec'] = round(time.time() - t, 1)
        s2 = {}
        rc_, rp_ = G.commits(tmp, br, full, s2), G.prs(tmp, br, full, s2)
        res[mode]['n_commits'] = len(rc_); res[mode]['n_prs'] = len(rp_)
        res[mode]['h_commits'] = hashlib.sha1(json.dumps(rc_, sort_keys=True).encode()).hexdigest()[:12]
        res[mode]['h_prs'] = hashlib.sha1(json.dumps(rp_, sort_keys=True).encode()).hexdigest()[:12]
        shutil.rmtree(tmp, ignore_errors=True)
    o, r = res['old'], res['raw']
    same = all(o.get(k) == r.get(k) for k in ('n_commits', 'n_prs', 'h_commits', 'h_prs'))
    print(json.dumps(dict(repo=full, same=same,
                          old=dict(ok=o['st'].get('ok'), err=o['st'].get('error'), wall=o['wall'], cpu=o['st'].get('cpu_sec'), pack=o['st'].get('pack_bytes'),
                                   nc=o.get('n_commits'), np=o.get('n_prs'), hc=o.get('h_commits'), hp=o.get('h_prs'), br=o['st'].get('branch')),
                          raw=dict(ok=r['st'].get('ok'), err=r['st'].get('error'), wall=r['wall'], cpu=r['st'].get('cpu_sec'), pack=r['st'].get('pack_bytes'),
                                   nc=r.get('n_commits'), np=r.get('n_prs'), hc=r.get('h_commits'), hp=r.get('h_prs'), br=r['st'].get('branch'),
                                   restore=r.get('restore_sec'), thr=r['st'].get('throttled')))), flush=True)
