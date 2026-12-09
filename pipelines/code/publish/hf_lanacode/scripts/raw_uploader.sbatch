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
  for d in $W/stage/LANA-Code__* $W/stage2/LANA-Code-*__github-git-raw-*; do
    o=${d##*/}; [ -e $W/raw/ORG_FULL_${o%%__*} ] && continue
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
  if [ -z "$D" ]; then
    [ -z "$(find $W/raw -maxdepth 1 -name 'packing_*' -mmin -60)" ] && break  # no packer alive, nothing more will come
    sleep 300; continue
  fi
  b=${D##*/}; org=${b%%__*}; name=${b#*__}
  log "upload $org/$name"
  timeout $(( end - $(date +%s) )) bash $W/code/upload_driver.sh $org/$name $D; rc=$?
  log "driver $name rc=$rc"
  if [ $rc -eq 0 ] && [ "${D%/*}" = $W/stage2 ] && [ -d "$D/raw" ]; then
    du -s --block-size=1G $D/raw >> $L 2>&1
    rm -rf -- "$D/raw" && touch $D/PUBLISHED && log "$name published; packed shard copies removed (originals kept)"
  elif [ $rc -eq 0 ]; then
    touch $D/PUBLISHED && log "$org/$name published"
  fi
  rm -rf -- "$D/.uploading"
  if [ $rc -eq 2 ]; then
    # storage refusal: only this organisation is full, go on with the others; anything else stops the chain
    if grep -aqiE 'exceeded your (public )?storage|storage limit' "$(ls -t $W/logs/${org}_$name/r*.log | head -1)"; then
      touch $W/raw/ORG_FULL_$org; log "$org is full (refused $name); skipping this organisation"
    else log "FATAL: stop"; fatal=1; break; fi
  fi
done
rm -rf -- "$TMPDIR"
left=$(for d in $W/stage/LANA-Code__* $W/stage2/LANA-Code-*__github-git-raw-*; do
         o=${d##*/}; [ -e $W/raw/ORG_FULL_${o%%__*} ] && continue
         [ -e $d/READY ] && [ ! -e $d/PUBLISHED ] && echo $d; done | wc -l)
packers=$(find $W/raw -maxdepth 1 -name 'packing_*' -mmin -60 | wc -l)
[ $fatal = 1 ] || [ -e $W/RAW_STOP ] && exit 0
if [ $left -gt 0 ] || [ $packers -gt 0 ]; then  # work left or a packer alive
  sbatch $W/code/raw_uploader.sbatch > /dev/null && log "resubmitted (unpublished: $left, packers: $packers)"
elif mkdir $W/raw/.finished_$(md5sum < $W/code/raw_orgs.tsv | cut -c1-8) 2>/dev/null; then  # all assigned parts online: once per assignment
  PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
  $PY -I $W/code/refresh_raw_cards.py >> $L 2>&1; log "cards refreshed rc=$?"
  G=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115  # give the serial slot back to the crawl
  rm -f $G/full/SERIAL_STOP_s1 && sbatch $G/code/ghh_serial.sbatch 1 > /dev/null && log "all done; ghhist serial slot 1 resubmitted"
fi
