#!/bin/bash -l
#SBATCH --job-name=claude_xl_mm
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=15
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=20:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate/logs/%x-%j.out
# Translation factory stage A7 (Claude 623cf627, 2026-11-30): MiniMax-M3.1-Flash BF16 cross-family problem vote (xl_mmjudge.py),
# 3 instances x TP4xPP5. env MNAME (work dir name), DIRS ("A_DIR:KEEP[,KEEP] ..." space-separated). T0, 6144 tokens. Resumable.
set -uo pipefail
umask 077
ulimit -n 65536
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
FC=$BASE/claude_fmtdata_20261127/code
X=$BASE/claude_data_breakthrough_20261128/xlate
SD=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate
W=$SD/mm/${MNAME:?}; mkdir -p $W
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 TZ=UTC GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=6000
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
echo "[xlm] job=$SLURM_JOB_ID mname=$MNAME start=$(date -u +%FT%TZ)"
if [ ! -s "$W/mm_req.jsonl" ]; then
  ARGS=""; for d in ${DIRS:?}; do ARGS="$ARGS --dir $d"; done
  "$PY" -I "$X/xl_mmjudge.py" make "$W" $ARGS > "$W/make.log" 2>&1; cat "$W/make.log"
fi
FD=$SD/fleet/${SLURM_JOB_ID}_minimax; mkdir -p $FD/instances $FD/logs
nodes=$(IFS=,; echo "${HOSTS[*]}")
FLEET_DIR=$FD MODEL=/leonardo_scratch/large/userexternal/hwang004/models/MiniMax-M3.1-Flash-BF16 LAYOUT=multi REASONING_PARSER=minimax_m3 \
  EXTRA_ARGS='--trust-remote-code --limit-mm-per-prompt {"image":0,"video":0}' PAIR_PARALLEL="--tensor-parallel-size 4 --pipeline-parallel-size 5" \
  MULTI_PAR="--tensor-parallel-size 4 --pipeline-parallel-size 5" NPI=5 MAXLEN=32768 MAX_NUM_SEQS=256 \
  srun --cpu-bind=none --overlap --exact -N$SLURM_JOB_NUM_NODES -n$SLURM_JOB_NUM_NODES --ntasks-per-node=1 -c16 --gres=gpu:4 -w "$nodes" --kill-on-bad-exit=0 \
  bash "$FC/fleet_node_fmt.sh" > "$W/fleet_$SLURM_JOB_ID.log" 2>&1 & SVC=$!
LIMIT_S=$(squeue -j $SLURM_JOB_ID -h -o %L | awk -F'[:-]' '{if(NF==4)print $1*86400+$2*3600+$3*60+$4; else if(NF==3)print $1*3600+$2*60+$3; else print $1*60+$2}')
END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-10*60))")
srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[0]}" "$PY" -u "$FC/gen_client_fmt.py" --requests "$W/mm_req.jsonl" \
  --out "$W/gen.jsonl" --fleet-dir "$FD" --per-instance 64 --max-tokens 6144 --temperature 0 --end-epoch "$END" >> "$W/client.log" 2>&1
kill $SVC 2>/dev/null || true
if [ "$(grep -c '"status": "ok"' $W/gen.jsonl)" -ge "$(grep -c . $W/mm_req.jsonl)" ]; then
  "$PY" -I "$X/xl_mmjudge.py" parse "$W" "$W/gen.jsonl"
else
  echo "[xlm] incomplete $(grep -c . $W/gen.jsonl)/$(grep -c . $W/mm_req.jsonl); resubmit to resume"
fi
echo "[xlm] end $(date -u +%FT%TZ)"
