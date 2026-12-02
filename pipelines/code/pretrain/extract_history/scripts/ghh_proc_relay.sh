#!/bin/bash
# ghh_proc_relay.sh: keep one ghhist phase-2 job queued or running (code-data session f92a5d38, 2026-11-17).
# Every 10 min: if fewer than PROC_JOBS (default 1) claude_ghh_proc jobs are pending or running, submit ghh_process.sbatch (PROC_NODES nodes, 4 h).
# 2026-11-17: 1 node by default — the account CPU quota (MaxCpuPerAccount) is shared with other sessions' big jobs, so a
# 4-node job sat PENDING for hours; 1-node jobs schedule in gaps and phase 2 catches up (tars are kept).
# Ends when every phase-1 run dir has FDONE and the processed count reaches the ok clone count. Stop: <H>/full/RELAY_STOP.
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
L=$H/full/proc/logs/relay.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log start
while [ ! -e $H/full/RELAY_STOP ]; do
  n=$(squeue -h -u $USER -n claude_ghh_proc -o %i 2>/dev/null | wc -l)
  if [ "$n" -lt "${PROC_JOBS:-1}" ]; then  # 2026-11-17: up to PROC_JOBS jobs queued/running at once
    J=$(cd $H/code && sbatch --parsable --nodes=${PROC_NODES:-1} ghh_process.sbatch < /dev/null 2>>$L)
    log "submitted ${J:-FAILED}"
  fi
  runs=$(ls -d $H/full/run_* 2>/dev/null | wc -l); fd=$(ls $H/full/run_*/FDONE 2>/dev/null | wc -l)
  if [ "$runs" -gt 0 ] && [ "$fd" = "$runs" ]; then
    ok=$(cat $H/full/run_*/done.jsonl | grep -c '"ok": true'); pr=$(ls -d $H/full/proc/??/* 2>/dev/null | wc -l)
    log "phase 1 done: ok $ok, processed dirs $pr"
    # 2026-11-17: also needs <H>/full/RELAY_MAY_END — after list_v1 every host briefly has FDONE before queue_next.sh
    # renames it to FDONE_v1 and starts list_v2; the relay must not end in that window
    [ "$pr" -ge "$ok" ] && [ -e $H/full/RELAY_MAY_END ] && { log end; exit 0; }
  fi
  sleep 600
done
log stop
