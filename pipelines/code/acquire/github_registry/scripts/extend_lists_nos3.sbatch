#!/bin/bash -l
#SBATCH --job-name=claude_extend_nos3
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=lrd_all_serial
#SBATCH --qos=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=15000
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-22: ghhist list of licence-search repos that Stack v3 lacks (Han: "Stack v3 没收的老仓库...去做",
# "不用管许可，全都下载"). usage: sbatch extend_lists_nos3.sbatch LICENCES OUT_NAME   e.g. gpl-3.0,gpl-2.0,... list_v6a_copyleft
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/extend_lists.py"
$PY nos3 --enum-dir /leonardo_scratch/large/userexternal/hwang004/claude_copyleft_20261122/enum --licenses "$1" \
  --ghhist-lists $H/list_v1.jsonl,$H/list_v2_s3h1000.jsonl,$H/list_v3_s3h100.jsonl,$H/list_v4_s3s10.jsonl,$H/list_v234_mixed.jsonl \
  --out $H/$2.jsonl --tier ns3
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
