#!/bin/bash
# run_crawl.sh: consolidate the git crawl log (crawl_log.py part/gather, one process per step), write the card, publish
# LANA-Code/github-git-crawl-log. Code-data session f92a5d38, 2026-12-06.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$W/logs/run_crawl.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log "start host=$(hostname -s) pid=$$"
N=$($PY -I -c "import json; print(len(json.load(open('$W/crawl/plan.json'))['ranges']))")
for i in $(seq 0 $((N-1))); do
  [ -e $W/crawl/done_r$i ] && continue
  nice -n 10 $PY -I $W/code/crawl_log.py part $i >> $L 2>&1 && touch $W/crawl/done_r$i || { log "FATAL part $i"; exit 2; }
done
for p in $(printf '%02x\n' $(seq 0 255)); do
  [ -e $W/stats/crawl/p$p.json ] && continue
  nice -n 10 $PY -I $W/code/crawl_log.py gather $p >> $L 2>&1 || { log "FATAL gather $p"; exit 2; }
done
nice -n 10 $PY -I $W/code/card_crawl.py >> $L 2>&1 || { log "FATAL card"; exit 2; }
bash $W/code/upload_driver.sh LANA-Code/github-git-crawl-log $W/stage/LANA-Code__github-git-crawl-log
log "driver rc=$?"
