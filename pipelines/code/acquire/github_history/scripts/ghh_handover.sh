#!/bin/bash
# ghh_handover.sh NEXT: hand this node back to phase A as soon as NEXT (the next phase A list) is built (code-data
# session f92a5d38, 2026-12-03). ghh_gapfill.sh only checks NEXT between B lists, and a B list is 5M repositories
# (~25 h), so phase A would wait up to a day. This waits for NEXT, and if the running ghh_loop is a B list
# (list_v7b_*) it stops that list now: <run>/STOP makes the driver drain and exit without FDONE and ghh_loop end; then
# STOP is removed and FDONE written, which lets the queue_next.sh ghseqm waiter start NEXT (gapfill sees NEXT and exits).
# The stopped B list resumes later (b_chain.sh / gapfill; finished repositories are skipped).
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
NEXT=${1:?NEXT}
R=$H/full/run_$(hostname -s)
L=$H/full/gapfill_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) handover: $*" >> $L; }
loops() { ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c'; }
log "waiting for $NEXT"
until [ -f "$NEXT" ]; do
  if [ -e $H/full/STOP ] || [ -e $H/full/GAPFILL_STOP ]; then log "stop file, exit"; exit 0; fi
  sleep 300
done
cur=$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -v 'bash -c' | grep -o 'list_[^ ]*' | head -1)
case "$cur" in
  list_v7b_*) ;;
  *) log "$NEXT built; running loop is '${cur:-none}', nothing to stop"; exit 0 ;;
esac
log "$NEXT built; stopping B list $cur early"
touch $R/STOP
until [ "$(loops)" = 0 ]; do sleep 30; done
rm -f $R/STOP
echo "$(date -u +%FT%TZ) handover from $cur" > $R/FDONE
log "B loop ended, STOP removed, FDONE written; ghseqm starts $NEXT"
# 2026-12-09: ghseqm sleeps up to 30 min between its checks for NEXT, and the node idled meanwhile (list_v5a_09: 20 min).
# End that one sleep (child of this node's queue_next.sh ghseqm); it then sees NEXT and FDONE and starts at once.
Q=$(pgrep -u $USER -f '^bash /[^ ]*/queue_next\.sh ghseqm ' | head -1)
if [ -n "$Q" ]; then
  S=$(pgrep -P "$Q" -x sleep | head -1)
  [ -n "$S" ] && kill "$S" && log "woke ghseqm (pid $Q)"
fi
