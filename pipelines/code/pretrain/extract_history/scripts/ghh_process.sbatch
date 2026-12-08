#!/bin/bash -l
#SBATCH --job-name=claude_ghh_proc
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=normal  # 2026-12-04: qos_llm_prod no longer associated with hwang004 (Invalid qos specification)
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/proc/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-16: ghhist phase 2 (commit + PR diff extraction from phase-1 tars; CPU only).
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
echo "start $(date -u +%FT%TZ) job=$SLURM_JOB_ID nodes=$SLURM_JOB_NODELIST"
srun --ntasks-per-node=1 --cpus-per-task=32 bash -c "export TMPDIR=/dev/shm/claude_ghh_\$SLURM_JOB_ID; mkdir -p -m 700 \$TMPDIR; \
  /leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $H/code/ghhist.py process --out $H/full --procs 32 \
  --minutes ${PROC_MIN:-220} --shm \$TMPDIR --salt \$SLURM_PROCID; rm -rf \$TMPDIR"
echo "end $(date -u +%FT%TZ)"
