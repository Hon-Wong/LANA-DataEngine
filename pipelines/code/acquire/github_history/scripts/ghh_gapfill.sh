#!/bin/bash
# ghh_gapfill.sh NEXT TAG0 CONC B_LIST...: fill the gap while gql_resolve.py is still building the next phase A list
# (code-data session f92a5d38, 2026-12-01). Raw mode made fetching ~370k repos/h, but the resolver builds a 5M-row phase A
# list in ~40 h (125k/h, already 4 GraphQL threads), so the ghseqm chain would sit idle ~30 h after each list.
# Waits for this node's current list to end (FDONE, no ghh_loop). While NEXT does not exist yet it runs the given B
# lists in order (the same list_v7b_* files b_chain.sh runs after phase A; repos done here are skipped there). The FDONE
# of each finished list is kept as FDONE_<tag>_gapfill. As soon as NEXT exists it leaves FDONE in place and exits, so the
# queue_next.sh ghseqm waiter (which only looks at FDONE once NEXT exists) starts NEXT. Stops on <out>/STOP or
# <out>/GAPFILL_STOP (checked between lists; a running B list is stopped like any list, with <out>/run_<host>/STOP).
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
NEXT=${1:?NEXT}; TAG=${2:?TAG0}; C=${3:?CONC}; shift 3
R=$H/full/run_$(hostname -s)
L=$H/full/gapfill_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
loops() { ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c'; }
log "start: next=$NEXT tag0=$TAG conc=$C lists=$*"
for BL in "$@"; do
  until [ -f $R/FDONE ] && [ "$(loops)" = 0 ]; do
    if [ -e $H/full/STOP ] || [ -e $H/full/GAPFILL_STOP ]; then log "stop file, exit"; exit 0; fi
    sleep 300
  done
  if [ -f "$NEXT" ]; then log "$NEXT is built: leave FDONE to ghseqm, exit"; exit 0; fi
  if [ -e $H/full/STOP ] || [ -e $H/full/GAPFILL_STOP ]; then log "stop file, exit"; exit 0; fi
  mv $R/FDONE $R/FDONE_${TAG}_gapfill
  log "start $BL (kept FDONE as FDONE_${TAG}_gapfill)"
  bash $H/code/ghh_loop.sh $BL $C
  TAG=$(basename $BL .jsonl)
done
log "all given B lists done"
