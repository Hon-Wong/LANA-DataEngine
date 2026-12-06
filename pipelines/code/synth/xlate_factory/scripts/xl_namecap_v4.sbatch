#!/bin/bash -l
#SBATCH --job-name=claude_xl_namecap
#SBATCH --account=euhpc_e07_125
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=boost_qos_dbg
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=120G
#SBATCH --time=00:30:00
#SBATCH --output=/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/xlate/logs/%x-%j.out
# A6 function-name cap for prod_v4 (Claude 623cf627, 2026-11-30): cap 20 per normalised function name; v1 (decon_keep), v2 (a_keep)
# and v3 (keep) problems count towards the cap first. Writes prod_v4/A_*/namecap_keep.txt + namecap.json, SHA256SUMS.namecap.
set -uo pipefail
X=/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_data_breakthrough_20261128/xlate
PY=/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python
REFS=""; for A in $X/prod_kodcode/A_KodCode?; do [ -s "$A/decon_keep.txt" ] && REFS="$REFS $A:decon_keep.txt"; done
for A in $X/prod_kodcode_v2/A_KodCodeX?; do [ -s "$A/a_keep.txt" ] && REFS="$REFS $A:a_keep.txt"; done
for A in $X/prod_v3/A_*; do [ -s "$A/keep.txt" ] && REFS="$REFS $A:keep.txt"; done
TGTS=""; for A in $X/prod_v4/A_KodCodeF? $X/prod_v4/A_OCF??; do [ -s "$A/keep.txt" ] && TGTS="$TGTS $A:keep.txt"; done
$PY -I -c "import ctypes;ctypes.CDLL(None).prctl(41,1,0,0,0);import runpy,sys;sys.argv=['xl_namecap.py','--cap','20','--ref']+'$REFS'.split()+['--target']+'$TGTS'.split();runpy.run_path('$X/xl_namecap.py',run_name='__main__')"
cd $X/prod_v4 && sha256sum A_*/namecap_keep.txt A_*/namecap.json > SHA256SUMS.namecap
echo "end $(date -u +%FT%TZ)"
