#!/bin/bash
# Routine check for the code-data download lines (code-data session f92a5d38, 2026-11-16). Read-only.
S="ssh -n -o ConnectTimeout=8 -o BatchMode=yes"
date -u +%FT%TZ
$S hwang004@login02-ext.leonardo.cineca.it 'SC=/leonardo_scratch/large/userexternal/hwang004; cd $SC && timeout 600 /leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I claude_swh_20261115/code/dl_eta.py claude_swh_20261115/eta_state
G=$SC/claude_gharchive_20261115
for d in $G/run* $G/opendigger; do printf "%-14s ok=%-4s bad=%-3s split=%s\n" $(basename $d) $(grep -c "\"ok\": true" $d/done.jsonl 2>/dev/null) $(grep -vc "\"ok\": true" $d/done.jsonl 2>/dev/null) $(grep -c "\"split\"" $d/done.jsonl 2>/dev/null); done
echo "claims: $(ls $G/claims_v7 | wc -l)"
echo "new failures (last 90 min):"; find $G/run_q* $G/opendigger -name done.jsonl -mmin -90 -exec grep -H -v "\"ok\": true" {} \; | sed "s|$G/||" | cut -c1-260 | tail -8
R=$SC/claude_swh_20261115/x2026-06-04; echo "SWH range_failed total: $(cat $R/logs_*/events.jsonl | grep -c range_failed)"
CM=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029; tail -2 $CM/codedl8k/logs/chain_ghf.progress
squeue -u hwang004 -h -o "%i %j %T %M %l" | grep -E "claude_dl|swh|gha" '
for h in login02 login07 login01 login05; do
  printf "%s: " $h
  $S hwang004@$h-ext.leonardo.cineca.it 'c() { pgrep -u hwang004 -c -f "$1"; }; echo "swh_loops=$(c "[c]ode/run.sh") swh_drivers=$(c "[s]whdl.py driver") swh_curls=$(c "[c]url .*softwareheritage") qloop=$(c "[g]ha_qloop.sh") qdriver=$(c "[g]harchive.py qdriver") old_driver=$(c "[g]harchive.py driver") workers=$(c "[g]harchive.py worker") chain=$(c "[c]hain_ghf.sh") load=$(cut -d" " -f1 /proc/loadavg)"' 2>&1
done
