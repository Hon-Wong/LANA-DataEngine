#!/bin/bash -l
#SBATCH --job-name=claude_fmt_s4v
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=boost_qos_bprod
#SBATCH --nodes=66
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=05:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_fmtdata_20261127/logs/%x-%j.out
# Formatting data part 2 (Claude 623cf627 2026-11-27): S4 stdin problems from verified L3 Python tasks, single vs multi
# input layout. Flash-Next fleet (LAYOUT=pair, launcher unchanged from codesyn production), thinking on, one client;
# generation stops GEN_STOP_MIN minutes before the limit, then contained execution (exec_s4.py) on every node.
# REQ4=<requests jsonl> (env, required).
# s4v (2026-11-27, Han: 「Qwen3.8-27B和qwen3.8-flash-next呢」): the same Flash-Next fleet also answers the general-item
# verification requests blind (VREQ dir: req_mcq.jsonl no-think greedy, req_math.jsonl thinking T0.6) -> gen/verify/<job>/flashnext_*.jsonl.
set -euo pipefail
umask 077
ulimit -n 65536
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
CS=$BASE/claude_codesyn_20261123
FC=$BASE/claude_fmtdata_20261127/code
SD=/leonardo_scratch/large/userexternal/hwang004/claude_fmtdata_20261127
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
: "${REQ4:?requests jsonl}" "${VREQ:?verification request dir}"; test -s "$REQ4"
export FLEET_DIR="$SD/fleet/$SLURM_JOB_ID"
export MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export LAYOUT=pair MAXLEN=65536 MAX_NUM_SEQS=192 GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=5520
export EXTRA_ARGS='--dtype bfloat16 --limit-mm-per-prompt {"image":0,"video":0}'
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TZ=UTC
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
OUT=$SD/s4/$SLURM_JOB_ID
NN=$SLURM_JOB_NUM_NODES
mkdir -p "$FLEET_DIR/instances" "$FLEET_DIR/logs" "$OUT"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
echo "[s4] job=$SLURM_JOB_ID nn=$NN start=$(date -u +%FT%TZ)"
srun --cpu-bind=none --overlap --exact -N$NN -n$NN --ntasks-per-node=1 -c16 --gres=gpu:4 --kill-on-bad-exit=0 \
  bash "$BASE/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh" > "$OUT/fleet.log" 2>&1 & SERVICE=$!
LIMIT_S=$(squeue -j $SLURM_JOB_ID -h -o %L | awk -F'[:-]' '{if(NF==4)print $1*86400+$2*3600+$3*60+$4; else if(NF==3)print $1*3600+$2*60+$3; else print $1*60+$2}')
END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-${GEN_STOP_MIN:-50}*60))")
srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[0]}" "$PY" -u "$CS/code/gen_client.py" \
  --requests "$REQ4" --out "$OUT/gen_s4.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 128 \
  --max-tokens 24000 --end-epoch "$END" > "$OUT/client_s4.log" 2>&1 & C1=$!
VO=$SD/gen/verify/$SLURM_JOB_ID; mkdir -p $VO
srun --overlap --exact -N1 -n1 -c2 --mem=8G --gres=none -w "${HOSTS[2]}" "$PY" -u "$CS/code/gen_client.py" \
  --requests "$VREQ/req_mcq.jsonl" --out "$VO/flashnext_mcq.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 48 \
  --no-think --max-tokens 64 --temperature 0 --end-epoch "$END" > "$VO/client_flashnext_mcq.log" 2>&1 & C2=$!
srun --overlap --exact -N1 -n1 -c2 --mem=8G --gres=none -w "${HOSTS[4]}" "$PY" -u "$CS/code/gen_client.py" \
  --requests "$VREQ/req_math.jsonl" --out "$VO/flashnext_math.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 24 \
  --max-tokens 16384 --temperature 0.6 --end-epoch "$END" > "$VO/client_flashnext_math.log" 2>&1 & C3=$!
wait $C1 $C2 $C3 || true
echo "[s4] verify rows mcq $(wc -l < $VO/flashnext_mcq.jsonl) math $(wc -l < $VO/flashnext_math.jsonl)"
echo "[s4] generation done $(date -u +%FT%TZ) rows $(wc -l < $OUT/gen_s4.jsonl)"
kill $SERVICE 2>/dev/null || true; sleep 60
EX=()
for i in $(seq 0 $((NN - 1))); do
  srun --overlap --exact -N1 -n1 -c30 --mem=200G --gres=none -w "${HOSTS[$i]}" \
    "$PY" -I "$FC/exec_s4.py" "$OUT/gen_s4.jsonl" "$REQ4" --out "$OUT/exec/shard_$i" --workers 28 --timeout 10 --shard $i/$NN \
    > "$OUT/exec_$i.log" 2>&1 & EX+=($!)
done
wait "${EX[@]}" || true
cat $OUT/exec/shard_*/kept.jsonl > $OUT/kept.jsonl
echo "[s4] kept $(wc -l < $OUT/kept.jsonl); summaries $(ls $OUT/exec/shard_*/summary.json 2>/dev/null | wc -l)"
echo "[s4] end $(date -u +%FT%TZ)"
