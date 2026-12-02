#!/bin/bash
# switch_v234.sh: on this login node, wait until the list_v24 driver has drained after STOP, then start list_v234_mixed
# (all remaining list_v2 + list_v4 + list_v3, by stars then commits; no follow-up list). Code-data session
# f92a5d38, 2026-11-18: keeps list_v3 from waiting ~2 days behind the slow low-star tail of list_v2.
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
R=$H/full/run_$(hostname -s); L=$H/full/switch_v234_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log "wait for list_v24 loop and driver to exit"
for i in $(seq 1 360); do
  n=$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c')
  f=$(ps -u $USER -o args= | grep -c '[g]hhist.py fdriver')
  [ "$n" = 0 ] && [ "$f" = 0 ] && break
  sleep 60
done
[ "$n" = 0 ] && [ "$f" = 0 ] || { log "still running after 6 h; abort"; exit 1; }
[ -f $R/FDONE ] && { log "unexpected FDONE; abort"; exit 1; }
rm -f $R/STOP; log "drained; start list_v234_mixed"
setsid nohup bash $H/code/ghh_loop.sh $H/full/list_v234_mixed.jsonl 10 > /dev/null 2>&1 < /dev/null &

log "started list_v234_mixed loop"
