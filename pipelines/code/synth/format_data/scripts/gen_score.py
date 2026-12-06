#!/usr/bin/env python3
"""Score the blind cross-model verification of the general items (Claude 623cf627, 2026-11-27).
An item is kept only when EVERY verifier model given answers it correctly: mcq/hswag = the first option letter in the reply
equals the gold letter; gsm/math = math_verify 0.9.0 (as our 5-shot grader) accepts the reply's answer against the gold.
A missing or unparsable reply counts as a disagreement. Usage: gen_score.py ITEMS_JSONL VERIFY_DIR OUT_DIR MODEL [MODEL ...]"""
import ctypes, json, os, re, sys
from collections import Counter, defaultdict
ctypes.CDLL("libc.so.6").prctl(41, 1, 0, 0, 0)
from math_verify import LatexExtractionConfig, parse, verify

ITEMS, VD, OUT, MODELS = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
os.makedirs(OUT, exist_ok=True)
items = {x["id"]: x for x in (json.loads(l) for l in open(ITEMS))}


def letter(text, n):
    t = (text or "").strip()
    if "</think>" in t:
        t = t.rsplit("</think>", 1)[1].strip()
    ok = "ABCDEFGH"[:n]
    m = re.match(r"^\(?([A-H])\)?(?:[.:)\s]|$)", t)
    if m and m.group(1) in ok:
        return m.group(1)
    m = re.search(r"(?:answer|Answer|ANSWER)\s*(?:is|:)?\s*\(?\**([A-H])\b", t)
    if m and m.group(1) in ok:
        return m.group(1)
    c = [x for x in re.findall(r"\b([A-H])\b", t) if x in ok]
    return c[0] if len(set(c)) == 1 else None


def math_ok(text, gold):
    t = text or ""
    if "</think>" in t:
        t = t.rsplit("</think>", 1)[1]
    try:
        g = parse("\\boxed{" + gold + "}", extraction_config=[LatexExtractionConfig()]); p = parse(t)
        return bool(g and p and verify(g, p))
    except Exception:
        return False


res = defaultdict(dict)
for m in MODELS:
    for kind in ("mcq", "math"):
        p = os.path.join(VD, f"{m}_{kind}.jsonl")
        if not os.path.exists(p):
            continue
        for l in open(p):
            r = json.loads(l)
            it = items.get(r["id"])
            if not it or r.get("status") != "ok":
                continue
            if it["type"] in ("mcq", "hswag"):
                res[r["id"]][m] = letter(r.get("content"), len(it["options"])) == it["gold"]
            else:
                res[r["id"]][m] = math_ok(r.get("content"), it["gold"])
acc = Counter(); tot = Counter(); kept = []
for i, it in items.items():
    v = res.get(i, {})
    for m in MODELS:
        if m in v:  # accuracy over answered items; unanswered items still count as disagreement for keeping
            tot[(m, it["type"])] += 1
            acc[(m, it["type"])] += bool(v[m])
    if all(v.get(m) for m in MODELS):
        kept.append(it)
with open(os.path.join(OUT, "gen_kept.jsonl"), "w") as f:
    for it in kept:
        f.write(json.dumps(it) + "\n")
types = sorted({it["type"] for it in items.values()})
rep = dict(models=MODELS, items=len(items), kept=len(kept), kept_by_type=dict(Counter(it["type"] for it in kept)),
           total_by_type=dict(Counter(it["type"] for it in items.values())),
           accuracy={m: {t: round(acc[(m, t)] / max(1, tot[(m, t)]), 4) for t in types} for m in MODELS},
           answered={m: sum(1 for v in res.values() if m in v) for m in MODELS})
json.dump(rep, open(os.path.join(OUT, "gen_score.json"), "w"), indent=1)
print(json.dumps(rep, indent=1))
