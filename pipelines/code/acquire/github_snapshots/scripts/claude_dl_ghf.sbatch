#!/bin/bash
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=lrd_all_serial
#SBATCH --qos=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=30000
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k/logs/%x-%j.out
# Claude codedl8k 2026-11-02: fresh-GitHub fetch (one job at a time = one IP; 4 polite downloads; nothing extracted). env: TIER
set -uo pipefail
export TMPDIR=/dev/shm/claude_dl_$SLURM_JOB_ID; mkdir -p "$TMPDIR"; trap 'rm -rf "$TMPDIR"' EXIT
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export GHF_GAP=${GHF_GAP:-0.25}  # 2026-11-16: 6 workers (8 needed ~37 GB; QOS caps a user at ~30 GB on lrd_all_serial), 0.25 s start spacing (was 4 / 0.5 s); back-off on 429/403 unchanged
W=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/codedl8k
echo "start $(date -u +%FT%TZ) host=$(hostname) job=$SLURM_JOB_ID tier=$TIER"
/usr/bin/nice -n 10 /leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I -u $W/scripts/ghf_fetch.py $TIER --deadline-min ${DEADLINE_MIN:-225} --workers ${GHF_WORKERS:-6} ${EXTRA_ARGS:-}
rc=$?
echo "end $(date -u +%FT%TZ) rc=$rc"
exit $rc
