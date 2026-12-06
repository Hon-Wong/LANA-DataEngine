#!/bin/bash -l
#SBATCH --job-name=claude_lx2_post
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --mem=240G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/logs/%x-%j.out
# Claude 623cf627 2026-11-28: exec v2 post-processing = 11-14 stats/pack/verify with two documented changes
# (lx_pack_v2.py / lx_verify_v2.py, made by patch_lx_v2.py): skip functions whose AST hash is already in the v1 units,
# and write groups with suffix _v2 so they never collide with the v1 groups. No caps (all unique cases kept).
set -uo pipefail
E=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/exec_v2
V1=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix_code_anneal_20261114/exec
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
PROMPTS=/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112/data/raw/cruxeval_official/prompts.py
TOK=/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer/tokenizer.json
SHM=/dev/shm/claude_lx2_post_$SLURM_JOB_ID
mkdir -p "$SHM"; trap 'chmod -R u+w "$SHM" 2>/dev/null; rm -rf "$SHM"' EXIT
export TMPDIR=$SHM OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 RAYON_NUM_THREADS=8
cd "$E"
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID"
mkdir -p _receipts
$PY -I src/lx_stats.py work/v2/units > _receipts/build_stats.json || exit 1
$PY -I src/lx_pack_v2.py --units-dir work/v2/units --exclude-units-dir $V1/work/full/units --group-suffix _v2 \
  --dest "$E" --prompts "$PROMPTS" --tokenizer "$TOK" --tok-sample 0.02 || exit 2
$PY -I src/lx_verify_v2.py --group-suffix _v2 --dest "$E" --refs $V1/work/bench_refs.json --shm "$SHM" --prompts "$PROMPTS" --n 4000
rc=$?
echo "end $(date -u +%FT%TZ) rc=$rc"
exit $rc
