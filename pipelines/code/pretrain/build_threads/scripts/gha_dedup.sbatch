#!/bin/bash -l
#SBATCH --job-name=claude_gha_dedup
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115/logs_threads/%x-%j.out
# Code-data session f92a5d38 2026-11-16: thread dedup vs code_gh_prs / code_gh_threads / v2pr (CPU only). env: THREADS, OUT
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
G=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $G/code/gha_dedup.py"
echo "start $(date -u +%FT%TZ) host=$(hostname) threads=$THREADS out=$OUT"
$PY refs --out $OUT --procs 24 && $PY threads --out $OUT --threads $THREADS --procs 24 && $PY join --out $OUT --procs 24
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
