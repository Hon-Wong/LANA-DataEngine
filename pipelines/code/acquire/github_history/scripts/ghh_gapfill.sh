#!/bin/bash
# ghh_gapfill.sh NEXT TAG0 CONC B_LIST...: fill the gap while gql_resolve.py is still building the next phase A list
# (code-data session f92a5d38, 2026-12-01). Raw mode made fetching ~370k repos/h, but the resolver builds a 5M-row phase A
# list in ~40 h (125k/h, already 4 GraphQL threads), so the ghseqm chain would sit idle ~30 h after each list.
# Waits for this node's current list to end (FDONE, no ghh_loop). While NEXT does not exist yet it runs the given B
# lists in order (the same list_v7b_* files b_chain.sh runs after phase A; repos done here are skipped there). The FDONE
# of each finished list is kept as FDONE_<tag>_gapfill. As soon as NEXT exists it leaves FDONE in place and exits, so the
# queue_next.sh ghseqm waiter (which only looks at FDONE once NEXT exists) starts NEXT. Stops on <out>/STOP or
# <out>/GAPFILL_STOP (checked between lists; a running B list is stopped like any list, with <out>/run_<host>/STOP).
# 2026-12-04: never take an FDONE that the ghseqm waiter is waiting for. When list_v5a_06 was built, ghh_handover.sh
# stopped the B lists and wrote FDONE for ghseqm (which polls every 10 min), but ghh_cycle.sh at once started the gap
# filler for list_v5a_07, which polls every 5 min and took that FDONE on three hosts, so phase A ran on login02 alone.
# Now, while the last ghseqm line in queue_next_<host>.log is "ghseqm waits for FDONE, then X" and X is built, FDONE
# is left for ghseqm and this script keeps waiting (for the end of X).
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
NEXT=${1:?NEXT}; TAG=${2:?TAG0}; C=${3:?CONC}; shift 3
R=$H/full/run_$(hostname -s)
L=$H/full/gapfill_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
loops() { ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c'; }
Q=$H/full/queue_next_$(hostname -s).log
qwants() {  # true while ghseqm on this node waits for FDONE to start a phase A list that is already built
  local l; l=$(grep 'ghseqm' $Q 2>/dev/null | tail -n 1)
  case "$l" in
    *"ghseqm waits for FDONE, then "*) [ -f "${l##*then }" ] ;;
    *"ghseqm: waiting for "*" to be built") x=${l##*waiting for }; [ -f "${x% to be built}" ] ;;  # 2026-12-06: built while it sleeps
    *) return 1 ;;
  esac
}
log "start: next=$NEXT tag0=$TAG conc=$C lists=$*"
for BL in "$@"; do
  while :; do
    until [ -f $R/FDONE ] && [ "$(loops)" = 0 ]; do
      if [ -e $H/full/STOP ] || [ -e $H/full/GAPFILL_STOP ]; then log "stop file, exit"; exit 0; fi
      sleep 300
    done
    if [ -f "$NEXT" ]; then log "$NEXT is built: leave FDONE to ghseqm, exit"; exit 0; fi
    qwants || break
    log "ghseqm is waiting to start a built phase A list: leave FDONE to it"
    sleep 300
  done
  if [ -e $H/full/STOP ] || [ -e $H/full/GAPFILL_STOP ]; then log "stop file, exit"; exit 0; fi
  mv $R/FDONE $R/FDONE_${TAG}_gapfill
  log "start $BL (kept FDONE as FDONE_${TAG}_gapfill)"
  bash $H/code/ghh_loop.sh $BL $C
  TAG=$(basename $BL .jsonl)
done
log "all given B lists done"
