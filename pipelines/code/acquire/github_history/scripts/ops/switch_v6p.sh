#!/bin/bash
# switch_v6p.sh CONC: on this login node, drain the current ghhist list (per-host STOP: running clones finish), then start
# a new ghseqm chain: copyleft partial first, then the rest of list_v234, full copyleft, phase A 01, other, phase A 02..13.
# Code-data session f92a5d38, 2026-11-22 (Han asked why GPL repo hildekuehne/Mining_YouTube_dataset is missing: copyleft
# repos have no copy at all, list_v234's rest is history for repos whose HEAD Stack v3 has, so copyleft goes first).
set -u
C=${1:?CONC}
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
h=$(hostname -s); R=$H/full/run_$h; L=$H/full/switch_v6p_$h.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log "drain: touch $R/STOP"; touch $R/STOP
until [ "$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c')" = 0 ]; do sleep 30; done
rm -f $R/STOP; date -u +%FT%TZ > $R/FDONE; log "drained; FDONE marker written; starting chain"
F=$H/full
LISTS="$F/list_v6p_copyleft_partial.jsonl $F/list_v234_mixed.jsonl $F/list_v6a_copyleft.jsonl $F/list_v5a_01.jsonl $F/list_v6b_other.jsonl"
for i in 02 03 04 05 06 07 08 09 10 11 12 13; do LISTS="$LISTS $F/list_v5a_$i.jsonl"; done
exec bash $H/code/queue_next.sh ghseqm v234pause $C $LISTS
