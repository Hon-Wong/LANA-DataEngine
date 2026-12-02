#!/bin/bash -l
#SBATCH --job-name=claude_head_export
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --time=03:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/logs_hx/%x-%j.out
# Code-data session f92a5d38 2026-11-17: HEAD files of big repositories from git tars -> snapshot raw batches. env: TIER, LIST
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
export HX_SHM=/dev/shm/claude_hx_$SLURM_JOB_ID; mkdir -p -m 700 $HX_SHM; trap 'rm -rf $HX_SHM' EXIT
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $H/code/head_export.py --tier $TIER --list $LIST --procs ${HX_PROCS:-16}
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
