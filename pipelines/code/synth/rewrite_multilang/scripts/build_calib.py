#!/usr/bin/env python3
"""Build the DSV41 calibration inputs (Claude 623cf627, 2026-12-06).
usage: build_calib.py V2PROD_DIR PILOT_REVIEW_DIR OUT_DIR
  audit/review_<lang>.jsonl  20 fresh rows per language from the production final.jsonl of chunks 00-04 (seed 20261206),
                             with the seed text joined; blind (no verdicts) for the reviewers
  calib_requests.jsonl       pilot 140 rows + audit 140 rows, 2 votes each (id = <rid>#v0 / #v1)
  probe_requests.jsonl       2000 further production rows (not in the audit), 2 votes each, for the throughput / keep-rate probe
  manifest.json              counts, sources, seed"""
import json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prompt_dsv41j import build  # noqa: E402

v2, pilot_dir, out = sys.argv[1:4]
LANGS = ["cpp", "csharp", "go", "java", "js", "php", "ts"]
CHUNKS = ["00", "01", "02", "03", "04"]
rng = random.Random(20261206)
os.makedirs(os.path.join(out, "audit"), exist_ok=True)

rows = []  # (chunk, row) of production final rows
for c in CHUNKS:
    jd = [d for d in os.listdir(os.path.join(v2, "chunk_" + c)) if d.startswith("job_")]
    assert len(jd) == 1, (c, jd)
    with open(os.path.join(v2, "chunk_" + c, jd[0], "filter", "final.jsonl")) as f:
        for line in f:
            r = json.loads(line)
            rows.append((c, r))
ids = [r["id"] for _, r in rows]
assert len(ids) == len(set(ids)), "duplicate ids across chunks"
by_lang = {l: [x for x in rows if x[1]["lang"] == l] for l in LANGS}
audit = []
for l in LANGS:
    audit += rng.sample(by_lang[l], 20)
audit_ids = {r["id"] for _, r in audit}
rest = [x for x in rows if x[1]["id"] not in audit_ids]
probe = rng.sample(rest, 2000)

need = {}  # (chunk, lang) -> seed ids
for c, r in audit + probe:
    need.setdefault((c, r["lang"]), set()).add(r["seed_id"])
seeds = {}
for (c, l), want in need.items():
    with open(os.path.join(v2, "chunk_" + c, "seeds", "seeds_%s.jsonl" % l)) as f:
        for line in f:
            s = json.loads(line)
            if s["id"] in want:
                seeds[(c, s["id"])] = s["text"]
    missing = [w for w in want if (c, w) not in seeds]
    assert not missing, (c, l, missing[:3])


def full(c, r):
    return dict(id=r["id"], lang=r["lang"], chunk=c, seed=seeds[(c, r["seed_id"])], prompt=r.get("prompt") or "",
                solution=r["solution"], tests=r["tests"], mode=r.get("mode"), keep_names=(r.get("meta") or {}).get("keep_names"))


for l in LANGS:
    with open(os.path.join(out, "audit", "review_%s.jsonl" % l), "w") as f:
        for c, r in audit:
            if r["lang"] == l:
                f.write(json.dumps(full(c, r)) + "\n")

pilot = []
for l in LANGS:
    with open(os.path.join(pilot_dir, "review_%s.jsonl" % l)) as f:
        for line in f:
            r = json.loads(line)
            pilot.append(dict(id=r["id"], lang=r["lang"], seed=r["seed"], prompt=r.get("prompt") or "", solution=r["solution"],
                              tests=r["tests"]))


def write_requests(path, items, src):
    n = 0
    with open(path, "w") as f:
        for it in items:
            msg = build(it)
            for v in (0, 1):
                f.write(json.dumps(dict(id="%s#v%d" % (it["id"], v), rid=it["id"], vote=v, src=src, lang=it["lang"],
                                        messages=[{"role": "user", "content": msg}])) + "\n")
                n += 1
    return n


n1 = write_requests(os.path.join(out, "calib_requests.jsonl"), pilot, "pilot")
with open(os.path.join(out, "calib_requests.jsonl"), "a") as f:
    for c, r in audit:
        it = full(c, r)
        msg = build(it)
        for v in (0, 1):
            f.write(json.dumps(dict(id="%s#v%d" % (it["id"], v), rid=it["id"], vote=v, src="audit", lang=it["lang"],
                                    messages=[{"role": "user", "content": msg}])) + "\n")
n2 = write_requests(os.path.join(out, "probe_requests.jsonl"), [full(c, r) for c, r in probe], "probe")
chars = [len(build(full(c, r))) for c, r in probe]
json.dump(dict(production_rows=len(rows), per_lang={l: len(by_lang[l]) for l in LANGS}, audit=len(audit), pilot=len(pilot),
               calib_requests=n1 + 2 * len(audit), probe_rows=len(probe), probe_requests=n2, seed=20261206,
               probe_prompt_chars_mean=sum(chars) / len(chars), probe_prompt_chars_max=max(chars)),
          open(os.path.join(out, "manifest.json"), "w"), indent=1)
print(open(os.path.join(out, "manifest.json")).read())
