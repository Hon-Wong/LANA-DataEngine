#!/bin/bash
# queue_next.sh KIND [HOST_INDEX]: start the next batch when the current one finishes (code-data session f92a5d38,
# 2026-11-17; lets the queues continue while nobody can log in).
#   serial  : after fetch/c1/complete.json -> chain_ghf2.sh z100 (serial job chain)
#   login K : after fetch/c1_K/complete.json -> ghf_login_loop.sh 3 z100_K (this login node)
#   ghhist  : after this node's ghhist run dir has FDONE and its loop is gone -> ghh_loop.sh list_v2 (history of Stack v3
#             repositories with > 1000 commits), FDONE of the first list kept as FDONE_v1
#   ghseq LIST TAG [CONC] : same hand-over to any LIST (FDONE kept as FDONE_TAG)
#   ghseqm TAG0 CONC LIST1 [LIST2 ...] : several lists in order on this node (one waiter, so no race on FDONE)
set -u
W=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k
G=/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
L=$H/full/queue_next_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
case "${1:?KIND}" in
  serial)
    log "serial waits for c1"; until [ -f $G/fetch/c1/complete.json ]; do sleep 600; done
    log "serial: start chain_ghf2 z100"; cd $W && exec bash scripts/chain_ghf2.sh z100 ;;
  login)
    K=${2:?K}; log "login waits for c1_$K"; until [ -f $G/fetch/c1_$K/complete.json ]; do sleep 600; done
    log "login: start z100_$K"; exec bash $W/scripts/ghf_login_loop.sh 3 z100_$K ;;
  ghhist)
    R=$H/full/run_$(hostname -s); log "ghhist waits for FDONE"
    until [ -f $R/FDONE ] && [ "$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c')" = 0 ]; do sleep 600; done
    mv $R/FDONE $R/FDONE_v1; log "ghhist: start list_v2"
    exec bash $H/code/ghh_loop.sh $H/full/list_v2_s3h1000.jsonl 10 ;;
  ghseq)
    # 2026-11-18: generic hand-over — when this node's current list ends (FDONE, loop gone), keep FDONE as FDONE_<TAG>
    # and start LIST. usage: queue_next.sh ghseq LIST TAG [CONC]
    NL=${2:?LIST}; TAG=${3:?TAG}; C=${4:-10}
    R=$H/full/run_$(hostname -s); log "ghseq waits for FDONE, then $NL"
    until [ -f $R/FDONE ] && [ "$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c')" = 0 ]; do sleep 600; done
    mv $R/FDONE $R/FDONE_$TAG; log "ghseq: start $NL"
    exec bash $H/code/ghh_loop.sh $NL $C ;;
  ghseqm)
    # 2026-11-20 (phase A, Han: "总github想办法搞下来"): one waiter per node walks a list of lists. Each step waits for the
    # current list's FDONE with no ghh_loop left, keeps it as FDONE_<previous tag>, then runs the next list in the foreground.
    # A STOP makes ghh_loop end without FDONE, so the chain just waits (paused) until someone restarts the loop.
    TAG=${2:?TAG0}; C=${3:?CONC}; shift 3
    R=$H/full/run_$(hostname -s)
    for NL in "$@"; do
      # phase A lists appear as gql_resolve.py finishes each one (atomic rename); wait for it
      until [ -f "$NL" ]; do log "ghseqm: waiting for $NL to be built"; sleep 1800; done
      log "ghseqm waits for FDONE, then $NL"
      until [ -f $R/FDONE ] && [ "$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c')" = 0 ]; do sleep 600; done
      mv $R/FDONE $R/FDONE_$TAG; log "ghseqm: start $NL"
      bash $H/code/ghh_loop.sh $NL $C
      TAG=$(basename $NL .jsonl)
    done
    log "ghseqm: chain finished" ;;
esac
