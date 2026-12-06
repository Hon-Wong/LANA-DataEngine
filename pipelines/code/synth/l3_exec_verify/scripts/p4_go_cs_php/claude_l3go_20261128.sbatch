#!/bin/bash -l
#SBATCH --job-name=claude_l3x_go
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=4
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=08:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/rawcode8k/logs/%x-%j.out
# Claude 623cf627 2026-11-28 (Han 「想办法数据突破」): UltraData-Code-L3 Go execution filter, same runner/sandbox as the
# 11-02 java/js/rs/sh pass (l3ext_run.py -> l3_verify_ext2.check, go test, unshare -Urn, work dirs in /dev/shm).
# Units are claimed with O_EXCL, so one --run per node shares the work. Output: data/UltraData-Code-L3-verified-ext/go/.
set -u
W=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/rawcode8k
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
cd $W
srun --ntasks-per-node=1 --cpu-bind=none bash -c "export TMPDIR=/dev/shm/claude_l3go_\${SLURM_JOB_ID}_\${SLURM_PROCID}; mkdir -p \$TMPDIR; $PY scripts/l3ext_run.py --run --langs go --procs 30 > logs/claude_l3x_go_\${SLURM_JOB_ID}_\${SLURM_PROCID}.log 2>&1; rm -rf \$TMPDIR"
$PY scripts/l3ext_run.py --summary --langs go > logs/claude_l3x_go_${SLURM_JOB_ID}_summary.log 2>&1
echo "end $(date -u +%FT%TZ)"
