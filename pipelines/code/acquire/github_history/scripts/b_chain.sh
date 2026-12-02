#!/bin/bash
# b_chain.sh CONC: after this node's main ghseqm chain (... phase A list_v5a_13) has finished and exited, run the B lists
# list_v7b_001..032 (history of the small Stack v3 repos, 2..100 commits, <= 10 stars; Han 2026-11-25 "补历史要 2-3 个月 也要做").
# Code-data session f92a5d38. The main chain leaves FDONE behind when its last list ends; ghseqm hands it over.
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115
C=${1:-96}
while ps -u $USER -o args= | grep -v grep | grep -q 'queue_next.sh ghseqm maint20261125'; do sleep 1800; done
L=""; for f in $(ls $H/full/list_v7b_[0-9][0-9][0-9].jsonl | sort); do L="$L $f"; done
exec bash $H/code/queue_next.sh ghseqm afterA $C $L
