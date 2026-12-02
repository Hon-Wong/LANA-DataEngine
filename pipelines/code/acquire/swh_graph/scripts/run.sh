#!/bin/bash
# Restart loop for swhdl.py driver (Claude 623cf627, 2026-11-15). usage: run.sh ROOT GROUPS CONC
# The driver exits by itself before the login node's 600 s CPU limit; this loop (no CPU) restarts it until DONE or STOP.
ROOT=$1; GRPS=$2; CONC=$3; PART=${4:-}   # not GROUPS: that is a bash builtin array (the user's group ids)
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
CODE=/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/code/swhdl.py
TAG=$(echo "$GRPS" | tr ',' '_')${PART:+_part$(echo "$PART" | sed 's#/#of#')}
while [ ! -f "$ROOT/DONE_$TAG" ] && [ ! -f "$ROOT/STOP" ]; do
  nice -n 10 $PY -I $CODE driver --out "$ROOT" --groups "$GRPS" --conc "$CONC" ${PART:+--part "$PART"} < /dev/null
  echo "$(date -u +%FT%TZ) driver exited rc=$?" >> "$ROOT/run_$(hostname -s)_$TAG.log"
  sleep 5
done
echo "$(date -u +%FT%TZ) loop end" >> "$ROOT/run_$(hostname -s)_$TAG.log"
