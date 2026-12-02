#!/bin/bash -l
#SBATCH --job-name=claude_extend_v7b
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=300G
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/logs/%x-%j.out
# B lists (Han 11-25: "补历史要 2-3 个月 也要做"): Stack v3 small repos' history. Code-data session f92a5d38 2026-11-18: list_v4 = Stack v3 non-fork repos with <= 100 commits and > 10 stars, not in list_v1..v3 (tier s3s10); Han asked for them
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/extend_lists.py"
$PY history_b --ghhist-list $H/list_v1.jsonl,$H/list_v2_s3h1000.jsonl,$H/list_v3_s3h100.jsonl,$H/list_v4_s3s10.jsonl,$H/list_v234_mixed.jsonl \
  --out-dir $R/v2/b_lists --min-commits 1 --max-commits 100 --max-stars 10 --split 5000000 --tier s3b --procs 32
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
