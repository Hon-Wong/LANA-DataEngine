#!/usr/bin/env python3
"""Claude 623cf627 2026-12-01: code_syn_s3 TS/JS documents end with the MultiPL-E test harness
(declare var require: any; / const assert = require(assert); + assert.* lines). Training on them made step 303500 append that
harness after MultiPL-E completions ([evaluation numbers redacted for the public repo]). This writes code_syn_s3b = s3 with
the TS/JS harness cut off (solution kept, it passed execution); other languages unchanged. Docs whose cut leaves no balanced
solution are dropped (precision first). usage: strip_s3_harness.py SRC_DIR OUT_DIR"""
import ctypes, glob, json, os, sys, collections, re
try: ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)
except Exception: pass
import pyarrow as pa, pyarrow.parquet as pq
src, out = sys.argv[1], sys.argv[2]
assert not os.path.exists(out), out
os.makedirs(out)
MARK = re.compile(r"\n\s*(declare var require: any;|const assert = require\([\x27\"]assert[\x27\"]\);)")
st = collections.Counter(); ex = []
for f in sorted(glob.glob(f"{src}/part_*.parquet")):
    t = pq.read_table(f, columns=["text", "source_uid"])
    T, U = [], []
    for s, u in zip(t.column(0).to_pylist(), t.column(1).to_pylist()):
        lang = u.split("_")[3]
        if lang in ("ts", "js"):
            m = MARK.search(s)
            if not m:
                st[lang + "_nomark_dropped"] += 1; continue
            sol = s[:m.start()].rstrip()
            if "require(" in sol or "assert" in sol or not sol.endswith("}") or sol.count("{") != sol.count("}") or len(sol) < 40:
                st[lang + "_bad_dropped"] += 1; continue
            s = sol + "\n"; st[lang + "_stripped"] += 1
            if len(ex) < 2: ex.append(s[-200:])
        else:
            st[lang + "_kept"] += 1
        T.append(s); U.append(u)
    pq.write_table(pa.table({"text": T, "source_uid": U}), f"{out}/{os.path.basename(f)}")
json.dump(dict(st, src=src), open(f"{out}/strip.json", "w"), indent=1)
print(json.dumps(st)); [print("--- tail:", repr(e)) for e in ex]
