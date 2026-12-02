#!/bin/bash -l
#SBATCH --job-name=claude_extend_v4
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=300G
#SBATCH --time=01:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-18: list_v4 = Stack v3 non-fork repos with <= 100 commits and > 10 stars, not in list_v1..v3 (tier s3s10); Han asked for them
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/extend_lists.py"
$PY history --ghhist-list /leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/list_v1.jsonl,/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/list_v2_s3h1000.jsonl,/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/v2/ext_history_gt100_v3.jsonl --min-commits 0 --max-commits 100 --min-stars 11 --tier s3s10 --out $R/v2/ext_s10_le100_v4.jsonl
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
