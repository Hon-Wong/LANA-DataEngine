#!/bin/bash
#SBATCH --job-name=claude_webcode_label
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=0
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-28: web_code gold-set labelling with a Qwen3.8-Flash-Next BF16 pair (Han
# "你做就做呗"). Fleet step (claude_sft_20261004/distill/fleet_node_v2.sh, LAYOUT=pair) + client in the same job; the
# job ends when the client is done (no idle fleet).
set -uo pipefail
W=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127
DIST=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/distill
export FLEET_DIR=$W/labels/fleet_${SLURM_JOB_ID}
export LAYOUT=pair MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export MAXLEN=16384 READY_POLLS=720 MAX_NUM_SEQS=256
echo "start $(date -u +%FT%TZ) job=$SLURM_JOB_ID nodes=$SLURM_JOB_NODELIST"
srun --ntasks-per-node=1 --kill-on-bad-exit=0 bash $DIST/fleet_node_v2.sh &
SP=$!
f=
for i in $(seq 1 720); do
  f=$(ls $FLEET_DIR/instances/*.json 2>/dev/null | head -1); [ -n "$f" ] && break
  kill -0 $SP 2>/dev/null || { echo "fleet step died"; exit 1; }
  sleep 5
done
[ -n "$f" ] || { echo "never ready"; kill $SP; exit 1; }
echo "ready after $((i*5)) s $(date -u +%FT%TZ)"
P=/leonardo_scratch/large/userexternal/hwang004/deploy/temp/vllmstack/venv/bin/python
$P -u $W/code/label_client.py --fleet $FLEET_DIR --conc 192
echo "LABEL_DONE $(date -u +%FT%TZ)"
kill $SP; wait
