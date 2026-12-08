#!/bin/bash
# run_raw.sh BAND H...: for each hex digit H, select the band's archives with key H* (pack_raw.py plan), pack them into
# ~8 GB shards (one process per shard), index, write the card and mark the repo READY; raw_uploader.sbatch publishes it
# from a serial node (2026-12-06: 8 GB-shard uploads stall under the login-node 600 CPU-s limit) and then deletes the
# packed copies. Packs at most MAXAHEAD repos ahead of publication. Waits for the crawl log first. Code-data session f92a5d38, 2026-12-06. Stop between steps: touch <work>/RAW_STOP.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
BAND=${1:?BAND}; shift
L=$W/logs/run_raw_${BAND}_$(hostname -s).log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log "start host=$(hostname -s) pid=$$ band=$BAND digits=$*"
PK=$W/raw/packing_$(hostname -s)_$BAND; mkdir -p $W/raw; echo $$ > $PK; trap 'rm -f $PK' EXIT  # tells raw_uploader a packer is alive
until [ "$(ls $W/stats/crawl 2>/dev/null | wc -l)" -ge 256 ]; do [ -e $W/RAW_STOP ] && exit 0; sleep 300; done
MAXAHEAD=${MAXAHEAD:-3}
ahead() { for d in $W/stage2/LANA-Code-*__github-git-raw-*; do [ -e $d/READY ] && [ ! -e $d/PUBLISHED ] && echo $d; done | wc -l; }
for H in "$@"; do
  org=$(awk -v p=$BAND-$H '$1==p{print $2}' $W/code/raw_orgs.tsv)
  [ -n "$org" ] || { log "FATAL $BAND-$H has no organisation in raw_orgs.tsv"; exit 2; }
  D=$W/stage2/${org}__github-git-raw-$BAND-$H
  [ -e $D/PUBLISHED ] || [ -e $D/READY ] && continue
  while [ "$(ahead)" -ge $MAXAHEAD ]; do [ -e $W/RAW_STOP ] && exit 0; touch $PK; sleep 600; done
  [ -e $W/RAW_STOP ] && { log "stop file"; exit 0; }
  if [ ! -e $W/stats/raw/$BAND-$H.json ]; then
    [ -e $W/raw/plan_${BAND}_$H.json ] || nice -n 10 $PY -I $W/code/pack_raw.py plan $BAND $H >> $L 2>&1 || { log "FATAL plan $H"; exit 2; }
    ns=$($PY -I -c "import json; print(len(json.load(open('$W/raw/plan_${BAND}_$H.json'))['shards']))")
    for s in $(seq 0 $((ns-1))); do
      [ -e $W/raw/index_parts/$BAND-$H/s$(printf %04d $s).json ] && continue
      [ -e $W/RAW_STOP ] && { log "stop file"; exit 0; }
      ok=0; touch $PK  # raw_uploader counts a packer as alive only if this file is recent
      for try in 1 2 3; do nice -n 10 $PY -I $W/code/pack_raw.py shard $BAND $H $s >> $L 2>&1 && { ok=1; break; }; log "shard $H $s try $try failed"; sleep 30; done
      [ $ok = 1 ] || { log "FATAL shard $H $s"; exit 2; }
    done
    nice -n 10 $PY -I $W/code/pack_raw.py index $BAND $H >> $L 2>&1 || { log "FATAL index $H"; exit 2; }
  fi
  nice -n 10 $PY -I $W/code/card_raw.py $BAND $H >> $L 2>&1 || { log "FATAL card $H"; exit 2; }
  touch $D/READY && log "$BAND-$H packed, READY for raw_uploader"
done
log "all done"
