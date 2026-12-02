#!/bin/bash
# gql_resolve_loop.sh: keep gql_resolve.py running until ALL_DONE or STOP (code-data session f92a5d38, 2026-11-22).
# Each python run exits after a query budget (login-node 600 s CPU limit per process) and resumes from its part files.
set -u
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full
D=$R/v2/gql
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
mkdir -p $D
while [ ! -e $D/ALL_DONE ] && [ ! -e $D/STOP ]; do
  # threads: 2 by default (GitHub's secondary limit counts ~60 s of GraphQL response time per minute); a throttle writes THREADS=1
  T=$(cat $D/THREADS 2>/dev/null || echo 2)
  timeout 3600 nice -n 10 $PY -I $R/code/gql_resolve.py --src-dir $R/v2 --dst-dir $H --gql-dir $D --threads $T --batch 50 --max-queries 2400 >> $D/resolve.log 2>&1 < /dev/null
  rc=$?
  echo "{\"event\": \"loop_rc\", \"rc\": $rc, \"t\": \"$(date -u +%FT%TZ)\"}" >> $D/resolve.log
  [ $rc = 3 ] && { echo "auth failed, loop stops" >> $D/resolve.log; exit 3; }
  sleep 5
done
