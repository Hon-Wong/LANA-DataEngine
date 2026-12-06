#!/bin/bash
# follow_snap.sh: run the snapshot export in debug jobs, one at a time and only while no other claude_hfx_* job of ours is
# queued (the account has two debug slots shared with other sessions), then write the card and publish
# LANA-Code/github-code-snapshots. Code-data session f92a5d38, 2026-12-06. Stop: touch <work>/FOLLOW_STOP.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$W/logs/follow_snap.log; MAXJ=${MAXJ:-16}
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
N=$($PY -I -c "import json; print(len(json.load(open('$W/snap/plan.json'))))")
n() { ls $W/stats/snap 2>/dev/null | wc -l; }
log "start host=$(hostname -s) pid=$$ have=$(n)/$N"
jobs=0; last=-1
while [ "$(n)" -lt $N ]; do
  [ -e $W/FOLLOW_STOP ] && { log "stop file"; exit 0; }
  if [ -z "$(squeue -u $USER -h -o %j | grep '^claude_hfx_')" ]; then
    cur=$(n)
    if [ $cur -eq $last ]; then log "FATAL: last job added nothing ($cur)"; exit 2; fi
    [ $jobs -ge $MAXJ ] && { log "FATAL: $MAXJ jobs, still $cur/$N"; exit 2; }
    j=$(sbatch --parsable $W/code/snap_dbg.sbatch); jobs=$((jobs+1)); last=$cur
    log "submitted $j (have $cur/$N)"
  fi
  sleep 120
done
log "export complete; card"
nice -n 10 $PY -I $W/code/card_snapshots.py >> $L 2>&1 || { log "FATAL card"; exit 2; }
bash $W/code/upload_driver.sh LANA-Code/github-code-snapshots $W/stage/LANA-Code__github-code-snapshots
log "driver rc=$?"
