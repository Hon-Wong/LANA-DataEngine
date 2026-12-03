#!/bin/bash
# ghh_cycle.sh FIRST LAST: run the gap filler + hand-over pair for every phase A list list_v5a_FIRST..LAST in turn
# (code-data session f92a5d38, 2026-12-03). ghh_gapfill.sh and ghh_handover.sh each cover one gap and then exit; after
# list_v5a_05 the four hosts idled 30 min because nothing restarted them. For each NEXT this starts ghh_handover.sh NEXT in
# the background and ghh_gapfill.sh NEXT in the foreground, passing only the B lists this host has not finished yet
# (no FDONE_list_v7b_NNN_gapfill marker), so finished lists are not re-read. It first waits for any pair already running.
# Stops on <out>/STOP or <out>/GAPFILL_STOP (checked between gaps).
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
F=$H/full
R=$F/run_$(hostname -s)
L=$F/gapfill_$(hostname -s).log
FIRST=${1:?FIRST}; LAST=${2:?LAST}
log() { echo "$(date -u +%FT%TZ) cycle: $*" >> $L; }
mine() { ps -u $USER -o args= | grep -E "^bash $H/code/ghh_(gapfill|handover)\.sh" | grep -vc 'bash -c'; }
log "start list_v5a_$FIRST .. list_v5a_$LAST"
while [ "$(mine)" != 0 ]; do sleep 300; done
for n in $(seq -w $FIRST $LAST); do
  if [ -e $F/STOP ] || [ -e $F/GAPFILL_STOP ]; then log "stop file, exit"; exit 0; fi
  NEXT=$F/list_v5a_$n.jsonl
  prev=$(printf 'list_v5a_%02d' $((10#$n - 1)))
  todo=""
  for f in $(ls $F/list_v7b_[0-9][0-9][0-9].jsonl | sort); do
    b=$(basename $f .jsonl)
    [ -e $R/FDONE_${b}_gapfill ] || todo="$todo $f"
  done
  log "gap before $(basename $NEXT): $(echo $todo | wc -w) B lists left"
  bash $H/code/ghh_handover.sh $NEXT &
  bash $H/code/ghh_gapfill.sh $NEXT $prev 96 $todo
  wait
done
log "all phase A lists covered"
