#!/bin/bash
# orchestrate_round2.sh: web_code round 2 (code-data session f92a5d38, 2026-11-28). Login node, setsid nohup.
# download done -> extraction job per crawl -> both extracted -> 4-node labelling job (prep runs inside it).
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127
L=$W/logs/orchestrate_round2.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log start
for C in CC-MAIN-2024-30 CC-MAIN-2019-30; do
  until grep -q "done crawl=$C" $W/logs/fetch_warcs.log; do sleep 60; done
  J=$(CRAWL=$C sbatch --parsable --export=ALL $W/code/pilot.sbatch); log "extract $C job $J"
done
for C in CC-MAIN-2024-30 CC-MAIN-2019-30; do
  until [ -s $W/extract/$C/report.json ]; do sleep 60; done; log "extracted $C"
done
J=$(sbatch --parsable $W/code/label2.sbatch); log "label2 job $J"
log end
