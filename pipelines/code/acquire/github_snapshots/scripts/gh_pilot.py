"""Fresh GitHub code pilot (repos created or pushed after 2023-09), ~1,000 repos (Claude codedl8k, 2026-11-02).

Han 2026-11-02: "code数据缺的要记得拉". Public code datasets stop near the Stack v2 cutoff (~2023-09).
Stages (login05 for network stages, fleet CPU steps for the rest):
  discover  GitHub search API (authenticated: token only from env GITHUB_TOKEN, removed from os.environ at start, never
            logged), strata = created month (2023-09..2026-10) x star bin, plus a pushed-after stratum of older repos;
            records total_count per stratum (for the extrapolation) and up to 100 items each. Search limit 30 req/min:
            one request every 2.5 s; core API is not used.
  select    stratified sample (proportional to total_count), non-fork, non-archived, size <= 1 GB
  fetch     https://codeload.github.com/<repo>/tar.gz/HEAD (default branch, no .git, no API quota, no token),
            4 concurrent curls, >= 0.5 s between starts, sizes and timings recorded
  process   tarball -> files: rawcode rules (UTF-8, no NUL, not blank, 0 < bytes <= 100,000, PATH_RE lock/minified/map/
            generated, plus a vendor-directory rule standing in for Stack's is_vendor), L2 key, MinHash band keys
            (rawcode/neardedup.py parameters: 5-gram, 112 perms, 14x8 bands)
  dedup     exact L2 key vs codedl8k union index (raw pool, delta, L2, v3match, stack-v3-train, cp_stackv2) + P1/P7/P2 kept
            keys; within-pilot exact; near-dup estimate = >= 2 of 14 band keys present in the frozen pools' band-key
            stores (rawcode neardedup/sig and rawcode8k sig, read-only) or earlier in the pilot; 13-gram T1 on survivors
  report    per-repo bytes/tokens, survival, throughput, extrapolation by stratum
"""
import argparse, collections, glob, gzip, hashlib, io, json, os, random, re, subprocess, sys, tarfile, time, urllib.parse, urllib.request
from pathlib import Path

import numpy as np

CM = Path("/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029")
W = CM / "codedl8k"
S = Path("/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/gh_pilot")
SC = Path("/leonardo_scratch/large/userexternal/hwang004")
sys.path.insert(0, str(CM / "code_xdedup/scripts"))
sys.path.insert(0, str(CM / "code_merge/scripts"))
sys.path.insert(0, str(CM / "rawcode/scripts"))
sys.path.insert(0, str(W / "scripts"))
TOK_PER_BYTE = 0.2811
BYTE_CAP = 100_000
STAR_BINS = [(10, 49), (50, 199), (200, 999), (1000, None)]
PATH_RE = re.compile(  # verbatim rawcode.py
    r"(?P<lock>/(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|composer\.lock|gemfile\.lock|cargo\.lock|poetry\.lock"
    r"|pipfile\.lock|go\.sum|podfile\.lock|packages\.lock\.json|mix\.lock|pubspec\.lock|flake\.lock|bun\.lockb)$)"
    r"|(?P<minname>[.-]min\.(?:js|css|mjs)$|\.bundle\.js$|\.chunk\.(?:js|css)$|\.prod\.js$)"
    r"|(?P<map>\.(?:js|css)\.map$|\.map$)"
    r"|(?P<gen>_pb2(?:_grpc)?\.py$|\.pb\.(?:go|cc|h)$|\.pb\.gw\.go$|\.g\.dart$|\.freezed\.dart$|\.designer\.cs$"
    r"|\.g\.(?:cs|i\.cs)$|\.generated\.\w+$|_generated\.\w+$|\.gen\.\w+$|/generated/|/gen-src/|/autogen/)")
VENDOR_RE = re.compile(  # main go-enry vendor.yml directory patterns (Stack's is_vendor is not available for fresh repos)
    r"(^|/)(node_modules|bower_components|jspm_packages|vendor|vendors|third[_-]?party|3rdparty|external|externals|extern"
    r"|deps|Pods|Carthage|\.venv|venv|virtualenv|site-packages|dist-packages|__pycache__|\.tox|\.mypy_cache|\.gradle"
    r"|\.idea|\.vs|\.next|\.nuxt|\.svelte-kit|\.angular|\.yarn|\.pnpm-store|\.cache|dist|build|out|target|bin|obj"
    r"|coverage|htmlcov|\.terraform|Godeps|packages)/", re.I)
BIN_EXT = set("png jpg jpeg gif bmp ico icns webp tif tiff psd svgz pdf zip gz tgz bz2 xz 7z rar jar war ear class dll exe so dylib"
              " a o obj lib pyc pyo whl egg mp3 mp4 wav ogg flac avi mov mkv webm ttf otf woff woff2 eot db sqlite sqlite3 bin dat"
              " pkl pt pth onnx h5 npy npz parquet arrow feather safetensors ckpt tflite pb mlmodel wasm".split())


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def wjson(p, obj):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name("." + p.name + ".tmp"); t.write_text(json.dumps(obj, default=str)); os.replace(t, p)


# ================================================================ discover (login05; token in env only)
def months():
    import calendar
    out = []
    y, m = 2023, 9
    while (y, m) <= (2026, 10):
        out.append((f"{y:04d}-{m:02d}-01", f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def gh_search(q, tok, page=1):
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(dict(q=q, per_page=100, page=page))
    hdr = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "codedl8k-pilot"}
    if tok:
        hdr["Authorization"] = "Bearer " + tok
    req = urllib.request.Request(url, headers=hdr)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                rem = r.headers.get("X-RateLimit-Remaining"); reset = r.headers.get("X-RateLimit-Reset")
                return json.loads(r.read()), int(rem or 0), int(reset or 0)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise RuntimeError("401 bad credentials")
            if e.code in (403, 429):
                ra = int(e.headers.get("Retry-After") or 0)
                reset = int(e.headers.get("X-RateLimit-Reset") or 0)
                time.sleep(max(ra, reset - time.time() + 2, 30))
                continue
            if e.code == 422:
                return dict(total_count=0, items=[], error="422"), 1, 0
            time.sleep(10 * (attempt + 1))
        except Exception:
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("search failed: " + q)


def stage_discover(a):
    tok = os.environ.pop("GITHUB_TOKEN", None)  # 2026-11-02: the ghp_ token in the credential file is rejected (401 Bad
    gap = 2.5 if tok else 7.0                   # credentials) -> pilot runs unauthenticated (search: 10 req/min per IP)
    out = S / "discover"
    out.mkdir(parents=True, exist_ok=True)
    strata = []
    for lo, hi in STAR_BINS:
        st = f"stars:{lo}..{hi}" if hi else f"stars:>={lo}"
        for m0, m1 in months():
            strata.append(dict(kind="created", window=[m0, m1], stars=[lo, hi], q=f"created:{m0}..{m1} {st} fork:false archived:false is:public"))
        strata.append(dict(kind="pushed_old", window=["2008-01-01", "2023-08-31"], stars=[lo, hi],
                           q=f"created:2008-01-01..2023-08-31 pushed:>=2025-05-01 {st} fork:false archived:false is:public"))
    done = {json.loads(l)["q"] for l in open(out / "strata.jsonl")} if (out / "strata.jsonl").exists() else set()
    fs = open(out / "strata.jsonl", "a"); fi = open(out / "items.jsonl", "a")
    t_last = 0
    for k, s in enumerate(strata):
        if s["q"] in done:
            continue
        time.sleep(max(0, gap - (time.time() - t_last)))
        t_last = time.time()
        d, rem, reset = gh_search(s["q"], tok)
        items = d.get("items", [])
        fs.write(json.dumps(dict(**s, total_count=d.get("total_count", 0), incomplete=d.get("incomplete_results"), n_items=len(items),
                                 rate_remaining=rem, t=now())) + "\n"); fs.flush()
        for it in items:
            fi.write(json.dumps(dict(q=s["q"], full_name=it["full_name"], default_branch=it.get("default_branch"), size_kb=it.get("size"),
                                     stars=it.get("stargazers_count"), language=it.get("language"), fork=it.get("fork"),
                                     archived=it.get("archived"), license=(it.get("license") or {}).get("spdx_id"),
                                     created_at=it.get("created_at"), pushed_at=it.get("pushed_at"))) + "\n")
        fi.flush()
        if rem <= 1 and reset:
            time.sleep(max(0, reset - time.time() + 2))
        if k % 20 == 0:
            print(json.dumps(dict(stage="discover", done=k + 1, of=len(strata), rate_remaining=rem)), flush=True)
    del tok
    print("discover done", flush=True)


# ================================================================ select
def stage_select(a):
    strata = [json.loads(l) for l in open(S / "discover" / "strata.jsonl")]
    items = collections.defaultdict(list)
    seen = set()
    for l in open(S / "discover" / "items.jsonl"):
        it = json.loads(l)
        if it["fork"] or it["archived"] or (it["size_kb"] or 0) > 1_000_000 or it["full_name"] in seen:
            continue
        seen.add(it["full_name"]); items[it["q"]].append(it)
    rng = random.Random(20261102)
    plan = []
    for kind, n_total in (("created", a.n_created), ("pushed_old", a.n_pushed)):
        ss = [s for s in strata if s["kind"] == kind and items[s["q"]]]
        tot = sum(s["total_count"] for s in ss)
        alloc = {s["q"]: max(1, round(n_total * s["total_count"] / tot)) for s in ss}
        for s in ss:
            pool = items[s["q"]]
            take = rng.sample(pool, min(alloc[s["q"]], len(pool)))
            for it in take:
                plan.append(dict(**it, kind=kind, stratum_total=s["total_count"], stratum_sampled_from=len(pool)))
    wjson(S / "select.json", dict(n=len(plan), repos=plan, made=now()))
    print(json.dumps(dict(selected=len(plan), created=sum(p["kind"] == "created" for p in plan),
                          pushed_old=sum(p["kind"] == "pushed_old" for p in plan))), flush=True)


# ================================================================ fetch (login05; no token)
def tar_path(full):
    return S / "tar" / (full.replace("/", "__") + ".tar.gz")


def stage_fetch(a):
    plan = json.loads((S / "select.json").read_text())["repos"]
    (S / "tar").mkdir(parents=True, exist_ok=True)
    log = open(S / "fetch_log.jsonl", "a")
    done = {json.loads(l)["repo"] for l in open(S / "fetch_log.jsonl")} if (S / "fetch_log.jsonl").exists() else set()
    todo = [p for p in plan if p["full_name"] not in done]
    running = {}
    t0 = time.time(); last = 0
    i = 0
    while i < len(todo) or running:
        while i < len(todo) and len(running) < a.conc and time.time() - last >= 0.5:
            p = todo[i]; i += 1; last = time.time()
            out = tar_path(p["full_name"])
            cmd = ["curl", "-sS", "-L", "--fail", "--retry", "3", "--retry-delay", "10", "--connect-timeout", "20", "--max-time", "1800",
                   "--max-filesize", str(2 << 30), "-A", "codedl8k-pilot", "-o", str(out) + ".part",
                   "https://codeload.github.com/" + urllib.parse.quote(p["full_name"], safe="/") + "/tar.gz/HEAD"]
            running[p["full_name"]] = (subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE), time.time(), out)
        for full in list(running):
            pr, ts, out = running[full]
            rc = pr.poll()
            if rc is None:
                continue
            del running[full]
            part = Path(str(out) + ".part")
            nb = part.stat().st_size if part.exists() else 0
            if rc == 0:
                part.replace(out)
            elif part.exists():
                part.unlink()
            log.write(json.dumps(dict(repo=full, rc=rc, bytes=nb, sec=round(time.time() - ts, 2), t=now(),
                                      err=(pr.stderr.read().decode(errors="replace")[-200:] if rc else ""))) + "\n"); log.flush()
        time.sleep(0.1)
    print(json.dumps(dict(stage="fetch", n=len(todo), seconds=round(time.time() - t0))), flush=True)


# ================================================================ process (fleet)
def process_repo(full):
    import xd_common as X
    import neardedup as ND
    js = S / "proc" / (full.replace("/", "__") + ".json")
    if js.exists():
        return json.loads(js.read_text())
    tp = tar_path(full)
    cnt = collections.Counter()
    texts, rels, langs, digs = [], [], [], []
    try:
        with tarfile.open(tp, "r:gz") as tf:
            for m in tf:
                if not m.isfile():
                    continue
                rel = m.name.split("/", 1)[1] if "/" in m.name else m.name
                cnt["files"] += 1; cnt["bytes_all"] += m.size
                low = "/" + rel.lower()
                ext = rel.rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
                if VENDOR_RE.search("/" + rel):
                    cnt["vendor"] += 1; cnt["vendor_bytes"] += m.size; continue
                if PATH_RE.search(low):
                    cnt["path_rule"] += 1; cnt["path_rule_bytes"] += m.size; continue
                if ext in BIN_EXT:
                    cnt["binary_ext"] += 1; cnt["binary_ext_bytes"] += m.size; continue
                if m.size == 0:
                    cnt["empty"] += 1; continue
                if m.size > BYTE_CAP:
                    cnt["over_100kB"] += 1; cnt["over_100kB_bytes"] += m.size; continue
                b = tf.extractfile(m).read()
                if b"\x00" in b:
                    cnt["nul"] += 1; cnt["nul_bytes"] += len(b); continue
                try:
                    s = b.decode("utf-8")
                except UnicodeDecodeError:
                    cnt["bad_utf8"] += 1; cnt["bad_utf8_bytes"] += len(b); continue
                if not s.strip():
                    cnt["blank"] += 1; continue
                texts.append(s); rels.append(rel); langs.append(X.CANON[X.canon_id(rel)]); digs.append(X.key_bytes(b))
                cnt["eligible"] += 1; cnt["eligible_bytes"] += len(b)
    except Exception as e:
        r = dict(repo=full, error=repr(e)[:300])
        wjson(js, r)
        return r
    h, l = X.digests_to_hilo(digs)
    K = np.zeros((ND.BANDS, 0), np.uint64); has = np.zeros(0, bool)
    if texts:
        Ks, Hs = [], []
        for s0 in range(0, len(texts), 512):
            sig, hh = ND.minhash_batch(texts[s0:s0 + 512])
            kk = np.zeros((ND.BANDS, len(hh)), np.uint64)
            if hh.any():
                kk[:, hh] = ND.band_keys(sig[hh])
            Ks.append(kk); Hs.append(hh)
        K = np.concatenate(Ks, axis=1); has = np.concatenate(Hs)
    nbv = np.array([len(t.encode("utf-8")) for t in texts], np.int64)
    out = S / "proc" / (full.replace("/", "__") + ".npz")
    X.atomic_savez(out, hi=h, lo=l, nbytes=nbv, bands=K, has_sig=has)
    import pyarrow as pa, pyarrow.parquet as pq
    pq.write_table(pa.table(dict(text=texts, repo=[full] * len(texts), rel_path=rels, language=langs)),
                   S / "proc" / (full.replace("/", "__") + ".parquet"), compression="zstd")
    r = dict(repo=full, tar_bytes=tp.stat().st_size, counts=dict(cnt))
    wjson(js, r)
    return r


def stage_process(a):
    import multiprocessing as mp
    plan = json.loads((S / "select.json").read_text())["repos"]
    todo = [p["full_name"] for p in plan if tar_path(p["full_name"]).exists()]
    sh, ns = int(os.environ.get("SHARD", 0)), int(os.environ.get("NSHARD", 1))
    todo = todo[sh::ns]
    t0 = time.time()
    with mp.get_context("fork").Pool(a.procs, maxtasksperchild=20) as pool:
        for k, r in enumerate(pool.imap_unordered(process_repo, todo, chunksize=1)):
            if k % 100 == 0:
                print(json.dumps(dict(stage="process", done=k + 1, of=len(todo), s=round(time.time() - t0))), flush=True)
    wjson(S / f"process_done_{sh}.json", dict(n=len(todo), seconds=round(time.time() - t0), made=now()))


# ================================================================ dedup + T1 (fleet)
_G = {}


def _band_hits(job):
    """one band: which pilot keys occur in the frozen pools' band-key files of this band."""
    b, files = job
    pk = _G["pk"][b]
    found = np.zeros(pk.size, bool)
    for f in files:
        try:
            k = np.load(f, mmap_mode="r")
        except Exception:
            continue
        if k.size == 0:
            continue
        pos = np.searchsorted(pk, k)
        pos[pos >= pk.size] = 0
        m = pk[pos] == k
        found[pos[m]] = True
    return b, found


def stage_dedup(a):
    import multiprocessing as mp
    import xd_common as X
    import neardedup as ND
    t0 = time.time()
    plan = json.loads((S / "select.json").read_text())["repos"]
    repos = [p for p in plan if (S / "proc" / (p["full_name"].replace("/", "__") + ".npz")).exists()]
    H, L, NBv, R, Kb, HAS = [], [], [], [], [], []
    for ri, p in enumerate(repos):
        z = np.load(S / "proc" / (p["full_name"].replace("/", "__") + ".npz"))
        H.append(z["hi"]); L.append(z["lo"]); NBv.append(z["nbytes"]); R.append(np.full(z["hi"].size, ri, np.int32))
        Kb.append(z["bands"]); HAS.append(z["has_sig"])
    H = np.concatenate(H); L = np.concatenate(L); NBv = np.concatenate(NBv); R = np.concatenate(R)
    Kb = np.concatenate(Kb, axis=1); HAS = np.concatenate(HAS)
    N = H.size
    # exact vs union index + new groups' kept keys (bucketed)
    U = Path("/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031")
    exact_pool = np.zeros(N, bool)
    bk = (H >> np.uint64(56)).astype(np.int64)
    for k in range(256):
        idx = np.nonzero(bk == k)[0]
        if idx.size == 0:
            continue
        hs, ls = [], []
        z = np.load(U / "uix" / f"b{k:03d}.npz"); hs.append(z["hi"]); ls.append(z["lo"])
        for src in ("p1", "p7", "p2"):
            z = np.load(U / "work" / src / "kept_keys" / f"b{k:03d}.npz"); hs.append(z["hi"]); ls.append(z["lo"])
        hh = np.concatenate(hs); ll = np.concatenate(ls)
        o = np.argsort(hh, kind="stable"); hh = hh[o]; ll = ll[o]
        pos = np.minimum(np.searchsorted(hh, H[idx]), hh.size - 1)
        m = (hh[pos] == H[idx]) & (ll[pos] == L[idx])
        p2 = np.minimum(pos + 1, hh.size - 1)
        m |= (hh[p2] == H[idx]) & (ll[p2] == L[idx])
        exact_pool[idx[m]] = True
    # within-pilot exact (first occurrence in repo order wins)
    o = np.lexsort((np.arange(N), L, H))
    first = np.ones(N, bool); first[1:] = (H[o][1:] != H[o][:-1]) | (L[o][1:] != L[o][:-1])
    exact_within = np.zeros(N, bool); exact_within[o[~first]] = True
    # near-dup vs frozen pools: band-key files of both stores, per band
    files = {b: [] for b in range(ND.BANDS)}
    for root in (SC / "claude_rawcode_20261030/neardedup/sig", SC / "claude_rawcode8k_20261031/sig"):
        for b in range(ND.BANDS):
            files[b] += glob.glob(str(root / "**" / f"k{b:02d}.npy"), recursive=True)
    _G["pk"] = [np.unique(Kb[b][HAS]) for b in range(ND.BANDS)]
    hitband = np.zeros((ND.BANDS, N), bool)
    with mp.get_context("fork").Pool(a.procs) as pool:
        for b, found in pool.imap_unordered(_band_hits, [(b, files[b]) for b in range(ND.BANDS)]):
            fk = _G["pk"][b][found]
            hitband[b] = HAS & np.isin(Kb[b], fk)
    near_pool = hitband.sum(axis=0) >= 2
    # within-pilot near (>= 2 shared bands with an earlier doc)
    near_within = np.zeros(N, bool)
    cnt2 = np.zeros(N, np.int32)
    for b in range(ND.BANDS):
        kb = Kb[b]
        o = np.lexsort((np.arange(N), kb))
        ks = kb[o]
        dup = np.zeros(N, bool); dup[1:] = ks[1:] == ks[:-1]
        cnt2[o[dup]] += 1
    near_within = HAS & (cnt2 >= 2) & ~exact_within
    surv = ~exact_pool & ~exact_within & ~near_pool & ~near_within
    # T1 on survivors
    import decon_13gram as D
    import decon_report as DR
    import pyarrow.parquet as pq
    Rf = D.build_refs()
    hits = {}
    off = np.concatenate([[0], np.cumsum([np.load(S / "proc" / (p["full_name"].replace("/", "__") + ".npz"))["hi"].size for p in repos])])
    for ri, p in enumerate(repos):
        loc = np.nonzero(surv[off[ri]:off[ri + 1]])[0]
        if loc.size == 0:
            continue
        tx = pq.read_table(S / "proc" / (p["full_name"].replace("/", "__") + ".parquet"), columns=["text"]).column(0).to_pylist()
        sel = [tx[i] for i in loc]
        for s0 in range(0, len(sel), 512):
            for d, g in D.scan_texts(sel[s0:s0 + 512], Rf).items():
                hits[int(off[ri] + loc[s0 + d])] = sorted(g)
    gdf = collections.Counter()
    for g in hits.values():
        gdf.update(g)
    info = {k: DR.informative(" ".join(Rf["gram_list"][k])) for k in gdf}
    t1 = np.zeros(N, bool)
    for i, g in hits.items():
        if any(info[k] and gdf[k] <= 1000 for k in g):
            t1[i] = True
    keep = surv & ~t1
    per = []
    for ri, p in enumerate(repos):
        sl = slice(off[ri], off[ri + 1])
        pj = json.loads((S / "proc" / (p["full_name"].replace("/", "__") + ".json")).read_text())
        per.append(dict(repo=p["full_name"], kind=p["kind"], stars=p["stars"], language=p["language"], license=p["license"],
                        created_at=p["created_at"], tar_bytes=pj.get("tar_bytes"), files=pj["counts"].get("files", 0),
                        bytes_all=pj["counts"].get("bytes_all", 0), eligible_docs=int(NBv[sl].size), eligible_bytes=int(NBv[sl].sum()),
                        exact_pool_bytes=int(NBv[sl][exact_pool[sl]].sum()), near_pool_bytes=int(NBv[sl][near_pool[sl] & ~exact_pool[sl]].sum()),
                        within_bytes=int(NBv[sl][(exact_within[sl] | near_within[sl]) & ~exact_pool[sl] & ~near_pool[sl]].sum()),
                        t1_docs=int(t1[sl].sum()), kept_docs=int(keep[sl].sum()), kept_bytes=int(NBv[sl][keep[sl]].sum()),
                        stratum_total=p["stratum_total"], stratum_q=p["q"]))
    np.save(S / "keep_mask.npy", keep)
    wjson(S / "dedup_result.json", dict(repos=len(repos), docs=int(N), eligible_bytes=int(NBv.sum()),
                                        exact_pool=dict(docs=int(exact_pool.sum()), bytes=int(NBv[exact_pool].sum())),
                                        exact_within=dict(docs=int(exact_within.sum()), bytes=int(NBv[exact_within].sum())),
                                        near_pool=dict(docs=int((near_pool & ~exact_pool).sum()), bytes=int(NBv[near_pool & ~exact_pool].sum())),
                                        near_within=dict(docs=int(near_within.sum()), bytes=int(NBv[near_within].sum())),
                                        t1=dict(docs=int(t1.sum())), kept=dict(docs=int(keep.sum()), bytes=int(NBv[keep].sum()),
                                                                              tokens_est=int(NBv[keep].sum() * TOK_PER_BYTE)),
                                        band_files={b: len(files[b]) for b in files}, per_repo=per, seconds=round(time.time() - t0), made=now()))
    print(json.dumps(dict(stage="dedup", docs=int(N), kept=int(keep.sum()), kept_bytes=int(NBv[keep].sum()), s=round(time.time() - t0))), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["discover", "select", "fetch", "process", "dedup"])
    ap.add_argument("--n-created", type=int, default=800)
    ap.add_argument("--n-pushed", type=int, default=200)
    ap.add_argument("--conc", type=int, default=4)
    ap.add_argument("--procs", type=int, default=14)
    a = ap.parse_args()
    dict(discover=stage_discover, select=stage_select, fetch=stage_fetch, process=stage_process, dedup=stage_dedup)[a.stage](a)


if __name__ == "__main__":
    main()
