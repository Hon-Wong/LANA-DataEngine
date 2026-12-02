#!/bin/bash
# restart_after_maint_20261125.sh HOST: restart this code-data session's long-running processes on one login node after the
# Leonardo maintenance of 2026-11-23 07:00Z .. 11-25 07:00Z (all login-node processes were stopped).
# Run once per node:  ssh hwang004@<node>-ext... "bash $H/code/restart_after_maint_20261125.sh <node>"
# Everything resumes from files on scratch (done.jsonl, slices, part files, shard state). Nothing is deleted.
set -u
SC=/leonardo_scratch/large/userexternal/hwang004
H=$SC/claude_ghhist_20261115; F=$H/full
C=$SC/claude_copyleft_20261122; R=$SC/claude_repo_registry_20261116; L=$SC/claude_repo_lookup_20261122
h=${1:?HOST}
start() { setsid nohup "$@" > /dev/null 2>&1 < /dev/null & }
already() { ps -u $USER -o args= | grep -v grep | grep -q -- "$1"; }

# 1. ghhist chain: same order as before the maintenance; the copyleft partial list resumes (done repos are skipped)
if ! already 'queue_next.sh ghseqm'; then
  rm -f $F/run_$h/STOP $F/run_$h/RESTART
  [ -e $F/run_$h/FDONE ] || date -u +%FT%TZ > $F/run_$h/FDONE   # hand-over marker for the chain's first list
  LISTS="$F/list_v6p_copyleft_partial.jsonl $F/list_v234_mixed.jsonl $F/list_v6a_copyleft.jsonl $F/list_v5a_01.jsonl $F/list_v6b_other.jsonl"
  for i in 02 03 04 05 06 07 08 09 10 11 12 13; do LISTS="$LISTS $F/list_v5a_$i.jsonl"; done
  start bash $H/code/queue_next.sh ghseqm maint20261125 96 $LISTS
fi

case $h in
  login07)  # licence enumeration: gpl-3.0 chunk workers (3) + the rest/other stream + autobuild. Run login07 FIRST:
    # chunks that were in progress at the shutdown still hold a claim dir without a DONE file; release them
    if ! already 'chunk_worker.sh'; then
      for d in $C/enum/claims/gpl-3.0_c*; do t=$(basename $d); [ -e $C/enum/DONE_$t ] || rmdir $d; done
    fi
    for i in 1 2 3; do start bash $C/code/chunk_worker.sh gpl-3.0 $C/code/gpl3_chunks.txt; sleep 2; done
    already 'search_enum_loop.sh rest' || start bash $C/code/search_enum_loop.sh rest gpl-2.0,agpl-3.0,lgpl-3.0,lgpl-2.1,mpl-2.0,epl-2.0,epl-1.0,cc-by-sa-4.0,osl-3.0,eupl-1.2,eupl-1.1,cecill-2.1,ms-rl,lppl-1.3c,ofl-1.1,other
    already 'autobuild.sh' || start bash $C/code/autobuild.sh
    ;;
  login01)  # 2 more gpl-3.0 chunk workers (claims of chunks that were in progress are released first, see below)
    for i in 1 2; do start bash $C/code/chunk_worker.sh gpl-3.0 $C/code/gpl3_chunks.txt; sleep 2; done
    ;;
  login05)  # live lookup index
    already 'lookup_loop.sh' || start bash $L/code/lookup_loop.sh
    ;;
  login02)  # ghhist phase-2 relay (1-node jobs) + 2011-2014 discussion index if unfinished
    already 'ghh_proc_relay.sh' || PROC_NODES=1 PROC_JOBS=3 start bash $H/code/ghh_proc_relay.sh
    [ "$(ls $L/threads_old 2>/dev/null | wc -l)" = 64 ] || start bash $L/code/thread_set_build.sh $SC/claude_gharchive_20261115/threads_old_v1/threads 64 old
    ;;
esac
echo "$(date -u +%FT%TZ) restarted on $h" >> $H/full/restart_after_maint.log
