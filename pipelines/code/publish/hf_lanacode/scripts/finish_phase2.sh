#!/bin/bash
# finish_phase2.sh: export the remaining phase-2 units on this login node (parallel processes), then write the cards and
# publish LANA-Code/github-commits and github-pr-diffs. Code-data session f92a5d38, 2026-12-06.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$W/logs/finish_phase2.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
miss=$($PY -I -c "
import os; d={f[1:4] for f in os.listdir('$W/stats/phase2')}
print(' '.join(str(i) for i in range(4096) if '%03x' % i not in d))")
log "start host=$(hostname -s) pid=$$ missing units: $miss"
for i in $miss; do nice -n 10 $PY -I $W/code/export_phase2.py $i >> $L 2>&1 & done
wait
n=$(ls $W/stats/phase2 | wc -l); log "have $n/4096"
[ $n -eq 4096 ] || { log "FATAL: still missing"; exit 2; }
for k in commits prs; do nice -n 10 $PY -I $W/code/card_phase2.py $k >> $L 2>&1 || { log "FATAL card $k"; exit 2; }; done
for name in github-commits github-pr-diffs; do
  bash $W/code/upload_driver.sh LANA-Code/$name $W/stage/LANA-Code__$name; rc=$?
  log "driver $name rc=$rc"; [ $rc -eq 0 ] || exit 2
done
log "all done"
