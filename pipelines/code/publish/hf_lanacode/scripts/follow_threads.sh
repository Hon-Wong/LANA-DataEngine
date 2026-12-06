#!/bin/bash
# follow_threads.sh: finish the thread export (resubmit threads_dbg.sbatch while buckets are missing, at most MAXJ jobs and
# stop if a job adds nothing), then write both cards and publish LANA-Code/github-pr-threads and github-issue-threads.
# Code-data session f92a5d38, 2026-12-06. Stop: touch <work>/FOLLOW_STOP.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$W/logs/follow_threads.log; MAXJ=${MAXJ:-6}
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
n() { grep -l '"v": 2' $W/stats/threads/*.json 2>/dev/null | wc -l; }
log "start host=$(hostname -s) pid=$$ have=$(n)"
jobs=0; last=-1
while [ "$(n)" -lt 1024 ]; do
  [ -e $W/FOLLOW_STOP ] && { log "stop file"; exit 0; }
  if [ -z "$(squeue -u $USER -h -n claude_hfx_threads -o %i)" ]; then
    cur=$(n)
    if [ $cur -eq $last ]; then log "FATAL: last job added nothing ($cur)"; exit 2; fi
    [ $jobs -ge $MAXJ ] && { log "FATAL: $MAXJ jobs, still $cur/1024"; exit 2; }
    j=$(sbatch --parsable $W/code/threads_dbg.sbatch); jobs=$((jobs+1)); last=$cur
    log "submitted $j (have $cur)"
  fi
  sleep 120
done
log "export complete; cards"
for k in pr issue; do nice -n 10 $PY -I $W/code/card_threads.py $k >> $L 2>&1 || { log "FATAL card $k"; exit 2; }; done
for name in github-pr-threads github-issue-threads; do
  log "publish $name"
  bash $W/code/upload_driver.sh LANA-Code/$name $W/stage/LANA-Code__$name; rc=$?
  log "driver $name rc=$rc"; [ $rc -eq 0 ] || exit 2
done
log "all done"
