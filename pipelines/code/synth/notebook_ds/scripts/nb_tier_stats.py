import ctypes, sys, glob, collections, random
ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)
sys.path.insert(0, sys.argv[1])
import pyarrow.parquet as pq
import nb_features as NF
D = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix20261031_code8k/code_notebook"
fs = sorted(glob.glob(D + "/*.parquet")); rng = random.Random(1128); pick = rng.sample(fs, 4)
rows = []
for f in pick:
    pf = pq.ParquetFile(f)
    for g in rng.sample(range(pf.num_row_groups), min(3, pf.num_row_groups)):
        rows += pf.read_row_group(g, columns=["text"]).column(0).to_pylist()
tot = sum(len(t) for t in rows)
F = [(t, NF.features(t)) for t in rows]
K = [(t, f) for t, f in F if NF.keep(f)[0]]
HEAVY = {"sklearn", "scipy", "torch", "tensorflow"}
def tier(f, md, nlib, cmax):
    return f["md_share"] >= md and (len(f["ds7"]) >= nlib or HEAVY & set(f["ds7"])) and f["chars"] <= cmax
for md, nlib, cmax in [(0.15, 2, 30000), (0.2, 2, 30000), (0.15, 3, 30000), (0.2, 3, 20000), (0.25, 2, 30000)]:
    sel = [t for t, f in K if tier(f, md, nlib, cmax)]
    print("md>=%.2f nlib>=%d|heavy chars<=%d: rows %.1f%% chars %.1f%% of all" % (md, nlib, cmax, 100.0*len(sel)/len(rows), 100.0*sum(map(len, sel))/tot))
sel = [t for t, f in K if tier(f, 0.2, 2, 30000)]
r2 = random.Random(7)
for t in r2.sample(sel, 2):
    print("=" * 80); print(t[:1800])
