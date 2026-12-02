#!/bin/bash
# chain_ghf2.sh TIER [TIER...]: snapshot-fetch chain for new tiers (code-data session f92a5d38, 2026-11-16).
# Same mechanics as chain_ghf.sh (one serial job at a time, singleton), but starts only after the original chain has
# finished t10 (fetch/t10/complete.json and its PID gone), and takes the tier list from the command line.
# New tiers come from the repo registry (SC/claude_repo_registry_20261116/v2/candidates_*.jsonl) copied to
# ghf/discover/<tier>/repos.jsonl with a done.json beside it.
W=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k
G=/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf
OLD_PID=${OLD_PID:-350836}
cd $W
st() { echo "$(date -u +%FT%TZ) chain2 $*" >> logs/chain_ghf.progress; }
st start tiers="$*"
until [ -f $G/fetch/t10/complete.json ] && ! ps -p $OLD_PID > /dev/null 2>&1; do sleep 300; done
st t10_complete_old_chain_gone
for T in "$@"; do
  until [ -f $G/discover/$T/done.json ]; do sleep 300; done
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
st all_new_tiers_fetched
