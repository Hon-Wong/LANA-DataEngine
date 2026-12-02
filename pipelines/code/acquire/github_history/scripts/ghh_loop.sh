#!/bin/bash
# ghh_loop.sh LIST CONC [OUT] [EXTRA_ARGS]: keep one ghhist phase-1 fdriver running on this login node until its run dir has FDONE or a STOP
# file appears (<out>/STOP for all hosts, <out>/run_<host>/STOP for this host). Code-data session f92a5d38, 2026-11-16.
set -eu
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
LIST=${1:?LIST}; CONC=${2:?CONC}
OUT=${3:-$H/full}; EXTRA=${4:-}; RUN=$OUT/run_$(hostname -s)
mkdir -p "$RUN/logs"
while [ ! -e "$RUN/FDONE" ] && [ ! -e "$RUN/STOP" ] && [ ! -e "$OUT/STOP" ]; do
  echo "$(date -u +%FT%TZ) fdriver start conc=$CONC" >> "$RUN/logs/loop.log"
  "$PY" -I "$H/code/ghhist.py" fdriver --out "$OUT" --list "$LIST" --conc "$CONC" $EXTRA >> "$RUN/logs/fdriver.log" 2>&1 < /dev/null \
      || echo "$(date -u +%FT%TZ) fdriver rc=$?" >> "$RUN/logs/loop.log"
  sleep 10
done
echo "$(date -u +%FT%TZ) loop end" >> "$RUN/logs/loop.log"
