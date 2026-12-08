#!/bin/bash
# ghh_handover_now_20261206.sh: one-off repair (code-data session f92a5d38, 2026-12-06). When list_v5a_07 was built, the
# new cycle's gap filler for list_v5a_08 took the FDONE that ghh_handover.sh had written for ghseqm (ghseqm was in its
# 30-min "waiting for <list> to be built" sleep, which the old guard did not recognise), so login01/02 went back to a B
# list. This stops the running B list (<run>/STOP, wait for the loop to end), removes STOP and writes FDONE; ghseqm, now
# in "waits for FDONE", takes it within 10 min and the patched guard keeps the gap filler away.
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
R=$H/full/run_$(hostname -s)
L=$H/full/gapfill_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) handover_now: $*" >> $L; }
loops() { ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c'; }
cur=$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -v 'bash -c' | grep -o 'list_[^ ]*' | head -1)
case "$cur" in list_v7b_*) ;; *) log "running loop is '${cur:-none}', nothing to do"; exit 0 ;; esac
log "stopping B list $cur"
touch $R/STOP
for i in $(seq 1 80); do [ "$(loops)" = 0 ] && break; sleep 15; done
if [ "$(loops)" != 0 ]; then log "loop still running after 20 min; STOP left in place"; exit 1; fi
rm -f $R/STOP
[ -e $R/FDONE ] || echo "$(date -u +%FT%TZ) handover_now from $cur" > $R/FDONE
log "B loop ended, STOP removed, FDONE written for ghseqm (list_v5a_07)"
