#!/bin/bash
# ghf_login_loop.sh WORKERS TIER [TIER...]: snapshot fetch on a login node (code-data session f92a5d38, 2026-11-16).
# Same ghf_fetch.py as the serial job, for tiers that only this host fetches (sub-tiers split by build_tier.py --part,
# so no repository is fetched twice). Login nodes kill a process after 600 s CPU: workers are recycled every
# GHF_MAXTASKS repos and the parent exits after --deadline-min; this loop restarts it until fetch/<tier>/complete.json.
set -u
W=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k
G=${GHF_S:-/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf}
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
WORKERS=${1:?WORKERS}; shift
LOG=$G/fetch/login_$(hostname -s).log
mkdir -p "$G/fetch"
export GHF_MAXTASKS=${GHF_MAXTASKS:-40} GHF_GAP=${GHF_GAP:-0.25} OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for T in "$@"; do
  until [ -f "$G/discover/$T/done.json" ]; do sleep 300; done
  until [ -f "$G/fetch/$T/complete.json" ]; do
    [ -f "$G/fetch/STOP" ] && { echo "$(date -u +%FT%TZ) STOP" >> "$LOG"; exit 2; }
    [ -f "$G/fetch/STOP_$(hostname -s)" ] && { echo "$(date -u +%FT%TZ) STOP host" >> "$LOG"; exit 2; }
    export GHF_JOB=L$(hostname -s | tr -dc 0-9)_$(date +%s)
    echo "$(date -u +%FT%TZ) start $T job=$GHF_JOB" >> "$LOG"
    nice -n 10 "$PY" -I -u "$W/scripts/ghf_fetch.py" "$T" --deadline-min "${DEADLINE_MIN:-30}" --workers "$WORKERS" >> "$LOG" 2>&1 < /dev/null
    echo "$(date -u +%FT%TZ) end $T rc=$?" >> "$LOG"
    sleep 10
  done
  echo "$(date -u +%FT%TZ) complete $T" >> "$LOG"
done
