"""Repair threads_all_v1: find buckets corrupted by the two gather jobs' tmp collision, rebuild them, then it is safe to
dedup (code-data session f92a5d38, 2026-11-17). Runs on a compute node (no CPU limit)."""
import glob, os, sys, subprocess, json, time
from pathlib import Path
A = '/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/threads_all_v1'
CODE = '/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/code/gha_threads.py'
COLS = ['repo_id', 'number', 'repo_names', 'kind']


def chk(f):
    import pyarrow.parquet as pq
    try:
        pq.read_table(f, columns=COLS); return None
    except Exception as e:
        return os.path.basename(f)


def main():
    import multiprocessing as mp
    fs = sorted(glob.glob(A + '/threads/b*.parquet'))
    t0 = time.time(); bad = []
    with mp.get_context('fork').Pool(int(os.environ.get('RP_PROCS', '28'))) as p:
        for r in p.imap_unordered(chk, fs):
            if r:
                bad.append(r)
    print(json.dumps(dict(event='scan', files=len(fs), bad=len(bad), buckets=sorted(bad), sec=round(time.time() - t0, 1))), flush=True)
    for name in bad:  # bXXXX.parquet -> delete, re-gather that bucket
        os.remove(A + '/threads/' + name)
    if bad:
        r = subprocess.run(['/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python', '-I', CODE, 'gather',
                            '--out', A, '--nb', '1024', '--procs', str(min(16, len(bad)))],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(r.stdout.decode('utf-8', 'replace')[-500:], flush=True)
        # verify the rebuilt ones
        still = [n for n in bad if chk(A + '/threads/' + n)]
        print(json.dumps(dict(event='rebuilt', count=len(bad), still_bad=still)), flush=True)
    print('REPAIR_OK' if not any(chk(A + '/threads/' + n) for n in bad) else 'REPAIR_FAIL', flush=True)


if __name__ == '__main__':
    main()
