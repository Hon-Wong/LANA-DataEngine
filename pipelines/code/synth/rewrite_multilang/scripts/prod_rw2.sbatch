#!/bin/bash -l
#SBATCH --job-name=claude_rw2_prod
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=16
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --time=12:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/rewrite/logs/%x-%j.out
# Rewrite v2 production job (Claude 623cf627, 2026-11-28; PLAN 3a; pilot 65434333 + blind review -> filter v3). One request chunk per job:
# CHUNK=chunk_XX (v2prod/chunk_XX/{requests,seeds}). Same pipeline as pilot_rw2.sbatch with three production changes:
#  - execution follows the generation file on every node (exec_follow_rw2.py, CPU cores beside the fleet), not one pass at the end;
#  - post_rw2.py (parallel analyze) instead of analyze_rw2.py;
#  - filter_rw2.py v3 (F_note) + the unchanged no-think judge.
# Generation stops GEN_STOP_MIN (default 100) before the limit; the judge stops 15 min before the limit. Resumable: rerun the same CHUNK
# with a new job id -> new OUT dir (client resume is per OUT); unfinished requests can be re-chunked from gen output later.
set -uo pipefail
umask 077
ulimit -n 65536
: "${CHUNK:?set CHUNK=chunk_XX}"
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
C=$BASE/claude_data_breakthrough_20261128/code/rewrite
SDC=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/rewrite/v2prod/$CHUNK
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
test -s "$SDC/requests/requests_nothink.jsonl" || { echo "missing $SDC/requests" >&2; exit 2; }
export FLEET_DIR="$SDC/fleet/$SLURM_JOB_ID"
export MODEL=/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/models/Qwen3.8-Flash-Next
export LAYOUT=pair MAXLEN=65536 MAX_NUM_SEQS=192 GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=5520
export EXTRA_ARGS='--dtype bfloat16 --limit-mm-per-prompt {"image":0,"video":0}'
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TZ=UTC
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
OUT=$SDC/job_$SLURM_JOB_ID
NN=$SLURM_JOB_NUM_NODES
STOP=$OUT/gen_stopped
mkdir -p "$FLEET_DIR/instances" "$FLEET_DIR/logs" "$OUT"
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
echo "[rw2p] job=$SLURM_JOB_ID chunk=$CHUNK nn=$NN start=$(date -u +%FT%TZ) requests=$(wc -l < $SDC/requests/requests_nothink.jsonl)"
# fleet launch with retry: smoke 65437933 lost the whole run to "Task launch ... Communication connection failure" on 5 of 8 nodes
SERVICE=""
for TRY in 1 2 3; do
  srun --cpu-bind=none --overlap --exact -N$NN -n$NN --ntasks-per-node=1 -c16 --gres=gpu:4 --kill-on-bad-exit=0 \
    bash "$BASE/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh" > "$OUT/fleet.log.$TRY" 2>&1 & SERVICE=$!
  sleep 240
  if grep -q "Task launch for StepId\|Application launch failed" "$OUT/fleet.log.$TRY" || ! kill -0 $SERVICE 2>/dev/null; then
    echo "[rw2p] fleet launch try $TRY failed $(date -u +%FT%TZ)"; kill $SERVICE 2>/dev/null; wait $SERVICE 2>/dev/null; SERVICE=""; sleep 60
  else
    echo "[rw2p] fleet launch try $TRY ok"; break
  fi
done
[ -n "$SERVICE" ] || { echo "[rw2p] fleet launch failed 3 times" >&2; exit 3; }
LIMIT_S=$(squeue -j $SLURM_JOB_ID -h -o %L | awk -F'[:-]' '{if(NF==4)print $1*86400+$2*3600+$3*60+$4; else if(NF==3)print $1*3600+$2*60+$3; else print $1*60+$2}')
GEN_END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-${GEN_STOP_MIN:-100}*60))")
JUDGE_END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-15*60))")
echo "[rw2p] limit_s=$LIMIT_S gen_end=$GEN_END judge_end=$JUDGE_END"
# readiness watchdog: no registered instance within 50 min -> stop early instead of idling the allocation
for k in $(seq 1 100); do ls "$FLEET_DIR"/instances/*.json >/dev/null 2>&1 && break; sleep 30; done
ls "$FLEET_DIR"/instances/*.json >/dev/null 2>&1 || { echo "[rw2p] no instance ready after 50 min" >&2; kill $SERVICE; exit 4; }
echo "[rw2p] first instance ready $(date -u +%FT%TZ)"
EX=()
for i in $(seq 0 $((NN - 1))); do
  srun --overlap --exact -N1 -n1 -c14 --mem=120G --gres=none -w "${HOSTS[$i]}" \
    "$PY" -I "$C/exec_follow_rw2.py" "$OUT/gen_nothink.jsonl" --out "$OUT/follow/shard_$i" --shard $i/$NN --workers 12 --timeout 60 \
    --poll 300 --stop-file "$STOP" > "$OUT/follow_$i.log" 2>&1 & EX+=($!)
done
srun --overlap --exact -N1 -n1 -c4 --mem=24G --gres=none -w "${HOSTS[0]}" "$PY" -u "$C/gen_client_rw.py" \
  --requests "$SDC/requests/requests_nothink.jsonl" --out "$OUT/gen_nothink.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 192 \
  --no-think --max-tokens 16000 --end-epoch "$GEN_END" > "$OUT/client_nothink.log" 2>&1 || true
echo "[rw2p] gen done $(date -u +%FT%TZ) rows $(wc -l < $OUT/gen_nothink.jsonl)"
touch "$STOP"
for p in "${EX[@]}"; do wait $p || true; done
echo "[rw2p] exec done $(date -u +%FT%TZ)"
cd $C
$PY post_rw2.py "$OUT" --procs 14 > "$OUT/post.log" 2>&1 || echo "[rw2p] post failed"
tail -1 "$OUT/post.log"
$PY -I filter_rw2.py filter "$OUT/analysis" "$SDC/seeds" "$OUT/gen_nothink.jsonl" "$OUT/filter" > "$OUT/filter.log" 2>&1 || echo "[rw2p] filter failed"
cat "$OUT/filter.log"
if [ -s "$OUT/filter/judge_requests.jsonl" ]; then
  srun --overlap --exact -N1 -n1 -c4 --mem=24G --gres=none -w "${HOSTS[0]}" "$PY" -u "$C/gen_client_rw.py" \
    --requests "$OUT/filter/judge_requests.jsonl" --out "$OUT/judge_gen.jsonl" --fleet-dir "$FLEET_DIR" --per-instance 192 \
    --no-think --max-tokens 256 --temperature 0 --end-epoch "$JUDGE_END" > "$OUT/client_judge.log" 2>&1 || true
  $PY -I filter_rw2.py judge "$OUT/filter" "$OUT/judge_gen.jsonl" > "$OUT/judge.log" 2>&1 || echo "[rw2p] judge parse failed"
  cat "$OUT/judge.log"
fi
kill $SERVICE 2>/dev/null || true
echo "[rw2p] end $(date -u +%FT%TZ)"
