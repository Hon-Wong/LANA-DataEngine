#!/bin/bash
#SBATCH --job-name=claude_hfx_phase2
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=boost_qos_dbg
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=32
#SBATCH --cpus-per-task=1
#SBATCH --gres=gpu:1
#SBATCH --mem=480G
#SBATCH --time=00:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206/logs/%x-%j.out
# Consolidate the 4096 phase-2 units for LANA-Code/github-commits and github-pr-diffs (export_phase2.py), resumable: done prefixes have
# a stats file. Code-data session f92a5d38, 2026-12-06. No internet needed; nothing is uploaded here.
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
export FARM_END=$(( $(date +%s) + 30*60 )) FARM_MARGIN=900  # a unit takes ~12 min
srun --kill-on-bad-exit=0 $PY -I $W/code/farm.py $W/code/export_phase2.py 4096 "$W/stats/phase2/p%03x.json"
echo "done $(ls $W/stats/phase2 | wc -l) / 4096"
