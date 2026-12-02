#!/bin/bash
# gha_qloop.sh OUT CONC: keep one v7 work-sharing GH Archive qdriver running on this host until the global day order is
# exhausted (OUT/QDONE) or a STOP file appears (OUT/STOP, or claims_v7/STOP for all hosts).
# qdriver exits after 400 s of its own CPU (login-node limit 600 s per process); this loop restarts it.
# Claude code-data session f92a5d38, 2026-11-16.
set -eu
G=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
OUT=${1:?OUT}; CONC=${2:?CONC}
mkdir -p "$OUT/logs"
while [ ! -e "$OUT/QDONE" ] && [ ! -e "$OUT/STOP" ] && [ ! -e "$G/claims_v7/STOP" ]; do
  echo "$(date -u +%FT%TZ) qdriver start conc=$CONC" >> "$OUT/logs/qloop.log"
  "$PY" -I "$G/code/gharchive.py" qdriver --out "$OUT" --order "${ORDER:-$G/run/days_v1.txt}" --claims "$G/claims_v7" \
      --conc "$CONC" >> "$OUT/logs/qdriver.log" 2>&1 < /dev/null || echo "$(date -u +%FT%TZ) qdriver rc=$?" >> "$OUT/logs/qloop.log"
  echo "$(date -u +%FT%TZ) qdriver exited" >> "$OUT/logs/qloop.log"
  sleep 10
done
echo "$(date -u +%FT%TZ) loop end" >> "$OUT/logs/qloop.log"
