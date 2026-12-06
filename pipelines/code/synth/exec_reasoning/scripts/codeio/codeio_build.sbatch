#!/bin/bash
#SBATCH --job-name=claude_codeio_build
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=08:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/logs/%x-%j.out
# Claude 623cf627 2026-11-28: IFM/Code-Reasoning codeio -> chat group code_sft_codeio (+ code_sft_codeio_doc) with the 11-14
# lanacode-data SFT stages (lc_build_cio.py = lc_build.py + codeio source/adapter; first-attempt execution-verified rows only).
# Writes only under claude_data_breakthrough_20261128/ingest/codeio/. CPU only.
set -uo pipefail
D=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/ingest/codeio
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
STAGES=${STAGES:-bench,sftscan,sftdedup,sftbuild,report,finalize}
export LC_OUT=$D
export TMPDIR=/dev/shm/claude_codeio_${SLURM_JOB_ID}
mkdir -p "$TMPDIR"
trap 'chmod -R u+w "$TMPDIR" 2>/dev/null; rm -rf "$TMPDIR"' EXIT
export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 PYTHONHASHSEED=0 ARROW_NUM_THREADS=1
cd "$TMPDIR"
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID stages=$STAGES"
$PY -s $D/scripts/lc_build_cio.py "$STAGES" --procs 30
rc=$?
echo "end $(date -u +%FT%TZ) rc=$rc"
exit $rc
