#!/bin/bash -l
#SBATCH --job-name=claude_csyn_exec2
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=05:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123/logs/%x-%j.out
# Execution of production 65262511 outputs (Claude 623cf627 2026-11-27). The in-job exec step never ran (original clients
# frozen); the 7200 s clients wrote gen_sK_t7200.jsonl. 1) union per kind, one row per id (dedupe_union.py); 2) contained
# execution sharded over all nodes (exec_s1.py --kind s1/s2, exec_s3.py; unchanged executors); 3) merged kept per kind;
# 4) decontam_render.py -> render_20261127. Peer tiny-SFT session (slf-16) reads the merged kept.jsonl / render read-only.
set -uo pipefail
CS=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_codesyn_20261123
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
P=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123/prod/65262511
O=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123/prod/exec_20261127
R=/leonardo_scratch/large/userexternal/hwang004/claude_codesyn_20261123/prod/render_20261127
mkdir -p $O; echo "[ex2] job=$SLURM_JOB_ID nodes=$SLURM_JOB_NODELIST start=$(date -u +%FT%TZ)"
for k in 1 2 3; do $PY -I $CS/code/dedupe_union.py $O/gen_s${k}_union.jsonl $P/gen_s${k}.jsonl $P/gen_s${k}_t7200.jsonl | tee -a $O/union.log; done
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST"); NN=${#HOSTS[@]}
EX=()
for i in $(seq 0 $((NN-1))); do
  srun --overlap --exact -N1 -n1 -c30 --mem=200G --gres=none -w "${HOSTS[$i]}" bash -c \
    "'$PY' -I '$CS/code/exec_s1.py' '$O/gen_s1_union.jsonl' --kind s1 --out '$O/s1/shard_$i' --workers 28 --timeout 60 --shard $i/$NN; \
     '$PY' -I '$CS/code/exec_s1.py' '$O/gen_s2_union.jsonl' --kind s2 --out '$O/s2/shard_$i' --workers 28 --timeout 60 --shard $i/$NN; \
     '$PY' -I '$CS/code/exec_s3.py' '$O/gen_s3_union.jsonl' --out '$O/s3/shard_$i' --workers 28 --timeout 60 --shard $i/$NN" \
    > "$O/exec_$i.log" 2>&1 & EX+=($!)
done
wait "${EX[@]}"
for k in s1 s2 s3; do cat $O/$k/shard_*/kept.jsonl > $O/$k/kept.jsonl; echo "[ex2] $k kept $(wc -l < $O/$k/kept.jsonl) shards $(ls -d $O/$k/shard_* | wc -l) summaries $(ls $O/$k/shard_*/summary.json 2>/dev/null | wc -l)"; done
$PY -I $CS/code/decontam_render.py $R s1=$O/s1/kept.jsonl s2=$O/s2/kept.jsonl s3=$O/s3/kept.jsonl > $O/render.log 2>&1; echo "[ex2] render rc=$?"
echo "[ex2] end=$(date -u +%FT%TZ)"
