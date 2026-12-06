"""Write the full-run unit list (Claude claude_lx_, 2026-11-14). Big units first so the pool stays balanced."""
import glob, sys
import pyarrow.parquet as pq
S = "/leonardo_scratch/large/userexternal/hwang004/data"
out = []
oci = sorted(glob.glob(S + "/sft_dl/opencodeinstruct/data/train-*.parquet"))
for i in range(0, 50, 5):                       # 10 of 50 files (100k rows each), 20k-row slices
    for st in range(0, 100000, 20000):
        out.append(("oci", oci[i], 0, st, 20000))
l3 = sorted(glob.glob(S + "/UltraData-Code/data/UltraData-Code-L3/py/*.parquet"))
for j in range(60):                             # 60 row groups (~15.7k rows) spread over the 147 files
    p = l3[(j * len(l3)) // 60]
    nrg = pq.ParquetFile(p).metadata.num_row_groups
    out.append(("l3", p, j % nrg, 0, 0))
for b in range(40):                             # procedural programs (lx_synth.py): 40 x 5000
    out.append(("synth", "blk%03d" % b, 0, 0, 5000))
kod = sorted(glob.glob(S + "/sft_dl/kodcode_v1/data/train-*.parquet"))  # 'use_with_caution' excluded
for p in kod:
    for rg in range(pq.ParquetFile(p).metadata.num_row_groups):
        out.append(("kodcode", p, rg, 0, 0))
with open(sys.argv[1], "w") as f:
    for u in out:
        f.write("\t".join(map(str, u)) + "\n")
print(len(out), "units")
