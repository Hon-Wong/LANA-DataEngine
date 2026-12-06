#!/bin/bash -l
#SBATCH --job-name=claude_csyn_prod
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=72
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=24:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123/logs/%x-%j.out
# Code-synthesis PRODUCTION (copy of pilot.sbatch; Claude 623cf627 2026-11-24; 11-25 Han "开思考吧，用更多token预算":
# thinking on, MAXLEN 65536, max_tokens 48000 for every kind; qos_llm_prod 72 nodes so it never competes with the 130-node
# bprod LANA-Coder stage 2 under the 256-node per-user cap). REQ=<request dir> (env, required);
# node count from the allocation (even); generation stops 2.5 h before the limit, then contained execution on every node.
# Pilot header follows. 8 nodes = 4 Flash-Next BF16 instances
# (LAYOUT=pair, launcher unchanged from the math fleet), three clients (S1 library tasks, S2 data questions, S3 translations
# into 8 languages) sharing the instances, then contained execution on all 8 nodes' CPUs (BigCodeBench image for S1/S2,
# MultiPL-E image for S3; no network, /dev/shm work dirs).
# Requests: SD/pilot/requests_s1/s2.jsonl (make_requests.py), requests_s3.jsonl (make_requests_s3.py). Outputs: SD/pilot/<job>/.
set -euo pipefail
umask 077
ulimit -n 65536
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
CS=$BASE/claude_codesyn_20261123
SD=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
: "${REQ:?request dir}"
for f in requests_s1.jsonl requests_s2.jsonl requests_s3.jsonl; do test -s "$REQ/$f" || { echo "missing $REQ/$f" >&2; exit 2; }; done
export FLEET_DIR="$SD/fleet/$SLURM_JOB_ID"
export MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export LAYOUT=pair MAXLEN=65536 MAX_NUM_SEQS=192 GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=5520
export EXTRA_ARGS='--dtype bfloat16 --limit-mm-per-prompt {"image":0,"video":0}'
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TZ=UTC
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
OUT=$SD/prod/$SLURM_JOB_ID
NN=$SLURM_JOB_NUM_NODES
mkdir -p "$FLEET_DIR/instances" "$FLEET_DIR/logs" "$OUT"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
echo "[prod] job=$SLURM_JOB_ID hosts=${HOSTS[*]} start=$(date -u +%FT%TZ)"
srun --cpu-bind=none --overlap --exact -N$NN -n$NN --ntasks-per-node=1 -c16 --gres=gpu:4 --kill-on-bad-exit=0 \
  bash "$BASE/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh" > "$OUT/fleet.log" 2>&1 & SERVICE=$!
END=$($PY -c 'import time;print(int(time.time()+21*3600+30*60))')
srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[0]}" "$PY" -u "$CS/code/gen_client.py" \
  --requests "$REQ/requests_s1.jsonl" --out "$OUT/gen_s1.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 96 \
  --max-tokens 48000 --end-epoch "$END" > "$OUT/client_s1.log" 2>&1 & C1=$!
srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[2]}" "$PY" -u "$CS/code/gen_client.py" \
  --requests "$REQ/requests_s2.jsonl" --out "$OUT/gen_s2.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 64 \
  --max-tokens 48000 --end-epoch "$END" > "$OUT/client_s2.log" 2>&1 & C2=$!
srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[4]}" "$PY" -u "$CS/code/gen_client.py" \
  --requests "$REQ/requests_s3.jsonl" --out "$OUT/gen_s3.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 48 \
  --max-tokens 48000 --end-epoch "$END" > "$OUT/client_s3.log" 2>&1 & C3=$!
wait $C1 $C2 $C3 || true
echo "[prod] generation done $(date -u +%FT%TZ)"
kill $SERVICE 2>/dev/null || true; sleep 60
EX=()
for i in $(seq 0 $((NN - 1))); do
  srun --overlap --exact -N1 -n1 -c30 --mem=200G --gres=none -w "${HOSTS[$i]}" bash -c \
    "'$PY' -I '$CS/code/exec_s1.py' '$OUT/gen_s1.jsonl' --kind s1 --out '$OUT/exec_s1/shard$i' --workers 28 --timeout 60 --shard $i/$NN; \
     '$PY' -I '$CS/code/exec_s1.py' '$OUT/gen_s2.jsonl' --kind s2 --out '$OUT/exec_s2/shard$i' --workers 28 --timeout 60 --shard $i/$NN; \
     '$PY' -I '$CS/code/exec_s3.py' '$OUT/gen_s3.jsonl' --out '$OUT/exec_s3/shard$i' --workers 28 --timeout 60 --shard $i/$NN" \
    > "$OUT/exec_$i.log" 2>&1 & EX+=($!)
done
wait "${EX[@]}" || true
echo "[prod] end $(date -u +%FT%TZ)"
