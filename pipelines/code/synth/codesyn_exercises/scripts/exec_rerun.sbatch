#!/bin/bash -l
#SBATCH --job-name=claude_csyn_rerun
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=4
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=01:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123/logs/%x-%j.out
# Re-execute pilot outputs with fixed executors (Claude 623cf627 2026-11-25): S3 after the Java public-class / C# csc fixes,
# S1 no-think (gen_s1nt) and S1 think-29k (gen_s1t). P=<pilot dir> (env).
set -uo pipefail
CS=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_codesyn_20261123
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
: "${P:?pilot dir}"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
EX=()
for i in 0 1 2 3; do
  srun --overlap --exact -N1 -n1 -c30 --mem=200G --gres=none -w "${HOSTS[$i]}" bash -c \
    "'$PY' -I '$CS/code/exec_s3.py' '$P/gen_s3.jsonl' --out '$P/rerun_s3/shard$i' --workers 28 --timeout 60 --shard $i/4; \
     '$PY' -I '$CS/code/exec_s1.py' '$P/gen_s1nt.jsonl' --kind s1 --out '$P/rerun_s1nt/shard$i' --workers 28 --timeout 60 --shard $i/4; \
     '$PY' -I '$CS/code/exec_s1.py' '$P/gen_s1t.jsonl' --kind s1 --out '$P/rerun_s1t/shard$i' --workers 28 --timeout 60 --shard $i/4" \
    > "$P/rerun_$i.log" 2>&1 & EX+=($!)
done
wait "${EX[@]}"
