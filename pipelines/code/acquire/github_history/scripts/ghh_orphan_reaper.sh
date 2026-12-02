#!/bin/bash
# ghh_orphan_reaper.sh [--loop]: kill orphaned git processes of ghhist fetch workers on this login node (code-data
# session f92a5d38, 2026-11-30). A worker killed by its git timeout or by the memory-cgroup OOM killer leaves
# `git index-pack` children re-parented to init; their result can no longer be recorded (the repo is retried by the
# final sweep) and they held up to ~19 GB per node. Kills only processes that: belong to this user, have ppid 1, are
# git*, and carry both ghhist env markers (GIT_ASKPASS=/bin/true and the github.com extraheader config key).
L=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/logs_orphan_reaper.log
reap() {
  n=0; kb=0
  for p in $(ps -u "$USER" -o pid=,ppid=,comm= | awk '$2==1 && $3 ~ /^git/ {print $1}'); do
    e=$(tr '\0' '\n' < /proc/$p/environ 2>/dev/null)
    echo "$e" | grep -qx 'GIT_ASKPASS=/bin/true' || continue
    echo "$e" | grep -qx 'GIT_CONFIG_KEY_0=http.https://github.com/.extraheader' || continue
    r=$(awk '/VmRSS/{print $2}' /proc/$p/status 2>/dev/null); kill -9 "$p" 2>/dev/null && { n=$((n+1)); kb=$((kb+${r:-0})); }
  done
  [ $n -gt 0 ] && echo "$(date -u +%FT%TZ) $(hostname -s) killed $n orphan git processes, $((kb/1024)) MB" >> $L
}
if [ "${1:-}" = "--loop" ]; then while true; do reap; sleep 60; done; else reap; fi
