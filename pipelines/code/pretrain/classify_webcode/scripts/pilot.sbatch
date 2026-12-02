#!/bin/bash -l
#SBATCH --job-name=claude_webcode_pilot
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=02:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-27: web_code pilot (Han "先做1-3步"). Steps are skipped when their output exists.
set -uo pipefail
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
W=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127
PY="$W/venv/bin/python -u -I $W/code/webcode_pilot.py"
C=${CRAWL:-CC-MAIN-2026-47}
echo "start $(date -u +%FT%TZ) job=$SLURM_JOB_ID node=$SLURM_JOB_NODELIST"
[ -s $W/models/ft_train.txt ] || srun $PY sample
[ -s $W/models/code_ft_valid.json ] || srun $PY train
[ -s $W/models/opc_url_h64.npy ] || srun $PY opcurls
for i in $(seq 1 60); do grep -q "done crawl=$C" $W/logs/fetch_warcs.log && break; sleep 30; done
echo "warcs $(ls $W/warc/$C/*.warc.gz | wc -l) $(date -u +%FT%TZ)"
srun $PY extract --tag $C --warcs "$W/warc/$C/*.warc.gz"
srun $PY report --tag $C
echo "end $(date -u +%FT%TZ)"
