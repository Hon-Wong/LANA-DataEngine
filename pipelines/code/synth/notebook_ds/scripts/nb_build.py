#!/usr/bin/env python3
"""code_notebook_ds: library-heavy, explained Jupyter notebooks for DS-1000 / BigCodeBench (Claude 623cf627,
2026-11-28). CPU only. Input: the frozen code_notebook group (stack-v3 notebooks as scripts, outputs stripped;
CM/data_mix20261031_code8k/code_notebook, read-only). Writes only under --out.

Selection (pre-registered 2026-11-28, nb_features.keep + strict tier):
  Python (not R / Julia), imports >= 1 DS-1000 library (numpy pandas scipy sklearn matplotlib torch tensorflow),
  1,500-20,000 chars, >= 20 code lines, no line > 1,000 chars, markdown-comment share 0.20-0.60, and
  (>= 3 of the DS-1000 libraries, or any of sklearn / scipy / torch / tensorflow).
Decontamination: lc_common 13-gram rule (11-14 lanacode-data; HE/HE+, MBPP+MBPP+, MultiPL-E 8, CRUXEval, LCB v6,
  BCB v0.1.4) plus DS-1000 (1,000 problems: prompt, reference_code, prompt+reference_code) added as a 14th benchmark
  with the same normalization, boilerplate (DF_MAX) and degenerate-gram exemptions. A row with any applied hit
  (13-gram or whole short field) is dropped.
Output: --out/code_notebook_ds/part_<input index>.parquet (same columns as the input; rows shuffled per file with a
  fixed seed; zstd; 256-row row groups), --out/work/u<idx>.json per input file, then stage `finalize`:
  manifest_code_notebook_ds.tsv, sha256 list, token estimate (Nemotron-3 v3 tokenizer, 2 % sample), summary.json.
Usage: PYTHONHASHSEED=0 nb_build.py build --out DIR --procs 30 ; nb_build.py finalize --out DIR
"""
import argparse
import collections
import glob
import hashlib
import json
import os
import random
import sys
import time
from multiprocessing import get_context

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nb_features as NF  # noqa: E402

LC_DIR = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix_code_anneal_20261114/scripts"
SRC = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/data_mix20261031_code8k/code_notebook"
DS_PROMPTS = "/leonardo_scratch/large/userexternal/hwang004/claude_codebench_20261120/inputs/ds1000.jsonl"
DS_REFS = "/leonardo_scratch/large/userexternal/hwang004/claude_codebench_20261120/refs/ds1000.jsonl"
TOK = "/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer/tokenizer.json"
GROUP = "code_notebook_ds"
HEAVY = {"sklearn", "scipy", "torch", "tensorflow"}
SEED = 20261128
_G = {}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def select(f):
    ok, why = NF.keep(f)
    if not ok:
        return False, why
    if f["chars"] > 20000:
        return False, "tier_long"
    if f["md_share"] < 0.20:
        return False, "tier_few_explanation"
    if len(f["ds7"]) < 3 and not (HEAVY & set(f["ds7"])):
        return False, "tier_few_libs"
    return True, "keep"


def build_bench():
    sys.path.insert(0, LC_DIR)
    import lc_common as C  # asserts PYTHONHASHSEED=0
    assert "ds1000" not in C.BENCHES and len(C.BENCHES) < 16
    C.BENCHES.append("ds1000")
    C.BIT["ds1000"] = 1 << C.BENCHES.index("ds1000")
    orig = C.bench_rows
    prompts = {json.loads(l)["id"]: json.loads(l)["raw_prompt"] for l in open(DS_PROMPTS)}
    refs = {json.loads(l)["id"]: json.loads(l)["reference_code"] for l in open(DS_REFS)}
    assert len(prompts) == 1000 and set(prompts) == set(refs)

    def rows_plus():
        rows = orig()
        for k in sorted(prompts, key=lambda x: int(x.split(":")[1])):
            for field, text in (("prompt", prompts[k]), ("reference_code", refs[k]), ("prompt+reference_code", prompts[k] + refs[k])):
                if isinstance(text, str) and text.strip():
                    rows.append(dict(bench="ds1000", item=k, field=field, text=text, src="DS-1000 (codebench inputs/refs)"))
        return rows

    C.bench_rows = rows_plus
    B = C.Bench()
    return C, B


def unit(job):
    idx, path, out = job["idx"], job["path"], job["out"]
    js = os.path.join(out, "work", "u%05d.json" % idx)
    if os.path.exists(js):
        return json.load(open(js))
    t0 = time.time()
    pa.set_cpu_count(1)
    C, B = _G["C"], _G["B"]
    t = pq.read_table(path)
    texts = t.column("text").to_pylist()
    why = collections.Counter()
    lib = collections.Counter()
    sel = []
    for i, s in enumerate(texts):
        if not isinstance(s, str):
            why["null"] += 1
            continue
        f = NF.features(s)
        ok, w = select(f)
        why[w] += 1
        if ok:
            sel.append(i)
            lib.update(f["ds7"])
    decon = collections.Counter()
    keep = []
    for s0 in range(0, len(sel), 512):
        ids = sel[s0:s0 + 512]
        am, sm, ex = B.scan([texts[i] for i in ids])
        for j, i in enumerate(ids):
            if am[j]:
                for b in C.BENCHES:
                    if am[j] & C.BIT[b]:
                        decon[b] += 1
            else:
                keep.append(i)
    why["decon"] = len(sel) - len(keep)
    why["keep"] -= why["decon"]
    rng = np.random.RandomState(SEED + idx)
    order = [keep[k] for k in rng.permutation(len(keep))]
    dest = os.path.join(out, GROUP, "part_%05d.parquet" % idx)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    res = {"idx": idx, "src": path, "rows_in": len(texts), "rows_kept": len(order), "reasons": dict(why), "decon_by_bench": dict(decon),
           "ds7_kept_select": dict(lib), "chars_in": int(sum(len(s) for s in texts if isinstance(s, str))),
           "chars_kept": int(sum(len(texts[i]) for i in order))}
    if order:
        t2 = t.take(pa.array(order, pa.int64()))
        tmp = dest + ".tmp"
        pq.write_table(t2, tmp, compression="zstd", row_group_size=256)
        assert pq.ParquetFile(tmp).metadata.num_rows == len(order)
        os.replace(tmp, dest)
        res["dest"] = dest
        res["sha256"] = sha_file(dest)
        res["bytes"] = os.path.getsize(dest)
    res["seconds"] = round(time.time() - t0, 1)
    tmpj = js + ".tmp"
    with open(tmpj, "w") as f:
        json.dump(res, f)
    os.replace(tmpj, js)
    return res


def stage_build(a):
    assert os.environ.get("PYTHONHASHSEED") == "0"
    files = sorted(glob.glob(os.path.join(SRC, "*.parquet")))
    assert len(files) == 260, len(files)
    os.makedirs(os.path.join(a.out, "work"), exist_ok=True)
    C, B = build_bench()
    _G["C"], _G["B"] = C, B
    bs = B.summary()
    json.dump({"bench_refs_sha256": B.refs_sha256, "summary": bs, "benches": C.BENCHES, "utc": now()},
              open(os.path.join(a.out, "work", "bench.json"), "w"), indent=1)
    print(json.dumps({"event": "bench", "items": bs.get("items"), "refs_sha256": B.refs_sha256}), flush=True)
    jobs = [{"idx": i, "path": p, "out": a.out} for i, p in enumerate(files)]
    if a.limit:
        jobs = jobs[:a.limit]
    jobs.sort(key=lambda j: -os.path.getsize(j["path"]))
    t0 = time.time()
    tot = collections.Counter()
    with get_context("fork").Pool(a.procs) as pool:
        for k, r in enumerate(pool.imap_unordered(unit, jobs, chunksize=1)):
            tot["rows_in"] += r["rows_in"]; tot["rows_kept"] += r["rows_kept"]
            if k % 10 == 0 or k == len(jobs) - 1:
                print(json.dumps({"event": "build", "done": k + 1, "of": len(jobs), "s": round(time.time() - t0), **tot}), flush=True)


def stage_finalize(a):
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(TOK)
    us = [json.load(open(p)) for p in sorted(glob.glob(os.path.join(a.out, "work", "u*.json")))]
    n_expect = a.limit or 260
    assert len(us) == n_expect, (len(us), n_expect)
    reasons, decon, lib = collections.Counter(), collections.Counter(), collections.Counter()
    for u in us:
        reasons.update(u["reasons"]); decon.update(u["decon_by_bench"]); lib.update(u["ds7_kept_select"])
    files = [u for u in us if u.get("dest")]
    bad = [u["dest"] for u in files if sha_file(u["dest"]) != u["sha256"]]
    assert not bad, bad[:5]
    rng = random.Random(SEED)
    samp_chars = samp_tok = samp_docs = 0
    for u in rng.sample(files, min(40, len(files))):
        pf = pq.ParquetFile(u["dest"])
        t = pf.read_row_group(rng.randrange(pf.num_row_groups), columns=["text"]).column(0).to_pylist()
        enc = tok.encode_batch(t, add_special_tokens=False)
        samp_chars += sum(len(x) for x in t); samp_tok += sum(len(e.ids) for e in enc); samp_docs += len(t)
    chars = sum(u["chars_kept"] for u in us)
    cpt = samp_chars / max(samp_tok, 1)
    for u in files:
        os.chmod(u["dest"], 0o444)
    man = os.path.join(a.out, "manifest_%s.tsv" % GROUP)
    with open(man, "w") as f:
        for u in sorted(files, key=lambda x: x["dest"]):
            f.write("%s\t%s\n" % (GROUP, u["dest"]))
    with open(os.path.join(a.out, "sha256_%s.txt" % GROUP), "w") as f:
        for u in sorted(files, key=lambda x: x["dest"]):
            f.write("%s  %s\n" % (u["sha256"], u["dest"]))
    summ = {"group": GROUP, "files": len(files), "rows_in": sum(u["rows_in"] for u in us), "rows_kept": sum(u["rows_kept"] for u in us),
            "chars_in": sum(u["chars_in"] for u in us), "chars_kept": chars, "reasons": dict(reasons),
            "decon_by_bench_rows": dict(decon), "ds7_in_selected": dict(lib), "tok_sample_docs": samp_docs,
            "chars_per_token": round(cpt, 4), "tokens_est": int(chars / cpt), "bytes": sum(u["bytes"] for u in files),
            "manifest": man, "manifest_sha256": sha_file(man), "bench": json.load(open(os.path.join(a.out, "work", "bench.json"))),
            "script_sha256": sha_file(os.path.abspath(__file__)), "features_sha256": sha_file(os.path.join(HERE, "nb_features.py")),
            "utc": now()}
    json.dump(summ, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in summ.items() if k != "bench"}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["build", "finalize"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--procs", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0, help="tests: first N input files")
    a = ap.parse_args()
    {"build": stage_build, "finalize": stage_finalize}[a.stage](a)


if __name__ == "__main__":
    main()
