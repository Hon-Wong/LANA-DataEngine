#!/bin/bash
# ghh_racefix_20261204.sh stopB|keep : one-off repair of the 2026-12-04 FDONE race (code-data session f92a5d38).
# When list_v5a_06 was built (18:43Z), ghh_handover.sh stopped the B lists and wrote FDONE for the ghseqm waiter, but the
# next ghh_cycle.sh iteration started ghh_gapfill.sh for list_v5a_07 at once and took that FDONE on login01/05/07, so
# those hosts went back to list_v7b_003 while ghseqm kept waiting and phase A ran on login02 alone.
#  1. stop this host's old ghh_cycle.sh 07 13 and its ghh_gapfill.sh / ghh_handover.sh for list_v5a_07 (exact command
#     lines, own user only; a running ghh_loop is not touched by this step);
#  2. stopB: stop the running B list (list_v7b_*) with <run>/STOP, wait for its loop to end, remove STOP and write FDONE,
#     which the waiting ghseqm takes within 10 min to start list_v5a_06 (the stopped B list resumes later);
#  3. start ghh_cycle.sh 07 13 again; ghh_gapfill.sh now leaves FDONE alone while ghseqm waits for a built list.
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
F=$H/full
R=$F/run_$(hostname -s)
L=$F/gapfill_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) racefix: $*" >> $L; }
loops() { ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c'; }
MODE=${1:?stopB|keep}
log "start ($MODE)"
for pat in "bash $H/code/ghh_cycle.sh 07 13" "bash $H/code/ghh_gapfill.sh $F/list_v5a_07.jsonl " "bash $H/code/ghh_handover.sh $F/list_v5a_07.jsonl"; do
  for p in $(pgrep -u $USER -f "ghh_(cycle|gapfill|handover)\.sh"); do
    a=$(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null)
    case "$a" in "$pat"*) kill $p && log "stopped $p: ${a:0:110}" ;; esac
  done
done
if [ "$MODE" = stopB ]; then
  cur=$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -v 'bash -c' | grep -o 'list_[^ ]*' | head -1)
  case "$cur" in
    list_v7b_*)
      log "stopping B list $cur"
      touch $R/STOP
      for i in $(seq 1 80); do [ "$(loops)" = 0 ] && break; sleep 15; done
      if [ "$(loops)" != 0 ]; then log "loop still running after 20 min; STOP left in place, not writing FDONE"; exit 1; fi
      rm -f $R/STOP
      [ -e $R/FDONE ] || echo "$(date -u +%FT%TZ) racefix handover from $cur" > $R/FDONE
      log "B loop ended, STOP removed, FDONE written for ghseqm (list_v5a_06)" ;;
    *) log "running loop is '${cur:-none}', nothing to stop" ;;
  esac
fi
setsid nohup bash $H/code/ghh_cycle.sh 07 13 > /dev/null 2>&1 < /dev/null &
log "ghh_cycle.sh 07 13 restarted (pid $!)"
