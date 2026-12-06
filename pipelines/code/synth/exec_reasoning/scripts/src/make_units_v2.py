"""Claude 623cf627 2026-11-28 (Han 「想办法数据突破」, plan item 1d): units the 11-14 exec build (make_units.py) did NOT use.
v1 took OCI files 0,5,...,45 (5 x 20k slices each), 60 L3-py row groups (j*len/60, rg j%nrg), synth blk000-039, all KodCode.
v2 = the other 40 OCI files, every remaining L3-py row group, synth blk040-blk399 (new names -> new programs)."""
import glob, sys
import pyarrow.parquet as pq
try:
    import ctypes; ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)
except Exception:
    pass
S = "/leonardo_scratch/large/userexternal/hwang004/data"
out = []
oci = sorted(glob.glob(S + "/sft_dl/opencodeinstruct/data/train-*.parquet"))
used_oci = {oci[i] for i in range(0, 50, 5)}
for p in oci:
    if p in used_oci:
        continue
    for st in range(0, 100000, 20000):
        out.append(("oci", p, 0, st, 20000))
l3 = sorted(glob.glob(S + "/UltraData-Code/data/UltraData-Code-L3/py/*.parquet"))
used = set()
for j in range(60):
    p = l3[(j * len(l3)) // 60]
    used.add((p, j % pq.ParquetFile(p).metadata.num_row_groups))
for p in l3:
    for rg in range(pq.ParquetFile(p).metadata.num_row_groups):
        if (p, rg) not in used:
            out.append(("l3", p, rg, 0, 0))
for b in range(40, 400):
    out.append(("synth", "blk%03d" % b, 0, 0, 5000))
with open(sys.argv[1], "w") as f:
    for u in out:
        f.write("\t".join(map(str, u)) + "\n")
print(len(out), "units", sum(1 for u in out if u[0] == "l3"), "l3", sum(1 for u in out if u[0] == "oci"), "oci")
