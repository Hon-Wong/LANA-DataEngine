#!/bin/bash -l
#SBATCH --job-name=claude_xl_prod_ab4
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=qos_llm_prod
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=32
#SBATCH --mem=400G
#SBATCH --time=03:00:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate/logs/%x-%j.out
# Translation factory production v4, stage A (Claude 623cf627, 2026-11-30): same as v3 (xl_prod_ab_v3.sbatch) but with xl_extract v4
# --strip-trailing (drop example-usage code after the last function) and --data-fences (sample-data fences in the statement become
# indented text); problems already in v1/v2/v3 (question_id) are removed, so v4 holds only what the two fixes unlock. v3 header:
#   sources: OpenCodeInstruct 50 shards (xl_extract_oci.py --multi, prefix OCI<2 letters>; OCI rows with every own unit test
#   passing and LLM judgement 5/5) + KodCode re-extracted with helper functions allowed (xl_extract.py v3 --multi, prefix
#   KodCodeM<letter>; question_ids already in v1/v2 removed, so this adds only the multi-function problems);
#   A2 (Python reference passes every case) -> A1 (decontamination) -> a_keep = A1 ∩ A2 -> A0 near-duplicate screen
#   (xl_neardup.py; reference = all KodCode v1/v2 kept problems; within the batch, KodCodeM first, then OCI) -> keep.txt
#   -> B (MultiPL-E translators as a tool) on the survivors. Output prod_v3/ (WORK).
set -uo pipefail
umask 077
X=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/xlate
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
PYV=/leonardo_scratch/large/userexternal/hwang004/claude_code8b_eval_20261107/score/venv_evalplus/bin/python
KSRC=/leonardo_scratch/large/userexternal/hwang004/data/sft_dl/kodcode_v1/data
OSRC=/leonardo_scratch/large/userexternal/hwang004/data/sft_dl/opencodeinstruct/data
V1=$X/prod_kodcode; V2=$X/prod_kodcode_v2; V3=$X/prod_v3
OUT=$X/prod_v4
SHM=/dev/shm/claude_xlab4_$SLURM_JOB_ID
test ! -e "$OUT" || { echo "$OUT exists"; exit 1; }
mkdir -p "$OUT" "$SHM"; trap 'rm -rf "$SHM"' EXIT
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 TMPDIR=$SHM
NOTHP="import ctypes;ctypes.CDLL(None).prctl(41,1,0,0,0);import runpy,sys"
cat "$V1"/A_*/problems.jsonl "$V2"/A_*/problems.jsonl "$V3"/A_*/problems.jsonl | "$PY" -I -c "import sys,json;[print(json.loads(l)['question_id']) for l in sys.stdin]" | sort -u > "$SHM/v12_ids.txt"
echo "v1+v2+v3 problems $(wc -l < $SHM/v12_ids.txt) start $(date -u +%FT%TZ)"
L=(A B C D E F G H I J K L M N O P Q R S T U V W X Y Z)
run_bg() { while [ "$(jobs -rp | wc -l)" -ge 30 ]; do sleep 2; done; ( "$@" ) & }
ext_kod() {  # P parquet
  "$PY" -I -c "$NOTHP;sys.argv=['xl_extract.py','$SHM/A_$1','$2','--prefix','$1','--multi','--strip-trailing','--data-fences'];runpy.run_path('$X/xl_extract.py',run_name='__main__')" > "$SHM/extract_$1.log" 2>&1
  "$PY" -I "$X/xl_dropids.py" "$SHM/A_$1" "$SHM/v12_ids.txt" >> "$SHM/extract_$1.log" 2>&1
}
ext_oci() {  # P parquet
  "$PY" -I -c "$NOTHP;sys.argv=['xl_extract_oci.py','$SHM/A_$1','$2','--prefix','$1','--multi','--strip-trailing','--data-fences'];runpy.run_path('$X/xl_extract_oci.py',run_name='__main__')" > "$SHM/extract_$1.log" 2>&1
  "$PY" -I "$X/xl_dropids.py" "$SHM/A_$1" "$SHM/v12_ids.txt" >> "$SHM/extract_$1.log" 2>&1
}
for k in $(seq 0 14); do run_bg ext_kod "KodCodeF${L[$k]}" "$(printf "%s/train-%05d-of-00015.parquet" "$KSRC" "$k")"; done
for k in $(seq 0 49); do run_bg ext_oci "OCF${L[$((k / 26))]}${L[$((k % 26))]}" "$(printf "%s/train-%05d-of-00050.parquet" "$OSRC" "$k")"; done
wait
echo "A done $(date -u +%FT%TZ)"
DIRS=$(ls -d "$SHM"/A_KodCodeF? "$SHM"/A_OCF??)
"$PY" -I "$X/xl_verify_py.py" "$X/xl_extract.py" $DIRS --workers 28 --python "$PYV" > "$SHM/verify.log" 2>&1; tail -2 "$SHM/verify.log"
"$PY" -I "$X/xl_decon.py" "$X/../code/rewrite/decontam_render.py" $DIRS > "$SHM/decon.log" 2>&1; tail -2 "$SHM/decon.log"
for A in $DIRS; do
  sort "$A/decon_keep.txt" > "$A/.d"; sort "$A/verify_keep.txt" > "$A/.v"; comm -12 "$A/.d" "$A/.v" > "$A/a_keep.txt"; rm -f "$A/.d" "$A/.v"
done
REFS=""; for A in "$V1"/A_KodCode?; do [ -s "$A/decon_keep.txt" ] && REFS="$REFS $A:decon_keep.txt"; done
for A in "$V2"/A_KodCodeX?; do [ -s "$A/a_keep.txt" ] && REFS="$REFS $A:a_keep.txt"; done
for A in "$V3"/A_*; do [ -s "$A/keep.txt" ] && REFS="$REFS $A:keep.txt"; done
TGTS=""; for A in $DIRS; do TGTS="$TGTS $A:a_keep.txt"; done
"$PY" -I "$X/xl_neardup.py" --thr 0.8 --workers 30 --ref $REFS --target $TGTS > "$SHM/neardup.log" 2>&1; tail -3 "$SHM/neardup.log"
prune_translate() {  # A_dir
  local A=$1 P; P=$(basename "$1"); P=${P#A_}
  cp "$A/neardup_keep.txt" "$A/keep.txt"
  "$PY" -I -c "import os,sys;A=sys.argv[1];k=set(x.strip() for x in open(A+'/keep.txt'));[os.remove(A+'/originals/'+f) for f in os.listdir(A+'/originals') if f[:-3] not in k]" "$A"
  "$PY" -I "$X/xl_translate.py" "$X/ext/multipl_e_src" "$A/originals" "$SHM/B_$P" > "$SHM/translate_$P.log" 2>&1
  mkdir -p "$OUT/A_$P" "$OUT/B_$P"
  cp "$A"/problems.jsonl "$A"/extract_stats.json "$A"/verify.json "$A"/verify_keep.txt "$A"/decon.json "$A"/decon_keep.txt \
     "$A"/a_keep.txt "$A"/neardup.json "$A"/neardup_keep.txt "$A"/keep.txt "$OUT/A_$P/"
  cp "$SHM"/B_$P/*.jsonl "$SHM/B_$P/translate_stats.json" "$OUT/B_$P/"
  cp "$SHM/extract_$P.log" "$SHM/translate_$P.log" "$OUT/A_$P/"
  tar cf "$OUT/A_$P/originals.tar" -C "$A" originals
}
for A in $DIRS; do run_bg prune_translate "$A"; done
wait
cp "$SHM/verify.log" "$SHM/decon.log" "$SHM/neardup.log" "$OUT/"
"$PY" -I -c "
import json,glob
for grp in ('KodCodeF','OCF'):
    for name in ('extract_stats','verify','decon','neardup'):
        t={}
        for f in sorted(glob.glob('$OUT/A_'+grp+'*/'+name+'.json')):
            for k,v in json.load(open(f)).items():
                if isinstance(v,int): t[k]=t.get(k,0)+v
        print(grp, name, json.dumps(dict(sorted(t.items(), key=lambda kv: -kv[1]))))
    print(grp, 'keep total', sum(sum(1 for _ in open(f)) for f in glob.glob('$OUT/A_'+grp+'*/keep.txt')))
"
cd "$OUT" && find . -type f | sort | xargs sha256sum > SHA256SUMS
echo "end $(date -u +%FT%TZ)"
