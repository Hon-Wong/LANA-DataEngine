#!/bin/bash -l
#SBATCH --job-name=claude_swh_coverage
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --time=01:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/analysis/%x-%j.out
# Claude 623cf627 2026-11-15: SWH 2026-06-04 coverage of our GitHub discovery list (CPU only; GPU node because it is the partition we use).
set -uo pipefail
export TMPDIR=/dev/shm/claude_swhcov_$SLURM_JOB_ID; mkdir -p -m 700 $TMPDIR; trap 'rm -rf $TMPDIR' EXIT; cd $TMPDIR
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
A=/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/analysis
/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $A/swh_coverage.py $A/swh_coverage_$SLURM_JOB_ID.json
