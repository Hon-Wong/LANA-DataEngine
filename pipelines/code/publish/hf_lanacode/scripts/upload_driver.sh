#!/bin/bash
# upload_driver.sh ORG/NAME FOLDER : rerun hf_publish.py until DONE (code-data session f92a5d38, 2026-12-06).
# Login nodes kill any process after 600 CPU-seconds; upload_large_folder resumes, so a killed round just continues.
# A round is also killed when the Xet log of its python process is quiet for STALL s (Xet sockets can hang).
# Stops on DONE (exit 0), on a FATAL line or a storage/permission refusal (exit 2), or after MAXR rounds (exit 3).
set -u
REPO=${1:?ORG/NAME}; FOLDER=${2:?FOLDER}
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
export HF_XET_CACHE=$W/xet_cache  # 2026-12-06: Xet staging/shard cache filled the 50 GB HOME quota; keep it on scratch
XL=$HF_XET_CACHE/logs
STALL=${STALL:-330}; MAXR=${MAXR:-60}
TAG=$(echo $REPO | tr '/' '_')
mkdir -p $W/logs/$TAG
D=$W/logs/$TAG/driver.log
log() { echo "$(date -u +%FT%TZ) $*" >> $D; }
FAT='^FATAL|torage limit|403 Forbidden|403 Client Error|401 Client Error|exceeded your storage|exceeded your public storage'
RATE='rate limit you|429 Client Error|Too Many Requests'  # free tier: 1000 API requests / 5 min -> wait and resume
log "start $REPO $FOLDER host=$(hostname -s) pid=$$"
for round in $(seq 1 $MAXR); do
  L=$W/logs/$TAG/r$round.log
  setsid nice -n 10 $PY -I -u $W/code/hf_publish.py $REPO $FOLDER > $L 2>&1 < /dev/null &
  pid=$!; start=$(date +%s)
  log "round $round pid $pid"
  while kill -0 $pid 2>/dev/null; do
    sleep 30
    now=$(date +%s)
    xf=$(ls -t $XL/*_${pid}.log 2>/dev/null | head -1)
    # no Xet log yet = still hashing (sha256 of every file, minutes per 100 GB): allow up to an hour
    if [ -n "$xf" ]; then age=$((now - $(stat -c %Y "$xf"))); lim=$STALL; else age=$((now - start)); lim=3600; fi
    grep -aqE "^DONE|$RATE" $L && { sleep 20; break; }
    if grep -aqE "$FAT" $L; then  # upload_large_folder retries a 403 forever: stop it here
      sleep 20; kill -9 -- -$pid 2>/dev/null; kill -9 $pid 2>/dev/null; break
    fi
    if [ $age -gt $lim ]; then
      log "round $round quiet ${age}s -> kill $pid"
      kill -9 -- -$pid 2>/dev/null; kill -9 $pid 2>/dev/null; sleep 5; break
    fi
  done
  wait $pid 2>/dev/null; rc=$?
  log "round $round end rc=$rc $(tr '\r' '\n' < $L | grep -a 'committed' | tail -1 | cut -c1-120)"
  if grep -aq '^DONE' $L; then log "DONE round $round"; exit 0; fi
  if grep -aqE "$RATE" $L; then log "round $round rate-limited: wait 6 min"; sleep 360; continue; fi
  if grep -aqE "$FAT" $L; then log "FATAL round $round: $(grep -aE "$FAT" $L | head -1 | cut -c1-200)"; exit 2; fi
  sleep 15
done
log "GAVE UP after $MAXR rounds"; exit 3
