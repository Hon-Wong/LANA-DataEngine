#!/usr/bin/env python3
"""Translation factory stage A0 (Claude 623cf627, 2026-11-30): problem-level near-duplicate screen BEFORE teacher calls.
Statement word 5-shingles, MinHash 64 perms, LSH 16 bands x 4 rows, exact Jaccard >= THR verified. Reference dirs (e.g. all
KodCode stage-A dirs, via their keep files) are inserted first and never dropped; a target problem is dropped if it is a
near-duplicate of any reference problem or of an earlier kept target problem (target order = argument order, then file order).
usage: xl_neardup.py [--thr 0.8] [--workers N] --ref DIR:KEEPFILE ... --target DIR:KEEPFILE ...
  -> DIR/neardup_keep.txt and DIR/neardup.json for each target dir"""
import collections, hashlib, json, os, re, sys
from concurrent.futures import ProcessPoolExecutor

PERMS, BANDS, ROWS = 64, 16, 4
SALTS = [str(i).encode() for i in range(PERMS)]
P61 = (1 << 61) - 1
AB = [(int.from_bytes(hashlib.blake2b(s + b"a", digest_size=8).digest(), "big") % P61 | 1,
       int.from_bytes(hashlib.blake2b(s + b"b", digest_size=8).digest(), "big") % P61) for s in SALTS]


def shingles(text):
    w = re.findall(r"[a-z0-9]+", text.lower())
    return frozenset(" ".join(w[i:i + 5]) for i in range(max(1, len(w) - 4)))


def sig(text):
    sh = shingles(text)
    hs = [int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "big") for s in sh]
    # 64 cheap permutations of one 64-bit hash: (a*h + b) mod p, p = 2^61-1
    return sh, [min((a * h + b) % P61 for h in hs) for a, b in AB]


def load(spec):
    d, k = spec.split(":", 1)
    keep = set(x.strip() for x in open(os.path.join(d, k)) if x.strip())
    rows = []
    for l in open(os.path.join(d, "problems.jsonl")):
        p = json.loads(l); nm = p["file"][:-3]
        if nm in keep:
            rows.append((nm, "\n".join(x[4:] if x.startswith("    ") else x for x in p["doc"].split("\n")).strip()))
    return d, rows


def main():
    argv = sys.argv[1:]
    thr, nw, refs, tgts, cur = 0.8, 16, [], [], None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--thr":
            thr = float(argv[i + 1]); i += 2; continue
        if a == "--workers":
            nw = int(argv[i + 1]); i += 2; continue
        if a in ("--ref", "--target"):
            cur = refs if a == "--ref" else tgts; i += 1; continue
        cur.append(a); i += 1
    groups = [(True, load(s)) for s in refs] + [(False, load(s)) for s in tgts]
    texts = [t for _, (_, rows) in groups for _, t in rows]
    with ProcessPoolExecutor(nw) as ex:
        sigs = list(ex.map(sig, texts, chunksize=512))
    buckets = collections.defaultdict(list)
    kept_sh = []  # index -> shingles of inserted (kept) problems
    j = 0
    for is_ref, (d, rows) in groups:
        keep, st = [], collections.Counter()
        for nm, _ in rows:
            sh, mh = sigs[j]; j += 1
            keys = [(b, tuple(mh[ROWS * b:ROWS * b + ROWS])) for b in range(BANDS)]
            dup = False
            if not is_ref:
                cand = set()
                for k in keys:
                    cand.update(buckets[k])
                for c in cand:
                    o = kept_sh[c]
                    if len(sh & o) / max(1, len(sh | o)) >= thr:
                        dup = True; break
            if dup:
                st["near_dup"] += 1; continue
            idx = len(kept_sh); kept_sh.append(sh)
            for k in keys:
                buckets[k].append(idx)
            keep.append(nm)
        if not is_ref:
            st["in"] = len(rows); st["kept"] = len(keep)
            open(os.path.join(d, "neardup_keep.txt"), "w").write("".join(n + "\n" for n in keep))
            json.dump(dict(st, thr=thr), open(os.path.join(d, "neardup.json"), "w"), indent=1)
            print(os.path.basename(d), json.dumps(dict(st)))
        else:
            print("ref", os.path.basename(d), len(rows))


if __name__ == "__main__":
    main()
