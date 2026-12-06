#!/bin/bash
#SBATCH --job-name=claude_e0c_excl
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/logs/%x-%j.out
# Claude 623cf627 2026-11-28: E0c exclusion for the new data-breakthrough groups (claude_e0c_exclude.py).
# MODE=smoke: one file each of code_exec_trace_v2 and code_ultra_l3_ext_go, no H receipt.
# MODE=nb: code_notebook_ds only.
# MODE=generic: EGROUPS="group:manifest_tsv ..." (not GROUPS: bash builtin) (batch-2 ingest groups), H receipts written.
# MODE=full: all four exec v2 groups (with the function-hash closure over work/v2/units) and the three L3-ext
# groups; writes H/exclude/receipts/<group>.json for each group whose bundle is complete.
set -uo pipefail
D=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
T=$D/code/claude_e0c_exclude.py
MODE=${MODE:-smoke}
export TMPDIR=/dev/shm/claude_e0c_excl_${SLURM_JOB_ID}; mkdir -p $TMPDIR
trap 'chmod -R u+w "$TMPDIR" 2>/dev/null; rm -rf "$TMPDIR"' EXIT
export OMP_NUM_THREADS=1 ARROW_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false
EX=$D/exec_v2/manifest_new_groups.tsv
L3=$D/pool_l3x/manifest_lanacode_pool.tsv
UN=$D/exec_v2/work/v2/units
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID mode=$MODE"
if [ "$MODE" = smoke ]; then
  O=$D/e0c_excl/smoke_$SLURM_JOB_ID; mkdir -p $O
  grep -P "^code_exec_trace_v2\t" $EX | head -1 > $O/m_trace.tsv
  grep -P "^code_ultra_l3_ext_go\t" $L3 | head -1 > $O/m_go.tsv
  $PY -s $T --group code_exec_trace_v2 --manifest-tsv $O/m_trace.tsv --out $O --units-dir $UN \
     --closure-cache $D/e0c_excl/closure_exec_v2.json --procs 30 || exit 1
  $PY -s $T --group code_ultra_l3_ext_go --manifest-tsv $O/m_go.tsv --out $O --procs 30 || exit 2
elif [ "$MODE" = generic ]; then
  O=$D/e0c_excl/full; mkdir -p $O
  for gm in ${EGROUPS:?}; do
    g=${gm%%:*}; m=${gm#*:}
    $PY -s $T --group $g --manifest-tsv $m --out $O --procs 30 --write-h-receipt || exit 6
  done
elif [ "$MODE" = nb ]; then
  O=$D/e0c_excl/full; mkdir -p $O
  $PY -s $T --group code_notebook_ds --manifest-tsv $D/notebook_ds/manifest_code_notebook_ds.tsv --out $O --procs 30 --write-h-receipt || exit 5
else
  O=$D/e0c_excl/full; mkdir -p $O
  for g in code_exec_out_v2 code_exec_in_v2 code_exec_trace_v2 code_exec_synth_v2; do
    $PY -s $T --group $g --manifest-tsv $EX --out $O --units-dir $UN --closure-cache $D/e0c_excl/closure_exec_v2.json \
       --procs 30 --write-h-receipt || exit 3
  done
  for g in code_ultra_l3_ext_go code_ultra_l3_ext_cs code_ultra_l3_ext_php; do
    $PY -s $T --group $g --manifest-tsv $L3 --out $O --procs 30 --write-h-receipt || exit 4
  done
fi
echo "end $(date -u +%FT%TZ)"
