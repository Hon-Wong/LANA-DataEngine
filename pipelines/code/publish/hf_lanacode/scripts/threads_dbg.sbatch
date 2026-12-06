#!/bin/bash
#SBATCH --job-name=claude_hfx_threads
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=boost_qos_dbg
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=16
#SBATCH --cpus-per-task=2
#SBATCH --gres=gpu:1
#SBATCH --mem=480G
#SBATCH --time=00:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206/logs/%x-%j.out
# Export the 1024 thread buckets for LANA-Code/github-{pr,issue}-threads (export_threads.py), resumable: done buckets have
# a stats file. Code-data session f92a5d38, 2026-12-06. No internet needed; nothing is uploaded here.
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
export FARM_END=$(( $(date +%s) + 30*60 ))
srun --kill-on-bad-exit=0 $PY -I $W/code/farm.py $W/code/export_threads.py 1024 "$W/stats/threads/b%04d.json" '"v": 2'
echo "done $(grep -l '"v": 2' $W/stats/threads/*.json | wc -l) / 1024"
