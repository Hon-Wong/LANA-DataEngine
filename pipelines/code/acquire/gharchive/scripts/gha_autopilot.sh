#!/bin/bash
# gha_autopilot.sh: unattended GH Archive follow-up (code-data session f92a5d38, 2026-11-17; the ssh certificate was about
# to lapse). 1) wait until every work-sharing qdriver has finished (QDONE in all run_q* dirs); 2) rerun the days without
# an ok record (run_rerun1, 6 workers); 3) submit the full thread assembly (all run dirs + OpenDigger, 1024 buckets) and
# the dedup job after it. Log: <G>/autopilot.log. Stop: touch <G>/AUTOPILOT_STOP.
set -u
G=/leonardo_scratch/large/userexternal/hwang004/claude_gharchive_20261115
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$G/autopilot.log
log() { echo "$(date -u +%FT%TZ) $*" >> $L; }
log start
while true; do
  [ -e $G/AUTOPILOT_STOP ] && { log stop; exit 1; }
  n=0; d=0
  for r in $G/run_q*; do n=$((n+1)); [ -e $r/QDONE ] && d=$((d+1)); done
  [ $n -gt 0 ] && [ $d -eq $n ] && break
  sleep 300
done
log "all $n qdrivers done"
$PY -I - <<PYEOF >> $L 2>&1
import json, glob
G = "$G"
days = [d.strip() for d in open(G + "/run/days_v1.txt") if d.strip()]
ok = set()
for f in glob.glob(G + "/run*/done.jsonl"):
    for l in open(f):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("ok"):
            ok.add(r["day"])
left = [d for d in days if d not in ok]
open(G + "/days_rerun_final.txt", "w").write("".join(d + "\n" for d in left))
print("days", len(days), "ok", len(ok), "to rerun", len(left), left[:30])
PYEOF
mkdir -p $G/run_rerun1/logs
if [ -s $G/days_rerun_final.txt ]; then
  log "rerun start"
  (cd $G && $PY -I code/gharchive.py driver --out $G/run_rerun1 --list $G/days_rerun_final.txt --conc 6 >> $G/run_rerun1/logs/driver.log 2>&1 < /dev/null)
  log "rerun end rc=$?"
fi
RUNS=$(ls -d $G/run $G/run_p* $G/run_q* $G/run_rerun1 $G/opendigger 2>/dev/null | paste -sd, -)
log "runs: $RUNS"
cd $G/code
J=$(RUNS="$RUNS" OUT=$G/threads_all_v1 NB=1024 SCATTER_PROCS=12 GATHER_PROCS=8 sbatch --parsable --export=ALL --time=08:00:00 gha_threads.sbatch < /dev/null 2>>$L)
[ -z "$J" ] && J=$(RUNS="$RUNS" OUT=$G/threads_all_v1 NB=1024 SCATTER_PROCS=12 GATHER_PROCS=8 sbatch --parsable --export=ALL --time=04:00:00 gha_threads.sbatch < /dev/null 2>>$L)
log "threads job $J"
[ -n "$J" ] && D=$(THREADS=$G/threads_all_v1 OUT=$G/dedup_all_v1 sbatch --parsable --export=ALL --time=04:00:00 --dependency=afterok:$J gha_dedup.sbatch < /dev/null 2>>$L)
log "dedup job ${D:-none}"
log end
