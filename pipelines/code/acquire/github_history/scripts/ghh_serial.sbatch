#!/bin/bash -l
#SBATCH --job-name=claude_ghh_serial
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=lrd_all_serial
#SBATCH --qos=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=15000
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/serial_logs/%x-%j.out
# ghhist phase 1 on a serial-partition node (login08/login13 have internet; user limit 2 jobs, 8 CPU, 30.8 GB, 4 h).
# Code-data session f92a5d38, 2026-11-22 (Han: "能不能加速"). Same shared list / claim files as the login-node drivers,
# own run dir run_<node>_s<SLOT> (two slots; both may land on the same node). Follows the list the login nodes are on:
# the newest "ghseqm: start <list>" line in queue_next_*.log, else <H>/full/CURRENT_LIST (queue_next.sh is not edited:
# running waiters read it as they go). usage: sbatch ghh_serial.sbatch SLOT At 3 h 30 min it touches RESTART so the driver
# drains its clones (git timeout 900 s) and exits cleanly — no claims are left behind — then resubmits itself.
# Stop: <H>/full/SERIAL_STOP (or the global STOP). Concurrency: <run>/CONC (default 12).
set -u
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
SLOT=${1:?SLOT}
RUN=$H/full/run_$(hostname -s)_s$SLOT; mkdir -p $RUN/logs
# 2026-12-06: per-slot stop (frees one serial slot for HF uploads): SERIAL_STOP_s<SLOT> ends this slot without resubmitting
[ -e $H/full/SERIAL_STOP_s$SLOT ] && { echo "$(date -u +%FT%TZ) job=$SLURM_JOB_ID slot $SLOT stop file, exit" >> $H/full/serial_logs/serial.log; exit 0; }
log() { echo "$(date -u +%FT%TZ) job=$SLURM_JOB_ID $*" >> $H/full/serial_logs/serial.log; }
[ -e $H/full/SERIAL_STOP ] || [ -e $H/full/STOP ] && { log "stop file, exit"; exit 0; }
# 2026-12-02: also follow ghh_gapfill.sh ("<time> start <list> (kept ...)" in gapfill_*.log), newest line wins
LIST=$(grep -h -E 'ghseqm: start |^[0-9T:-]+Z start /' $H/full/queue_next_*.log $H/full/gapfill_*.log 2>/dev/null | sort | tail -n 1 | sed -E 's/.* start ([^ ]+).*/\1/')
[ -z "$LIST" ] && LIST=$(cat $H/full/CURRENT_LIST 2>/dev/null)
[ -f "$LIST" ] || { log "no list ($LIST); resubmit in 30 min"; sbatch --begin=now+30minutes $H/code/ghh_serial.sbatch $SLOT > /dev/null; exit 0; }
TAG=$(basename "$LIST" .jsonl)
if [ -e $RUN/FDONE ]; then mv $RUN/FDONE $RUN/FDONE_done_before_$TAG; fi
if [ -e $RUN/FDONE_$TAG ]; then  # this list is finished here; wait for the login nodes to move on
  log "list $TAG already done on $(hostname -s); resubmit in 30 min"
  sbatch --begin=now+30minutes $H/code/ghh_serial.sbatch $SLOT > /dev/null; exit 0
fi
C=$(cat $RUN/CONC 2>/dev/null || echo 20)
log "start on $(hostname -s) slot=$SLOT list=$TAG conc=$C"
rm -f $RUN/RESTART
( sleep 12600; touch $RUN/RESTART ) & TIMER=$!
END=$((SECONDS + 12600))
while [ $SECONDS -lt $END ] && [ ! -e $RUN/FDONE ] && [ ! -e $RUN/RESTART ] && [ ! -e $H/full/STOP ] && [ ! -e $RUN/STOP ] && [ ! -e $H/full/SERIAL_STOP ]; do
  "$PY" -I $H/code/ghhist.py fdriver --out $H/full --list "$LIST" --conc "$C" --run-tag _s$SLOT >> $RUN/logs/fdriver.log 2>&1 < /dev/null \
      || echo "$(date -u +%FT%TZ) fdriver rc=$?" >> $RUN/logs/loop.log
  sleep 5
done
kill $TIMER 2>/dev/null; rm -f $RUN/RESTART
[ -e $RUN/FDONE ] && mv $RUN/FDONE $RUN/FDONE_$TAG
log "end list=$TAG fdone=$([ -e $RUN/FDONE_$TAG ] && echo yes || echo no)"
[ -e $H/full/SERIAL_STOP ] || [ -e $H/full/STOP ] || sbatch $H/code/ghh_serial.sbatch $SLOT > /dev/null
