#!/usr/bin/env python3
"""Analyse the DSV41 judge calibration (Claude 623cf627, 2026-12-06).
usage: analyze_calib.py OUT_CALIB.jsonl PILOT_BLIND_REVIEW.md PILOT_REVIEW_KEY.json AUDIT_REVIEW_DIR [OUT_PROBE.jsonl] > report
Labels: pilot = grades in blind_review.md of pilot 65434333 (good / acceptable / reject); audit = audit_review/<lang>.md tables
written by the blind reviewers. "defect" = grade reject. Verdict = last line matching VERDICT: PASS / VERDICT: FAIL[: CAT: reason].
keep2 = both votes PASS (production rule: two judge votes must both pass); keep1 = vote 0 PASS."""
import collections, glob, json, math, os, re, sys

VRE = re.compile(r"VERDICT:\s*(PASS|FAIL)(?::\s*([A-Z]+))?", re.I)


def verdict(text):
    m = None
    for m in VRE.finditer(text or ""):
        pass
    if not m:
        return "UNPARSED", None
    return m.group(1).upper(), (m.group(2) or "").upper() or None


def grades_from_md(path):
    g = {}
    for line in open(path):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].startswith("rw2n_") and cells[1] in ("good", "acceptable", "reject"):
            g[cells[0]] = (cells[1], cells[2] if len(cells) > 3 and cells[1] == "reject" else None)
    return g


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (100 * max(0, c - h), 100 * min(1, c + h))


out_calib, pilot_md, pilot_key, audit_dir = sys.argv[1:5]
probe = sys.argv[5] if len(sys.argv) > 5 else None
votes = collections.defaultdict(dict)
meta = {}
for line in open(out_calib):
    r = json.loads(line)
    votes[r["rid"]][r["vote"]] = verdict(r["content"])
    meta[r["rid"]] = (r["src"], r["lang"])
labels = {}
for rid, (g, cat) in grades_from_md(pilot_md).items():
    labels[rid] = ("pilot", g, cat)
for p in glob.glob(os.path.join(audit_dir, "*.md")):
    for rid, (g, cat) in grades_from_md(p).items():
        labels[rid] = ("audit", g, cat)
fn = {k: v[0] for k, v in json.load(open(pilot_key)).items()}

print("# DSV41 judge calibration\n")
for src in ("pilot", "audit"):
    rids = [r for r, (s, g, c) in labels.items() if s == src]
    both = [r for r in rids if 0 in votes.get(r, {}) and 1 in votes.get(r, {})]
    print("## %s: %d labelled rows, %d with both votes\n" % (src, len(rids), len(both)))
    if not both:
        continue
    rej = [r for r in both if labels[r][1] == "reject"]
    print("label rejects: %d / %d = %.1f %% (CI %.1f-%.1f)" % (len(rej), len(both), 100 * len(rej) / len(both), *wilson(len(rej), len(both))))
    unp = sum(1 for r in both for v in (0, 1) if votes[r][v][0] == "UNPARSED")
    print("unparsed votes: %d of %d" % (unp, 2 * len(both)))
    agree = sum(1 for r in both if votes[r][0][0] == votes[r][1][0])
    print("vote agreement v0 == v1: %d / %d" % (agree, len(both)))
    rules = {"keep1 (v0 PASS)": lambda r: votes[r][0][0] == "PASS",
             "keep2 (both PASS)": lambda r: votes[r][0][0] == "PASS" and votes[r][1][0] == "PASS"}
    if src == "pilot":
        rules["Flash-Next PASS"] = lambda r: fn.get(r) == "PASS"
        rules["Flash-Next PASS + keep2"] = lambda r: fn.get(r) == "PASS" and rules["keep2 (both PASS)"](r)
    print("\n| rule | kept | defects among kept | defect % (95% CI) | non-defects kept / all non-defects |")
    print("|---|---|---|---|---|")
    nondef = [r for r in both if labels[r][1] != "reject"]
    for name, f in rules.items():
        kept = [r for r in both if f(r)]
        d = [r for r in kept if labels[r][1] == "reject"]
        lo, hi = wilson(len(d), len(kept))
        print("| %s | %d | %d | %.1f (%.1f-%.1f) | %d / %d |" % (name, len(kept), len(d), 100 * len(d) / max(1, len(kept)), lo, hi,
              len([r for r in kept if labels[r][1] != "reject"]), len(nondef)))
    print("\nlabel-reject categories and whether keep2 caught them:")
    cc = collections.Counter()
    for r in rej:
        caught = not rules["keep2 (both PASS)"](r)
        cc[(labels[r][2] or "?", caught)] += 1
    for (cat, caught), n in sorted(cc.items()):
        print("  %-10s %s: %d" % (cat, "caught" if caught else "MISSED", n))
    print("\nmissed rejects (kept by keep2):")
    for r in rej:
        if rules["keep2 (both PASS)"](r):
            print("  %s (%s)" % (r, labels[r][2]))
    fp = collections.Counter(votes[r][v][1] for r in nondef for v in (0, 1) if votes[r][v][0] == "FAIL")
    print("\nFAIL categories on non-defect rows (votes): %s\n" % dict(fp))

if probe and os.path.exists(probe):
    pv = collections.defaultdict(dict)
    ct, pt, fin, sec = [], [], collections.Counter(), []
    for line in open(probe):
        r = json.loads(line)
        pv[r["rid"]][r["vote"]] = verdict(r["content"])
        u = r.get("usage") or {}
        ct.append(u.get("completion_tokens", 0)); pt.append(u.get("prompt_tokens", 0)); fin[r.get("finish_reason")] += 1
        sec.append(r.get("seconds", 0))
    both = [k for k, v in pv.items() if 0 in v and 1 in v]
    k2 = sum(1 for k in both if pv[k][0][0] == "PASS" and pv[k][1][0] == "PASS")
    print("## probe: %d requests, %d rows with both votes, keep2 %d (%.1f %%)" % (len(ct), len(both), k2, 100 * k2 / max(1, len(both))))
    print("mean prompt tokens %.0f, mean completion tokens %.0f, finish %s, mean seconds %.0f" % (
        sum(pt) / max(1, len(pt)), sum(ct) / max(1, len(ct)), dict(fin), sum(sec) / max(1, len(sec))))
    cats = collections.Counter(v[1] for k in both for v in pv[k].values() if v[0] == "FAIL")
    print("FAIL categories (votes): %s" % dict(cats))
