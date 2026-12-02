#!/bin/bash -l
#SBATCH --job-name=claude_webcode_apply
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=01:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127/logs/%x-%j.out
# Code-data session f92a5d38 2026-11-28: web_code classifier v2 (train on labels2, test on round-1 gold).
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
W=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127
srun $W/venv/bin/python -u -I $W/code/apply_v2.py
