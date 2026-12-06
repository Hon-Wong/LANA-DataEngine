#!/bin/bash
# republish.sh [--after PID] ORG/NAME FOLDER [ORG/NAME FOLDER ...]: (optionally wait for PID to exit, then) run
# upload_driver.sh for each pair in order; stops at the first failure. Code-data session f92a5d38, 2026-12-06.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
L=$W/logs/republish_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
if [ "${1:-}" = --after ]; then p=$2; shift 2; log "waiting for pid $p"; while kill -0 $p 2>/dev/null; do sleep 60; done; fi
while [ $# -ge 2 ]; do
  log "publish $1"; bash $W/code/upload_driver.sh $1 $2; rc=$?; log "driver $1 rc=$rc"
  [ $rc -eq 0 ] || exit 2
  shift 2
done
log "done"
