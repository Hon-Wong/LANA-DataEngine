"""New code training groups for the 8B r5 8K cutover (Claude c8k agent, 2026-10-31).

Han 2026-10-31: much more code (category mix ~37.5% code). Each group is a frozen, trainer-ready, decontaminated set to be
appended to the cutover manifest by the driver; this script writes NO manifest and changes no production file.

Groups (sets):
  cp   code_cp_stackv2_nd         rawcode/neardedup code_cp_stackv2_nd (26 shards, already exact-deduped, T1-deconned and
                                  near-deduped against all pools at lowest priority): row-contiguous reshard into >= 128 files
  v1   code_stack_v1_nd           bigcode/the-stack @153f6301 (lana/the_stack_v1_20261018): rawcode.py eligibility, exact dedup
                                  against every existing pool at lowest priority, 13-gram T1, MinHash near-dedup (neardedup.py v2
                                  signatures and verification) against the EXISTING kept near-dedup pools, then within Stack v1
  l3   code_ultra_l3_exec         UltraData-Code-L3 rows that passed their own tests (l3_filter_all.py, Claude 2026-10-10;
                                  data/UltraData-Code-L3-verified, 1897 row-group units)
       code_ultra_l3_exec_codex   the remaining 929 units of the same execution filter (Codex recovery output_v1 with the
                                  identical l3_verify.py, plus 1 bounded-recovery unit), from Codex's union manifest
                                  takeover_20261019/fastclean/original_filter_union (2826/2826 units complete)
  sw   code_swallow_v2            SwallowCode-v2 stage5-auto-format python/medium (parquet text copy, 678 files)
  opc  code_opc_anneal            OpenCoder opc-annealing-corpus (algorithmic_corpus, synthetic_code_snippet, synthetic_qa)

Rules
  eligible   text not null, no NUL, not blank, valid UTF-8; v1 additionally: programming class only (rawsplit.class_of ==
             "prog", minus .smali/.yy/.ll as in neardedup.py), not vendor (go-enry VendorMatchers = linguist vendor.yml, the
             rule behind stack-v3-train's is_vendor; Stack v1 has no vendor column), not the rawcode PATH_RE (lock / minified /
             source map / generated), 0 < UTF-8 bytes <= 100,000
  exact      L2 key (xd_common.key_bytes, 128 bits). Existing keys (lower code wins attribution): 0 raw-pool snapshot
             (Codex release raw rows, xdedup), 1 raw rows committed since that snapshot (fresh delta, this run), 2
             UltraData-Code-L2, 3 code_nemotron_v3match kept, 4 stack-v3-train eligible, 5 Common Pile stackv2 eligible.
             New documents lose to every existing key, then first occurrence wins inside the set (plan order).
             sw: inside the set only (rewrites).
  decon      13-gram T1 = code_merge decon_13gram (HumanEval, MBPP, LiveCodeBench, OJBench refs, DF_MAX 3) + decon_report
             informative() + corpus df <= 1000 within the set (the rawcode keep rule). T0 and the strict variant (no df
             exemption) are reported as well.
  near       (v1, l3) neardedup.py signatures (fastgram words, 5-gram shingles, 112 MinHash, 14 bands x 8 rows). For each band
             the candidate is the best KEPT document of the existing near-dedup run (cc/drop.npy == False; pool priority,
             then plan order) with the same band key; the document is dropped when it agrees with that candidate on >= 2 of
             the 14 band keys (the cc2 verification). Survivors are then near-deduplicated among themselves with the cc2-mis
             method (star edges to the band-group best, >= 2 bands, neardedup.greedy_mis). < 5 words: kept unsigned.
Output: zstd parquet with a `text` column (256-row row groups, rows shuffled inside each file), >= 128 files per group,
frozen read-only copies DST/<group>/<name> with receipts DST/_receipts/<group>/<name>.json, lines W8/manifests/<group>_lines.tsv
("group<TAB>path") and <group>_sha256.txt. Tokens are estimated from bytes with a per-group tokens/byte ratio measured on a
random sample with the Nemotron-3 tokenizer (the trainer tokenizes `text` online).
"""
import argparse, collections, glob, gzip, hashlib, json, os, random, re, shutil, sqlite3, sys, time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

CM = Path("/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029")
W8 = Path(os.environ.get("C8K_W", str(CM / "code8k_build")))
S8 = Path(os.environ.get("C8K_S", "/leonardo_scratch/large/userexternal/hwang004/claude_code8k_20261031"))
DST = Path(os.environ.get("C8K_DST", str(CM / "data_mix20261031_code8k")))
XK = Path("/leonardo_scratch/large/userexternal/hwang004/claude_code8k_20261031/xkeys")  # shared by tests
SC = Path("/leonardo_scratch/large/userexternal/hwang004")
for _p in ("code_xdedup/scripts", "code_merge/scripts", "rawcode/scripts"):
    sys.path.insert(0, str(CM / _p))
import xd_common as X  # noqa: E402
import rawcode as RC  # noqa: E402  (PATH_RE, uid_of, side files of the rawcode run)
import rawsplit as RS  # noqa: E402  (class_of)
import neardedup as ND  # noqa: E402  (MinHash parameters, minhash_batch, band_keys, greedy_mis)

# ---------------------------------------------------------------- sources
V1 = SC / "lana/the_stack_v1_20261018/files/data"
V1_FILES = 6824
L3_UNION = Path("/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/takeover_20261019/fastclean/original_filter_union/units.jsonl")
SWP = SC / "data/swallow_v2/parquet/code"
OPC = SC / "data/opc-annealing"
OPC_SUBSETS = ("algorithmic_corpus", "synthetic_code_snippet", "synthetic_qa")
CP_LINES = CM / "rawcode/neardedup/code_cp_stackv2_nd_lines.tsv"
CP_SHA = CM / "rawcode/neardedup/code_cp_stackv2_nd_sha256.txt"
ENRY = CM / "code8k_build" / "enry_vendor_patterns.json"
TOKJ = "/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer/tokenizer.json"
TRAINER = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/8b/source_releaseB9_longctx_claude_20261031/train_simplex_gpt.py"
LONG_MAN = CM / "mixcut_20261031/manifests_long/v45_plus_mix_long20261031.txt"
# existing key sets (exact dedup)
KX = Path("/leonardo_scratch/large/userexternal/hwang004/claude_code_xdedup_20261030")
V3KEPT = Path("/leonardo_scratch/large/userexternal/hwang004/claude_v3recover_20261030/keys_kept.npz")
RCW = CM / "rawcode"                                                         # rawcode run (units.tsv)
RCS = Path("/leonardo_scratch/large/userexternal/hwang004/claude_rawcode_20261030")   # rawcode side/ files
XCODES = ["raw_snapshot", "raw_delta_now", "l2", "v3match", "stack_v3_train", "commonpile_stackv2"]
# existing near-dedup run (read-only)
NDW0 = CM / "rawcode/neardedup"
NDS0 = Path("/leonardo_scratch/large/userexternal/hwang004/claude_rawcode_20261030/neardedup")

BYTE_CAP = 100_000
TOK_PER_BYTE = 0.2811
SEED = 20261031
NPART = 256
F_NULL, F_NUL, F_BLANK, F_VENDOR, F_PATH, F_BIG, F_T0, F_BADUTF, F_NONPROG, F_DROPEXT = 1, 2, 4, 8, 16, 32, 64, 128, 256, 512
F_INELIGIBLE = F_NULL | F_NUL | F_BLANK | F_VENDOR | F_PATH | F_BIG | F_BADUTF | F_NONPROG | F_DROPEXT
FLAG_NAMES = [(F_NONPROG, "nonprog_class"), (F_DROPEXT, "drop_ext"), (F_VENDOR, "vendor"), (F_PATH, "path_rule"),
              (F_BIG, "over_100kB"), (F_NULL, "null"), (F_BADUTF, "bad_utf8"), (F_NUL, "nul"), (F_BLANK, "blank")]
SETS = {
    "v1": dict(groups=["code_stack_v1_nd"], existing=True, near=True),
    "l3": dict(groups=["code_ultra_l3_exec", "code_ultra_l3_exec_codex"], existing=True, near=True),
    "sw": dict(groups=["code_swallow_v2"], existing=False, near=False),
    "opc": dict(groups=["code_opc_anneal"], existing=True, near=False),
}
SCHEMAS = {
    "v1": pa.schema([("text", pa.string()), ("source_uid", pa.string()), ("repo", pa.string()), ("rel_path", pa.string()),
                     ("language", pa.string())]),
    "l3": pa.schema([("text", pa.string()), ("source_uid", pa.string()), ("language", pa.string()), ("n_assert", pa.int32()),
                     ("provider", pa.string()), ("full_content_format", pa.string())]),
    "sw": pa.schema([("text", pa.string()), ("source_uid", pa.string())]),
    "opc": pa.schema([("text", pa.string()), ("source_uid", pa.string()), ("subset", pa.string()), ("language", pa.string())]),
}
T1_MODE = {"v1": "dfc", "sw": "dfc", "l3": "strict", "opc": "strict"}
ALL_GROUPS = ["code_cp_stackv2_nd"] + [g for s in SETS.values() for g in s["groups"]]


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def rank_nn():
    return int(os.environ.get("SLURM_PROCID", 0)), int(os.environ.get("SLURM_NTASKS", 1))


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 22), b""):
            h.update(blk)
    return h.hexdigest()


def atomic_npy(path, arr):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        np.save(f, arr)
    os.replace(tmp, path)


def jload(p):
    return json.loads(Path(p).read_text())


def sdir(st):
    return S8 / st


def plan_units(st):
    return jload(sdir(st) / "units.json")


def side(st, u):
    return sdir(st) / "side" / f"{u // 1000:02d}" / f"u{u:05d}.npz"


def lpt(items, nn, rank, weight):
    order = sorted(range(len(items)), key=lambda i: -weight(items[i]))
    load = [0] * nn
    mine = []
    for i in order:
        k = min(range(nn), key=lambda q: (load[q], q))
        load[k] += weight(items[i])
        if k == rank:
            mine.append(items[i])
    return mine


def pool_map(fn, jobs, procs, chunksize=1):
    """concurrent.futures pool (a dead worker fails the step instead of hanging it)."""
    import concurrent.futures as cf
    import multiprocessing as mp
    with cf.ProcessPoolExecutor(procs, mp_context=mp.get_context("fork")) as ex:
        for r in ex.map(fn, jobs, chunksize=chunksize):
            yield r


_VENDOR = None


def vendor_re():
    global _VENDOR
    if _VENDOR is None:
        _VENDOR = re.compile("|".join("(?:%s)" % p for p in jload(ENRY)["patterns"]))
    return _VENDOR


# ---------------------------------------------------------------- plan
def stage_plan(a):
    st = a.set
    units = []
    if st == "v1":
        files = sorted(glob.glob(str(V1 / "*" / "*.parquet")))
        assert len(files) == V1_FILES, len(files)
        for p in files:
            units.append(dict(path=p, size=os.stat(p).st_size, group="code_stack_v1_nd", lang_dir=Path(p).parent.name))
    elif st == "l3":
        recs = [json.loads(l) for l in L3_UNION.read_text().splitlines() if l.strip()]
        assert len(recs) == 2826 and len({r["id"] for r in recs}) == 2826
        recs.sort(key=lambda r: (r["provider"] != "claude_original", r["id"]))
        for r in recs:
            assert os.path.exists(r["passing"]), r["passing"]
            g = "code_ultra_l3_exec" if r["provider"] == "claude_original" else "code_ultra_l3_exec_codex"
            units.append(dict(path=r["passing"], size=os.stat(r["passing"]).st_size, group=g, provider=r["provider"],
                              lang=r["lang"], uid=r["id"], kept=r["kept"], source=r["source"], row_group=r["row_group"]))
    elif st == "sw":
        files = sorted(glob.glob(str(SWP / "*.parquet")))
        dones = sorted(glob.glob(str(SWP / "*.done")))
        rows = collections.Counter()
        for p in files:
            rows[Path(p).name.rsplit("_", 1)[0]] += pq.ParquetFile(p).metadata.num_rows
        for d in dones:
            b = Path(d).name[:-5]
            assert int(Path(d).read_text().split()[0]) == rows[b], (d, rows[b])
        assert len(dones) == len(rows) == 150, (len(dones), len(rows))
        for p in files:
            units.append(dict(path=p, size=os.stat(p).st_size, group="code_swallow_v2"))
    elif st == "opc":
        for sub in OPC_SUBSETS:
            fs = sorted(glob.glob(str(OPC / sub / "*.jsonl")), key=lambda p: int(Path(p).stem))
            for p in fs:
                units.append(dict(path=p, size=os.stat(p).st_size, group="code_opc_anneal", subset=sub))
    for i, u in enumerate(units):
        u["unit"] = i
    d = sdir(st)
    d.mkdir(parents=True, exist_ok=True)
    X.atomic_json(d / "units.json", units)
    X.atomic_json(d / "plan_summary.json", dict(set=st, units=len(units), bytes=sum(u["size"] for u in units),
                                                by_group=dict(collections.Counter(u["group"] for u in units)), unix=time.time()))
    print(json.dumps(dict(set=st, units=len(units))), flush=True)


# ---------------------------------------------------------------- document readers (fixed order; map, sig and build agree)
def v1_meta_rg(pf, g):
    return pf.read_row_group(g, columns=["max_stars_repo_path", "size"]).to_pydict()


def strings(col):
    """Arrow string column -> list[str|None]; rows that are not valid UTF-8 come back as bytes."""
    try:
        return col.to_pylist()
    except Exception:
        out = []
        for x in col.cast(pa.binary()).to_pylist():
            if x is None:
                out.append(None)
                continue
            try:
                out.append(x.decode("utf-8"))
            except UnicodeDecodeError:
                out.append(x)
        return out


def iter_plain(st, u, cols_meta=False):
    """l3 / sw / opc: yields lists of (text, meta) in file order."""
    p = u["path"]
    if st in ("l3", "sw"):
        pf = pq.ParquetFile(p)
        tcol = "full_content" if st == "l3" else "text"
        mcols = ["uuid", "n_assert", "full_content_format"] if (st == "l3" and cols_meta) else []
        base = Path(p).stem
        row = 0
        for g in range(pf.num_row_groups):
            t = pf.read_row_group(g, columns=[tcol] + mcols)
            texts = strings(t.column(0))
            if st == "l3":
                if cols_meta:
                    uu = t.column(1).to_pylist(); na = t.column(2).to_pylist(); ff = t.column(3).to_pylist()
                    yield [(texts[i], (uu[i], u["lang"], na[i], u["provider"], ff[i])) for i in range(len(texts))]
                else:
                    yield [(x, None) for x in texts]
            else:
                yield [(texts[i], (f"swallow_v2:{base}:{row + i}",)) for i in range(len(texts))]
            row += len(texts)
    else:  # opc jsonl
        out = []
        sub = u["subset"]
        stem = Path(p).stem
        with open(p, "rb") as f:
            for ln, line in enumerate(f):
                d = json.loads(line)
                tx = d.get("text")
                lang = d.get("program_lang") or d.get("lang") or ""
                out.append((tx, (f"opc:{sub}:{stem}:{ln}", opc_kind(d, sub), str(lang))))
                if len(out) >= 8192:
                    yield out
                    out = []
        if out:
            yield out


def opc_kind(d, dir_subset):
    """subset by content: the local copy's algorithmic_corpus/ holds the {"type": "qa"} rows and synthetic_qa/ holds the raw
    files (file_name / program_lang fields), i.e. the two directory names are swapped relative to their content"""
    t = d.get("type")
    if t == "qa":
        return "synthetic_qa"
    if t == "snippet":
        return "synthetic_code_snippet"
    if "file_name" in d or "program_lang" in d:
        return "algorithmic_corpus"
    return dir_subset


# ---------------------------------------------------------------- map
_G = {}


def _hits_scan(work, work_i, flags, hits, base):
    import decon_13gram as D
    for s0 in range(0, len(work), 512):
        res = D.scan_texts(work[s0:s0 + 512], _G["R"])
        for d, gids in res.items():
            j = work_i[s0 + d]
            flags[j] |= F_T0
            hits.append([base + j, sorted(gids)])


def _elig(s, cap):
    """returns (flags, nbytes, utf8 bytes or None)"""
    if s is None:
        return F_NULL, 0, None
    if isinstance(s, bytes):
        return F_BADUTF, len(s), None
    try:
        b = s.encode("utf-8")
    except UnicodeEncodeError:
        return F_BADUTF, len(s.encode("utf-8", "surrogatepass")), None
    f = 0
    if b"\x00" in b:
        f |= F_NUL
    if not s.strip():
        f |= F_BLANK
    if cap and len(b) > cap:
        f |= F_BIG
    return f, len(b), b


def map_unit(job):
    st, u = job
    out = side(st, u["unit"])
    js = out.with_suffix(".json")
    if js.exists():
        return jload(js)
    X.arrow_single()
    t0 = time.time()
    zero = bytes(32)
    his, los, nbs, fls, aux, rhi, rlo = [], [], [], [], [], [], []
    hits = []
    n = 0
    stats = collections.Counter()
    try:
        if st == "v1":
            VR = vendor_re()
            pf = pq.ParquetFile(u["path"])
            for g in range(pf.num_row_groups):
                md = v1_meta_rg(pf, g)
                paths, sizes = md["max_stars_repo_path"], md["size"]
                m = len(paths)
                flags = np.zeros(m, np.uint16); nb = np.array([int(x or 0) for x in sizes], np.int64)
                canon = np.zeros(m, np.uint8)
                need, maybe = [], set()
                for j in range(m):
                    rel = paths[j] or ""
                    canon[j] = X.canon_id(rel)
                    c = RS.class_of(rel, None)
                    f = 0
                    if c != "prog":
                        base = rel.rsplit("/", 1)[-1].lower()
                        if c == "other" and X.CANON[canon[j]] == "(no ext)" and base not in RS.PROSE_BASENAMES:
                            maybe.add(j)  # extension-less file: "#!" decides (needs the text)
                        else:
                            flags[j] = F_NONPROG  # first rule; the other path rules are not evaluated
                            continue
                    if ND.ext_of(rel) in ND.DROP_EXT:
                        f |= F_DROPEXT
                    if VR.search(rel.lstrip("/")):
                        f |= F_VENDOR
                    if RC.PATH_RE.search("/" + rel.lstrip("/").lower()):
                        f |= F_PATH
                    if nb[j] > BYTE_CAP:
                        f |= F_BIG
                    flags[j] = f
                    if not f:
                        need.append(j)
                digs = [zero] * m
                if need:
                    content = strings(pf.read_row_group(g, columns=["content"]).column(0))
                    work, work_i = [], []
                    for j in need:
                        s = content[j]
                        if j in maybe:
                            if RS.class_of(paths[j] or "", s if isinstance(s, str) else None) != "prog":
                                flags[j] |= F_NONPROG
                                continue
                        f, nbj, b = _elig(s, BYTE_CAP)
                        nb[j] = nbj
                        flags[j] |= f
                        if f:
                            continue
                        digs[j] = X.key_bytes(b)
                        work.append(s); work_i.append(j)
                    _hits_scan(work, work_i, flags, hits, n)
                needset = set(need)
                for j in maybe:  # extension-less files never read (another rule hit first) count as non-prog
                    if j not in needset:
                        flags[j] |= F_NONPROG
                h, l = X.digests_to_hilo(digs)
                his.append(h); los.append(l); nbs.append(nb); fls.append(flags); aux.append(canon)
                n += m
        else:
            for batch in iter_plain(st, u):
                m = len(batch)
                flags = np.zeros(m, np.uint16); nb = np.zeros(m, np.int64)
                digs = [zero] * m
                work, work_i = [], []
                for j, (s, meta) in enumerate(batch):
                    f, nbj, b = _elig(s, None)
                    flags[j] = f; nb[j] = nbj
                    if f:
                        continue
                    digs[j] = X.key_bytes(b)
                    work.append(s); work_i.append(j)
                _hits_scan(work, work_i, flags, hits, n)
                h, l = X.digests_to_hilo(digs)
                his.append(h); los.append(l); nbs.append(nb); fls.append(flags)
                if st == "opc":
                    aux.append(np.array([OPC_SUBSETS.index(meta[1]) for _, meta in batch], np.uint8))
                    for _, meta in batch:
                        stats[f"dir={u['subset']}|content={meta[1]}"] += 1
                else:
                    aux.append(np.zeros(m, np.uint8))
                n += m
            if st == "l3":  # key of the L2 seed (raw_content) of every row, to measure the overlap with UltraData-Code-L2
                pf = pq.ParquetFile(u["path"])
                rd = []
                for g in range(pf.num_row_groups):
                    for s in strings(pf.read_row_group(g, columns=["raw_content"]).column(0)):
                        rd.append(X.key_bytes(s.encode("utf-8")) if isinstance(s, str) and s.strip() else zero)
                assert len(rd) == n, (len(rd), n)
                h, l = X.digests_to_hilo(rd)
                rhi.append(h); rlo.append(l)
        cat = lambda v, dt: np.concatenate(v).astype(dt) if v else np.zeros(0, dt)
        arrs = dict(hi=cat(his, np.uint64), lo=cat(los, np.uint64), nbytes=cat(nbs, np.int64), flags=cat(fls, np.uint16),
                    aux=cat(aux, np.uint8))
        if rhi:
            arrs.update(rhi=cat(rhi, np.uint64), rlo=cat(rlo, np.uint64))
        X.atomic_savez(out, **arrs)
        if st == "l3":
            assert n == u["kept"], (u["unit"], n, u["kept"])
        res = dict(unit=u["unit"], rows=n, bytes=int(arrs["nbytes"].sum()), hits=hits, stats=dict(stats),
                   eligible=int(((arrs["flags"] & F_INELIGIBLE) == 0).sum()), seconds=round(time.time() - t0, 1))
        X.atomic_json(js, res)
        ef = sdir(st) / "errors" / f"u{u['unit']:05d}.json"
        if ef.exists():
            ef.unlink()
        return res
    except Exception as exc:
        X.atomic_json(sdir(st) / "errors" / f"u{u['unit']:05d}.json", dict(unit=u["unit"], path=u["path"], error=repr(exc)[:3000], unix=time.time()))
        return dict(unit=u["unit"], error=repr(exc)[:300])


def stage_map(a):
    import decon_13gram as D
    st = a.set
    rank, nn = rank_nn()
    units = plan_units(st)
    if a.limit:
        units = units[:a.limit]
    if a.only:
        units = [units[int(i)] for i in a.only.split(",")]
    mine = lpt(units, nn, rank, lambda u: u["size"])
    todo = [u for u in mine if not side(st, u["unit"]).with_suffix(".json").exists()]
    _G["R"] = D.build_refs()
    X.arrow_single()
    t0 = time.time(); tot = collections.Counter()
    print(json.dumps(dict(stage="map", set=st, rank=rank, nn=nn, host=os.uname().nodename, assigned=len(mine), todo=len(todo))), flush=True)
    for k, r in enumerate(pool_map(map_unit, [(st, u) for u in todo], a.procs)):
        tot["units"] += 1
        if "error" in r:
            tot["errors"] += 1
        else:
            tot["rows"] += r["rows"]; tot["bytes"] += r["bytes"]; tot["hit_docs"] += len(r["hits"]); tot["eligible"] += r["eligible"]
        if k % 20 == 0 or k == len(todo) - 1:
            el = time.time() - t0
            print(json.dumps(dict(rank=rank, done=k + 1, of=len(todo), elapsed=round(el), mb_s=round(tot["bytes"] / 1e6 / max(el, 1), 1), **tot)), flush=True)
    assert tot["errors"] == 0, tot


def unit_offsets(st, units):
    n = [jload(side(st, u["unit"]).with_suffix(".json"))["rows"] for u in units]
    return np.concatenate([[0], np.cumsum(n)]).astype(np.int64)


# ---------------------------------------------------------------- existing key index (exact dedup)
def stage_delta(a):
    """rawcode.stage_delta, written to this run's directory: L2 keys of the raw_source rows of every release part that was
    committed after the active_parts_20261030a snapshot (the raw-pool snapshot keys cover the parts before it)."""
    t0 = time.time()
    old = [l.split("\t") for l in RC.OLD_LIST.read_text().splitlines()[1:] if l.strip()]
    old_max = max(int(r[2]) for r in old); old_paths = {r[0] for r in old}
    con = sqlite3.connect(f"file:{RC.DB}?mode=ro", uri=True, timeout=300)
    con.execute("BEGIN")
    active = con.execute("SELECT path,rows,first_seq FROM active_parts").fetchall()
    comp = {r[0]: r[1] for r in con.execute("SELECT path,last_seq FROM compactions WHERE kind='data'")}
    con.close()
    new = [p for p, rows, first in active if comp.get(p, first) > old_max or p not in old_paths]
    digs = []
    for d in pool_map(RC._delta_part, new, a.procs, chunksize=4):
        digs.extend(d)
    hi, lo = X.digests_to_hilo(digs)
    X.atomic_savez(XK / "delta_keys.npz", hi=hi, lo=lo)
    X.atomic_json(XK / "delta_keys.json", dict(old_max_seq=old_max, active_now=len(active), delta_parts=len(new),
                                                         raw_keys=len(digs), seconds=round(time.time() - t0, 1), utc=now()))
    print("delta done", len(new), len(digs), flush=True)


def xkey_jobs():
    jobs = [("set", f, 0) for f in sorted(glob.glob(str(KX / "raw" / "u*.npz")))]
    jobs += [("set", str(XK / "delta_keys.npz"), 1)]
    jobs += [("set", f, 2) for f in sorted(glob.glob(str(KX / "l2" / "b*.npz")))]
    jobs += [("set", str(V3KEPT), 3)]
    rows = [l.split("\t") for l in (RCW / "units.tsv").read_text().splitlines()[1:] if l.strip()]
    assert len(rows) == 8956
    for r in rows:
        jobs.append(("side", str(RC.side(int(r[0]))), 4 if r[1] == "s3" else 5))
    return jobs


def _xk_load(job):
    kind, path, code = job
    z = np.load(path)
    h, l = z["hi"], z["lo"]
    if kind == "set":
        m = (h != 0) | (l != 0)
    else:
        m = (z["flags"] & RC.F_INELIGIBLE) == 0
    h, l = h[m], l[m]
    p = (h >> np.uint64(56)).astype(np.int64)
    o = np.argsort(p, kind="stable")
    h, l, p = h[o], l[o], p[o]
    bounds = np.searchsorted(p, np.arange(NPART + 1))
    return code, h, l, bounds


def stage_xscatter(a):
    rank, nn = rank_nn()
    out = XK / "scatter" / f"r{rank:02d}"
    if (out / "done.json").exists():
        return
    jobs = xkey_jobs()
    mine = jobs[rank::nn]
    buf = [[] for _ in range(NPART)]
    cnt = collections.Counter()
    t0 = time.time()
    for k, (code, h, l, bounds) in enumerate(pool_map(_xk_load, mine, a.procs)):
        cnt[XCODES[code]] += int(h.size)
        for p in range(NPART):
            s0, s1 = bounds[p], bounds[p + 1]
            if s1 > s0:
                buf[p].append((h[s0:s1], l[s0:s1], np.full(s1 - s0, code, np.uint8)))
        if k % 200 == 0:
            print(json.dumps(dict(rank=rank, done=k + 1, of=len(mine), s=round(time.time() - t0))), flush=True)
    out.mkdir(parents=True, exist_ok=True)
    for p in range(NPART):
        if buf[p]:
            hh = np.concatenate([x[0] for x in buf[p]]); ll = np.concatenate([x[1] for x in buf[p]]); cc = np.concatenate([x[2] for x in buf[p]])
        else:
            hh = ll = np.zeros(0, np.uint64); cc = np.zeros(0, np.uint8)
        X.atomic_savez(out / f"p{p:03d}.npz", hi=hh, lo=ll, code=cc)
        buf[p] = None
    X.atomic_json(out / "done.json", dict(rank=rank, nn=nn, jobs=len(mine), keys=dict(cnt), seconds=round(time.time() - t0, 1)))


def _xgather(p):
    out = XK / f"p{p:03d}.npz"
    if out.with_suffix(".json").exists():
        return p, jload(out.with_suffix(".json"))
    parts = sorted(glob.glob(str(XK / "scatter" / "r*" / f"p{p:03d}.npz")))
    H, L, C = [], [], []
    for f in parts:
        z = np.load(f); H.append(z["hi"]); L.append(z["lo"]); C.append(z["code"])
    H = np.concatenate(H); L = np.concatenate(L); C = np.concatenate(C)
    o = np.lexsort((C, L, H))
    H, L, C = H[o], L[o], C[o]
    first = np.ones(H.size, bool)
    first[1:] = (H[1:] != H[:-1]) | (L[1:] != L[:-1])
    X.atomic_savez(out, hi=H[first], lo=L[first], code=C[first])
    r = dict(keys=int(H.size), unique=int(first.sum()), by_code=np.bincount(C[first], minlength=len(XCODES)).tolist())
    X.atomic_json(out.with_suffix(".json"), r)
    return p, r


def stage_xgather(a):
    rank, nn = rank_nn()
    n_scatter = len(glob.glob(str(XK / "scatter" / "r*" / "done.json")))
    assert n_scatter == a.nscatter, (n_scatter, a.nscatter)
    mine = list(range(rank, NPART, nn))
    for p, r in pool_map(_xgather, mine, a.procs):
        pass


def stage_xfinal(a):
    tot = collections.Counter(); uniq = 0; byc = np.zeros(len(XCODES), np.int64)
    for p in range(NPART):
        r = jload(XK / f"p{p:03d}.json")
        assert (XK / f"p{p:03d}.npz").exists(), p
        tot["keys"] += r["keys"]; uniq += r["unique"]; byc += np.array(r["by_code"])
    sc = {}
    for f in sorted(glob.glob(str(XK / "scatter" / "r*" / "done.json"))):
        for k, v in jload(f)["keys"].items():
            sc[k] = sc.get(k, 0) + v
    X.atomic_json(XK / "READY.json", dict(input_keys=sc, unique_keys=int(uniq),
                                                   unique_by_first_source=dict(zip(XCODES, byc.tolist())),
                                                   delta=jload(XK / "delta_keys.json"), utc=now()))
    print(json.dumps(jload(XK / "READY.json")), flush=True)


# ---------------------------------------------------------------- exact dedup (distributed by key partition)
_B = {}


def _dd_load(u):
    st = _B["set"]
    z = np.load(side(st, u["unit"]))
    h, l, f = z["hi"], z["lo"], z["flags"]
    el = (f & F_INELIGIBLE) == 0
    p = (h >> np.uint64(56)).astype(np.int64)
    m = el & ((p % _B["nn"]) == _B["rank"])
    idx = np.nonzero(m)[0]
    return h[idx], l[idx], idx.astype(np.int64) + _B["off"][u["unit"]], z["nbytes"][idx]


def lookup(Hs, Ls, h, l):
    """exact (hi, lo) membership of (h, l) in the sorted arrays (Hs, Ls); returns position or -1."""
    L0 = np.searchsorted(Hs, h, "left"); R0 = np.searchsorted(Hs, h, "right")
    pos = np.full(h.size, -1, np.int64)
    span = R0 - L0
    for k in range(int(span.max()) if span.size else 0):
        m = (span > k) & (pos < 0)
        idx = L0[m] + k
        eq = Ls[idx] == l[m]
        w = np.nonzero(m)[0][eq]
        pos[w] = idx[eq]
    return pos


def stage_dedup(a):
    st = a.set
    rank, nn = rank_nn()
    out = sdir(st) / "dedup" / f"r{rank:02d}.npy"
    if out.with_suffix(".json").exists():
        return
    t0 = time.time()
    units = plan_units(st)
    off = unit_offsets(st, units)
    _B.update(set=st, rank=rank, nn=nn, off=off)
    H, L, O, NB = [], [], [], []
    for h, l, o, nb in pool_map(_dd_load, units, a.procs, chunksize=8):
        H.append(h); L.append(l); O.append(o); NB.append(nb)
    H = np.concatenate(H); L = np.concatenate(L); O = np.concatenate(O); NB = np.concatenate(NB)
    s = np.lexsort((O, L, H))
    H, L, O, NB = H[s], L[s], O[s], NB[s]
    first = np.ones(H.size, bool)
    first[1:] = (H[1:] != H[:-1]) | (L[1:] != L[:-1])
    stats = collections.Counter()
    stats["dup_within|docs"] = int((~first).sum()); stats["dup_within|bytes"] = int(NB[~first].sum())
    win = first.copy()
    if SETS[st]["existing"]:
        P = (H >> np.uint64(56)).astype(np.int64)
        code = np.full(H.size, -1, np.int64)
        for p in range(rank, NPART, nn):
            z = np.load(XK / f"p{p:03d}.npz")
            sel = np.nonzero(P == p)[0]
            if sel.size == 0:
                continue
            pos = lookup(z["hi"], z["lo"], H[sel], L[sel])
            hit = pos >= 0
            code[sel[hit]] = z["code"][pos[hit]]
        # a key that exists in an older pool takes all its copies in the set (the first copy is the duplicate of the pool)
        g = np.cumsum(first) - 1
        gcode = code[first][g]
        exist = gcode >= 0
        for c, nm in enumerate(XCODES):
            m = first & (gcode == c)
            stats[f"dup_{nm}|docs"] = int(m.sum()); stats[f"dup_{nm}|bytes"] = int(NB[m].sum())
        win = first & ~exist
        stats["dup_within_of_existing_key|docs"] = int((~first & exist).sum())
    winners = np.sort(O[win])
    atomic_npy(out, winners)
    X.atomic_json(out.with_suffix(".json"), dict(rank=rank, nn=nn, candidates=int(H.size), winners=int(winners.size),
                                                 stats=dict(stats), seconds=round(time.time() - t0, 1)))
    print(json.dumps(dict(rank=rank, candidates=int(H.size), winners=int(winners.size), seconds=round(time.time() - t0))), flush=True)


# ---------------------------------------------------------------- T1 decontamination (one process)
def stage_t1(a):
    import decon_13gram as D
    import decon_report as DR
    st = a.set
    t0 = time.time()
    units = plan_units(st)
    off = unit_offsets(st, units)
    N = int(off[-1])
    nd = len(glob.glob(str(sdir(st) / "dedup" / "r*.json")))
    assert nd == a.nnodes_dedup, (nd, a.nnodes_dedup)
    winner = np.zeros(N, bool)
    for r in range(nd):
        winner[np.load(sdir(st) / "dedup" / f"r{r:02d}.npy")] = True
    hits = []
    for u in units:
        o0 = off[u["unit"]]
        for li, gids in jload(side(st, u["unit"]).with_suffix(".json"))["hits"]:
            hits.append((o0 + li, gids))
    R = D.build_refs()
    grams = [" ".join(g) for g in R["gram_list"]]
    owners = [sorted({(o[0], o[1]) for o in ow}) for ow in R["owners"]]
    gdf = collections.Counter()
    for _, gids in hits:
        gdf.update(gids)
    info = [DR.informative(g) for g in grams]
    common = {k for k, v in gdf.items() if v > a.dfc}
    t1 = np.zeros(N, bool); strict = np.zeros(N, bool)
    bench = collections.Counter(); bench_strict = collections.Counter(); bench_t0 = collections.Counter()
    exempt_docs = collections.Counter()
    for gi, gids in hits:
        w = winner[gi]
        good = [k for k in gids if info[k] and k not in common]
        inf = [k for k in gids if info[k]]
        if w:
            for b in sorted({o[0] for k in gids for o in owners[k]}):
                bench_t0[b] += 1
        if inf:
            strict[gi] = True
            if w:
                for b in sorted({o[0] for k in inf for o in owners[k]}):
                    bench_strict[b] += 1
        if good:
            t1[gi] = True
            if w:
                for b in sorted({o[0] for k in good for o in owners[k]}):
                    bench[b] += 1
        elif inf and w:
            exempt_docs[",".join(sorted({o[0] for k in inf for o in owners[k]}))] += 1
    # exercise / QA sets (l3, opc) use the strict variant: any informative benchmark 13-gram drops the document, also when
    # the gram is common in the set (benchmark problem statements recur in exercise data); file-like code (v1, sw) uses T1
    mode = a.t1_mode or T1_MODE[st]
    drop = t1 if mode == "dfc" else strict
    (sdir(st) / "t1").mkdir(parents=True, exist_ok=True)
    for u in units:
        o0, o1 = off[u["unit"]], off[u["unit"] + 1]
        np.save(sdir(st) / "t1" / f"u{u['unit']:05d}.npy", np.nonzero(drop[o0:o1])[0].astype(np.int64))
    top_common = sorted(((gdf[k], k) for k in common if info[k]), reverse=True)[:40]
    summ = dict(set=st, mode=mode, dfc=a.dfc, docs=N, winners=int(winner.sum()), hit_docs=len(hits),
                T0_winner_docs=int(sum(1 for gi, _ in hits if winner[gi])),
                T1_winner_docs=int((t1 & winner).sum()), strict_winner_docs=int((strict & winner).sum()),
                dropped_winner_docs=int((drop & winner).sum()),
                T1_winner_by_bench=dict(bench), strict_winner_by_bench=dict(bench_strict), T0_winner_by_bench=dict(bench_t0),
                exempted_by_df_winner_docs=dict(exempt_docs), common_grams=len(common),
                top_common_informative_grams=[dict(df=d, gram=grams[k], owners=owners[k][:5]) for d, k in top_common],
                seconds=round(time.time() - t0, 1), utc=now())
    X.atomic_json(sdir(st) / "t1_summary.json", summ)
    print(json.dumps({k: v for k, v in summ.items() if k != "top_common_informative_grams"}), flush=True)


def survivors_local(st, u):
    """local indices (sorted) of exact-dedup winners minus T1 for unit u"""
    return _B["surv"][u["unit"]]


def load_survivors(st, units, off):
    N = int(off[-1])
    winner = np.zeros(N, bool)
    for f in sorted(glob.glob(str(sdir(st) / "dedup" / "r*.npy"))):
        winner[np.load(f)] = True
    res = {}
    for u in units:
        o0, o1 = off[u["unit"]], off[u["unit"] + 1]
        w = winner[o0:o1].copy()
        w[np.load(sdir(st) / "t1" / f"u{u['unit']:05d}.npy")] = False
        res[u["unit"]] = np.nonzero(w)[0].astype(np.int64)
    return res


# ---------------------------------------------------------------- texts of selected rows (sig and build)
def unit_rows(st, u, sel, with_meta):
    """yields (local_idx, text, meta) for the sorted local indices sel, in that order."""
    if sel.size == 0:
        return
    sset = sel
    if st == "v1":
        pf = pq.ParquetFile(u["path"])
        md = pf.metadata
        starts = np.concatenate([[0], np.cumsum([md.row_group(g).num_rows for g in range(md.num_row_groups)])])
        gs = np.searchsorted(starts, sset, side="right") - 1
        for g in np.unique(gs):
            cols = ["content"] + (["max_stars_repo_name", "max_stars_repo_head_hexsha", "max_stars_repo_path", "lang"] if with_meta else [])
            t = pf.read_row_group(int(g), columns=cols)
            content = strings(t.column(0))
            meta = [t.column(i).to_pylist() for i in range(1, len(cols))]
            for li in sset[gs == g]:
                r = int(li - starts[g])
                if with_meta:
                    repo, commit, rel, lang = meta[0][r], meta[1][r], meta[2][r], meta[3][r]
                    yield int(li), content[r], (RC.uid_of(repo, commit, rel), repo, rel, lang)
                else:
                    yield int(li), content[r], None
        return
    ptr = 0
    n = 0
    for batch in iter_plain(st, u, cols_meta=with_meta):
        m = len(batch)
        while ptr < sset.size and sset[ptr] < n + m:
            tx, meta = batch[sset[ptr] - n]
            yield int(sset[ptr]), tx, meta
            ptr += 1
        n += m
        if ptr >= sset.size:
            break
    assert ptr == sset.size, (u["unit"], ptr, sset.size)


# ---------------------------------------------------------------- MinHash signatures of the survivors
def sig_dir(st, u):
    return sdir(st) / "sig" / f"{u // 1000:02d}" / f"u{u:05d}"


def sig_unit(u):
    st = _B["set"]
    d = sig_dir(st, u["unit"])
    if (d / "done.json").exists():
        return jload(d / "done.json")
    X.arrow_single()
    t0 = time.time()
    sel = _B["surv"][u["unit"]]
    keyed, plain, keys_all = [], [], []
    batch, bidx = [], []

    def flush():
        if not batch:
            return
        sig, has = ND.minhash_batch(batch)
        if has.any():
            keys_all.append(ND.band_keys(sig[has]))
        for li, h in zip(bidx, has):
            (keyed if h else plain).append(li)
        batch.clear(); bidx.clear()

    nbytes = 0
    for li, tx, _ in unit_rows(st, u, sel, False):
        batch.append(tx); bidx.append(li); nbytes += len(tx)
        if len(batch) >= 512:
            flush()
    flush()
    d.mkdir(parents=True, exist_ok=True)
    K = np.concatenate(keys_all, axis=1) if keys_all else np.zeros((ND.BANDS, 0), np.uint64)
    for b in range(ND.BANDS):
        atomic_npy(d / f"k{b:02d}.npy", K[b])
    atomic_npy(d / "lidx.npy", np.asarray(keyed, np.int64))
    atomic_npy(d / "plain.npy", np.asarray(plain, np.int64))
    res = dict(unit=u["unit"], keyed=len(keyed), plain=len(plain), chars=nbytes, seconds=round(time.time() - t0, 1))
    X.atomic_json(d / "done.json", res)
    return res


def stage_sig(a):
    st = a.set
    rank, nn = rank_nn()
    units = plan_units(st)
    off = unit_offsets(st, units)
    surv = load_survivors(st, units, off)
    _B.update(set=st, surv=surv)
    mine = lpt(units, nn, rank, lambda u: int(surv[u["unit"]].size) + 1)
    todo = [u for u in mine if not (sig_dir(st, u["unit"]) / "done.json").exists()]
    t0 = time.time(); tot = collections.Counter()
    print(json.dumps(dict(stage="sig", set=st, rank=rank, nn=nn, todo=len(todo))), flush=True)
    for k, r in enumerate(pool_map(sig_unit, todo, a.procs)):
        tot["units"] += 1; tot["keyed"] += r["keyed"]; tot["chars"] += r["chars"]
        if k % 20 == 0 or k == len(todo) - 1:
            el = time.time() - t0
            print(json.dumps(dict(rank=rank, done=k + 1, of=len(todo), elapsed=round(el), mchars_s=round(tot["chars"] / 1e6 / max(el, 1), 1), **tot)), flush=True)


def set_keyed(st, units):
    nk = np.array([jload(sig_dir(st, u["unit"]) / "done.json")["keyed"] for u in units], np.int64)
    return np.concatenate([[0], np.cumsum(nk)]).astype(np.int64)


def load_set_band(st, units, koff, b):
    import concurrent.futures as cf
    Q = np.empty(int(koff[-1]), np.uint64)

    def one(args):
        u, o0, o1 = args
        if o1 > o0:
            x = np.load(sig_dir(st, u["unit"]) / f"k{b:02d}.npy")
            assert x.size == o1 - o0, (u["unit"], x.size, o1 - o0)
            Q[o0:o1] = x
        return 0
    with cf.ThreadPoolExecutor(16) as ex:
        list(ex.map(one, zip(units, koff[:-1].tolist(), koff[1:].tolist())))
    return Q


# ---------------------------------------------------------------- near-dup probe against the existing kept documents
_P = {}


def _probe_chunk(rng):
    """existing kept documents (global ids) in [c0, c1) whose band key is one of the set's keys Qu. A 2^30-entry flag
    table on the top 30 key bits prefilters (no false negatives), so the binary search runs only on the candidates."""
    c0, c1 = rng
    K, Qu, kept, FL = _P["K"], _P["Qu"], _P["kept"], _P["flag"]
    k = K[c0:c1]
    cand = np.nonzero(FL[k >> np.uint64(34)] & kept[c0:c1])[0]
    if cand.size == 0 or Qu.size == 0:
        return np.zeros(0, np.int64)
    kc = k[cand]
    pos = np.searchsorted(Qu, kc)
    pos[pos >= Qu.size] = 0
    return cand[Qu[pos] == kc].astype(np.int64) + c0


def load_existing_band(units0, off0, b):
    import concurrent.futures as cf
    K = np.empty(int(off0[-1]), np.uint64)

    def one(args):
        u, o0, o1 = args
        if o1 > o0:
            x = np.load(NDS0 / "sig" / f"{u['unit'] // 1000:02d}" / f"u{u['unit']:05d}" / f"k{b:02d}.npy")
            assert x.size == o1 - o0, (u["unit"], x.size, o1 - o0)
            K[o0:o1] = x
        return 0
    with cf.ThreadPoolExecutor(16) as ex:  # parallel reads of the 1,343 per-unit band files
        list(ex.map(one, zip(units0, off0[:-1].tolist(), off0[1:].tolist())))
    return K


def stage_probe(a):
    st = a.set
    t0 = time.time()
    P = sdir(st) / "probe"
    P.mkdir(parents=True, exist_ok=True)
    units = plan_units(st)
    koff = set_keyed(st, units)
    M = int(koff[-1])
    units0 = jload(NDW0 / "units.json")
    off0 = np.load(NDS0 / "cc" / "offsets.npy")
    assert off0.size == len(units0) + 1
    N0 = int(off0[-1])
    kept0 = ~np.load(NDS0 / "cc" / "drop.npy")
    assert kept0.size == N0
    prio_u = np.array([ND.POOLS[u["pool"]][2] for u in units0], np.int64)
    pool_u = np.array([u["pool"] for u in units0], np.int64)
    print(json.dumps(dict(stage="probe", set=st, M=M, N0=N0, kept0=int(kept0.sum()))), flush=True)
    NCH = 64
    chunks = [(int(i * N0 // NCH), int((i + 1) * N0 // NCH)) for i in range(NCH)]
    for b in range(ND.BANDS):
        rp = P / f"rep_b{b:02d}.npy"
        if rp.exists():
            continue
        tb = time.time()
        Q = load_set_band(st, units, koff, b)
        Qu = np.unique(Q)
        K = load_existing_band(units0, off0, b)
        FL = np.zeros(1 << 30, bool)
        FL[Qu >> np.uint64(34)] = True
        _P.update(K=K, Qu=Qu, kept=kept0, flag=FL)
        hit = np.concatenate(list(pool_map(_probe_chunk, chunks, a.procs))) if M else np.zeros(0, np.int64)
        _P.clear(); del FL
        hk = K[hit]
        del K
        ov = prio_u[np.searchsorted(off0, hit, side="right") - 1] * (1 << 40) + hit
        o = np.lexsort((ov, hk))
        hk, hit = hk[o], hit[o]
        f = np.ones(hk.size, bool); f[1:] = hk[1:] != hk[:-1]
        tk, tr = hk[f], hit[f]
        if tk.size and M:
            pos = np.searchsorted(tk, Q)
            pos[pos >= tk.size] = 0
            rep = np.where(tk[pos] == Q, tr[pos], -1).astype(np.int64)
        else:
            rep = np.full(M, -1, np.int64)
        atomic_npy(rp, rep)
        print(json.dumps(dict(stage="probe_band", band=b, existing_hits=int(hit.size), docs_with_candidate=int((rep >= 0).sum()),
                              s=round(time.time() - tb))), flush=True)
    vp = P / "pairs_cnt.npz"
    if not vp.exists():
        pk = []
        for b in range(ND.BANDS):
            rep = np.load(P / f"rep_b{b:02d}.npy")
            d = np.nonzero(rep >= 0)[0]
            pk.append((d.astype(np.uint64) << np.uint64(32)) | rep[d].astype(np.uint64))
        pk = np.unique(np.concatenate(pk)) if pk else np.zeros(0, np.uint64)
        D_ = (pk >> np.uint64(32)).astype(np.int64); Rr = (pk & np.uint64(0xFFFFFFFF)).astype(np.int64)
        assert N0 < (1 << 32) and M < (1 << 32)
        cnt = np.zeros(pk.size, np.uint8)
        for b in (range(ND.BANDS) if pk.size else []):
            tb = time.time()
            Q = load_set_band(st, units, koff, b)
            K = load_existing_band(units0, off0, b)
            cnt += (Q[D_] == K[Rr]).astype(np.uint8)
            del K, Q
            print(json.dumps(dict(stage="probe_verify_band", band=b, s=round(time.time() - tb))), flush=True)
        np.savez(P / "pairs_cnt.tmp.npz", d=D_, r=Rr, cnt=cnt)
        os.replace(P / "pairs_cnt.tmp.npz", vp)
    z = np.load(vp)
    D_, Rr, cnt = z["d"], z["r"], z["cnt"]
    ok = cnt >= a.min_bands
    drop = np.zeros(M, bool); drop[D_[ok]] = True
    root = np.full(M, -1, np.int64)
    o = np.lexsort((-cnt[ok].astype(np.int64), D_[ok]))
    dd, rr = D_[ok][o], Rr[ok][o]
    f = np.ones(dd.size, bool); f[1:] = dd[1:] != dd[:-1]
    root[dd[f]] = rr[f]
    atomic_npy(P / "drop.npy", drop)
    atomic_npy(P / "root.npy", root)
    rpool = pool_u[np.searchsorted(off0, root[drop], side="right") - 1] if drop.any() else np.zeros(0, np.int64)
    nb = np.zeros(M, np.int64)
    for u, o0, o1 in zip(units, koff[:-1], koff[1:]):
        if o1 > o0:
            nb[o0:o1] = np.load(side(st, u["unit"]))["nbytes"][np.load(sig_dir(st, u["unit"]) / "lidx.npy")]
    by_pool = {ND.POOLS[p][1]: dict(docs=int((rpool == p).sum()), bytes=int(nb[drop][rpool == p].sum())) for p in range(len(ND.POOLS))}
    summ = dict(set=st, keyed=M, candidate_pairs=int(cnt.size), match_hist=np.bincount(cnt, minlength=ND.BANDS + 1).tolist(),
                min_bands=a.min_bands, dropped=int(drop.sum()), dropped_bytes=int(nb[drop].sum()), dropped_by_kept_pool=by_pool,
                seconds=round(time.time() - t0, 1), utc=now())
    X.atomic_json(sdir(st) / "probe_summary.json", summ)
    print(json.dumps(summ), flush=True)


# ---------------------------------------------------------------- near-dedup within the set (cc2-mis)
def stage_ccw(a):
    st = a.set
    t0 = time.time()
    units = plan_units(st)
    koff = set_keyed(st, units)
    M = int(koff[-1])
    off = unit_offsets(st, units)
    surv = load_survivors(st, units, off)
    survk = np.zeros(M, bool)  # keyed documents that are still survivors (T1 may have been tightened after sig)
    for i, u in enumerate(units):
        li = np.load(sig_dir(st, u["unit"]) / "lidx.npy")
        survk[koff[i]:koff[i + 1]] = np.isin(li, surv[u["unit"]])
    alive = ~np.load(sdir(st) / "probe" / "drop.npy") & survk
    ids_alive = np.nonzero(alive)[0]
    E = []
    for b in range(ND.BANDS):
        Q = load_set_band(st, units, koff, b)
        k = Q[ids_alive]
        o = np.argsort(k, kind="stable")
        k = k[o]; ids = ids_alive[o]
        st_ = np.ones(k.size, bool); st_[1:] = k[1:] != k[:-1]
        g = np.cumsum(st_) - 1
        rep = ids[st_][g]           # ids ascending within a key group (stable sort) -> the first is the best
        m = ids != rep
        E.append((rep[m].astype(np.uint64) << np.uint64(32)) | ids[m].astype(np.uint64))
    E = np.unique(np.concatenate(E)) if E else np.zeros(0, np.uint64)
    U = (E >> np.uint64(32)).astype(np.int64); V = (E & np.uint64(0xFFFFFFFF)).astype(np.int64)
    del E
    match = np.zeros(U.size, np.uint8)
    for b in range(ND.BANDS):
        Q = load_set_band(st, units, koff, b)
        match += (Q[U] == Q[V]).astype(np.uint8)
        del Q
    hist = np.bincount(match, minlength=ND.BANDS + 1).tolist()
    keep = match >= a.min_bands
    U, V = U[keep], V[keep]
    drop = np.zeros(M, bool)
    root = np.full(M, -1, np.int64)
    sizes = np.zeros(0, np.int64); rounds = 0
    if U.size:
        ov = np.arange(M, dtype=np.int64)
        nodes, state, dom, rounds = ND.greedy_mis(U, V, ov)
        dsel = state == 2
        drop[nodes[dsel]] = True
        root[nodes[dsel]] = nodes[dom[dsel]]
        cl = np.bincount(dom[dsel], minlength=nodes.size)
        sizes = cl[cl > 0] + 1
    atomic_npy(sdir(st) / "ccw" / "drop.npy", drop)
    atomic_npy(sdir(st) / "ccw" / "root.npy", root)
    summ = dict(set=st, keyed=M, alive_after_probe=int(alive.sum()), candidate_edges=int(match.size), match_hist=hist,
                kept_edges=int(U.size), rounds=rounds, dropped=int(drop.sum()),
                largest_clusters=sorted(sizes.tolist())[-10:], seconds=round(time.time() - t0, 1), utc=now())
    X.atomic_json(sdir(st) / "ccw_summary.json", summ)
    print(json.dumps(summ), flush=True)


# ---------------------------------------------------------------- keep (one process) + build plan
def stage_keep(a):
    st = a.set
    t0 = time.time()
    units = plan_units(st)
    off = unit_offsets(st, units)
    N = int(off[-1])
    surv = load_survivors(st, units, off)
    near = SETS[st]["near"]
    if near:
        koff = set_keyed(st, units)
        pdrop = np.load(sdir(st) / "probe" / "drop.npy"); cdrop = np.load(sdir(st) / "ccw" / "drop.npy")
        assert cdrop.size == pdrop.size == koff[-1]
    flags = np.zeros(N, np.uint16); nb = np.zeros(N, np.int64); aux = np.zeros(N, np.uint8)
    winner = np.zeros(N, bool); t1 = np.zeros(N, bool)
    for f in sorted(glob.glob(str(sdir(st) / "dedup" / "r*.npy"))):
        winner[np.load(f)] = True
    keep = np.zeros(N, bool); nd_e = np.zeros(N, bool); nd_w = np.zeros(N, bool)
    for i, u in enumerate(units):
        o0, o1 = off[u["unit"]], off[u["unit"] + 1]
        z = np.load(side(st, u["unit"]))
        flags[o0:o1] = z["flags"]; nb[o0:o1] = z["nbytes"]; aux[o0:o1] = z["aux"]
        t1[o0 + np.load(sdir(st) / "t1" / f"u{u['unit']:05d}.npy")] = True
        s = surv[u["unit"]]
        if near:
            li = np.load(sig_dir(st, u["unit"]) / "lidx.npy")
            sk = np.isin(li, s)
            pe = pdrop[koff[i]:koff[i + 1]] & sk; ce = cdrop[koff[i]:koff[i + 1]] & sk
            nd_e[o0 + li[pe]] = True; nd_w[o0 + li[ce & ~pe]] = True
        kk = np.zeros(o1 - o0, bool); kk[s] = True
        keep[o0:o1] = kk
    keep &= ~(nd_e | nd_w)
    assert not (keep & ~winner).any() and not (keep & t1).any()
    # sequential attribution: first applicable rule
    summ = dict(set=st, units=len(units), rows=int(N), bytes=int(nb.sum()))
    rem = np.ones(N, bool)
    seq = {}
    for fl, nm in FLAG_NAMES:
        m = rem & ((flags & fl) > 0)
        if m.any() or True:
            seq[nm] = dict(docs=int(m.sum()), bytes=int(nb[m].sum()))
        rem &= ~m
    elig = rem.copy()
    seq["eligible"] = dict(docs=int(elig.sum()), bytes=int(nb[elig].sum()))
    m = elig & ~winner; seq["exact_duplicate"] = dict(docs=int(m.sum()), bytes=int(nb[m].sum()))
    m = winner & t1; seq["T1"] = dict(docs=int(m.sum()), bytes=int(nb[m].sum()))
    m = nd_e; seq["near_dup_existing"] = dict(docs=int(m.sum()), bytes=int(nb[m].sum()))
    m = nd_w; seq["near_dup_within"] = dict(docs=int(m.sum()), bytes=int(nb[m].sum()))
    seq["kept"] = dict(docs=int(keep.sum()), bytes=int(nb[keep].sum()), tokens_est_0p2811=int(nb[keep].sum() * TOK_PER_BYTE))
    assert seq["eligible"]["docs"] == sum(seq[k]["docs"] for k in ("exact_duplicate", "T1", "near_dup_existing", "near_dup_within", "kept")), seq
    summ["sequential"] = seq
    summ["flag_counts_independent"] = {nm: dict(docs=int(((flags & fl) > 0).sum()), bytes=int(nb[(flags & fl) > 0].sum())) for fl, nm in FLAG_NAMES}
    dd = collections.Counter()
    for f in sorted(glob.glob(str(sdir(st) / "dedup" / "r*.json"))):
        dd.update(jload(f)["stats"])
    summ["exact_dedup"] = dict(dd)
    summ["t1"] = {k: v for k, v in jload(sdir(st) / "t1_summary.json").items() if k != "top_common_informative_grams"}
    if near:
        summ["probe"] = jload(sdir(st) / "probe_summary.json"); summ["ccw"] = jload(sdir(st) / "ccw_summary.json")
    if st == "v1":
        lang = {}
        for c in range(len(X.CANON)):
            mm = keep & (aux == c)
            if mm.any():
                lang[X.CANON[c]] = dict(docs=int(mm.sum()), bytes=int(nb[mm].sum()))
        summ["kept_by_language"] = dict(sorted(lang.items(), key=lambda x: -x[1]["bytes"]))
    if st == "opc":
        dc = collections.Counter()
        for u in units:
            dc.update(jload(side(st, u["unit"]).with_suffix(".json")).get("stats", {}))
        summ["rows_by_directory_and_content"] = dict(dc)
        summ["kept_by_subset"] = {s: dict(docs=int((keep & (aux == i)).sum()), bytes=int(nb[keep & (aux == i)].sum())) for i, s in enumerate(OPC_SUBSETS)}
    if st == "l3":  # rows whose L2 seed (raw_content) is an UltraData-Code-L2 document (key in the l2 set)
        summ["l2_seed_overlap"] = l3_seed_overlap(units, off, keep)
    # per-group kept + build plan
    (sdir(st) / "keep").mkdir(parents=True, exist_ok=True)
    gb = collections.Counter(); ub = []
    for u in units:
        o0, o1 = off[u["unit"]], off[u["unit"] + 1]
        k = np.nonzero(keep[o0:o1])[0].astype(np.int64)
        np.save(sdir(st) / "keep" / f"u{u['unit']:05d}.npy", k)
        b = int(nb[o0:o1][k].sum())
        ub.append(b); gb[u["group"]] += b
    summ["kept_by_group"] = {g: dict(docs=int(sum(int(keep[off[u["unit"]]:off[u["unit"] + 1]].sum()) for u in units if u["group"] == g)),
                                     bytes=int(gb[g])) for g in SETS[st]["groups"]}
    tasks = []
    for g in SETS[st]["groups"]:
        gu = [u for u in units if u["group"] == g]
        target = int(min(1.5e9, gb[g] / 140))
        per_task = 3 * target
        cur, cb = [], 0
        for u in gu:
            cur.append(u["unit"]); cb += ub[u["unit"]]
            if cb >= per_task:
                tasks.append(dict(group=g, units=cur, bytes=cb, target=target)); cur, cb = [], 0
        if cur:
            tasks.append(dict(group=g, units=cur, bytes=cb, target=target))
    for i, t in enumerate(tasks):
        t["task"] = i
    exp = collections.Counter()
    for t in tasks:
        exp[t["group"]] += t["bytes"] // t["target"] + (1 if t["bytes"] % t["target"] else 0)
    summ["build_tasks"] = len(tasks); summ["expected_shards"] = dict(exp)
    for g in SETS[st]["groups"]:
        assert exp[g] >= 130, (g, exp[g])
    X.atomic_json(sdir(st) / "build_tasks.json", tasks)
    summ["seconds"] = round(time.time() - t0, 1); summ["utc"] = now()
    X.atomic_json(W8 / "summaries" / f"{st}_keep_summary.json", summ)
    print(json.dumps({k: summ[k] for k in ("rows", "sequential", "kept_by_group", "expected_shards")}), flush=True)


def l3_seed_overlap(units, off, keep):
    rh, rl, kp = [], [], []
    for u in units:
        o0, o1 = off[u["unit"]], off[u["unit"] + 1]
        z = np.load(side("l3", u["unit"]))
        rh.append(z["rhi"]); rl.append(z["rlo"]); kp.append(keep[o0:o1])
    rh = np.concatenate(rh); rl = np.concatenate(rl); kp = np.concatenate(kp)
    inl2 = np.zeros(rh.size, bool)
    P = (rh >> np.uint64(56)).astype(np.int64)
    for p in range(NPART):
        sel = np.nonzero(P == p)[0]
        if sel.size == 0:
            continue
        z = np.load(XK / f"p{p:03d}.npz")
        pos = lookup(z["hi"], z["lo"], rh[sel], rl[sel])
        ok = pos >= 0
        inl2[sel[ok]] = z["code"][pos[ok]] <= 2  # first source raw/delta/l2 (L2 keys rank behind raw: count any of them)
    nz = (rh != 0) | (rl != 0)
    seeds_kept = np.unique(rh[kp & nz] ^ (rl[kp & nz] * np.uint64(0x9E3779B97F4A7C15)))
    return dict(rows=int(rh.size), rows_seed_in_l2_or_raw=int(inl2.sum()), kept_rows=int(kp.sum()),
                kept_rows_seed_in_l2_or_raw=int((inl2 & kp).sum()), distinct_seeds_of_kept_rows=int(seeds_kept.size))


# ---------------------------------------------------------------- build (distributed)
def _write_shard(st, rows, group, name, seed):
    schema = SCHEMAS[st]
    out = sdir(st) / "shards" / group / name
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    perm = np.random.RandomState(seed).permutation(len(rows))
    nbt = 0
    lens = np.zeros(len(rows), np.int64)
    with pq.ParquetWriter(tmp, schema, compression="zstd") as w:
        for b0 in range(0, len(rows), 16384):
            idx = perm[b0:b0 + 16384]
            sel = [rows[i] for i in idx]
            cols = list(zip(*sel))
            ln = [len(x.encode("utf-8")) for x in cols[0]]
            lens[b0:b0 + len(sel)] = ln
            nbt += sum(ln)
            arrs = [pa.array(c, schema.field(k).type) for k, c in enumerate(cols)]
            w.write_table(pa.Table.from_arrays(arrs, schema=schema), row_group_size=256)
    assert pq.ParquetFile(tmp).metadata.num_rows == len(rows)
    h = sha_file(tmp)
    os.replace(tmp, out)
    atomic_npy(out.with_suffix(".lens.npy"), lens)
    return dict(path=str(out), rows=len(rows), text_bytes=nbt, bytes=out.stat().st_size, sha256=h)


def build_task(t):
    st = _B["set"]
    js = sdir(st) / "shards_done" / f"t{t['task']:05d}.json"
    if js.exists():
        return jload(js)
    X.arrow_single()
    t0 = time.time()
    units = _B["units"]
    shards, rows, rb, part, nrows = [], [], 0, 0, 0
    inputs = []
    for ui in t["units"]:
        u = units[ui]
        keep = np.load(sdir(st) / "keep" / f"u{ui:05d}.npy")
        if keep.size:
            inputs.append(u["path"])
        got = 0
        for li, tx, meta in unit_rows(st, u, keep, True):
            assert isinstance(tx, str)
            rows.append((tx,) + tuple(meta))
            rb += len(tx.encode("utf-8")); got += 1
            if rb >= t["target"]:
                shards.append(_write_shard(st, rows, t["group"], f"part_{t['task']:05d}_{part:02d}.parquet", SEED + t["task"] * 100 + part))
                part += 1; nrows += len(rows); rows, rb = [], 0
        assert got == keep.size, (ui, got, keep.size)
    if rows:
        shards.append(_write_shard(st, rows, t["group"], f"part_{t['task']:05d}_{part:02d}.parquet", SEED + t["task"] * 100 + part))
        nrows += len(rows)
    res = dict(task=t["task"], group=t["group"], rows=nrows, shards=shards, inputs=inputs, seconds=round(time.time() - t0, 1))
    X.atomic_json(js, res)
    return res


def stage_build(a):
    st = a.set
    rank, nn = rank_nn()
    units = plan_units(st)
    tasks = jload(sdir(st) / "build_tasks.json")
    _B.update(set=st, units={u["unit"]: u for u in units})
    mine = lpt(tasks, nn, rank, lambda t: t["bytes"])
    todo = [t for t in mine if not (sdir(st) / "shards_done" / f"t{t['task']:05d}.json").exists()]
    t0 = time.time(); tot = collections.Counter()
    for k, r in enumerate(pool_map(build_task, todo, a.procs)):
        tot["tasks"] += 1; tot["rows"] += r["rows"]; tot["shards"] += len(r["shards"])
        if k % 10 == 0 or k == len(todo) - 1:
            print(json.dumps(dict(rank=rank, done=k + 1, of=len(todo), elapsed=round(time.time() - t0), **tot)), flush=True)


# ---------------------------------------------------------------- cp: row-contiguous reshard
def cp_sources():
    shas = {}
    for l in CP_SHA.read_text().splitlines():
        if l.strip():
            h, p = l.split("  ", 1); shas[p] = h
    srcs = [l.split("\t")[1] for l in CP_LINES.read_text().splitlines() if l.strip()]
    assert len(srcs) == 26 and all(p in shas for p in srcs)
    return [(p, shas[p]) for p in srcs]


def _cp_one(job):
    src, h, k = job
    stem = Path(src).stem
    js = S8 / "cp" / "done" / f"{stem}.json"
    if js.exists():
        return jload(js)
    X.arrow_single()
    t0 = time.time()
    hs = sha_file(src)
    assert hs == h, (src, hs, h)
    pf = pq.ParquetFile(src)
    G = pf.num_row_groups
    md = pf.metadata
    rg_rows = [md.row_group(g).num_rows for g in range(G)]
    total = sum(rg_rows)
    cuts = [0]
    acc = 0
    for g in range(G):  # cut at row-group boundaries closest to equal row counts
        acc += rg_rows[g]
        if len(cuts) < k and acc >= total * len(cuts) / k:
            cuts.append(g + 1)
    cuts.append(G)
    cuts = sorted(set(cuts))
    src_hash = hashlib.sha256()
    out_hash = hashlib.sha256()
    pieces = []
    for i in range(len(cuts) - 1):
        g0, g1 = cuts[i], cuts[i + 1]
        t = pf.read_row_groups(list(range(g0, g1)))
        name = f"{stem}_p{i}.parquet"
        out = S8 / "cp" / "shards" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(name + ".tmp")
        pq.write_table(t, tmp, compression="zstd", row_group_size=256)
        txt = t.column("text").to_pylist()
        for x in txt:
            src_hash.update(x.encode("utf-8", "surrogatepass")); src_hash.update(b"\x00")
        t2 = pq.read_table(tmp)
        assert t2.schema.equals(t.schema) and t2.num_rows == t.num_rows
        for x in t2.column("text").to_pylist():
            out_hash.update(x.encode("utf-8", "surrogatepass")); out_hash.update(b"\x00")
        lens = np.array([len(x.encode("utf-8", "surrogatepass")) for x in txt], np.int64)
        hh = sha_file(tmp)
        os.replace(tmp, out)
        atomic_npy(out.with_suffix(".lens.npy"), lens)
        pieces.append(dict(path=str(out), rows=t.num_rows, text_bytes=int(lens.sum()), bytes=out.stat().st_size, sha256=hh,
                           src=src, src_row_groups=[g0, g1], src_rows=[int(sum(rg_rows[:g0])), int(sum(rg_rows[:g1]))]))
    assert sum(p["rows"] for p in pieces) == total
    assert src_hash.hexdigest() == out_hash.hexdigest()
    res = dict(src=src, src_sha256=h, rows=total, pieces=pieces, text_sha256=src_hash.hexdigest(), seconds=round(time.time() - t0, 1))
    X.atomic_json(js, res)
    return res


def stage_cpsplit(a):
    rank, nn = rank_nn()
    srcs = cp_sources()
    mine = [(p, h, a.pieces) for p, h in srcs][rank::nn]
    for r in pool_map(_cp_one, mine, a.procs):
        print(json.dumps(dict(src=r["src"], rows=r["rows"], pieces=len(r["pieces"]), s=r["seconds"])), flush=True)


# ---------------------------------------------------------------- final (scratch lines + summary)
def group_shards(group):
    if group == "code_cp_stackv2_nd":
        recs = [jload(S8 / "cp" / "done" / f"{Path(p).stem}.json") for p, _ in cp_sources()]
        return [dict(p, inputs=[p["src"]]) for r in recs for p in r["pieces"]]
    st = next(s for s, d in SETS.items() if group in d["groups"])
    tasks = jload(sdir(st) / "build_tasks.json")
    out = []
    for t in tasks:
        if t["group"] != group:
            continue
        r = jload(sdir(st) / "shards_done" / f"t{t['task']:05d}.json")
        for s in r["shards"]:
            out.append(dict(s, inputs=r["inputs"]))
    return out


def stage_final(a):
    out = {}
    for g in a.groups.split(","):
        sh = group_shards(g)
        assert len(sh) >= 128, (g, len(sh))
        tot = dict(shards=len(sh), rows=sum(s["rows"] for s in sh), text_bytes=sum(s["text_bytes"] for s in sh),
                   file_bytes=sum(s["bytes"] for s in sh))
        if g != "code_cp_stackv2_nd":
            st = next(s for s, d in SETS.items() if g in d["groups"])
            ks = jload(W8 / "summaries" / f"{st}_keep_summary.json")["kept_by_group"][g]
            assert tot["rows"] == ks["docs"] and tot["text_bytes"] == ks["bytes"], (g, tot, ks)
        else:
            fs = jload(NDW0 / "final_summary.json")["pools"]["code_cp_stackv2_nd"]
            assert tot["rows"] == fs["rows"] and tot["text_bytes"] == fs["text_bytes"], (tot, fs)
        (W8 / "manifests_scratch").mkdir(parents=True, exist_ok=True)
        with open(W8 / "manifests_scratch" / f"{g}_lines.tsv", "w") as f:
            for s in sh:
                f.write(f"{g}\t{s['path']}\n")
        with open(W8 / "manifests_scratch" / f"{g}_sha256.txt", "w") as f:
            for s in sh:
                f.write(f"{s['sha256']}  {s['path']}\n")
        out[g] = tot
        X.atomic_json(W8 / "summaries" / f"{g}_scratch_summary.json", dict(group=g, **tot, utc=now()))
    print(json.dumps(out), flush=True)


# ---------------------------------------------------------------- freeze (distributed copy to work)
def stage_freeze(a):
    import concurrent.futures as cf
    rank, nn = rank_nn()
    items = [(g, s) for g in a.groups.split(",") for s in group_shards(g)]
    def dst_of(g, s):
        return DST / g / Path(s["path"]).name
    todo_b = sum(s["bytes"] for g, s in items if not (DST / "_receipts" / g / (dst_of(g, s).name + ".json")).exists())
    stv = os.statvfs(str(CM))
    free = stv.f_bavail * stv.f_frsize
    if rank == 0:
        print(json.dumps(dict(groups=a.groups, files=len(items), todo_GB=round(todo_b / 1e9, 1), free_TB=round(free / 1e12, 2))), flush=True)
    assert free - todo_b > 2e12, f"work would keep only {(free - todo_b) / 1e12:.2f} TB free"
    names = [dst_of(g, s) for g, s in items]
    assert len(set(names)) == len(names)
    mine = items[rank::nn]

    def one(it):
        g, s = it
        d = dst_of(g, s)
        rec = DST / "_receipts" / g / (d.name + ".json")
        if rec.exists():
            return jload(rec)
        d.parent.mkdir(parents=True, exist_ok=True)
        tmp = d.with_name(d.name + ".tmp")
        if tmp.exists():
            tmp.chmod(0o644); tmp.unlink()
        shutil.copyfile(s["path"], tmp)
        hs = sha_file(tmp)
        if hs != s["sha256"]:
            tmp.unlink()
            raise RuntimeError(f"sha256 mismatch {s['path']}: {hs} vs {s['sha256']}")
        tmp.chmod(0o444)
        os.replace(tmp, d)
        pf = pq.ParquetFile(d)
        assert pf.metadata.num_rows == s["rows"] and "text" in pf.schema_arrow.names
        r = dict(group=g, path=str(d), src=s["path"], bytes=d.stat().st_size, rows=s["rows"], text_bytes=s["text_bytes"],
                 sha256=hs, source=s["inputs"], utc=now())
        rec.parent.mkdir(parents=True, exist_ok=True)
        tr = rec.with_name(rec.name + ".tmp")
        tr.write_text(json.dumps(r))
        os.replace(tr, rec)
        return r
    t0 = time.time(); nb = 0
    with cf.ThreadPoolExecutor(a.procs) as ex:
        for k, r in enumerate(ex.map(one, mine)):
            nb += r["bytes"]
            if k % 50 == 0 or k == len(mine) - 1:
                print(json.dumps(dict(rank=rank, done=k + 1, of=len(mine), GB=round(nb / 1e9, 1), s=round(time.time() - t0))), flush=True)


def stage_flines(a):
    """frozen lines + sha files (one process, after freeze)"""
    for g in a.groups.split(","):
        sh = group_shards(g)
        recs = []
        for s in sh:
            d = DST / g / Path(s["path"]).name
            r = jload(DST / "_receipts" / g / (d.name + ".json"))
            st_ = os.stat(d)
            assert r["bytes"] == st_.st_size and r["sha256"] == s["sha256"] and st_.st_mode & 0o222 == 0, d
            recs.append(r)
        m = W8 / "manifests"
        m.mkdir(parents=True, exist_ok=True)
        for nm, body in ((f"{g}_lines.tsv", "".join(f"{g}\t{r['path']}\n" for r in recs)),
                         (f"{g}_sha256.txt", "".join(f"{r['sha256']}  {r['path']}\n" for r in recs))):
            p = m / nm
            if p.exists():
                assert p.read_text() == body, f"{p} exists with different content"
                continue
            tmp = p.with_name(p.name + ".tmp"); tmp.write_text(body); tmp.chmod(0o444); os.replace(tmp, p)
        rl = list(recs); random.Random(0).shuffle(rl)
        (m / f"{g}_reader_check_lines.tsv").write_text("".join(f"{g}\t{r['path']}\n" for r in rl[:24]))
        X.atomic_json(W8 / "summaries" / f"{g}_frozen.json", dict(group=g, files=len(recs), rows=sum(r["rows"] for r in recs),
                                                                text_bytes=sum(r["text_bytes"] for r in recs),
                                                                file_bytes=sum(r["bytes"] for r in recs),
                                                                lines=str(m / f"{g}_lines.tsv"), sha256=str(m / f"{g}_sha256.txt"),
                                                                lines_sha256=sha_file(m / f"{g}_lines.tsv"), utc=now()))
        print(g, len(recs), flush=True)


# ---------------------------------------------------------------- tokens/byte + length histogram
def stage_lenhist(a):
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(TOKJ)
    for g in a.groups.split(","):
        sh = group_shards(g)
        lens = np.concatenate([np.load(Path(s["path"]).with_suffix(".lens.npy")) for s in sh])
        rng = random.Random(SEED)
        samp = []
        for s in rng.sample(sh, min(64, len(sh))):
            pf = pq.ParquetFile(s["path"])
            for rg in rng.sample(range(pf.num_row_groups), min(6, pf.num_row_groups)):
                tx = pf.read_row_group(rg, columns=["text"]).column(0).to_pylist()
                samp += rng.sample(tx, min(40, len(tx)))
        enc = tok.encode_batch(samp, add_special_tokens=False)
        nt = np.array([len(e.ids) for e in enc], np.int64); nbs = np.array([len(x.encode("utf-8")) for x in samp], np.int64)
        ratio = float(nt.sum() / max(nbs.sum(), 1))
        est = lens * ratio
        edges = [(0, 8192, "le8k"), (8192, 32768, "8k_32k"), (32768, 1 << 62, "gt32k")]
        hist = {nm: dict(docs=int(((est > lo) & (est <= hi)).sum()) if lo else int((est <= hi).sum()),
                         tokens_est=int(est[((est > lo) & (est <= hi))].sum()) if lo else int(est[est <= hi].sum()))
                for lo, hi, nm in edges}
        sh_hist = {nm: int(((nt > lo) & (nt <= hi)).sum()) if lo else int((nt <= hi).sum()) for lo, hi, nm in edges}
        res = dict(group=g, docs=int(lens.size), text_bytes=int(lens.sum()), sample_docs=len(samp), sample_tokens=int(nt.sum()),
                   tokens_per_byte=round(ratio, 4), tokens_est=int(lens.sum() * ratio), tokens_est_0p2811=int(lens.sum() * TOK_PER_BYTE),
                   hist_est=hist, sample_hist_exact=sh_hist, max_bytes=int(lens.max()), utc=now())
        X.atomic_json(W8 / "summaries" / f"{g}_lenhist.json", res)
        print(json.dumps(res), flush=True)


def stage_collide(a):
    """group names must not collide with the trainer's labels/groups or the long manifests' labels"""
    import ast
    tree = ast.parse(Path(TRAINER).read_text())
    m = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "NEMOTRON_DATASET_GROUP":
            m = ast.literal_eval(node.value)
    assert m
    labels = set()
    for p in glob.glob(str(CM / "mixcut_20261031" / "manifests_long*" / "*.txt")):
        labels |= {l.split("\t")[0] for l in open(p) if "\t" in l}
    bad = {g: [w for w, s in (("trainer key", set(m)), ("trainer group", set(m.values())), ("long manifest label", labels)) if g in s]
           for g in ALL_GROUPS}
    bad = {g: v for g, v in bad.items() if v}
    print(json.dumps(dict(groups=ALL_GROUPS, collisions=bad, trainer=TRAINER, manifests_checked=sorted(glob.glob(str(CM / "mixcut_20261031" / "manifests_long*" / "*.txt"))))), flush=True)
    assert not bad, bad


def stage_status(a):
    st = a.set
    d = sdir(st)
    units = plan_units(st) if (d / "units.json").exists() else []
    print(json.dumps(dict(set=st, units=len(units), mapped=sum(side(st, u["unit"]).with_suffix(".json").exists() for u in units),
                          errors=len(glob.glob(str(d / "errors" / "*.json"))), dedup=len(glob.glob(str(d / "dedup" / "r*.json"))),
                          t1=(d / "t1_summary.json").exists(),
                          sig=sum((sig_dir(st, u["unit"]) / "done.json").exists() for u in units) if SETS[st]["near"] else None,
                          probe=(d / "probe_summary.json").exists(), ccw=(d / "ccw_summary.json").exists(),
                          keep=(W8 / "summaries" / f"{st}_keep_summary.json").exists(),
                          built=len(glob.glob(str(d / "shards_done" / "*.json"))),
                          tasks=len(jload(d / "build_tasks.json")) if (d / "build_tasks.json").exists() else None)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage")
    ap.add_argument("--set", default="")
    ap.add_argument("--groups", default="")
    ap.add_argument("--procs", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="", help="map: comma-separated unit ids (tests)")
    ap.add_argument("--dfc", type=int, default=1000)
    ap.add_argument("--t1-mode", default="", choices=["", "dfc", "strict"])
    ap.add_argument("--nnodes-dedup", type=int, default=0)
    ap.add_argument("--nscatter", type=int, default=0)
    ap.add_argument("--min-bands", type=int, default=2)
    ap.add_argument("--pieces", type=int, default=5)
    a = ap.parse_args()
    (W8 / "logs").mkdir(parents=True, exist_ok=True)
    fn = globals().get("stage_" + a.stage)
    assert fn, a.stage
    fn(a)


if __name__ == "__main__":
    main()
