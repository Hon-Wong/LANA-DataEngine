#!/bin/bash
#SBATCH --job-name=claude_nb_ds
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/logs/%x-%j.out
# Claude 623cf627 2026-11-28: code_notebook_ds selection + 14-benchmark decon (nb_build.py). CPU only.
# env: OUT (output dir), LIMIT (0 = all 260 input files)
set -uo pipefail
D=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
OUT=${OUT:-$D/notebook_ds}; LIMIT=${LIMIT:-0}
export TMPDIR=/dev/shm/claude_nb_ds_${SLURM_JOB_ID}; mkdir -p $TMPDIR
trap 'rm -rf "$TMPDIR"' EXIT
export PYTHONHASHSEED=0 OMP_NUM_THREADS=1 ARROW_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false
cd $TMPDIR
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID out=$OUT limit=$LIMIT"
$PY -s $D/code/notebook/nb_build.py build --out $OUT --procs 30 --limit $LIMIT || exit 1
$PY -s $D/code/notebook/nb_build.py finalize --out $OUT --limit $LIMIT || exit 2
echo "end $(date -u +%FT%TZ)"
