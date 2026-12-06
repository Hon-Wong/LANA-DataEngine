#!/bin/bash
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --gres=gpu:4
#SBATCH --mem=400G
#SBATCH --time=03:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix_code_anneal_20261114/exec/logs/%x-%j.out
# Claude claude_lx_ 2026-11-14: CPU work only (GPUs allocated but unused, per coordinator: lrd_all_serial is held by
# the claude_dl_ghf fetch chain). Stage 1 build (sandboxed execution, resumable per unit), stage 2 stats + pack +
# receipts + manifest, stage 3 sampled re-execution of packed assertions under two unseen hash seeds.
# env: EXCL is passed with --exclude on the sbatch line. CAP_* / NVERIFY below.
set -uo pipefail
E=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix_code_anneal_20261114/exec
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
PROMPTS=/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112/data/raw/cruxeval_official/prompts.py
TOK=/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer/tokenizer.json
SHM=/dev/shm/claude_lx_$SLURM_JOB_ID
mkdir -p "$SHM"; trap 'rm -rf "$SHM"' EXIT
export TMPDIR=$SHM OMP_NUM_THREADS=1 ARROW_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 RAYON_NUM_THREADS=8
cd "$E"
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID"
unshare -rn true && echo "unshare -rn available" || echo "unshare -rn NOT available"
echo "ulimit -t $(ulimit -t) nproc $(nproc)"
$PY -I src/lx_build.py --units work/full_units.tsv --out work/full --refs work/bench_refs.json --shm "$SHM" \
  --workers 30 --max-seconds 7200
echo "build_end $(date -u +%FT%TZ) rc=$?"
NU=$(grep -c . work/full_units.tsv); ND=$(ls work/full/units/*.stats.json 2>/dev/null | wc -l)
echo "units done $ND / $NU"
if [ "$ND" -ne "$NU" ]; then echo "not all units finished; skipping pack (resubmit to resume)"; exit 3; fi
mkdir -p _receipts
$PY -I src/lx_stats.py work/full/units > _receipts/build_stats.json || exit 4
$PY -I src/lx_pack.py --units-dir work/full/units --dest "$E" --prompts "$PROMPTS" --tokenizer "$TOK" --tok-sample 0.02 \
  --cap-out ${CAP_OUT:-1300000} --cap-in ${CAP_IN:-600000} --cap-trace ${CAP_TRACE:-1100000} \
  --cap-synth ${CAP_SYNTH:-200000} || exit 5
echo "pack_end $(date -u +%FT%TZ)"
$PY -I src/lx_verify.py --dest "$E" --refs work/bench_refs.json --shm "$SHM" --prompts "$PROMPTS" --n ${NVERIFY:-4000}
rc=$?
echo "end $(date -u +%FT%TZ) rc=$rc"
exit $rc
