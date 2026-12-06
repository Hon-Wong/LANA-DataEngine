#!/bin/bash
# dsv41j_task.sh REQ1 [REQ2 ...] (Claude 623cf627, 2026-12-06): one bp2.py task = a 4-node DSV41-1017 server (DP2 x TP8, EP16,
# faithful, official sampling; config cfg_r3_dpep.env of 12-02 with max-model-len 278528 = 256K output + 16K prompt) plus the
# judge client on the request files in order. The server is stopped when the client is done or the time budget ends.
# env: JUDGE_CONC (default 768), BUDGET_MIN (default 190 = task --max-minutes minus 10)
set -uo pipefail
J=/leonardo_scratch/large/userexternal/hwang004/claude_dsv41j_20261206
W=/leonardo_scratch/large/userexternal/hwang004/claude_dsv41_20261201
SL=/leonardo_work/EUHPC_E07_125/han/workspace/Megatron-LM/simplex_lta
M=/leonardo_scratch/large/userexternal/hwang004/models/DeepSeek-V4.1-Flash-1017
T0=$(date +%s); END=$((T0 + ${BUDGET_MIN:-190} * 60))
OUT=$J/runs/${BP_TAG}_a${BP_ATTEMPT:-0}; mkdir -p $OUT $W/cache
HEAD=$(scontrol show hostnames "$BP_NODELIST" | head -1)
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $J/logs/${BP_TAG}.log; }
mkdir -p $J/logs
log "start tag=$BP_TAG attempt=${BP_ATTEMPT:-0} nodes=$BP_NODELIST head=$HEAD port=$BP_PORT out=$OUT end=$END"
export DP_SIZE=2 MAX_SEQS=512 MAX_BT=8192 GPU_UTIL=0.94 CG_MAX=512 MAX_LEN=278528 FAITHFUL=1 STAGE=1
bash $SL/claude_bprod_runner_20261205/bp_srun.sh --per-node 1 -- bash $J/code/serve_node3_bp.sh "$HEAD" "$M" "$OUT" &
SP=$!
URL=http://$HEAD:$BP_PORT; ok=0
for i in $(seq 1 540); do   # up to 90 min
  curl -sf -m 5 $URL/health > /dev/null 2>&1 && { ok=1; break; }
  kill -0 $SP 2>/dev/null || break
  grep -qE "Engine core initialization failed|EngineCore failed to start|not in BP_NODELIST" $OUT/serve_node*.log $OUT/*.out 2>/dev/null && break
  sleep 10
done
log "health ok=$ok after $(( $(date +%s) - T0 )) s"
grep -hE "KV cache size|Maximum concurrency|Model loading took" $OUT/serve_node0.log 2>/dev/null | head -6 | cut -c1-250 | while read -r l; do log "  $l"; done
rc=1
if [ $ok = 1 ]; then
  rc=0
  for R in "$@"; do
    name=$(basename "$R" .jsonl)
    log "client $name"
    $W/venv/bin/python -I $J/code/judge_client.py "$URL" "$R" "$J/data/out_${name}.jsonl" "${JUDGE_CONC:-768}" "$END" >> $J/logs/client_${name}.log 2>&1 || rc=$?
    log "client $name done rc=$rc: $(tail -1 $J/logs/client_${name}.log)"
    [ "$(date +%s)" -ge "$END" ] && break
  done
fi
grep -hiE "error|Traceback|out of memory" $OUT/serve_node*.log 2>/dev/null | grep -v "error_" | head -8 | cut -c1-250 | while read -r l; do log "  ERR $l"; done
kill $SP 2>/dev/null; sleep 30; kill -9 $SP 2>/dev/null
log "end rc=$rc"
exit $rc
