#!/usr/bin/env python3
"""Batch-2 document ingestion (Claude 623cf627, 2026-11-28; Han 「允许你自己下载」 + 「重视数据管线」). CPU only; inputs read-only;
writes only under --out. One source per run (SOURCES below); every input file is one unit.

Stages (resumable; one marker per unit):
  scan      per unit: adapter rows (fixed order) -> exact key (xd_common.key_bytes, pinned e0c tools = the key of every code pool),
            benchmark scan (lc_common Bench: HE/HE+, MBPP+, MultiPL-E 8, CRUXEval, LCB v6, BCB, plus DS-1000 as a 14th benchmark,
            same rules as notebook_ds/nb_build.py), byte length -> work/scan/u<idx>.npz + .json
  dedup     exact dedup over the whole source (first occurrence in unit/row order wins); pool mode against the claude_code8k xkeys
            index (2.65B keys): "drop" removes rows whose key exists in any pool, "only" keeps only those (re-weighting groups),
            "none" skips the lookup; rows with a benchmark hit are dropped -> work/keep/u<idx>.npy
  build     per unit: kept rows in a seeded shuffle -> OUT/<group>/part_<idx>.parquet (text, source_uid, language, provider, repo;
            zstd, 256-row row groups)
  finalize  sha256 re-check, chmod 444, manifest_<group>.tsv, sha256 list, token estimate (Nemotron-3 v3, 40-file sample),
            summary.json
Usage: PYTHONHASHSEED=0 doc_ingest.py STAGES --source NAME --out DIR [--procs 30]   (no -I: lc_common needs PYTHONHASHSEED)"""
import argparse, collections, glob, hashlib, json, os, random, sys, time
from multiprocessing import get_context

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

DL = "/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/dl"
E0C_SRC = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/e0c_bits_20261115"
CM = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029"
LC_DIR = CM + "/data_mix_code_anneal_20261114/scripts"
XK = "/leonardo_scratch/large/userexternal/hwang004/claude_code8k_20261031/xkeys"
DS_PROMPTS = "/leonardo_scratch/large/userexternal/hwang004/claude_codebench_20261120/inputs/ds1000.jsonl"
DS_REFS = "/leonardo_scratch/large/userexternal/hwang004/claude_codebench_20261120/refs/ds1000.jsonl"
TOK = "/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer/tokenizer.json"
SEED = 20261128
SCHEMA = pa.schema([("text", pa.string()), ("source_uid", pa.string()), ("language", pa.string()), ("provider", pa.string()),
                    ("repo", pa.string())])
_G = {}


# ------------------------------------------------------------------ sources
def jsonl_zst(path):
    with pa.input_stream(path, compression="zstd") as s:
        data = s.read()
    for line in data.split(b"\n"):
        if line.strip():
            yield json.loads(line)


def ad_dolmino_reasoning(path):
    sub = path.split("/data/")[1].split("/")[0]
    for d in jsonl_zst(path):
        t = d.get("text")
        if isinstance(t, str) and t.strip():
            yield dict(text=t, source_uid="dolmino:%s:%s" % (sub, d.get("id")), language="en_reasoning", provider="dolmino_" + sub, repo=None)


def ad_cranecode(path):
    for d in jsonl_zst(path):
        t = d.get("text"); m = d.get("metadata") or {}
        if isinstance(t, str) and t.strip():
            yield dict(text=t, source_uid="cranecode:%s:%s" % (d.get("id"), m.get("blob_id")), language="python", provider="dolmino_cranecode",
                       repo=None)


def ad_parquet_text(provider, language, maxchars=0):
    def f(path):
        pf = pq.ParquetFile(path)
        stem = os.path.basename(path)
        base = 0
        for rg in range(pf.num_row_groups):
            for j, t in enumerate(pf.read_row_group(rg, columns=["text"]).column(0).to_pylist()):
                if isinstance(t, str) and t.strip() and (not maxchars or len(t) <= maxchars):
                    yield dict(text=t, source_uid="%s:%s:%d" % (provider, stem, base + j), language=language, provider=provider, repo=None)
            base += pf.metadata.row_group(rg).num_rows
    return f


def ad_swe_cwm(path, maxchars=32768):
    pf = pq.ParquetFile(path)
    for rg in range(pf.num_row_groups):
        d = pf.read_row_group(rg, columns=["instance_id", "test_id", "affected", "text"]).to_pydict()
        for iid, tid, aff, t in zip(d["instance_id"], d["test_id"], d["affected"], d["text"]):
            if aff and isinstance(t, str) and t.strip() and len(t) <= maxchars:
                repo = iid.rsplit("-", 1)[0].replace("__", "/").lower() if iid and "__" in iid else None
                yield dict(text=t, source_uid="swe_cwm:%s:%s" % (iid, tid), language="python_trace", provider="swe_rebench_cwm", repo=repo)


def ad_udl2(path, maxbytes=65536):
    lang = path.rstrip("/").split("/")[-2]
    pf = pq.ParquetFile(path)
    for rg in range(pf.num_row_groups):
        d = pf.read_row_group(rg, columns=["uuid", "repo_name", "relative_path", "content"]).to_pydict()
        for u, rn, rp, t in zip(d["uuid"], d["repo_name"], d["relative_path"], d["content"]):
            if isinstance(t, str) and t.strip() and len(t.encode("utf-8", "surrogatepass")) <= maxbytes:
                yield dict(text=t, source_uid="udl2:%s" % u, language=lang, provider="ultradata_stack_v3_l2", repo=(rn or "").lower() or None)


UDL2 = DL + "/ultradata_l2/mirror/hf/openbmb/UltraData-Stack-v3-L2/data/UltraData-Stack-v3-L2"
SOURCES = {
    "dolmino_reasoning": dict(group="code_dolmino_reasoning", pool="none", adapter=ad_dolmino_reasoning,
                              files=lambda: sorted(glob.glob(DL + "/dolmino_code/mirror/hf/allenai/dolma3_dolmino_pool/data/code-meta-reasoning/*.jsonl.zst"))
                              + sorted(glob.glob(DL + "/dolmino_code/mirror/hf/allenai/dolma3_dolmino_pool/data/verifiable-*/*.jsonl.zst"))),
    "cranecode": dict(group="code_cranecode", pool="drop", adapter=ad_cranecode,
                      files=lambda: sorted(glob.glob(DL + "/dolmino_cranecode/mirror/hf/allenai/dolma3_dolmino_pool/data/cranecode/*.jsonl.zst"))),
    "swe_cwm": dict(group="code_swe_cwm_trace", pool="none", adapter=ad_swe_cwm,
                    files=lambda: sorted(glob.glob(DL + "/swe_cwm/mirror/hf/marin-community/swe-rebench-v2-CodeWorldModeling/data/*.parquet"))),
    "cnth5": dict(group="code_ifm_cnth_pilot", pool="none", adapter=ad_parquet_text("ifm_code_no_thinking_hard", "en_code"),
                  files=lambda: sorted(glob.glob(DL + "/ifm_cnth5/mirror/hf/IFM/Code-Reasoning/code-no-thinking-hard/*.parquet"))),
    "udl2_sel": dict(group="code_udl2_sel", pool="only", adapter=ad_udl2,
                     files=lambda: sorted(glob.glob(UDL2 + "/*/*.parquet"))),
}


# ------------------------------------------------------------------ shared
def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def ajson(p, d):
    tmp = p + ".tmp"
    json.dump(d, open(tmp, "w")); os.replace(tmp, p)


def build_bench():
    sys.path.insert(0, LC_DIR)
    import lc_common as C  # asserts PYTHONHASHSEED=0
    if "ds1000" not in C.BENCHES:
        assert len(C.BENCHES) < 16
        C.BENCHES.append("ds1000"); C.BIT["ds1000"] = 1 << C.BENCHES.index("ds1000")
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
    return C, C.Bench()


def units(src):
    fs = SOURCES[src]["files"]()
    assert fs, src
    return [dict(idx=i, path=p) for i, p in enumerate(fs)]


# ------------------------------------------------------------------ scan
def scan_unit(job):
    u, out, src = job
    js = os.path.join(out, "work", "scan", "u%05d.json" % u["idx"])
    if os.path.exists(js):
        return json.load(open(js))
    t0 = time.time()
    C, B, X = _G["C"], _G["B"], _G["X"]
    rows = list(SOURCES[src]["adapter"](u["path"]))
    texts = [r["text"] for r in rows]
    b = [t.encode("utf-8", "surrogatepass") for t in texts]
    h, l = X.digests_to_hilo([X.key_bytes(x) for x in b]) if b else (np.zeros(0, np.uint64), np.zeros(0, np.uint64))
    am = np.zeros(len(texts), np.uint16)
    for s0 in range(0, len(texts), 512):
        a1, _, _ = B.scan(texts[s0:s0 + 512])
        am[s0:s0 + 512] = a1
    np.savez(os.path.join(out, "work", "scan", "u%05d.npz" % u["idx"]), hi=h, lo=l, am=am, nbytes=np.array([len(x) for x in b], np.int64))
    dec = collections.Counter()
    for m in am[am > 0]:
        for k in C.BENCHES:
            if int(m) & C.BIT[k]:
                dec[k] += 1
    res = dict(idx=u["idx"], path=u["path"], rows=len(texts), bytes=int(sum(len(x) for x in b)), decon_rows=int((am > 0).sum()),
               decon_by_bench=dict(dec), seconds=round(time.time() - t0, 1))
    ajson(js, res)
    return res


def stage_scan(a):
    os.makedirs(os.path.join(a.out, "work", "scan"), exist_ok=True)
    us = units(a.source)
    C, B = build_bench()
    sys.path.insert(0, E0C_SRC)
    import e0c_select_real8 as S
    mods, prov = S.load_tools(["xd_common"], CM)
    _G.update(C=C, B=B, X=mods["xd_common"])
    json.dump(dict(bench=B.summary(), refs_sha256=B.refs_sha256, benches=C.BENCHES, tools=str(prov)[:2000], units=len(us), utc=now()),
              open(os.path.join(a.out, "work", "bench.json"), "w"), indent=1)
    us.sort(key=lambda u: -os.path.getsize(u["path"]))
    t0 = time.time(); tot = collections.Counter()
    with get_context("fork").Pool(a.procs) as pool:
        for k, r in enumerate(pool.imap_unordered(scan_unit, [(u, a.out, a.source) for u in us], chunksize=1)):
            tot["rows"] += r["rows"]; tot["decon"] += r["decon_rows"]
            if k % 20 == 0 or k == len(us) - 1:
                print(json.dumps(dict(stage="scan", done=k + 1, of=len(us), s=round(time.time() - t0), **tot)), flush=True)


# ------------------------------------------------------------------ dedup
def lookup(Hs, Ls, h, l):
    L0 = np.searchsorted(Hs, h, "left"); R0 = np.searchsorted(Hs, h, "right")
    pos = np.full(h.size, -1, np.int64); span = R0 - L0
    for k in range(int(span.max()) if span.size else 0):
        m = (span > k) & (pos < 0); idx = L0[m] + k; eq = Ls[idx] == l[m]
        w = np.nonzero(m)[0][eq]; pos[w] = idx[eq]
    return pos


def xk_part(p):
    sel = _G["sel"][p]
    if sel.size == 0:
        return p, sel, np.zeros(0, bool)
    z = np.load(os.path.join(XK, "p%03d.npz" % p))
    return p, sel, lookup(z["hi"], z["lo"], _G["H"][sel], _G["L"][sel]) >= 0


def stage_dedup(a):
    us = units(a.source); mode = SOURCES[a.source]["pool"]
    H, L, AM, NB, OFF = [], [], [], [], [0]
    for u in us:
        z = np.load(os.path.join(a.out, "work", "scan", "u%05d.npz" % u["idx"]))
        H.append(z["hi"]); L.append(z["lo"]); AM.append(z["am"]); NB.append(z["nbytes"]); OFF.append(OFF[-1] + z["hi"].size)
    H, L, AM, NB = map(np.concatenate, (H, L, AM, NB))
    n = H.size
    o = np.lexsort((np.arange(n), L, H))
    first_s = np.ones(n, bool); first_s[1:] = (H[o][1:] != H[o][:-1]) | (L[o][1:] != L[o][:-1])
    first = np.zeros(n, bool); first[o[first_s]] = True
    inpool = np.zeros(n, bool)
    if mode != "none":
        uk = o[first_s]
        P = (H[uk] >> np.uint64(56)).astype(np.int64)
        _G["H"], _G["L"] = H[uk], L[uk]; _G["sel"] = {p: np.nonzero(P == p)[0] for p in range(256)}
        uhit = np.zeros(uk.size, bool)
        with get_context("fork").Pool(min(a.procs, 16)) as pool:
            for p, sel, hit in pool.imap_unordered(xk_part, range(256)):
                uhit[sel] = hit
        grp = np.cumsum(first_s) - 1
        inpool[o] = uhit[grp]
    keep = first & (AM == 0)
    if mode == "drop":
        keep &= ~inpool
    elif mode == "only":
        keep &= inpool
    os.makedirs(os.path.join(a.out, "work", "keep"), exist_ok=True)
    for i, u in enumerate(us):
        np.save(os.path.join(a.out, "work", "keep", "u%05d.npy" % u["idx"]), keep[OFF[i]:OFF[i + 1]])
    summ = dict(source=a.source, pool_mode=mode, rows=int(n), bytes=int(NB.sum()), dup_within=int((~first).sum()), decon=int((first & (AM > 0)).sum()),
                in_pool_first=int((first & inpool).sum()), kept=int(keep.sum()), kept_bytes=int(NB[keep].sum()), utc=now())
    json.dump(summ, open(os.path.join(a.out, "work", "dedup.json"), "w"), indent=1)
    print(json.dumps(summ), flush=True)


# ------------------------------------------------------------------ build
def build_unit(job):
    u, out, src = job
    js = os.path.join(out, "work", "built", "u%05d.json" % u["idx"])
    if os.path.exists(js):
        return json.load(open(js))
    keep = np.load(os.path.join(out, "work", "keep", "u%05d.npy" % u["idx"]))
    rows = list(SOURCES[src]["adapter"](u["path"]))
    assert len(rows) == keep.size, (u["path"], len(rows), keep.size)
    sel = [rows[i] for i in np.nonzero(keep)[0]]
    rng = np.random.RandomState(SEED + u["idx"])
    sel = [sel[k] for k in rng.permutation(len(sel))]
    res = dict(idx=u["idx"], rows=len(sel), text_bytes=int(sum(len(r["text"].encode("utf-8", "surrogatepass")) for r in sel)))
    if sel:
        grp = SOURCES[src]["group"]
        dest = os.path.join(out, grp, "part_%05d.parquet" % u["idx"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        t = pa.Table.from_pylist([{k: r[k] for k in SCHEMA.names} for r in sel], schema=SCHEMA)
        tmp = dest + ".tmp"
        pq.write_table(t, tmp, compression="zstd", row_group_size=256)
        assert pq.ParquetFile(tmp).metadata.num_rows == len(sel)
        os.replace(tmp, dest)
        res.update(dest=dest, sha256=sha_file(dest), bytes=os.path.getsize(dest))
    ajson(js, res)
    return res


def stage_build(a):
    os.makedirs(os.path.join(a.out, "work", "built"), exist_ok=True)
    us = units(a.source)
    us.sort(key=lambda u: -os.path.getsize(u["path"]))
    t0 = time.time(); tot = collections.Counter()
    with get_context("fork").Pool(a.procs) as pool:
        for k, r in enumerate(pool.imap_unordered(build_unit, [(u, a.out, a.source) for u in us], chunksize=1)):
            tot["rows"] += r["rows"]
            if k % 20 == 0 or k == len(us) - 1:
                print(json.dumps(dict(stage="build", done=k + 1, of=len(us), s=round(time.time() - t0), **tot)), flush=True)


# ------------------------------------------------------------------ finalize
def stage_finalize(a):
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(TOK)
    grp = SOURCES[a.source]["group"]
    us = [json.load(open(p)) for p in sorted(glob.glob(os.path.join(a.out, "work", "built", "u*.json")))]
    assert len(us) == len(units(a.source))
    files = [u for u in us if u.get("dest")]
    bad = [u["dest"] for u in files if sha_file(u["dest"]) != u["sha256"]]
    assert not bad, bad[:5]
    rng = random.Random(SEED)
    sc = st = sd = 0
    for u in rng.sample(files, min(40, len(files))):
        pf = pq.ParquetFile(u["dest"])
        t = pf.read_row_group(rng.randrange(pf.num_row_groups), columns=["text"]).column(0).to_pylist()
        enc = tok.encode_batch(t, add_special_tokens=False)
        sc += sum(len(x) for x in t); st += sum(len(e.ids) for e in enc); sd += len(t)
    chars = 0
    for u in files:
        os.chmod(u["dest"], 0o444)
        chars += sum(len(x) for x in pq.read_table(u["dest"], columns=["text"]).column(0).to_pylist())
    cpt = sc / max(st, 1)
    man = os.path.join(a.out, "manifest_%s.tsv" % grp)
    with open(man, "w") as f:
        for u in sorted(files, key=lambda x: x["dest"]):
            f.write("%s\t%s\n" % (grp, u["dest"]))
    with open(os.path.join(a.out, "sha256_%s.txt" % grp), "w") as f:
        for u in sorted(files, key=lambda x: x["dest"]):
            f.write("%s  %s\n" % (u["sha256"], u["dest"]))
    summ = dict(source=a.source, group=grp, files=len(files), rows=sum(u["rows"] for u in us), chars=chars, chars_per_token=round(cpt, 4),
                tokens_est=int(chars / cpt), tok_sample_docs=sd, bytes=sum(u["bytes"] for u in files), manifest=man, manifest_sha256=sha_file(man),
                dedup=json.load(open(os.path.join(a.out, "work", "dedup.json"))),
                scan_decon_by_bench=dict(sum((collections.Counter(json.load(open(p))["decon_by_bench"]) for p in glob.glob(os.path.join(a.out, "work", "scan", "u*.json"))), collections.Counter())),
                script_sha256=sha_file(os.path.abspath(__file__)), utc=now())
    json.dump(summ, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in summ.items() if k != "dedup"}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stages"); ap.add_argument("--source", required=True, choices=sorted(SOURCES))
    ap.add_argument("--out", required=True); ap.add_argument("--procs", type=int, default=30)
    a = ap.parse_args()
    assert os.environ.get("PYTHONHASHSEED") == "0"
    for st in a.stages.split(","):
        t0 = time.time()
        print(json.dumps(dict(event="stage_start", stage=st, utc=now())), flush=True)
        globals()["stage_" + st](a)
        print(json.dumps(dict(event="stage_end", stage=st, s=round(time.time() - t0, 1), utc=now())), flush=True)


if __name__ == "__main__":
    main()
