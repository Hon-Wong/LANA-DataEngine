"""Sum per-unit build statistics (Claude claude_lx_, 2026-11-14). Usage: lx_stats.py OUT/units > stats.json"""
import collections, glob, json, sys
tot = collections.Counter()
by_src = collections.defaultdict(collections.Counter)
n = 0
for p in glob.glob(sys.argv[1] + "/*.stats.json"):
    d = json.load(open(p))
    src = p.split("/")[-1].split("__")[0]
    n += 1
    for k, v in d.items():
        if isinstance(v, (int, float)):
            tot[k] += v
            by_src[src][k] += v
print(json.dumps({"units": n, "total": dict(sorted(tot.items())),
                  "by_source": {s: dict(sorted(c.items())) for s, c in by_src.items()}}, indent=1))
