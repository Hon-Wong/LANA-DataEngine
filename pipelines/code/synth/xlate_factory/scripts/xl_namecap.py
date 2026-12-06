#!/usr/bin/env python3
"""Translation factory stage A6 (Claude 623cf627, 2026-11-30): task-redundancy cap. OCI repeats classic tasks thousands of times
under different wording (is_palindrome 12,395, factorial 8,399, fibonacci 7,247 problems in v3+v4) and the statement MinHash
screen cannot see paraphrases. At most CAP problems per normalised function name (lower case, repeated underscores collapsed);
reference dirs only count towards the cap (earlier batches are fixed). Within a name, problems are taken round-robin over distinct
typed signatures (so variants with different inputs/outputs survive first), in a deterministic hash order inside each signature.
usage: xl_namecap.py [--cap 20] [--out-name namecap_keep.txt] --ref DIR:KEEPFILE ... --target DIR:KEEPFILE ...
  -> DIR/<out-name> and DIR/namecap.json for every target dir"""
import collections, hashlib, json, os, re, sys


def load(spec):
    d, k = spec.split(":", 1)
    keep = set(x.strip() for x in open(os.path.join(d, k)) if x.strip())
    out = []
    for l in open(os.path.join(d, "problems.jsonl")):
        p = json.loads(l); nm = p["file"][:-3]
        if nm in keep:
            out.append((nm, re.sub(r"_+", "_", p["fn"].lower()), "|".join(p["ptypes"]) + "->" + p["rtype"]))
    return d, out


def main():
    argv = sys.argv[1:]
    cap, outname, refs, tgts, cur, i = 20, "namecap_keep.txt", [], [], None, 0
    while i < len(argv):
        a = argv[i]
        if a == "--cap":
            cap = int(argv[i + 1]); i += 2; continue
        if a == "--out-name":
            outname = argv[i + 1]; i += 2; continue
        if a in ("--ref", "--target"):
            cur = refs if a == "--ref" else tgts; i += 1; continue
        cur.append(a); i += 1
    used = collections.Counter()
    for s in refs:
        for _, fn, _ in load(s)[1]:
            used[fn] += 1
    tg = [load(s) for s in tgts]
    by = collections.defaultdict(lambda: collections.defaultdict(list))
    for d, rows in tg:
        for nm, fn, sg in rows:
            by[fn][sg].append((hashlib.sha1(f"{fn}|{nm}".encode()).hexdigest(), nm))
    chosen = set()
    for fn, sigs in by.items():
        room = cap - used[fn]
        if room <= 0:
            continue
        queues = [sorted(v) for _, v in sorted(sigs.items(), key=lambda kv: -len(kv[1]))]
        k = 0
        while room > 0 and any(queues):
            q = queues[k % len(queues)]; k += 1
            if q:
                chosen.add(q.pop(0)[1]); room -= 1
    tot = collections.Counter()
    for d, rows in tg:
        keep = [nm for nm, _, _ in rows if nm in chosen]
        open(os.path.join(d, outname), "w").write("".join(n + "\n" for n in keep))
        st = dict(in_=len(rows), kept=len(keep), cap=cap)
        json.dump(st, open(os.path.join(d, "namecap.json"), "w"), indent=1)
        tot["in"] += len(rows); tot["kept"] += len(keep)
    print(json.dumps(dict(tot, ref_names=len(used), ref_problems=sum(used.values()), cap=cap)))


if __name__ == "__main__":
    main()
