#!/usr/bin/env python3
"""farm.py SCRIPT N STATS_FMT [MARKER]: run `SCRIPT b` for every b in 0..N-1 assigned to this srun task (b % ntasks ==
procid) whose stats file STATS_FMT % b does not exist yet (or lacks the string MARKER); stops starting new buckets 4 min before the job ends.
Code-data session f92a5d38, 2026-12-06."""
import os, subprocess, sys, time
script, n, fmt = sys.argv[1], int(sys.argv[2]), sys.argv[3]
marker = sys.argv[4] if len(sys.argv) > 4 else ''


def done(b):
    try:
        return marker in open(fmt % b).read()
    except OSError:
        return False


pid, nt = int(os.environ.get('SLURM_PROCID', 0)), int(os.environ.get('SLURM_NTASKS', 1))
end = float(os.environ.get('FARM_END', time.time() + 1e9))
py = sys.executable
for b in range(pid, n, nt):
    if done(b):
        continue
    if time.time() > end - float(os.environ.get('FARM_MARGIN', 240)):  # no new unit that cannot finish
        print('time up', pid, flush=True); break
    r = subprocess.run([py, '-I', script, str(b)])
    if r.returncode:
        print('FAIL', b, r.returncode, flush=True)
