#!/bin/bash
# switch_v24.sh: on this login node, wait until the list_v2 driver has drained after STOP, then start list_v24_mixed
# (list_v2 remainder + list_v4 by stars) and a queue_next ghseq waiter that starts list_v3 after it. Code-data session
# f92a5d38, 2026-11-18 (Han asked for <= 100-commit starred repos; mixing keeps workers from all sitting on giant clones).
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
R=$H/full/run_$(hostname -s); L=$H/full/switch_v24_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log "wait for list_v2 loop and driver to exit"
for i in $(seq 1 360); do
  n=$(ps -u $USER -o args= | grep -E '^bash /.*/ghh_loop\.sh' | grep -vc 'bash -c')
  f=$(ps -u $USER -o args= | grep -c '[g]hhist.py fdriver')
  [ "$n" = 0 ] && [ "$f" = 0 ] && break
  sleep 60
done
[ "$n" = 0 ] && [ "$f" = 0 ] || { log "still running after 6 h; abort"; exit 1; }
[ -f $R/FDONE ] && { log "unexpected FDONE; abort"; exit 1; }
rm -f $R/STOP; log "drained; start list_v24_mixed"
setsid nohup bash $H/code/ghh_loop.sh $H/full/list_v24_mixed.jsonl 10 > /dev/null 2>&1 < /dev/null &
sleep 5
setsid nohup bash $H/code/queue_next.sh ghseq $H/full/list_v3_s3h100.jsonl v24 > /dev/null 2>&1 < /dev/null &
log "started list_v24_mixed loop and list_v3 waiter"
