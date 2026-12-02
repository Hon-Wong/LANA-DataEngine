#!/bin/bash
# build_lowstar.sh: tiers for 1-4-star candidates, each star range split 5 ways by sha1 of the final name
# (part 0 keeps the plain name c3 / c2 / c1 that chain_ghf2.sh waits for; parts 1-4 go to the login-node runners).
set -u
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
G=/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
L=$R/v2/build_lowstar.log
for spec in "c3 3 4" "c2 2 2" "c1 1 1"; do
  set -- $spec; T=$1; LO=$2; HI=$3
  for k in 0 1 2 3 4; do
    name=$T; [ $k -gt 0 ] && name=${T}_$k
    [ -e $G/discover/$name/done.json ] && continue
    echo "$(date -u +%FT%TZ) build $name stars $LO-$HI part $k/5" >> $L
    $PY -I $R/code/build_tier.py --cand $R/v2/candidates_star1.jsonl --resolve $R/v2/resolve --ghf $G --tier $name \
        --min-stars $LO --max-stars $HI --part $k/5 --allow-unresolved >> $L 2>&1 < /dev/null
  done
done
echo "$(date -u +%FT%TZ) all built" >> $L
