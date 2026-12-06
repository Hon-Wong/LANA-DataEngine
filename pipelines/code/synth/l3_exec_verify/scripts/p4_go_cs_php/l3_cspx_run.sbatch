#!/bin/bash -l
#SBATCH --job-name=claude_l3cspx
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=10:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/logs/%x-%j.out
# Claude 623cf627 2026-11-28: UltraData-Code-L3 C#/PHP execution filter, full run (pilot 65412537: cs 32% / php 37% pass).
# One l3_cspx.py --run per node; units claimed with O_EXCL. Output: data/UltraData-Code-L3-verified-ext/{cs,php}/.
set -u
C=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
srun --ntasks-per-node=1 --cpu-bind=none bash -c "export TMPDIR=/dev/shm/claude_l3cspx_\${SLURM_JOB_ID}_\${SLURM_PROCID}; mkdir -p \$TMPDIR; $PY $C/code/l3_cspx.py --run --langs cs php --procs 30 > $C/logs/claude_l3cspx_\${SLURM_JOB_ID}_\${SLURM_PROCID}.log 2>&1; rm -rf \$TMPDIR"
$PY $C/code/l3_cspx.py --summary > $C/logs/claude_l3cspx_${SLURM_JOB_ID}_summary.log 2>&1
echo "end $(date -u +%FT%TZ)"
