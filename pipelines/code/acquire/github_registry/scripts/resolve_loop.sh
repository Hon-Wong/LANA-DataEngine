#!/bin/bash
# resolve_loop.sh CAND OUT K N THREADS: restart resolve.py (it exits at 400 s CPU) until DONE_partK or STOP.
set -eu
CAND=${1:?}; OUT=${2:?}; K=${3:?}; N=${4:?}; TH=${5:-4}
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
CODE=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/code/resolve.py
mkdir -p "$OUT"
while [ ! -e "$OUT/DONE_part$K" ] && [ ! -e "$OUT/STOP" ]; do
  "$PY" -I "$CODE" --cand "$CAND" --out "$OUT" --part "$K/$N" --threads "$TH" >> "$OUT/run_part$K.log" 2>&1 < /dev/null || true
  sleep 5
done
