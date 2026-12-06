#!/bin/bash -l
#SBATCH --job-name=claude_hfu_upload  # not claude_hfx_*: the debug follow scripts wait while a claude_hfx_* job exists
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=lrd_all_serial
#SBATCH --time=04:00:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=15000
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206/logs/%x-%j.out
# sbatch hf_serial.sbatch ORG/NAME FOLDER: run upload_driver.sh on a serial node (internet, no 600 CPU-s limit, so no
# restart every few minutes) for up to 3 h 50 min; if not finished and not fatal, resubmit. Code-data session f92a5d38,
# 2026-12-06. Node /tmp is never written: TMPDIR is /dev/shm/<tag><job>.
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
export TMPDIR=/dev/shm/claude_hfx_$SLURM_JOB_ID; mkdir -p $TMPDIR
echo "$(date -u +%FT%TZ) job $SLURM_JOB_ID on $(hostname -s): $1" >> $W/logs/runners.txt
timeout 13800 bash $W/code/upload_driver.sh "$1" "$2"; rc=$?
rm -rf -- "$TMPDIR"
echo "$(date -u +%FT%TZ) rc=$rc"
if [ $rc -eq 124 ] || [ $rc -eq 3 ]; then sbatch $W/code/hf_serial.sbatch "$1" "$2"; fi
