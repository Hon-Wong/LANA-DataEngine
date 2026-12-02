#!/bin/bash -l
#SBATCH --job-name=claude_extend_v5a
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=lrd_all_serial
#SBATCH --qos=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=28000
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-20: phase A ghhist lists from ext_zero_push1_v5 (Han: "总github想办法搞下来"); serial partition because boost jobs wait on MaxCpuPerAccount
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
H=/leonardo_scratch/large/userexternal/hwang004/claude_ghhist_20261115/full
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/extend_lists.py"
$PY phasea --zero-list $R/v2/ext_zero_push1_v5.jsonl \
  --ghhist-lists $H/list_v1.jsonl,$H/list_v2_s3h1000.jsonl,$H/list_v3_s3h100.jsonl,$H/list_v4_s3s10.jsonl,$H/list_v234_mixed.jsonl \
  --out-prefix $R/v2/list_v5a --split 5000000 --tier zA
rc=$?; echo "end $(date -u +%FT%TZ) rc=$rc"; exit $rc
