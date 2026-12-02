#!/bin/bash -l
#SBATCH --job-name=claude_s3idx
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=00:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_stackv3full_index_20261127/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-27: Stack v3 full index export (reads only; see code/build_index.py).
# sbatch [--qos=...] [--nodes=N] [--time=...] index.sbatch OUT [LIMIT]
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
D=/leonardo_scratch/large/userexternal/hwang004/claude_stackv3full_index_20261127
OUT=${1:-$D/index}; LIMIT=${2:-0}
echo "start $(date -u +%FT%TZ) job=$SLURM_JOB_ID nodes=$SLURM_JOB_NODELIST out=$OUT limit=$LIMIT"
srun --ntasks-per-node=1 --cpus-per-task=32 /leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -u -I \
  $D/code/build_index.py --out $OUT --procs ${PROCS:-30} --limit $LIMIT
echo "end $(date -u +%FT%TZ)"
