#!/bin/bash -l
#SBATCH --job-name=claude_xl_final3
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate/logs/%x-%j.out
# v3 (2026-12-01): xl_finalize_v2 + xl_render.py --no-tests (T2 solution+tests rendered as T1).
# Translation factory stage F after the stage-G gate (Claude 623cf627, 2026-11-30). env OUTNAME, GROUP (code_xlate_<x>), KEEP (problem
# keep files, comma list), GATE (gate_pass.txt files, comma list), KEPT (kept.jsonl globs). Renders only gate-passed rows (stdin
# statements dropped, Python function names replaced by target names), writes the manifest, SHA256SUMS and the E0c receipt.
set -uo pipefail
umask 022
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
D=$BASE/claude_data_breakthrough_20261128
X=$D/xlate
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
O=$D/xlate_render/${OUTNAME:?}
test ! -e "$O" || { echo "$O exists"; exit 1; }
export TMPDIR=/dev/shm/claude_xlf2_$SLURM_JOB_ID; mkdir -p $TMPDIR; trap 'rm -rf $TMPDIR' EXIT
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
mkdir -p "$O"
$PY -I $X/xl_render.py --group "${GROUP:?}" --keep-names "${KEEP:?}" --keep-ids "${GATE:?}" --no-tests "$O" $KEPT || exit 2
for f in "$O"/$GROUP/part_*.parquet; do printf "%s\t%s\n" "$GROUP" "$f"; done > "$O/manifest_$GROUP.tsv"
chmod 444 "$O"/$GROUP/part_*.parquet
cd "$O" && sha256sum $GROUP/part_*.parquet render.json manifest_$GROUP.tsv > SHA256SUMS
MODE=generic EGROUPS="$GROUP:$O/manifest_$GROUP.tsv" bash $D/code/claude_e0c_excl.sbatch
echo "end $(date -u +%FT%TZ)"
