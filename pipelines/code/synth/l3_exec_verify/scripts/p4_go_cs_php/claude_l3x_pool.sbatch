#!/bin/bash
#SBATCH --job-name=claude_l3x_pool
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --time=03:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/pool_l3x/logs/%x-%j.out
# Claude 623cf627 2026-11-28: freeze L3 Go / C# / PHP execution-verified rows into training groups
# code_ultra_l3_ext_{go,cs,php} with the 11-14 lanacode-data pipeline (lc_build.py stages bench..finalize, L3 part only).
# Only change: lc_build_l3x.py reads L3LANGS from LC_L3LANGS (diff = 1 line). Writes only under pool_l3x/. CPU only.
set -uo pipefail
D=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/pool_l3x
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
STAGES=${STAGES:-bench,l3plan,l3scan,l3dedup,l3build,report,finalize}
export LC_OUT=$D LC_L3LANGS=go,cs,php
export TMPDIR=/dev/shm/claude_l3x_pool_${SLURM_JOB_ID}
mkdir -p "$TMPDIR"
trap 'chmod -R u+w "$TMPDIR" 2>/dev/null; rm -rf "$TMPDIR"' EXIT
export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 PYTHONHASHSEED=0 ARROW_NUM_THREADS=1
cd "$TMPDIR"
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID stages=$STAGES langs=$LC_L3LANGS"
$PY -s $D/scripts/lc_build_l3x.py "$STAGES" --procs 30
rc=$?
echo "end $(date -u +%FT%TZ) rc=$rc"
exit $rc
