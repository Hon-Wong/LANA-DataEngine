#!/bin/bash -l
#SBATCH --job-name=claude_extend_lists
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
# Code-data session f92a5d38 2026-11-17: extension lists (Stack v3 history > 1000 commits; zero-star active >= 100 pushes).
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/extend_lists.py"
$PY history --ghhist-list /leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full/list_v1.jsonl --min-commits 1000 --out $R/v2/ext_history_gt1000_v2.jsonl
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
