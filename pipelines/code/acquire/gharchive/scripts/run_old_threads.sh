#!/bin/bash
# run_old_threads.sh: assemble the 2011-02..2014-12 GH Archive events (old timeline format, run_qold_*) into PR / issue
# threads, which threads_all_v1 (gathered 11-17 before these runs finished) never included. Code-data session f92a5d38,
# 2026-11-23 (found while indexing discussions per repo for ghq). Login node: small workers, retried until gather ends
# (a worker past the 600 s CPU limit is killed; scatter / gather resume from their done markers).
G=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115
OUT=$G/threads_old_v1
RUNS=$(ls -d $G/run_qold_* | tr '\n' ',' | sed 's/,$//')
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $G/code/gha_threads.py"
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for i in $(seq 1 20); do
  echo "$(date -u +%FT%TZ) attempt $i" >> $OUT.log
  nice -n 10 $PY scatter --out $OUT --runs $RUNS --nb 64 --procs 3 --chunk-gb 0.5 >> $OUT.log 2>&1 < /dev/null && \
  nice -n 10 $PY gather --out $OUT --nb 64 --procs 3 >> $OUT.log 2>&1 < /dev/null && { echo "$(date -u +%FT%TZ) done" >> $OUT.log; exit 0; }
  sleep 30
done
