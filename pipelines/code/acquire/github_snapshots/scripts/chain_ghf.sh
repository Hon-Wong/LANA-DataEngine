#!/bin/bash
# Claude codedl8k 2026-11-02: fresh-GitHub full pull driver (login05). Fetch: one serial job at a time (single egress IP),
# tiers in order t1000 -> t200 -> t50 -> t10, each after its discovery finished. Stops on fetch STOP (throttling).
W=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k
G=/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf
cd $W
st() { echo "$(date -u +%FT%TZ) $*" >> logs/chain_ghf.progress; }
for T in t1000 t200 t50 t10; do
  until [ -f $G/discover/$T/done.json ]; do
    [ -f $G/discover/STOP ] && { st discover_STOP; exit 1; }
    pgrep -u hwang004 -f "scripts/ghf_discover.py" > /dev/null || { st discover_not_running_waiting_for_$T; sleep 600; continue; }
    sleep 300
  done
  st discover_done $T $(cat $G/discover/$T/done.json)
  n=0
  until [ -f $G/fetch/$T/complete.json ]; do
    [ -f $G/fetch/STOP ] && { st fetch_STOP $T; exit 2; }
    n=$((n+1))
    J=$(TIER=$T sbatch --parsable --job-name=claude_dl_ghf --dependency=singleton --export=ALL scripts/claude_dl_ghf.sbatch 2>/dev/null)
    [ -z "$J" ] && { st sbatch_failed $T; sleep 600; continue; }
    st fetch_job $T $J round=$n
    while squeue -h -j $J > /dev/null 2>&1 && [ -n "$(squeue -h -j $J -o %T 2>/dev/null)" ]; do sleep 300; done
    st fetch_job_end $T $J $(tail -n 1 logs/claude_dl_ghf-$J.out 2>/dev/null)
  done
  st fetch_complete $T
done
st all_tiers_fetched
