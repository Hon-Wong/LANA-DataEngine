#!/bin/bash -l
#SBATCH --job-name=claude_lx2_build
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/logs/%x-%j.out
# Claude 623cf627 2026-11-28: exec-trace / IO-prediction data v2 = the 11-14 builder (claude_lx_, src copied unchanged)
# on the units v1 did not use. Stage 1 only (sandboxed execution, resumable per unit); pack runs after all units are done.
set -uo pipefail
E=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/exec_v2
V1=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix_code_anneal_20261114/exec
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
cd $E
[ -s work/units_v2.tsv ] || $PY -I src/make_units_v2.py work/units_v2.tsv
N=$SLURM_JOB_NUM_NODES
srun --ntasks-per-node=1 --cpu-bind=none bash -c "SHM=/dev/shm/claude_lx2_\${SLURM_JOB_ID}_\${SLURM_PROCID}; mkdir -p \$SHM; export TMPDIR=\$SHM OMP_NUM_THREADS=1 ARROW_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1; $PY -I src/lx_build.py --units work/units_v2.tsv --chunk \$SLURM_PROCID --nchunks $N --out work/v2 --refs $V1/work/bench_refs.json --shm \$SHM --workers 30 --max-seconds 12600 > logs/lx2_\${SLURM_JOB_ID}_\${SLURM_PROCID}.log 2>&1; rm -rf \$SHM"
NU=$(grep -c . work/units_v2.tsv); ND=$(ls work/v2/units/*.stats.json 2>/dev/null | wc -l)
echo "units done $ND / $NU $(date -u +%FT%TZ)"
