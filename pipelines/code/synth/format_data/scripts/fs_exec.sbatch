#!/bin/bash -l
#SBATCH --job-name=claude_fs_exec
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=boost_qos_dbg
#SBATCH --nodes=4
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=00:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_fmtdata_20261127/logs/%x-%j.out
# Few-shot items verification (Claude 623cf627 2026-11-27): fs_tasks.jsonl from fs_build.py, contained execution, then render.
set -uo pipefail
FC=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_fmtdata_20261127/code
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
O=/leonardo_scratch/large/userexternal/hwang004/claude_fmtdata_20261127/fs
echo "[fs] job=$SLURM_JOB_ID nodes=$SLURM_JOB_NODELIST start=$(date -u +%FT%TZ)"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST"); NN=${#HOSTS[@]}
EX=()
for i in $(seq 0 $((NN-1))); do
  srun --overlap --exact -N1 -n1 -c30 --mem=200G --gres=none -w "${HOSTS[$i]}" \
    "$PY" -I "$FC/exec_code.py" "$O/fs_tasks.jsonl" --out "$O/exec/shard_$i" --workers 28 --timeout 30 --shard $i/$NN \
    > "$O/exec_$i.log" 2>&1 & EX+=($!)
done
wait "${EX[@]}"
cat $O/exec/shard_*/summary.json
"$PY" -I "$FC/fs_render.py" "$O/fs_items.jsonl" "$O/exec" "$O"
echo "[fs] end=$(date -u +%FT%TZ)"
