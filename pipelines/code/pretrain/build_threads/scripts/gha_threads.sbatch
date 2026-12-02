#!/bin/bash -l
#SBATCH --job-name=claude_gha_threads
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
# Code-data session f92a5d38 2026-11-16: PR / issue thread assembly (CPU only). env: RUNS (comma list), OUT, NB
# memory: a scatter worker holds ~5x its chunk in Arrow; 32 workers x 3 GB chunks reached 503 GB (job 64611687)
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
G=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $G/code/gha_threads.py"
echo "start $(date -u +%FT%TZ) host=$(hostname) runs=$RUNS out=$OUT nb=$NB"
$PY scatter --out $OUT --runs $RUNS --nb $NB --procs ${SCATTER_PROCS:-12} --chunk-gb ${CHUNK_GB:-1.5} && $PY gather --out $OUT --nb $NB --procs ${GATHER_PROCS:-8}
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
