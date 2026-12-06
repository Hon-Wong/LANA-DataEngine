#!/bin/bash
# run_registry.sh: export the 64 registry buckets (one process each: login nodes cap a process at 600 CPU-s), write the
# card, then publish LANA-Code/github-repo-registry with the watchdog driver. Code-data session f92a5d38, 2026-12-06.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$W/logs/run_registry.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log "start host=$(hostname -s) pid=$$"
for b in $(seq 0 63); do
  [ -e $W/stats/registry/b$(printf %02d $b).json ] && continue
  for try in 1 2 3; do
    nice -n 10 $PY -I $W/code/export_registry.py $b >> $L 2>&1 && break
    log "bucket $b try $try failed"; sleep 10
  done
  [ -e $W/stats/registry/b$(printf %02d $b).json ] || { log "FATAL bucket $b"; exit 2; }
done
nice -n 10 $PY -I $W/code/card_registry.py >> $L 2>&1 || { log "FATAL card"; exit 2; }
log "export+card done; publishing"
bash $W/code/upload_driver.sh LANA-Code/github-repo-registry $W/stage/LANA-Code__github-repo-registry
log "driver rc=$?"
