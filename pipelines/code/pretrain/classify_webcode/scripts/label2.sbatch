#!/bin/bash
#SBATCH --job-name=claude_webcode_label2
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=4
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=0
#SBATCH --time=03:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-28: web_code round-2 labelling (training pool for classifier v2) with a Qwen3.8-Flash-Next BF16 pair (Han
# "你做就做呗"). Fleet step (claude_sft_20261004/distill/fleet_node_v2.sh, LAYOUT=pair) + client in the same job; the
# job ends when the client is done (no idle fleet).
set -uo pipefail
W=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127
DIST=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/distill
export FLEET_DIR=$W/labels2/fleet_${SLURM_JOB_ID}
export LAYOUT=pair MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export MAXLEN=16384 READY_POLLS=720 MAX_NUM_SEQS=256
echo "start $(date -u +%FT%TZ) job=$SLURM_JOB_ID nodes=$SLURM_JOB_NODELIST"
srun --ntasks-per-node=1 --kill-on-bad-exit=0 bash $DIST/fleet_node_v2.sh &
SP=$!
# build the round-2 input while the servers load (batch host; reads the three crawl extractions)
[ -s $W/labels2/input.jsonl ] || $W/venv/bin/python -u -I $W/code/label2_prep.py || { echo "prep failed"; kill $SP; exit 1; }
# two pairs (4 nodes): wait for both instances; start with one if the second is not up 20 min after the first
first=0
for i in $(seq 1 720); do
  n=$(ls $FLEET_DIR/instances/*.json 2>/dev/null | wc -l)
  [ "$n" -ge 2 ] && break
  [ "$n" -ge 1 ] && [ $first -eq 0 ] && first=$i
  [ $first -gt 0 ] && [ $((i - first)) -ge 240 ] && break
  kill -0 $SP 2>/dev/null || { echo "fleet step died"; exit 1; }
  sleep 5
done
n=$(ls $FLEET_DIR/instances/*.json 2>/dev/null | wc -l)
[ "$n" -ge 1 ] || { echo "never ready"; kill $SP; exit 1; }
echo "instances $n"
echo "ready after $((i*5)) s $(date -u +%FT%TZ)"
P=/leonardo_scratch/large/userexternal/hwang004/deploy/temp/vllmstack/venv/bin/python
$P -u $W/code/label_client.py --fleet $FLEET_DIR --conc $((192 * n)) --input $W/labels2/input.jsonl --output $W/labels2/labels.jsonl
echo "LABEL_DONE $(date -u +%FT%TZ)"
kill $SP; wait
