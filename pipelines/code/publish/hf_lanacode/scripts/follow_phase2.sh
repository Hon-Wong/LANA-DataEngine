#!/bin/bash
# follow_phase2.sh: once the crawl log is gathered (it supplies fetched_at/clone_head), run the phase-2 consolidation in
# debug jobs (one claude_hfx_* job at a time), then write the cards and publish LANA-Code/github-commits and
# LANA-Code/github-pr-diffs. Code-data session f92a5d38, 2026-12-06. Stop: touch <work>/FOLLOW_STOP.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$W/logs/follow_phase2.log; MAXJ=${MAXJ:-20}
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
n() { ls $W/stats/phase2 2>/dev/null | wc -l; }
log "start host=$(hostname -s) pid=$$"
until [ "$(ls $W/stats/crawl 2>/dev/null | wc -l)" -ge 256 ]; do
  [ -e $W/FOLLOW_STOP ] && { log "stop file"; exit 0; }
  sleep 300
done
log "crawl log ready; have $(n)/4096"
jobs=0; last=-1
while [ "$(n)" -lt 4096 ]; do
  [ -e $W/FOLLOW_STOP ] && { log "stop file"; exit 0; }
  if [ -z "$(squeue -u $USER -h -o %j | grep '^claude_hfx_')" ]; then
    cur=$(n)
    if [ $cur -eq $last ]; then log "FATAL: last job added nothing ($cur)"; exit 2; fi
    [ $jobs -ge $MAXJ ] && { log "FATAL: $MAXJ jobs, still $cur/4096"; exit 2; }
    j=$(sbatch --parsable $W/code/phase2_dbg.sbatch); jobs=$((jobs+1)); last=$cur
    log "submitted $j (have $cur/4096)"
  fi
  sleep 120
done
log "export complete; cards"
for k in commits prs; do nice -n 10 $PY -I $W/code/card_phase2.py $k >> $L 2>&1 || { log "FATAL card $k"; exit 2; }; done
for name in github-commits github-pr-diffs; do
  bash $W/code/upload_driver.sh LANA-Code/$name $W/stage/LANA-Code__$name; rc=$?
  log "driver $name rc=$rc"; [ $rc -eq 0 ] || exit 2
done
log "all done"
