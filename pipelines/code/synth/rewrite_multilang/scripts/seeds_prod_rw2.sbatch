#!/bin/bash -l
#SBATCH --job-name=claude_rw2_seedsprod
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=05:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/rewrite/logs/%x-%j.out
# Rewrite v2 production seeds, day 1 (Claude 623cf627, 2026-11-28): seeds_rw2.py unchanged (pilot 65434333 settings), 380k per
# language, pool 1 (every candidate is used), seed 20261130 (different file/row-group sample from both pilots), then
# make_requests_rw2.py and split_chunks_rw2.py -> v2prod/chunk_XX/{seeds,requests}. CPU only.
set -uo pipefail
umask 077
C=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/code/rewrite
SD=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/rewrite/v2prod
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
MAN=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_lanacoder_20261119/manifest_b/stage2_v7.txt
export TMPDIR=/dev/shm/claude_rw2p_$SLURM_JOB_ID PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1; mkdir -p $TMPDIR $SD/all/seeds $SD/all/requests
cd $C
echo "[seedsprod] start $(date -u +%FT%TZ)"
$PY -I seeds_rw2.py $MAN $SD/all/seeds --per-lang 380000 --pool 1 --seed 20261130 --procs 30 --rg-per-file 2000 > $SD/all/seeds.log 2>&1
tail -c 3000 $SD/all/seeds.log
$PY -I make_requests_rw2.py $SD/all/seeds $SD/all/requests
$PY -I split_chunks_rw2.py $SD/all $SD --chunk-size 250000
echo "[seedsprod] end $(date -u +%FT%TZ)"
rm -rf $TMPDIR
