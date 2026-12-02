#!/bin/bash -l
#SBATCH --job-name=claude_extend_v5
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=300G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-20: list_v5 candidates = repos active since 2025-08-07 (ClickHouse) with 0 stars and >= 1 push, not in our snapshot tiers or bigdisc (Han: get all of GitHub; phase A = repos with no copy elsewhere)
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/extend_lists.py"
$PY zero --min-pushes 1 --out $R/v2/ext_zero_push1_v5.jsonl --procs 32
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
