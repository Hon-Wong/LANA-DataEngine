#!/bin/bash -l
#SBATCH --job-name=claude_xl_gate
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=16
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=08:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate/logs/%x-%j.out
# Translation factory stage G (Claude 623cf627, 2026-11-30; Han 「数据一定保精度 召回少点都行」): per-row judge gate, two votes
# (T0, T0.7; xl_gate.py). env GNAME (work dir name), KEEP (comma list of problem-name keep files), KEPT (space-separated kept.jsonl
# globs), JUNK=1 to apply xl_junk.py (v3: chat-style and stdin statements dropped) to KEEP first using PROBS (problems.jsonl globs).
# Output $SD/gate/$GNAME/gate_pass.txt. Resumable.
set -uo pipefail
umask 077
ulimit -n 65536
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
X=$BASE/claude_data_breakthrough_20261128/xlate
C=$BASE/claude_data_breakthrough_20261128/code/rewrite
SD=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate
W=$SD/gate/${GNAME:?}
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
export FLEET_DIR="$SD/fleet/$SLURM_JOB_ID"
export MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export LAYOUT=pair MAXLEN=32768 MAX_NUM_SEQS=192 GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=5520
export EXTRA_ARGS='--dtype bfloat16 --limit-mm-per-prompt {"image":0,"video":0}'
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TZ=UTC
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
NN=$SLURM_JOB_NUM_NODES
mkdir -p "$FLEET_DIR/instances" "$FLEET_DIR/logs" "$W"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
echo "[xlg] job=$SLURM_JOB_ID gname=$GNAME start=$(date -u +%FT%TZ)"
srun --cpu-bind=none --overlap --exact -N$NN -n$NN --ntasks-per-node=1 -c16 --gres=gpu:4 --kill-on-bad-exit=0 \
  bash "$BASE/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh" > "$W/fleet_$SLURM_JOB_ID.log" 2>&1 & SERVICE=$!
LIMIT_S=$(squeue -j $SLURM_JOB_ID -h -o %L | awk -F'[:-]' '{if(NF==4)print $1*86400+$2*3600+$3*60+$4; else if(NF==3)print $1*3600+$2*60+$3; else print $1*60+$2}')
GEN_END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-15*60))")
client() {
  srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[0]}" "$PY" -u "$C/gen_client_rw.py" \
    --requests "$1" --out "$2" --fleet-dir "$FLEET_DIR" --per-instance 192 --no-think --temperature "$3" --max-tokens "$4" \
    --end-epoch "$5" >> "$2.log" 2>&1 || true
}
complete() { [ -s "$2" ] && [ "$(grep -c '"status": "ok"' "$2")" -ge "$(grep -c . "$1")" ]; }
if [ ! -s "$W/gate_req.b.jsonl" ]; then
  K="$KEEP"
  if [ "${JUNK:-0}" = 1 ]; then
    "$PY" -I "$X/xl_junk.py" "$W/keep_names.txt" "$KEEP" $PROBS > "$W/junk.log" 2>&1; cat "$W/junk.log"; K="$W/keep_names.txt"
  fi
  "$PY" -I "$X/xl_gate.py" make "$W" "$K" $KEPT > "$W/make.log" 2>&1; cat "$W/make.log"
fi
echo "[xlg] requests $(grep -c . $W/gate_req.a.jsonl) x2 $(date -u +%FT%TZ)"
client "$W/gate_req.a.jsonl" "$W/gate_gen.a.jsonl" 0 256 "$GEN_END"
client "$W/gate_req.b.jsonl" "$W/gate_gen.b.jsonl" 0.7 256 "$GEN_END"
if complete "$W/gate_req.a.jsonl" "$W/gate_gen.a.jsonl" && complete "$W/gate_req.b.jsonl" "$W/gate_gen.b.jsonl"; then
  "$PY" -I "$X/xl_gate.py" parse "$W" "$W/gate_gen.a.jsonl" "$W/gate_gen.b.jsonl"
  echo "[xlg] pass $(grep -c . $W/gate_pass.txt)"
else
  echo "[xlg] incomplete; resubmit to resume"
fi
kill $SERVICE 2>/dev/null || true
echo "[xlg] end $(date -u +%FT%TZ)"
