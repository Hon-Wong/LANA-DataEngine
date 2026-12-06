#!/bin/bash
# serve_node3_bp.sh (Claude 623cf627, 2026-12-06): copy of claude_dsv41_20261201/serve_node3.sh (md5 8b68d4bb) for a bp2.py task step
# (bp_srun.sh --per-node 1) inside a shared bprod allocation. Differences only:
#   node rank = position of this host in BP_NODELIST (not SLURM_NODEID), --nnodes = BP_NODES (not SLURM_NNODES);
#   API port = BP_PORT, torch master port = BP_PORT+1, DP RPC port = BP_PORT+2 (each task owns BP_PORT..+9);
#   TMPDIR keyed by BP_TAG. Engine flags, FAITHFUL default, staging and cleanup are unchanged.
HEAD=$1; M=$2; OUT=$3
W=/leonardo_scratch/large/userexternal/hwang004/claude_dsv41_20261201
module load python/3.11.7 >/dev/null 2>&1; unset PYTHONPATH PIP_TARGET
. $W/venv/bin/activate; unset PYTHONPATH
export LD_LIBRARY_PATH=$W/compat13/cuda-compat:${LD_LIBRARY_PATH:-}
export CC=$W/tc13/bin/gcc CXX=$W/tc13/bin/g++ CUDAHOSTCXX=$W/tc13/bin/g++
export VLLM_USE_FLASHINFER_SAMPLER=0
mapfile -t HOSTS < <(scontrol show hostnames "$BP_NODELIST")
ME=$(hostname -s); RANK=-1
for i in "${!HOSTS[@]}"; do [ "${HOSTS[$i]}" = "$ME" ] && RANK=$i; done
[ "$RANK" -ge 0 ] || { echo "host $ME not in BP_NODELIST=$BP_NODELIST"; exit 3; }
NN=$BP_NODES; PORT=$BP_PORT
export TMPDIR=/dev/shm/claude_dsv41s_${SLURM_JOB_ID}_${BP_TAG}_$RANK; mkdir -p $TMPDIR
export HF_HUB_OFFLINE=1 VLLM_CACHE_ROOT=$W/cache/vllm TRITON_CACHE_DIR=$W/cache/triton TORCHINDUCTOR_CACHE_DIR=$W/cache/inductor XDG_CACHE_HOME=$W/cache/xdg
export VLLM_ENGINE_READY_TIMEOUT_S=3600 VLLM_LOGGING_LEVEL=INFO
if [ "${ALLOC:-expandable_segments:True}" = none ]; then unset PYTORCH_CUDA_ALLOC_CONF; else export PYTORCH_CUDA_ALLOC_CONF=${ALLOC:-expandable_segments:True}; fi
ARGS=(serve "$M" --served-model-name dsv41 --tokenizer-mode deepseek_v41
  --tensor-parallel-size 8 --nnodes "$NN" --node-rank "$RANK" --master-addr "$HEAD" --master-port $((PORT + 1))
  --language-model-only --engram-config '{"cpu_offload":true}'
  --max-model-len ${MAX_LEN:-32768} --max-num-seqs ${MAX_SEQS:-64} --max-num-batched-tokens ${MAX_BT:-4096}
  --gpu-memory-utilization ${GPU_UTIL:-0.90} --reasoning-parser deepseek_v41 --port $PORT
  --cpu-distributed-timeout-seconds 7200)
[ -n "${CG_MAX:-}" ] && ARGS+=(--max-cudagraph-capture-size "$CG_MAX")
[ -n "${SPEC_FILE:-}" ] && ARGS+=(--speculative-config "$(cat "$SPEC_FILE")")
[ "${FAITHFUL:-1}" = 1 ] && ARGS+=(--no-swa-bounded-replay --no-enable-prefix-caching)
[ "${DP_SIZE:-1}" -gt 1 ] && ARGS+=(--data-parallel-size "$DP_SIZE" --data-parallel-address "$HEAD" --data-parallel-rpc-port $((PORT + 2)) --enable-expert-parallel)
[ -n "${EXTRA_ARGS:-}" ] && ARGS+=(${EXTRA_ARGS})
[ "$RANK" = 0 ] || ARGS+=(--headless)
echo "node $RANK $ME start $(date -u +%FT%TZ) faithful=${FAITHFUL:-1} dp=${DP_SIZE:-1} nnodes=$NN port=$PORT args: ${ARGS[*]}"
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader
nvidia-smi --query-gpu=timestamp,index,memory.used,utilization.gpu --format=csv,noheader -l 20 > $OUT/gpumem_node$RANK.csv 2>&1 & P1=$!
( while true; do echo "$(date -u +%FT%TZ) $(free -g | awk '/Mem:/{print "used="$3" buffcache="$6" avail="$7}')"; sleep 30; done ) > $OUT/ram_node$RANK.log 2>&1 & P2=$!
MS=/dev/shm/claude_dsv41_model
cleanup() { kill $P1 $P2 $P3 2>/dev/null; rm -rf "$TMPDIR"; [ "${STAGE:-1}" = 1 ] && rm -rf "$MS"; }
trap cleanup EXIT
trap 'exit 143' TERM
if [ "${STAGE:-1}" = 1 ]; then
  [ -e "$MS" ] && rm -rf "$MS"
  mkdir -p "$MS"; for x in "$M"/*; do ln -s "$x" "$MS/$(basename "$x")"; done
  bash $W/stage_shards.sh "$M" "$MS" "$OUT/serve_node$RANK.log" ${STAGE_AHEAD:-6} ${STAGE_NPAR:-2} > $OUT/stage_node$RANK.log 2>&1 & P3=$!
  ARGS[1]=$MS
fi
echo "node $RANK model path for vllm: ${ARGS[1]}"
$W/venv/bin/vllm "${ARGS[@]}" > $OUT/serve_node$RANK.log 2>&1
echo "node $RANK vllm exit $? $(date -u +%FT%TZ)"
