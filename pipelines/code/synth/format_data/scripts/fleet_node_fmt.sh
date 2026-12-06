#!/bin/bash
# fleet_node_fmt.sh = copy of math_retry fleet_node.sh + LAYOUT=dp4 (Claude 623cf627 2026-11-27: one TP1 x DP4 + expert-parallel instance per node,
# for MiMo-V2.6-Flash whose fp8 qkv loader fails at TP4 on A100 and whose 4 KV heads forbid TP8).
# Claude 2026-10-06: teacher fleet node with selectable layout (fleet_node.sh stays unchanged).
#   LAYOUT=tp2x2 : two TP2 instances per node (Qwen3.8-27B, as fleet_node.sh)
#   LAYOUT=tp4   : one TP4 instance per node (e.g. Qwen3.8-Flash-Next-FP8, 186 GB)
#   LAYOUT=pair  : one instance per node pair (Qwen3.8-Flash-Next BF16, 360 GB), PAIR_PARALLEL (default TP8 + expert
#                  parallel; Qwen4Exp's n-gram embedding forbids PP>1); even node id = API head,
#                  odd node id = --headless worker (vLLM mp multi-node: --nnodes/--node-rank/--master-addr).
# Registers $FLEET_DIR/instances/<job>_<host>_<k>.json when /v1/models answers; deregisters on exit.
set -uo pipefail
umask 077
source /leonardo_scratch/large/userexternal/hwang004/deploy/temp/vllmstack/env.sh
FLEET_DIR=${FLEET_DIR:?}; MODEL=${MODEL:?}; LAYOUT=${LAYOUT:-tp2x2}
mkdir -p "$FLEET_DIR/instances" "$FLEET_DIR/logs"
OWN_CACHE_ROOT=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/mathcode/service_cache/${SLURM_JOB_ID}/$(hostname -s)
export HF_HOME=$OWN_CACHE_ROOT/hf PIP_CACHE_DIR=$OWN_CACHE_ROOT/pip TORCH_HOME=$OWN_CACHE_ROOT/torch
export TRITON_CACHE_DIR=$OWN_CACHE_ROOT/triton TORCHINDUCTOR_CACHE_DIR=$OWN_CACHE_ROOT/inductor XDG_CACHE_HOME=$OWN_CACHE_ROOT/xdg VLLM_CACHE_ROOT=$OWN_CACHE_ROOT/vllm
export FLASHINFER_WORKSPACE_BASE=$OWN_CACHE_ROOT/flashinfer CUDA_CACHE_PATH=$OWN_CACHE_ROOT/nv SPEAKER_SAMPLES_DIR=$OWN_CACHE_ROOT/speakers
export NUMBA_CACHE_DIR=$OWN_CACHE_ROOT/numba MPLCONFIGDIR=$OWN_CACHE_ROOT/matplotlib PYTHONDONTWRITEBYTECODE=1
export HF_HUB_CACHE=$HF_HOME/hub HUGGINGFACE_HUB_CACHE=$HF_HOME/hub HF_DATASETS_CACHE=$HF_HOME/datasets HF_ASSETS_CACHE=$HF_HOME/assets
export TORCH_EXTENSIONS_DIR=$OWN_CACHE_ROOT/torch_extensions TORCH_COMPILE_DEBUG_DIR=$OWN_CACHE_ROOT/compile_debug
export TMPDIR=/dev/shm/slf_f_${SLURM_JOB_ID}_${SLURM_STEP_ID:-0}
export VLLM_RPC_BASE_PATH=$TMPDIR
mkdir -m 700 -p "$TMPDIR"
chmod 700 "$TMPDIR"
mkdir -p "$HF_HOME" "$PIP_CACHE_DIR" "$TMPDIR" "$TORCH_HOME" "$TRITON_CACHE_DIR" "$TORCHINDUCTOR_CACHE_DIR" "$XDG_CACHE_HOME" "$VLLM_CACHE_ROOT" "$FLASHINFER_WORKSPACE_BASE" "$CUDA_CACHE_PATH" "$SPEAKER_SAMPLES_DIR" "$NUMBA_CACHE_DIR" "$MPLCONFIGDIR"
cd "$FLEET_DIR" || exit 1
python -B - <<'PY'
import json, os
from pathlib import Path
keys = ['HF_HOME','PIP_CACHE_DIR','TORCH_HOME','TRITON_CACHE_DIR','TORCHINDUCTOR_CACHE_DIR','XDG_CACHE_HOME','VLLM_CACHE_ROOT','FLASHINFER_WORKSPACE_BASE','CUDA_CACHE_PATH','SPEAKER_SAMPLES_DIR','NUMBA_CACHE_DIR','MPLCONFIGDIR']
root = Path('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/mathcode')
for key in keys:
    p = Path(os.environ[key])
    if root not in p.resolve().parents or p.is_symlink():
        raise RuntimeError('Cache escaped WORK: ' + key)
tmp = Path(os.environ['TMPDIR'])
if tmp.parent != Path('/dev/shm') or tmp.is_symlink() or len(str(tmp) + '/' + '0'*36) > 100:
    raise RuntimeError('Unsafe or overlong node-local IPC directory')
print(json.dumps({'ephemeral_ipc_root':str(tmp),'persistent_cache_root':str(root),'write_paths':{k:os.environ[k] for k in keys}}), flush=True)
PY
[ $? -eq 0 ] || exit 1
export VLLM_WORKER_MULTIPROC_METHOD=spawn VLLM_USE_FLASHINFER_SAMPLER=0 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export LD_LIBRARY_PATH="$HOME/nvml_host:${LD_LIBRARY_PATH:-}"
HOST=$(hostname -s); PIDS=(); PORTS=()
# node order of THIS step (an --overlap step inside a larger job must not use the job-wide node list / ids)
mapfile -t NODES < <(scontrol show hostnames "${SLURM_STEP_NODELIST:-$SLURM_JOB_NODELIST}")
NID=0; for i in "${!NODES[@]}"; do [ "${NODES[$i]}" = "$HOST" ] && NID=$i; done
cleanup() { [ -n "${STG:-}" ] && rm -rf -- "$STG"; rm -f "$FLEET_DIR"/instances/${SLURM_JOB_ID}_${HOST}_${LAYOUT}_*.json; kill "${PIDS[@]}" 2>/dev/null; rm -rf -- "$TMPDIR"; }
trap cleanup EXIT TERM INT
if [ "${STAGE_SHM:-0}" = 1 ]; then  # 2026-11-28: copy the model to node RAM first (Lustre per-shard loads took ~22 min for MiMo)
  STG=/dev/shm/slf_m_${SLURM_JOB_ID}_$(hostname -s); mkdir -m 700 -p "$STG"; T0=$SECONDS
  ( cd "$MODEL" && find -L . -type f ! -path "./.*" -print0 | xargs -0 -P 16 -I{} sh -c 'mkdir -p "$0/$(dirname "$1")" && cp -L "$1" "$0/$1"' "$STG" {} )
  echo "[fleet] staged $MODEL -> $STG in $((SECONDS-T0)) s ($(du -sh $STG | cut -f1))"; MODEL=$STG
fi
COMMON=(--served-model-name teacher --max-model-len ${MAXLEN:-40960} --gpu-memory-utilization ${GPU_UTIL:-0.90}
        --enable-prefix-caching --max-num-seqs ${MAX_NUM_SEQS:-256} --reasoning-parser ${REASONING_PARSER:-qwen3})
read -r -a EXTRA <<< "${EXTRA_ARGS:-}"
read -r -a PPAR <<< "${PAIR_PARALLEL:---tensor-parallel-size 8 --enable-expert-parallel}"
LOG="$FLEET_DIR/logs/${SLURM_JOB_ID}_${HOST}"
case $LAYOUT in
  tp2x2)
    for k in 0 1; do
      CUDA_VISIBLE_DEVICES=$((2*k)),$((2*k+1)) vllm serve "$MODEL" --host 0.0.0.0 --port $((8100+k)) \
        --tensor-parallel-size 2 "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_$k.log 2>&1 &
      PIDS+=($!); PORTS+=($((8100+k)))
    done ;;
  dp4)
    vllm serve "$MODEL" --host 0.0.0.0 --port 8100 --tensor-parallel-size 1 --data-parallel-size 4 --enable-expert-parallel "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_0.log 2>&1 &
    PIDS+=($!); PORTS+=(8100) ;;
  multi)
    NPI=${NPI:?nodes per instance}; GRP=$((NID / NPI)); LR=$((NID % NPI)); HEAD=${NODES[$((GRP * NPI))]}
    (( (GRP + 1) * NPI <= ${#NODES[@]} )) || { echo "[fleet] $HOST: incomplete instance group; idle"; exit 0; }
    read -r -a MPAR <<< "${MULTI_PAR:?}"
    MP=$((29500 + ((SLURM_JOB_ID + GRP) % 400)))
    if (( LR == 0 )); then
      vllm serve "$MODEL" --host 0.0.0.0 --port 8100 "${MPAR[@]}" --nnodes $NPI --node-rank 0 --master-addr "$HOST" --master-port $MP \
        "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_0.log 2>&1 &
      PIDS+=($!); PORTS+=(8100)
    else
      vllm serve "$MODEL" "${MPAR[@]}" --nnodes $NPI --node-rank $LR --master-addr "$HEAD" --master-port $MP --headless \
        "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_w.log 2>&1 &
      PIDS+=($!)
    fi ;;
  tp4)
    vllm serve "$MODEL" --host 0.0.0.0 --port 8100 --tensor-parallel-size 4 "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_0.log 2>&1 &
    PIDS+=($!); PORTS+=(8100) ;;
  pair)
    MP=$((29500 + ((SLURM_JOB_ID + ${SLURM_STEP_ID:-0}) % 400)))
    if (( NID % 2 == 0 )); then
      (( NID + 1 < ${#NODES[@]} )) || { echo "[fleet] $HOST has no pair partner; idle"; exit 0; }
      vllm serve "$MODEL" --host 0.0.0.0 --port 8100 "${PPAR[@]}" \
        --nnodes 2 --node-rank 0 --master-addr "$HOST" --master-port $MP "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_0.log 2>&1 &
      PIDS+=($!); PORTS+=(8100)
    else
      vllm serve "$MODEL" "${PPAR[@]}" --nnodes 2 --node-rank 1 \
        --master-addr "${NODES[$((NID-1))]}" --master-port $MP --headless "${COMMON[@]}" "${EXTRA[@]}" > ${LOG}_w.log 2>&1 &
      PIDS+=($!)
    fi ;;
  *) echo "unknown LAYOUT $LAYOUT"; exit 2 ;;
esac
for k in "${!PORTS[@]}"; do
  ( PORT=${PORTS[$k]}
    READY_STARTED=$SECONDS
    READY_DEADLINE=$((SECONDS + ${READY_TIMEOUT_SECONDS:-5520}))
    while (( SECONDS < READY_DEADLINE )); do
      if curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:$PORT/v1/models | grep -q 200; then
        echo "{\"base_url\": \"http://${HOST}:${PORT}/v1\", \"model\": \"teacher\", \"job\": \"${SLURM_JOB_ID}\", \"layout\": \"$LAYOUT\"}" \
          > "$FLEET_DIR/instances/${SLURM_JOB_ID}_${HOST}_${LAYOUT}_${k}.json"
        echo "[fleet] $HOST:$PORT ready after $((SECONDS-READY_STARTED)) s"; exit 0
      fi
      sleep 5
    done; echo "[fleet] $HOST:$PORT never became ready" ) &
done
while true; do
  for p in "${PIDS[@]}"; do kill -0 $p 2>/dev/null || { echo "[fleet] server pid $p on $HOST exited; shutting the node down"; exit 1; }; done
  sleep 30
done
