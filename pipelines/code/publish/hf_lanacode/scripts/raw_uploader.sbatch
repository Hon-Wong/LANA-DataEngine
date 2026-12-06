#!/bin/bash -l
#SBATCH --job-name=claude_hfu_raw
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=lrd_all_serial
#SBATCH --time=04:00:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=15000
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206/logs/%x-%j.out
# raw_uploader.sbatch: publish staged repos marked READY (stage2/LANA-Code-2__github-git-raw-* from run_raw.sh, and large
# LANA-Code tables under stage/LANA-Code__*) from a serial node: internet and no 600 CPU-s limit, which stalls TB uploads
# on login nodes. Takes one READY and not
# PUBLISHED repo at a time under a lock (<repo>/.uploading/job), runs upload_driver.sh, and after a verified DONE deletes the
# packed shard copies (originals under ghhist/full/bare untouched) and marks PUBLISHED. Resubmits itself before the 4 h
# limit while work remains. Two of these may run at once. Code-data session f92a5d38, 2026-12-06. Stop: <work>/RAW_STOP.
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
export TMPDIR=/dev/shm/claude_hfu_$SLURM_JOB_ID; mkdir -p $TMPDIR
L=$W/logs/raw_uploader.log
log() { echo "$(date -u +%FT%TZ) job=$SLURM_JOB_ID $*" >> $L; }
end=$(( $(date +%s) + 13500 ))
log "start on $(hostname -s)"
fatal=0
while [ $(date +%s) -lt $((end - 600)) ] && [ ! -e $W/RAW_STOP ]; do
  D=""
  for d in $W/stage/LANA-Code__* $W/stage2/LANA-Code-2__github-git-raw-*; do
    [ -e $d/READY ] && [ ! -e $d/PUBLISHED ] || continue
    if mkdir $d/.uploading 2>/dev/null; then echo $SLURM_JOB_ID > $d/.uploading/job; D=$d; break; fi
    j=$(cat $d/.uploading/job 2>/dev/null)
    if [ -n "$j" ] && [ -z "$(squeue -h -j $j -o %i 2>/dev/null)" ]; then  # stale lock of a finished job
      # atomic takeover (two uploaders starting together once both took the same stale lock): rename, then mkdir
      if mv $d/.uploading $d/.uploading.stale.$SLURM_JOB_ID 2>/dev/null && mkdir $d/.uploading 2>/dev/null; then
        rm -rf -- "$d/.uploading.stale.$SLURM_JOB_ID"; echo $SLURM_JOB_ID > $d/.uploading/job; D=$d
        log "took stale lock of job $j on ${d##*/}"; break
      fi
    fi
  done
  if [ -z "$D" ]; then sleep 300; continue; fi
  b=${D##*/}; org=${b%%__*}; name=${b#*__}
  log "upload $org/$name"
  timeout $(( end - $(date +%s) )) bash $W/code/upload_driver.sh $org/$name $D; rc=$?
  log "driver $name rc=$rc"
  if [ $rc -eq 0 ] && [ "$org" = LANA-Code-2 ]; then
    du -s --block-size=1G $D/raw >> $L 2>&1
    rm -rf -- "$D/raw" && touch $D/PUBLISHED && log "$name published; packed shard copies removed (originals kept)"
  elif [ $rc -eq 0 ]; then
    touch $D/PUBLISHED && log "$org/$name published"
  fi
  rm -rf -- "$D/.uploading"
  [ $rc -eq 2 ] && { log "FATAL: stop"; fatal=1; break; }
done
rm -rf -- "$TMPDIR"
left=$(for d in $W/stage/LANA-Code__* $W/stage2/LANA-Code-2__github-git-raw-*; do [ -e $d/READY ] && [ ! -e $d/PUBLISHED ] && echo $d; done | wc -l)
if [ $fatal = 0 ] && [ ! -e $W/RAW_STOP ] && { [ $left -gt 0 ] || [ -n "$(ls $W/raw/packing_* 2>/dev/null)" ]; }; then  # work left or a packer alive
  sbatch $W/code/raw_uploader.sbatch > /dev/null && log "resubmitted (unpublished: $left)"
fi
