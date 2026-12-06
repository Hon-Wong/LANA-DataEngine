import ctypes, sys, glob, json, collections, random
ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)
sys.path.insert(0, sys.argv[1])
import pyarrow.parquet as pq
import nb_features as NF
D = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix20261031_code8k/code_notebook"
fs = sorted(glob.glob(D + "/*.parquet"))
rng = random.Random(1128)
pick = rng.sample(fs, 4)
c = collections.Counter(); ch = collections.Counter(); lib = collections.Counter()
n = 0
for f in pick:
    pf = pq.ParquetFile(f)
    for g in rng.sample(range(pf.num_row_groups), min(3, pf.num_row_groups)):
        for t in pf.read_row_group(g, columns=["text"]).column(0).to_pylist():
            ft = NF.features(t); ok, why = NF.keep(ft)
            n += 1; c[why] += 1; ch[why] += len(t)
            if ok:
                for m in ft["ds7"]: lib[m] += 1
print("files", [x.split("/")[-1] for x in pick], "rows", n)
tot = sum(ch.values())
for k, v in c.most_common():
    print("%-16s rows %6.2f%%  chars %6.2f%%" % (k, 100.0 * v / n, 100.0 * ch[k] / tot))
print("ds7 among kept", {k: round(100.0 * v / max(c["keep"], 1), 1) for k, v in lib.most_common()})
