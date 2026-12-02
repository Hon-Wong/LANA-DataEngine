#!/bin/bash -l
#SBATCH --job-name=claude_gha_repair
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=03:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/logs_threads/%x-%j.out
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
G=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115
/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $G/code/gha_repair.py
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
