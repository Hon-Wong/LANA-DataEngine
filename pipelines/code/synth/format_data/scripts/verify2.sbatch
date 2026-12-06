#!/bin/bash -l
#SBATCH --job-name=claude_fmt_verify
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_fmtdata_20261127/logs/%x-%j.out
# verify2 = verify.sbatch with per-model PAIR_PARALLEL (smoke 2026-11-27: MiMo TP4 qkv-fp8 shard error, MiniMax TP8+EP w13 shape error). Blind cross-model verification of the general formatting items (Claude 623cf627 2026-11-27; Han: 「做好不同模型验证」,
# 「用qwen3.8-27B」「mimo2.6 flash或者minimax3.1 flash都用」). Three verifier fleets on disjoint node subsets of this job:
# SPEC="qwen38_27b:N,mimo26_flash:N,minimax31_flash:N" (nodes per model, in this order). Each model answers every request
# without the gold: req_mcq.jsonl no-think greedy (letter only), req_math.jsonl thinking T0.6 (\boxed{}). REQ=<request dir>.
# Outputs SD/gen/verify/<job>/<model>_{mcq,math}.jsonl. Generation stops GEN_STOP_MIN minutes before the limit.
set -uo pipefail
umask 077
ulimit -n 65536
BASE=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014
CS=$BASE/claude_codesyn_20261123
SD=/leonardo_scratch/large/userexternal/hwang004/claude_fmtdata_20261127
M=/leonardo_scratch/large/userexternal/hwang004/models
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
: "${SPEC:?}" "${REQ:?}"
OUT=$SD/gen/verify/$SLURM_JOB_ID; mkdir -p $OUT
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 TZ=UTC GPU_UTIL=0.90 READY_TIMEOUT_SECONDS=5000 MAXLEN=32768
unset SLURM_CPU_BIND SLURM_CPU_BIND_TYPE SLURM_CPU_BIND_LIST
mapfile -t HOSTS < <(scontrol show hostnames "$SLURM_JOB_NODELIST")
echo "[vf] job=$SLURM_JOB_ID spec=$SPEC nn=${#HOSTS[@]} start=$(date -u +%FT%TZ)"
LIMIT_S=$(squeue -j $SLURM_JOB_ID -h -o %L | awk -F'[:-]' '{if(NF==4)print $1*86400+$2*3600+$3*60+$4; else if(NF==3)print $1*3600+$2*60+$3; else print $1*60+$2}')
END=$($PY -c "import time;print(int(time.time()+$LIMIT_S-${GEN_STOP_MIN:-10}*60))")
cfg() {  # name -> MODEL LAYOUT REASONING_PARSER EXTRA_ARGS
  case $1 in
    qwen38_27b) echo "$M/Qwen3.8-27B|tp2x2|qwen3|--dtype bfloat16" ;;
    mimo26_flash) echo "$M/MiMo-V2.6-Flash-MOPD|dp4|mimo|--trust-remote-code|" ;;
    mimo26b) echo "$M/MiMo-V2.6-Flash-MOPD-attnbf16|tp4|mimo|--trust-remote-code|" ;;
    minimax_bf16) echo "$M/MiniMax-M3.1-Flash-BF16|multi|minimax_m3|--trust-remote-code --limit-mm-per-prompt {\"image\":0,\"video\":0}|--tensor-parallel-size 4 --pipeline-parallel-size 5|5" ;;
    mimo_bf16) echo "$M/MiMo-V2.6-Flash-MOPD-BF16|multi|mimo|--trust-remote-code|--tensor-parallel-size 4 --pipeline-parallel-size 4|4" ;;
    minimax31_flash) echo "$M/MiniMax-M3.1-Flash|pair|minimax_m3|--trust-remote-code|--tensor-parallel-size 8" ;;
  esac
}
off=0; SVC=(); CL=()
IFS=',' read -r -a PARTS <<< "$SPEC"
for part in "${PARTS[@]}"; do
  name=${part%%:*}; n=${part##*:}
  IFS='|' read -r MODEL LAYOUT RP EXTRA PPAR_ NPI_ <<< "$(cfg $name)"
  nodes=$(IFS=,; echo "${HOSTS[*]:$off:$n}"); off=$((off+n))
  FD=$SD/fleet/${SLURM_JOB_ID}_$name; mkdir -p $FD/instances $FD/logs
  echo "[vf] $name nodes=$nodes layout=$LAYOUT"
  FLEET_DIR=$FD MODEL=$MODEL LAYOUT=$LAYOUT REASONING_PARSER=$RP EXTRA_ARGS="$EXTRA" PAIR_PARALLEL="${PPAR_:---tensor-parallel-size 8 --enable-expert-parallel}" MULTI_PAR="$PPAR_" NPI="${NPI_:-1}" MAX_NUM_SEQS=256 \
    srun --cpu-bind=none --overlap --exact -N$n -n$n --ntasks-per-node=1 -c16 --gres=gpu:4 -w "$nodes" --kill-on-bad-exit=0 \
    bash "${FLEET_SH:-$BASE/math_retry_20261016/source_v4_claude_20261018/fleet_node.sh}" > "$OUT/fleet_$name.log" 2>&1 & SVC+=($!)
  first=${nodes%%,*}
  for kind in mcq math; do
    [ -s "$REQ/req_$kind.jsonl" ] || continue
    if [ $kind = mcq ]; then ARGS="--no-think --max-tokens 64 --temperature 0 --per-instance 96"; else ARGS="--max-tokens 16384 --temperature 0.6 --per-instance 48"; fi
    case $name in minimax*) [ $kind = mcq ] && ARGS="--max-tokens 2048 --temperature 0 --per-instance 64" ;; esac
    srun --overlap --exact -N1 -n1 -c2 --mem=8G --gres=none -w "$first" "$PY" -u "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_fmtdata_20261127/code/gen_client_fmt.py" \
      --requests "$REQ/req_$kind.jsonl" --out "$OUT/${name}_$kind.jsonl" --fleet-dir "$FD" $ARGS --end-epoch "$END" \
      > "$OUT/client_${name}_$kind.log" 2>&1 & CL+=($!)
  done
done
wait "${CL[@]}" || true
echo "[vf] clients done $(date -u +%FT%TZ)"; for f in $OUT/*_mcq.jsonl $OUT/*_math.jsonl; do echo "  $(basename $f) $(wc -l < $f)"; done
kill "${SVC[@]}" 2>/dev/null || true; sleep 30
echo "[vf] end $(date -u +%FT%TZ)"
