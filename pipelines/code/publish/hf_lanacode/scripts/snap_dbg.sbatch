#!/bin/bash
#SBATCH --job-name=claude_hfx_snap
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
# Export the snapshot file tables for LANA-Code/github-code-snapshots (export_snapshots.py), resumable: done inputs have
# a stats file. Code-data session f92a5d38, 2026-12-06. No internet needed; nothing is uploaded here.
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
export FARM_END=$(( $(date +%s) + 30*60 ))
N=$($PY -I -c "import json; print(len(json.load(open('$W/snap/plan.json'))))")
srun --kill-on-bad-exit=0 $PY -I $W/code/farm.py $W/code/export_snapshots.py $N "$W/stats/snap/i%06d.json"
echo "done $(ls $W/stats/snap | wc -l) / $N"
