#!/bin/bash -l
#SBATCH --job-name=claude_xl_prod3
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=16
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=12:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate/logs/%x-%j.out
# Translation factory production v3, generation (Claude 623cf627, 2026-11-30). All stage-A dirs of $PROD (default prod_v3)
# are processed together, one combined request file per phase so the fleet never idles between shards:
#   A5 statement hygiene (xl_junk.py) -> A3 source judge (two no-think votes T0 / T0.7) -> A4 differential test (independent
#   solution T0.6 + execution vs the reference on original tests and 20 fuzzed inputs, per dir on the nodes) -> translation
#   requests for A3 ∩ A4 survivors (prompt v2, T0.4) -> execution in the MultiPL-E container per dir in the background
#   -> monitoring judge (judge v2, 200 kept rows per language). Every phase is resumable (client skips done ids).
set -uo pipefail
umask 077
ulimit -n 65536
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
X=$BASE/claude_data_breakthrough_20261128/xlate
C=$BASE/claude_data_breakthrough_20261128/code/rewrite
PROD=${PROD:-$X/prod_v3}
KEEPNAME=${KEEPNAME:-keep.txt}  # prod_v4: namecap_keep.txt (A6 function-name cap, xl_namecap.py)
SD=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate
W=$SD/prod3/$(basename $PROD)
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
PYV=/leonardo_scratch/large/userexternal/hwang004/claude_code8b_eval_20261107/score/venv_evalplus/bin/python
export FLEET_DIR="$SD/fleet/$SLURM_JOB_ID"
export MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export LAYOUT=pair MAXLEN=32768 MAX_NUM_SEQS=192 GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=5520
export EXTRA_ARGS='--dtype bfloat16 --limit-mm-per-prompt {"image":0,"video":0}'
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TZ=UTC
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
NN=$SLURM_JOB_NUM_NODES
mkdir -p "$FLEET_DIR/instances" "$FLEET_DIR/logs" "$W"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
mapfile -t PS < <(ls -d $PROD/A_* | xargs -n1 basename | sed 's/^A_//')
echo "[xl3] job=$SLURM_JOB_ID nn=$NN prod=$PROD keep=$KEEPNAME dirs=${#PS[@]} start=$(date -u +%FT%TZ)"
srun --cpu-bind=none --overlap --exact -N$NN -n$NN --ntasks-per-node=1 -c16 --gres=gpu:4 --kill-on-bad-exit=0 \
  bash "$BASE/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh" > "$W/fleet_$SLURM_JOB_ID.log" 2>&1 & SERVICE=$!
LIMIT_S=$(squeue -j $SLURM_JOB_ID -h -o %L | awk -F'[:-]' '{if(NF==4)print $1*86400+$2*3600+$3*60+$4; else if(NF==3)print $1*3600+$2*60+$3; else print $1*60+$2}')
GEN_END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-75*60))")
END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-10*60))")
client() {  # requests out temperature max_tokens end
  srun --overlap --exact -N1 -n1 -c4 --mem=16G --gres=none -w "${HOSTS[0]}" "$PY" -u "$C/gen_client_rw.py" \
    --requests "$1" --out "$2" --fleet-dir "$FLEET_DIR" --per-instance 192 --no-think --temperature "$3" --max-tokens "$4" \
    --end-epoch "$5" >> "$2.log" 2>&1 || true
}
complete() { [ -s "$2" ] && [ "$(grep -c '"status": "ok"' "$2")" -ge "$(grep -c . "$1")" ]; }
stop() { echo "[xl3] $1 incomplete; stop (resubmit to resume) $(date -u +%FT%TZ)"; kill $SERVICE 2>/dev/null; exit 0; }
# ---- A5 + A3 source judge
if [ ! -s "$W/src/keep.txt" ]; then
  if [ ! -s "$W/src_req.b.jsonl" ]; then
    : > "$W/src_req.a.jsonl.tmp"; : > "$W/src_req.b.jsonl.tmp"
    for P in "${PS[@]}"; do
      A=$PROD/A_$P; mkdir -p "$W/$P"
      "$PY" -I "$X/xl_junk.py" "$W/$P/keep5.txt" "$A/${KEEPNAME:-keep.txt}" "$A/problems.jsonl" > "$W/$P/junk.log" 2>&1
      "$PY" -I "$X/xl_srcjudge.py" make "$A" "$W/$P/src_req" --names "$W/$P/keep5.txt" > "$W/$P/src_make.log" 2>&1
      cat "$W/$P/src_req.a.jsonl" >> "$W/src_req.a.jsonl.tmp"; cat "$W/$P/src_req.b.jsonl" >> "$W/src_req.b.jsonl.tmp"
    done
    mv "$W/src_req.a.jsonl.tmp" "$W/src_req.a.jsonl"; mv "$W/src_req.b.jsonl.tmp" "$W/src_req.b.jsonl"
  fi
  echo "[xl3] A3 requests $(grep -c . $W/src_req.a.jsonl) x2 $(date -u +%FT%TZ)"
  client "$W/src_req.a.jsonl" "$W/src_gen.a.jsonl" 0 2048 "$GEN_END"
  client "$W/src_req.b.jsonl" "$W/src_gen.b.jsonl" 0.7 2048 "$GEN_END"
  complete "$W/src_req.a.jsonl" "$W/src_gen.a.jsonl" && complete "$W/src_req.b.jsonl" "$W/src_gen.b.jsonl" || stop "A3"
  "$PY" -I "$X/xl_srcjudge.py" parse "$W/src" "$W/src_gen.a.jsonl" "$W/src_gen.b.jsonl" > "$W/src_parse.log" 2>&1
fi
echo "[xl3] A3 $(cat $W/src/src_summary.json | tr -d '\n ') $(date -u +%FT%TZ)"
# ---- A4 differential test
if [ ! -s "$W/diff_keep_all.txt" ]; then
  if [ ! -s "$W/diff_req.jsonl" ]; then
    : > "$W/diff_req.jsonl.tmp"
    for P in "${PS[@]}"; do
      "$PY" -I "$X/xl_diff.py" make "$PROD/A_$P" "$W/src/keep.txt" "$W/$P/diff_req.jsonl" > "$W/$P/diff_make.log" 2>&1
      cat "$W/$P/diff_req.jsonl" >> "$W/diff_req.jsonl.tmp"
    done
    mv "$W/diff_req.jsonl.tmp" "$W/diff_req.jsonl"
  fi
  echo "[xl3] A4 requests $(grep -c . $W/diff_req.jsonl) $(date -u +%FT%TZ)"
  client "$W/diff_req.jsonl" "$W/diff_gen.jsonl" 0.6 3072 "$GEN_END"
  complete "$W/diff_req.jsonl" "$W/diff_gen.jsonl" || stop "A4 generation"
  i=0; pids=()
  for P in "${PS[@]}"; do
    h=${HOSTS[$((NN - 1 - (i % NN)))]}; i=$((i + 1))
    srun --overlap --exact -N1 -n1 -c14 --mem=100G --gres=none -w "$h" bash -c \
      "export TMPDIR=/dev/shm/claude_xl3d_${SLURM_JOB_ID}_$P; mkdir -p \$TMPDIR; '$PY' -I '$X/xl_diff.py' run '$X/xl_extract.py' '$PROD/A_$P' '$W/diff_gen.jsonl' '$W/$P/diff' --workers 12 --python '$PYV'; rm -rf \$TMPDIR" \
      > "$W/$P/diff_run.log" 2>&1 &
    pids+=($!)
    while [ "$(jobs -rp | wc -l)" -ge $((2 * NN)) ]; do sleep 5; done
  done
  for p in "${pids[@]}"; do wait $p || true; done
  n_ok=$(ls $W/*/diff/diff_keep.txt 2>/dev/null | wc -l)
  [ "$n_ok" -ge "${#PS[@]}" ] || stop "A4 execution ($n_ok/${#PS[@]})"
  cat $W/*/diff/diff_keep.txt > "$W/diff_keep_all.txt"
fi
echo "[xl3] A4 kept $(grep -c . $W/diff_keep_all.txt) $(date -u +%FT%TZ)"
# ---- translation
if [ ! -s "$W/requests.jsonl" ]; then
  : > "$W/requests.jsonl.tmp"
  for P in "${PS[@]}"; do
    "$PY" -I "$X/xl_requests.py" "$PROD/A_$P" "$PROD/B_$P" "$W/$P/requests.jsonl" --keep "$W/diff_keep_all.txt" > "$W/$P/requests.log" 2>&1
    cat "$W/$P/requests.jsonl" >> "$W/requests.jsonl.tmp"
  done
  mv "$W/requests.jsonl.tmp" "$W/requests.jsonl"
fi
echo "[xl3] translation requests $(grep -c . $W/requests.jsonl) $(date -u +%FT%TZ)"
client "$W/requests.jsonl" "$W/gen.jsonl" 0.4 4096 "$GEN_END"
complete "$W/requests.jsonl" "$W/gen.jsonl" || stop "translation"
echo "[xl3] translation done $(date -u +%FT%TZ)"
"$PY" -I -c "
import json, sys, collections
out = collections.defaultdict(list)
for l in open('$W/gen.jsonl'):
    g = json.loads(l); out[g['id'].split('|')[0].split('_')[0]].append(l)
for p, ls in out.items():
    open('$W/' + p + '/gen.jsonl', 'w').writelines(ls)
"
i=0; pids=()
for P in "${PS[@]}"; do
  [ -s "$W/$P/exec/summary_done" ] && continue
  [ -s "$W/$P/gen.jsonl" ] || continue
  h=${HOSTS[$((NN - 1 - (i % NN)))]}; i=$((i + 1))
  srun --overlap --exact -N1 -n1 -c14 --mem=100G --gres=none -w "$h" bash -c \
    "export TMPDIR=/dev/shm/claude_xl3x_${SLURM_JOB_ID}_$P; mkdir -p \$TMPDIR; '$PY' -I '$X/xl_exec.py' '$W/$P/gen.jsonl' '$PROD/A_$P' '$PROD/B_$P' '$W/$P/exec/shard_0' --workers 12 && date -u +%FT%TZ > '$W/$P/exec/summary_done'; rm -rf \$TMPDIR" \
    > "$W/$P/exec.log" 2>&1 &
  pids+=($!)
  while [ "$(jobs -rp | wc -l)" -ge $((2 * NN + 1)) ]; do sleep 5; done
done
for p in "${pids[@]}"; do wait $p || true; done
echo "[xl3] exec done $(ls $W/*/exec/summary_done 2>/dev/null | wc -l)/${#PS[@]} $(date -u +%FT%TZ)"
cat $W/*/exec/shard_*/kept.jsonl > "$W/kept_$SLURM_JOB_ID.jsonl" 2>/dev/null
if [ -s "$W/kept_$SLURM_JOB_ID.jsonl" ]; then
  "$PY" -I "$X/xl_judge.py" make "$W/kept_$SLURM_JOB_ID.jsonl" "$W/judge_req_$SLURM_JOB_ID.jsonl" --per-lang 200
  client "$W/judge_req_$SLURM_JOB_ID.jsonl" "$W/judge_gen_$SLURM_JOB_ID.jsonl" 0 256 "$END"
  "$PY" -I "$X/xl_judge.py" parse "$W/judge_gen_$SLURM_JOB_ID.jsonl" "$W/judge_$SLURM_JOB_ID"
fi
kill $SERVICE 2>/dev/null || true
echo "[xl3] end $(date -u +%FT%TZ)"
