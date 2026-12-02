#!/bin/bash -l
#SBATCH --job-name=claude_repo_registry_v2
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --time=01:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-16: GitHub repository registry v1 (CPU only; GPU partition is the one we can use).
set -uo pipefail
export TMPDIR=/dev/shm/claude_reg_$SLURM_JOB_ID; mkdir -p -m 700 $TMPDIR; trap 'rm -rf $TMPDIR' EXIT; cd $TMPDIR
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
R=/leonardo_scratch/large/userexternal/hwang004/claude_repo_registry_20261116
PY="/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I $R/code/repo_registry.py"
OUT=$R/v2; V1=$R/v1; mkdir -p $OUT/src; for s in s3 swh cc v2pr agpr locus; do [ -e $OUT/src/$s ] || ln -s $V1/src/$s $OUT/src/$s; done
SRCS=ghf,hist,ch,big
echo "start $(date -u +%FT%TZ) host=$(hostname) out=$OUT srcs=$SRCS"
for s in ${SRCS//,/ }; do $PY scatter --out $OUT --src $s --procs 32 || echo "scatter $s rc=$?"; done
$PY gather --out $OUT --procs 24 && $PY report --out $OUT --procs 24 > /dev/null && $PY candidates --out $OUT --dst $OUT/candidates_star1.jsonl --min-stars 1 --procs 24
echo "end $(date -u +%FT%TZ) rc=$?"
