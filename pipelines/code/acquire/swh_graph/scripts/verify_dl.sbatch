#!/bin/bash -l
#SBATCH --job-name=claude_verify_dl
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_swh_20261115/verify/%x-%j.out
# Code-data session f92a5d38 2026-11-16: checksum / ORC verification of the mirrored downloads (CPU only).
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
SC=/leonardo_scratch/large/userexternal/hwang004
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $SC/claude_swh_20261115/code/verify_dl.py"
V=$SC/claude_swh_20261115/verify
echo "start $(date -u +%FT%TZ) host=$(hostname)"
$PY orc  --root $SC/claude_swh_20261115/x2026-06-04 --out $V/swh_orc_$SLURM_JOB_ID.jsonl --procs 32
$PY hash --root $SC/claude_bulk2_20261116 --out $V/bulk2_hash_$SLURM_JOB_ID.jsonl --procs 32
$PY hash --root $SC/claude_bulk_20261115 --plan $SC/claude_bulk_20261115/verify/plan.jsonl --out $V/bulk_hash_$SLURM_JOB_ID.jsonl --procs 32
echo "end $(date -u +%FT%TZ)"
