#!/usr/bin/env python3
"""lc_build_cio.py = lc_build.py (11-14 lanacode-data pipeline, unchanged stages) with two edits (Claude 623cf627, 2026-11-28, batch-2
data, Han 「允许你自己下载」): SFT_SETS = IFM/Code-Reasoning codeio only (12 parquet files at revision e971bd78, downloaded and verified
under claude_data_breakthrough_20261128/dl/ifm_codeio), and an sft_rows branch for it. A codeio row is
"User: <task>\n\nAssistant: <reasoning + JSON answer>\n\nUser: Correct output!|Correct input!" (execution feedback). Kept: exactly three
turns user/assistant/user whose last turn is "Correct output!" or "Correct input!" (first attempt verified correct); prompt = first
user turn, answer = assistant turn; verified=True, method=codeio_feedback_correct; subset codeio/out|in. Other rows -> unverified.
Run only the sft stages: bench,sftscan,sftdedup,sftbuild,report,finalize with LC_OUT set.

LANA-code exercise + instruction pool (Claude lanacode-data agent, 2026-11-14). CPU only.

Writes only under OUT = CM/data_mix_code_anneal_20261114 (work/ side files, <group>/ shards, summaries/, receipts).
Every input is read-only.

Stages (resumable; each unit writes a done marker):
  bench       benchmark reference index summary (HumanEval/+, MBPP 974 + MBPP+, MultiPL-E 8 langs, CRUXEval, LCB v6, BCB)
  l3plan      UltraData-Code-L3-verified-ext units (java/js/rs/sh row groups) + completeness check vs the L3 source
  l3scan      per unit: verification re-check (passing rows == status 'pass' rows, same uuids), eligibility, exact key
              (xd_common.key_bytes, same key as every code pool), benchmark scan
  l3dedup     exact dedup within the set (plan order) and against the existing pool key index (claude_code8k xkeys:
              raw snapshot/delta, UltraData-L2, v3match, stack-v3-train, Common Pile); decon drop
  l3build     shards in the code_ultra_l3_exec schema/format (zstd, 256-row row groups, rows shuffled in each file)
  sftscan     instruction sets: verification filter, basic filters, normalized-prompt key, benchmark scan
  sftdedup    exact prompt dedup within and across sets (priority kodcode > oci > opc_s2 > magicoder > opc_s1); decon
  sftbuild    per kept row: chat shard (math_qwen_cot schema, trainer Nemotron render, exact token fields) and doc shard
              (code_opc_anneal schema, plain problem + solution [+ tests]); same rows, same order in both renderings
  report      token counts per group / language
  finalize    re-hash every file, chmod 444, manifest_new_groups.tsv + sha256, schema + reader checks
"""
import argparse
import collections
import glob
import hashlib
import json
import math
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lc_common as C  # noqa: E402

CM = C.CM
OUT = Path(os.environ.get("LC_OUT", str(CM / "data_mix_code_anneal_20261114")))
WK = OUT / "work"
SUM = OUT / "summaries"
SC = C.SC
EXT = SC / "data/UltraData-Code-L3-verified-ext"
L3SRC = SC / "data/UltraData-Code/data/UltraData-Code-L3"
SFTDL = SC / "data/sft_dl"
CODESFT = SC / "data/code_sft"
XK = SC / "claude_code8k_20261031/xkeys"
XCODES = ["raw_snapshot", "raw_delta_now", "l2", "v3match", "stack_v3_train", "commonpile_stackv2"]
REF_CHAT = CM / "data_mix20261031/math_qwen_cot/le2k__part_000.parquet"
REF_L3 = CM / "data_mix20261031_code8k/code_ultra_l3_exec/part_00000_00.parquet"
REF_DOC_DIR = CM / "data_mix20261031_code8k/code_opc_anneal"
CUT8K = CM / "mixcut_20261031/manifests_cut8k/v45_plus_mix_cut8k20261031.txt"
sys.path.insert(0, str(CM / "code_xdedup/scripts"))
import xd_common as X  # noqa: E402

L3LANGS = ["java", "js", "rs", "sh"]
L3_PROVIDER = "claude_ext"
SEED = 20261114
LIMIT = int(os.environ.get("LC_LIMIT", "0"))  # tests: rows per unit
MAX_TOKENS = 8192  # rendered chat tokens + EOS (two-lane r6 16K slots holds 2 copies)
F_NULL, F_NUL, F_BLANK, F_BADUTF = 1, 2, 4, 8
FLAG_NAMES = [(F_NULL, "null"), (F_BADUTF, "bad_utf8"), (F_NUL, "nul"), (F_BLANK, "blank")]
CHAT_MARKERS = ("<|im_start|>", "<|im_end|>", "<|endoftext|>")
CIO = "/leonardo_scratch/large/userexternal/hwang004/claude_data_breakthrough_20261128/dl/ifm_codeio/mirror/hf/IFM/Code-Reasoning/codeio"
SFT_SETS = [
    dict(name="codeio", group="code_sft_codeio", repo="IFM/Code-Reasoning@e971bd78/codeio", pattern=CIO + "/*.parquet", nfiles=12),
]
PRE_REASONS = ["ok", "unverified", "empty", "nul", "chat_markers", "think_tags"]
POST_REASONS = ["render_none", "token_prefix_mismatch", "plain_prefix_mismatch", "gt8k_tokens"]
LANG_MAP = {"python": "python", "py": "python", "python3": "python", "py3": "python", "ipython": "python", "cpp": "cpp", "c++": "cpp",
            "cc": "cpp", "cxx": "cpp", "c": "c", "h": "c", "java": "java", "javascript": "js", "js": "js", "jsx": "js", "node": "js",
            "nodejs": "js", "typescript": "ts", "ts": "ts", "tsx": "ts", "php": "php", "csharp": "cs", "cs": "cs", "c#": "cs",
            "bash": "sh", "sh": "sh", "shell": "sh", "zsh": "sh", "console": "sh", "shellscript": "sh", "rust": "rust", "rs": "rust",
            "go": "go", "golang": "go", "ruby": "ruby", "rb": "ruby", "sql": "sql", "mysql": "sql", "postgresql": "sql", "sqlite": "sql",
            "kotlin": "kotlin", "kt": "kotlin", "swift": "swift", "scala": "scala", "r": "r", "lua": "lua", "perl": "perl",
            "haskell": "haskell", "hs": "haskell", "html": "html", "css": "css", "json": "json", "yaml": "yaml", "yml": "yaml",
            "xml": "xml", "dart": "dart", "julia": "julia", "matlab": "matlab", "powershell": "powershell", "vb": "vb", "vbnet": "vb",
            "fortran": "fortran", "assembly": "asm", "asm": "asm", "elixir": "elixir", "erlang": "erlang", "clojure": "clojure",
            "fsharp": "fsharp", "f#": "fsharp", "ocaml": "ocaml", "racket": "racket", "scheme": "scheme", "groovy": "groovy",
            "objective-c": "objc", "objc": "objc", "verilog": "verilog", "vhdl": "vhdl", "solidity": "solidity", "zig": "zig",
            "markdown": "markdown", "md": "markdown", "text": "text", "plaintext": "text", "txt": "text"}
LANGS = sorted(set(LANG_MAP.values())) + ["other", "unlabeled_fence", "none"]
FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+#.\-]*)")
CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def jload(p):
    return json.loads(Path(p).read_text())


def ajson(p, obj):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp"); t.write_text(json.dumps(obj, ensure_ascii=False, default=str, indent=1)); os.replace(t, p)


def anpz(p, **arrs):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp.npz"); np.savez(t, **arrs); os.replace(t, p)


def pool_map(fn, jobs, procs, init=None):
    import concurrent.futures as cf
    import multiprocessing as mp
    with cf.ProcessPoolExecutor(procs, mp_context=mp.get_context("fork"), initializer=init) as ex:
        for r in ex.map(fn, jobs, chunksize=1):
            yield r


def strings(col):
    try:
        return col.to_pylist()
    except Exception:
        out = []
        for x in col.cast(pa.binary()).to_pylist():
            if x is None:
                out.append(None); continue
            try:
                out.append(x.decode("utf-8"))
            except UnicodeDecodeError:
                out.append(x)
        return out


def elig(s):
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
    return f, len(b), b


def disk_guard(need_bytes):
    st = os.statvfs(str(CM))
    free = st.f_bavail * st.f_frsize
    print(json.dumps(dict(event="disk_guard", free_GB=round(free / 1e9, 1), need_GB=round(need_bytes / 1e9, 1))), flush=True)
    assert free - need_bytes > 300e9, f"WORK free {free / 1e9:.0f} GB - need {need_bytes / 1e9:.0f} GB < 300 GB margin"


def ref_schema(p):
    return pq.read_schema(p).remove_metadata()


_G = {}


def init_bench():
    if "B" not in _G:
        _G["B"] = C.Bench()
    return _G["B"]


def init_tok_worker():
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    pa.set_cpu_count(1)
    from tokenizers import Tokenizer
    _G["tok"] = Tokenizer.from_file(str(Path(C.TOKDIR) / "tokenizer.json"))


def init_render_worker():
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    pa.set_cpu_count(1)
    ns, tok, rec = C.load_renderer()
    _G["ns"], _G["rtok"], _G["rrec"] = ns, tok, rec
    _G["think_close_id"] = tok.backend.token_to_id("</think>")


# ================================================================ bench
def stage_bench(a):
    B = init_bench()
    s = B.summary()
    (OUT / "bench").mkdir(parents=True, exist_ok=True)
    with open(OUT / "bench" / "bench_refs.jsonl", "w") as f:
        for r in B.rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    s["bench_refs_file"] = str(OUT / "bench" / "bench_refs.jsonl")
    s["bench_refs_file_sha256"] = C.sha_file(OUT / "bench" / "bench_refs.jsonl")
    s["inputs"] = {str(p): C.sha_file(p) for p in (C.EVALPLUS_REFS, C.MBPP_ORIG, C.CRUX, C.LCB, C.BCB, C.QE / "humaneval-python.jsonl")}
    s["inputs"].update({str(C.QP / "inputs" / f"mple_{l}.jsonl"): C.sha_file(C.QP / "inputs" / f"mple_{l}.jsonl") for l in C.MPLE_LANGS})
    s["utc"] = now()
    ajson(OUT / "bench" / "bench_summary.json", s)
    print(json.dumps({k: v for k, v in s.items() if k != "inputs"}), flush=True)


# ================================================================ L3-ext
def stage_l3plan(a):
    units, miss = [], {}
    for lang in L3LANGS:
        js = sorted(glob.glob(str(EXT / "status" / lang / "*.json")))
        have = set()
        for j in js:
            d = jload(j)
            base = Path(j).stem
            units.append(dict(lang=lang, base=base, json=j, passing=str(EXT / lang / f"{base}.parquet"),
                              status=str(EXT / "status" / lang / f"{base}.parquet"), src=d["src"], row_group=int(d["row_group"]),
                              rows=int(d["rows"]), kept=int(d["kept"]), status_counts=d["status"], job=d.get("job"), host=d.get("host"),
                              sandbox=d.get("sandbox")))
            have.add((d["src"], int(d["row_group"])))
        want = set()
        for f in sorted(glob.glob(str(L3SRC / lang / "*.parquet"))):
            for g in range(pq.ParquetFile(f).num_row_groups):
                want.add((f, g))
        miss[lang] = dict(source_units=len(want), status_units=len(have), missing=sorted(map(list, want - have))[:20],
                          n_missing=len(want - have), extra=len(have - want))
    order = {l: i for i, l in enumerate(L3LANGS)}
    units.sort(key=lambda u: (order[u["lang"]], u["src"], u["row_group"]))
    if os.environ.get("LC_TEST"):  # tests: 2 units per language
        units = [u for l in L3LANGS for u in [x for x in units if x["lang"] == l][:2]]
    for i, u in enumerate(units):
        u["unit"] = i
        assert os.path.exists(u["passing"]) and os.path.exists(u["status"]), u
    ajson(WK / "l3" / "units.json", units)
    summ = dict(units=len(units), completeness=miss, by_lang={l: dict(units=sum(u["lang"] == l for u in units),
                rows=sum(u["rows"] for u in units if u["lang"] == l), kept=sum(u["kept"] for u in units if u["lang"] == l))
                for l in L3LANGS}, jobs=sorted({str(u["job"]).split(".")[0] for u in units}), utc=now())
    ajson(SUM / "l3_plan.json", summ)
    print(json.dumps(summ)[:3000], flush=True)


def l3scan_unit(u):
    out = WK / "l3" / "side" / f"u{u['unit']:05d}.npz"
    js = out.with_suffix(".json")
    if js.exists():
        return jload(js)
    pa.set_cpu_count(1)
    B = _G["B"]
    t0 = time.time()
    t = pq.read_table(u["passing"], columns=["uuid", "full_content"])
    uu = t.column("uuid").to_pylist()
    tx = strings(t.column("full_content"))
    st = pq.read_table(u["status"], columns=["uuid", "status"])
    su, ss = st.column("uuid").to_pylist(), st.column("status").to_pylist()
    pass_uu = [x for x, s in zip(su, ss) if s == "pass"]
    ver = dict(passing_rows=len(uu), json_kept=u["kept"], json_pass=int(u["status_counts"].get("pass", 0)), status_rows=len(su),
               json_rows=u["rows"], status_pass=len(pass_uu), uuid_sets_equal=set(uu) == set(pass_uu), uuids_unique=len(set(uu)) == len(uu))
    ok = (ver["passing_rows"] == ver["json_kept"] == ver["json_pass"] == ver["status_pass"] and ver["status_rows"] == ver["json_rows"]
          and ver["uuid_sets_equal"] and ver["uuids_unique"])
    if LIMIT:
        tx = tx[:LIMIT]
    n = len(tx)
    flags = np.zeros(n, np.uint8); nb = np.zeros(n, np.int64); digs = [bytes(32)] * n
    work, wi = [], []
    for j, s in enumerate(tx):
        f, b_, b = elig(s)
        flags[j] = f; nb[j] = b_
        if not f:
            digs[j] = X.key_bytes(b); work.append(s); wi.append(j)
    am = np.zeros(n, np.uint16); sm = np.zeros(n, np.uint16); ex = np.zeros(n, bool)
    wi = np.array(wi, np.int64)
    for s0 in range(0, len(work), 512):
        a1, s1, e1 = B.scan(work[s0:s0 + 512])
        idx = wi[s0:s0 + 512]
        am[idx] = a1; sm[idx] = s1; ex[idx] = e1
    h, l = X.digests_to_hilo(digs)
    anpz(out, hi=h, lo=l, flags=flags, nbytes=nb, am=am, sm=sm, ex=ex)
    res = dict(unit=u["unit"], lang=u["lang"], rows=n, verified=bool(ok), verification=ver, bytes=int(nb.sum()),
               decon_docs=int((am > 0).sum()), seconds=round(time.time() - t0, 1))
    ajson(js, res)
    return res


def stage_l3scan(a):
    units = jload(WK / "l3" / "units.json")
    if a.only:
        units = [units[int(i)] for i in a.only.split(",")]
    init_bench()
    todo = sorted(units, key=lambda u: -os.path.getsize(u["passing"]))
    t0 = time.time(); tot = collections.Counter()
    for k, r in enumerate(pool_map(l3scan_unit, todo, a.procs)):
        tot["rows"] += r["rows"]; tot["decon"] += r["decon_docs"]; tot["unverified_units"] += int(not r["verified"])
        if k % 100 == 0 or k == len(todo) - 1:
            print(json.dumps(dict(stage="l3scan", done=k + 1, of=len(todo), s=round(time.time() - t0), **tot)), flush=True)


def lookup(Hs, Ls, h, l):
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


def _xk_part(p):
    sel = _G["xk_sel"][p]
    if sel.size == 0:
        return p, sel, np.zeros(0, np.int64)
    z = np.load(XK / f"p{p:03d}.npz")
    pos = lookup(z["hi"], z["lo"], _G["xk_H"][sel], _G["xk_L"][sel])
    code = np.full(sel.size, -1, np.int64)
    hit = pos >= 0
    code[hit] = z["code"][pos[hit]]
    return p, sel, code


def stage_l3dedup(a):
    units = jload(WK / "l3" / "units.json")
    t0 = time.time()
    H, L, F, NB, AM, SM, EX, LG, OFF = [], [], [], [], [], [], [], [], [0]
    unver = []
    for u in units:
        r = jload(WK / "l3" / "side" / f"u{u['unit']:05d}.json")
        z = np.load(WK / "l3" / "side" / f"u{u['unit']:05d}.npz")
        f = z["flags"].copy()
        if not r["verified"]:
            unver.append(u["unit"]); f[:] |= 128  # a unit whose verification re-check fails is excluded entirely
        H.append(z["hi"]); L.append(z["lo"]); F.append(f); NB.append(z["nbytes"]); AM.append(z["am"]); SM.append(z["sm"])
        EX.append(z["ex"]); LG.append(np.full(z["hi"].size, L3LANGS.index(u["lang"]), np.int8)); OFF.append(OFF[-1] + z["hi"].size)
    H, L, F, NB, AM, SM, EX, LG = map(np.concatenate, (H, L, F, NB, AM, SM, EX, LG))
    N_ = H.size
    el = F == 0
    idx = np.nonzero(el)[0]
    o = np.lexsort((idx, L[idx], H[idx]))
    s = idx[o]
    first_s = np.ones(s.size, bool); first_s[1:] = (H[s][1:] != H[s][:-1]) | (L[s][1:] != L[s][:-1])
    grp = np.cumsum(first_s) - 1
    first = np.zeros(N_, bool); first[s[first_s]] = True
    # existing pools: look up each distinct key once
    uk = s[first_s]
    P = (H[uk] >> np.uint64(56)).astype(np.int64)
    _G["xk_H"], _G["xk_L"] = H[uk], L[uk]
    _G["xk_sel"] = {p: np.nonzero(P == p)[0] for p in range(256)}
    ucode = np.full(uk.size, -1, np.int64)
    if not os.environ.get("LC_SKIP_XK"):
        for p, sel, code in pool_map(_xk_part, list(range(256)), a.procs):
            ucode[sel] = code
    summ_xk = dict(checked=not os.environ.get("LC_SKIP_XK"), distinct_keys=int(uk.size), xkeys_ready=jload(XK / "READY.json").get("unique_keys"))
    exist_s = ucode[grp] >= 0  # every copy of a key that already exists in a pool
    exist = np.zeros(N_, bool); exist[s[exist_s]] = True
    dup_within = el & ~first & ~exist
    winner = first & ~exist
    decon = winner & (AM > 0)
    keep = winner & ~decon
    summ = dict(rows=int(N_), unverified_units=unver, existing_pool_check=summ_xk, utc=now())
    per = {}
    for li, lang in enumerate(L3LANGS):
        m = LG == li
        d = dict(rows=int(m.sum()), bytes=int(NB[m].sum()))
        rem = m.copy()
        if unver:
            mm = rem & ((F & 128) > 0); d["unverified_unit"] = int(mm.sum()); rem &= ~mm
        for fl, nm in FLAG_NAMES:
            mm = rem & ((F & fl) > 0); d[nm] = int(mm.sum()); rem &= ~mm
        d["eligible"] = int(rem.sum())
        d["dup_within"] = int((dup_within & m).sum())
        d["dup_existing_total"] = int((exist & m).sum())
        ex_codes = collections.Counter()
        for c in ucode[grp][exist_s & (LG[s] == li)].tolist():
            ex_codes[XCODES[c]] += 1
        d["dup_existing_by_pool"] = dict(ex_codes)
        d["decon_docs"] = int((decon & m).sum())
        d["decon_by_bench_doc_pairs"] = {b: int((decon & m & ((AM & C.BIT[b]) > 0)).sum()) for b in C.BENCHES}
        d["decon_exact_containment_docs"] = int((decon & m & EX).sum())
        d["strict_only_extra_docs"] = int((keep & m & (SM > 0)).sum())  # would also drop with no boilerplate exemption
        d["strict_only_by_bench"] = {b: int((keep & m & ((SM & C.BIT[b]) > 0)).sum()) for b in C.BENCHES}
        d["kept"] = int((keep & m).sum()); d["kept_bytes"] = int(NB[keep & m].sum())
        assert d["eligible"] == d["dup_within"] + d["dup_existing_total"] + d["decon_docs"] + d["kept"], d
        per[lang] = d
    summ["per_language"] = per
    (WK / "l3" / "keep").mkdir(parents=True, exist_ok=True)
    ub = []
    for u in units:
        o0, o1 = OFF[u["unit"]], OFF[u["unit"] + 1]
        k = np.nonzero(keep[o0:o1])[0].astype(np.int64)
        np.save(WK / "l3" / "keep" / f"u{u['unit']:05d}.npy", k)
        ub.append(int(NB[o0:o1][k].sum()))
    tasks = []
    for lang in L3LANGS:
        gu = [u for u in units if u["lang"] == lang]
        gb = sum(ub[u["unit"]] for u in gu)
        target = int(max(1, min(1.5e9, gb / 140)))
        cur, cb = [], 0
        for u in gu:
            cur.append(u["unit"]); cb += ub[u["unit"]]
            if cb >= 3 * target:
                tasks.append(dict(group=f"code_ultra_l3_ext_{lang}", lang=lang, units=cur, bytes=cb, target=target)); cur, cb = [], 0
        if cur:
            tasks.append(dict(group=f"code_ultra_l3_ext_{lang}", lang=lang, units=cur, bytes=cb, target=target))
    for i, t in enumerate(tasks):
        t["task"] = i
    exp = collections.Counter()
    for t in tasks:
        exp[t["group"]] += t["bytes"] // t["target"] + (1 if t["bytes"] % t["target"] else 0)
    summ["build_tasks"] = len(tasks); summ["expected_shards"] = dict(exp); summ["seconds"] = round(time.time() - t0, 1)
    ajson(WK / "l3" / "build_tasks.json", tasks)
    ajson(SUM / "l3_dedup_decon.json", summ)
    print(json.dumps(summ)[:4000], flush=True)


L3_SCHEMA = pa.schema([("text", pa.string()), ("source_uid", pa.string()), ("language", pa.string()), ("n_assert", pa.int32()),
                       ("provider", pa.string()), ("full_content_format", pa.string())])


def write_shard(path, schema, rows, seed, rg_rows=256, sample_n=120):
    """rows: list of tuples in schema order (text first). Shuffled inside the file. Returns receipt + token sample."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    perm = np.random.RandomState(seed).permutation(len(rows))
    rows = [rows[i] for i in perm]
    cols = list(zip(*rows))
    arrs = [pa.array(list(c), schema.field(k).type) for k, c in enumerate(cols)]
    pq.write_table(pa.Table.from_arrays(arrs, schema=schema), tmp, compression="zstd", row_group_size=rg_rows)
    assert pq.ParquetFile(tmp).metadata.num_rows == len(rows)
    h = C.sha_file(tmp)
    os.replace(tmp, path)
    lens = [len(x.encode("utf-8")) for x in cols[0]]
    rng = random.Random(seed)
    si = rng.sample(range(len(rows)), min(sample_n, len(rows)))
    samp = [cols[0][i] for i in si]
    enc = _G["tok"].encode_batch(samp, add_special_tokens=False)
    return dict(path=str(path), rows=len(rows), text_bytes=int(sum(lens)), bytes=path.stat().st_size, sha256=h,
                sample_docs=len(samp), sample_bytes=int(sum(lens[i] for i in si)), sample_tokens=int(sum(len(e.ids) for e in enc)))


def l3build_task(t):
    js = WK / "l3" / "built" / f"t{t['task']:05d}.json"
    if js.exists():
        return jload(js)
    units = _G["l3units"]
    t0 = time.time()
    shards, rows, rb, part, inputs = [], [], 0, 0, []
    for ui in t["units"]:
        u = units[ui]
        keep = np.load(WK / "l3" / "keep" / f"u{ui:05d}.npy")
        if not keep.size:
            continue
        inputs.append(u["passing"])
        tb = pq.read_table(u["passing"], columns=["uuid", "full_content", "n_assert", "full_content_format"])
        tx = strings(tb.column("full_content")); uu = tb.column("uuid").to_pylist()
        na = tb.column("n_assert").to_pylist(); ff = tb.column("full_content_format").to_pylist()
        for i in keep.tolist():
            assert isinstance(tx[i], str)
            rows.append((tx[i], uu[i], u["lang"], None if na[i] is None else int(na[i]), L3_PROVIDER, ff[i]))
            rb += len(tx[i].encode("utf-8"))
            if rb >= t["target"]:
                shards.append(write_shard(OUT / t["group"] / f"part_{t['task']:05d}_{part:02d}.parquet", L3_SCHEMA, rows,
                                          SEED + t["task"] * 100 + part))
                part += 1; rows, rb = [], 0
    if rows:
        shards.append(write_shard(OUT / t["group"] / f"part_{t['task']:05d}_{part:02d}.parquet", L3_SCHEMA, rows,
                                  SEED + t["task"] * 100 + part))
    res = dict(task=t["task"], group=t["group"], lang=t["lang"], rows=sum(s["rows"] for s in shards), shards=shards, inputs=inputs,
               seconds=round(time.time() - t0, 1))
    ajson(js, res)
    return res


def stage_l3build(a):
    assert L3_SCHEMA.equals(ref_schema(REF_L3)), (L3_SCHEMA, ref_schema(REF_L3))
    units = jload(WK / "l3" / "units.json")
    tasks = jload(WK / "l3" / "build_tasks.json")
    todo = [t for t in tasks if not (WK / "l3" / "built" / f"t{t['task']:05d}.json").exists()]
    disk_guard(sum(t["bytes"] for t in todo) * 0.45)
    _G["l3units"] = {u["unit"]: u for u in units}
    todo.sort(key=lambda t: -t["bytes"])
    t0 = time.time(); tot = collections.Counter()
    for k, r in enumerate(pool_map(l3build_task, todo, a.procs, init=init_tok_worker)):
        tot["rows"] += r["rows"]; tot["shards"] += len(r["shards"])
        if k % 10 == 0 or k == len(todo) - 1:
            print(json.dumps(dict(stage="l3build", done=k + 1, of=len(todo), s=round(time.time() - t0), **tot)), flush=True)


# ================================================================ instruction sets
def sft_units():
    units = []
    for si, s in enumerate(SFT_SETS):
        files = s.get("files") or sorted(glob.glob(s["pattern"]))
        assert len(files) == s["nfiles"], (s["name"], len(files))
        if os.environ.get("LC_TEST"):  # tests: first and last file of each set
            files = sorted({files[0], files[-1]})
        for f in files:
            assert os.path.exists(f), f
            units.append(dict(unit=len(units), set=s["name"], set_idx=si, group=s["group"], repo=s["repo"], path=f,
                              rows=pq.ParquetFile(f).metadata.num_rows))
    return units


def fence(lang, code):
    return f"```{lang}\n{(code or '').strip()}\n```"


def detect_lang(answer, hint=None):
    if hint:
        h = str(hint).strip().lower()
        return LANG_MAP.get(h, "other")
    m = FENCE.search(answer or "")
    if not m:
        return "none"
    tag = m.group(1).strip().lower()
    if not tag:
        return "unlabeled_fence"
    return LANG_MAP.get(tag, "other")


def _rows_of(p, cols):
    """row-group streaming reader: yields (row index in file, {col: value})"""
    pf = pq.ParquetFile(p)
    base = 0
    for g in range(pf.num_row_groups):
        d = pf.read_row_group(g, columns=cols).to_pydict()
        n = len(d[cols[0]])
        for j in range(n):
            yield base + j, {c: d[c][j] for c in cols}
        base += n


def sft_rows(u):
    """yields dict(oid, prompt, answer, tests, lang, subset, verified, method, raw) in file order"""
    p, st = u["path"], u["set"]
    stem = Path(p).stem; sub = Path(p).parent.name
    if st == "kodcode":
        for i, x in _rows_of(p, ["question_id", "style", "subset", "question", "solution", "test", "gpt_pass_trial_num"]):
            yield dict(oid=f"kodcode:{x['question_id']}", prompt=x["question"], answer=fence("python", x["solution"]) if x["solution"] else None,
                       tests=x["test"] or "", lang="python", subset=f"{x['subset']}/{x['style']}",
                       verified=(x["gpt_pass_trial_num"] or 0) >= 1, method="pytest_pass_gpt4o_trial",
                       raw=(x["question"], x["solution"], x["test"]))
    elif st == "oci":
        for i, x in _rows_of(p, ["id", "input", "output", "domain", "generation_algorithm", "unit_tests", "average_test_score"]):
            tests = ""
            try:
                tl = json.loads(x["unit_tests"] or "[]")
                tests = "\n".join(str(t).strip() for t in tl if str(t).strip())
            except Exception:
                pass
            sc = x["average_test_score"]
            yield dict(oid=f"oci:{x['id']}", prompt=x["input"], answer=x["output"], tests=tests, lang=None,
                       subset=f"{x['domain']}/{x['generation_algorithm']}", verified=(sc is not None and sc >= 0.999999),
                       method="unit_tests_all_pass", raw=(x["input"], x["output"], x["unit_tests"]))
    elif st == "opc_s2":
        if sub == "educational_instruct":
            for i, x in _rows_of(p, ["seq_id", "instruction", "output", "testcase"]):
                tc = x["testcase"] or []
                yield dict(oid=f"opc_s2:educational_instruct:{x['seq_id']}", prompt=x["instruction"], answer=x["output"],
                           tests="\n".join(t.strip() for t in tc if t and t.strip()), lang=None, subset="educational_instruct",
                           verified=False, method="testcases_unexecuted", raw=(x["instruction"], x["output"], json.dumps(tc)))
        else:
            for i, x in _rows_of(p, ["instruction", "output", "tag"]):
                yield dict(oid=f"opc_s2:{sub}:{stem}:{i}", prompt=x["instruction"], answer=x["output"], tests="", lang=None,
                           subset=f"{sub}/{x['tag']}", verified=False, method="none", raw=(x["instruction"], x["output"]))
    elif st == "magicoder":
        if sub == "magicoder_oss":
            for i, x in _rows_of(p, ["index", "lang", "problem", "solution"]):
                yield dict(oid=f"magicoder_oss:{x['index']}", prompt=x["problem"], answer=x["solution"], tests="",
                           lang=detect_lang(x["solution"], x["lang"]), subset="oss_instruct", verified=False, method="none",
                           raw=(x["problem"], x["solution"]))
        else:
            for i, x in _rows_of(p, ["instruction", "response"]):
                yield dict(oid=f"magicoder_evol:{i}", prompt=x["instruction"], answer=x["response"], tests="", lang=None,
                           subset="evol_instruct", verified=False, method="none", raw=(x["instruction"], x["response"]))
    elif st == "opc_s1":
        for i, x in _rows_of(p, ["instruction", "output", "tag"]):
            yield dict(oid=f"opc_s1:{stem}:{i}", prompt=x["instruction"], answer=x["output"], tests="", lang=None,
                       subset=str(x["tag"]), verified=False, method="none", raw=(x["instruction"], x["output"]))
    elif st == "codeio":
        TURN = re.compile(r"(?:^|\n\n)(User|Assistant): ")
        for i, x in _rows_of(p, ["text"]):
            t = x["text"] or ""
            pos = [(m.start(), m.end(), m.group(1)) for m in TURN.finditer(t)]
            turns = [(pos[k][2], t[pos[k][1]:(pos[k + 1][0] if k + 1 < len(pos) else len(t))]) for k in range(len(pos))]
            roles = [r for r, _ in turns]
            last = turns[-1][1].strip() if turns else ""
            ok = roles == ["User", "Assistant", "User"] and last in ("Correct output!", "Correct input!") and pos[0][0] == 0
            kind = "out" if last == "Correct output!" else ("in" if last == "Correct input!" else "other")
            yield dict(oid=f"codeio:{stem}:{i}", prompt=turns[0][1].strip() if ok else t, answer=turns[1][1].strip() if ok else "",
                       tests="", lang="python", subset=f"codeio/{kind}/turns{len(turns)}", verified=ok,
                       method="codeio_feedback_correct", raw=(t,))
    else:
        raise ValueError(st)


def norm_prompt_key(s):
    t = " ".join(s.lower().split())
    return hashlib.blake2b(t.encode("utf-8", "surrogatepass"), digest_size=16).digest()


def prefilter(r):
    pr, an = r["prompt"], r["answer"]
    if not r["verified"] and r["method"] in ("pytest_pass_gpt4o_trial", "unit_tests_all_pass", "codeio_feedback_correct"):
        return 1
    if not isinstance(pr, str) or not isinstance(an, str) or not pr.strip() or not an.strip():
        return 2
    allt = pr + an + (r["tests"] or "")
    if "\x00" in allt:
        return 3
    if any(m in allt for m in CHAT_MARKERS):
        return 4
    if "<think>" in pr + an or "</think>" in pr + an:
        return 5
    return 0


def doc_text(r):
    parts = [r["prompt"].replace("\r\n", "\n").strip(), r["answer"].replace("\r\n", "\n").strip()]
    if r["tests"]:
        parts.append(fence("python", r["tests"].replace("\r\n", "\n")))
    return "\n\n".join(parts)


def sftscan_unit(u):
    out = WK / "sft" / "side" / f"u{u['unit']:03d}.npz"
    js = out.with_suffix(".json")
    if js.exists():
        return jload(js)
    pa.set_cpu_count(1)
    B = _G["B"]
    t0 = time.time()
    pre, keys, lang, nb = [], [], [], []
    AM, SM, EX = [], [], []
    buf, bufi = [], []
    think_marker = 0

    def flush():
        a1, s1, e1 = B.scan(buf)
        for j, i in enumerate(bufi):
            AM.append((i, int(a1[j]), int(s1[j]), bool(e1[j])))
        buf.clear(); bufi.clear()

    for i, r in enumerate(sft_rows(u)):
        if LIMIT and i >= LIMIT:
            break
        c = prefilter(r)
        pre.append(c)
        if c == 0:
            keys.append(norm_prompt_key(r["prompt"]))
            lg = r["lang"] or detect_lang(r["answer"])
            lang.append(LANGS.index(lg))
            dt = doc_text(r)
            buf.append(dt); bufi.append(i); nb.append(len(dt.encode("utf-8")))
            think_marker += int("/think" in r["prompt"] or "/no_think" in r["prompt"])
            if len(buf) >= 1024:
                flush()
        else:
            keys.append(bytes(16)); lang.append(LANGS.index("none")); nb.append(0)
    if buf:
        flush()
    n = len(pre)
    am = np.zeros(n, np.uint16); sm = np.zeros(n, np.uint16); ex = np.zeros(n, bool)
    for i, a_, s_, e_ in AM:
        am[i] = a_; sm[i] = s_; ex[i] = e_
    k = np.frombuffer(b"".join(keys), dtype=">u8").reshape(-1, 2) if keys else np.zeros((0, 2), ">u8")
    anpz(out, pre=np.array(pre, np.uint8), hi=k[:, 0].astype(np.uint64), lo=k[:, 1].astype(np.uint64), am=am, sm=sm, ex=ex,
         lang=np.array(lang, np.uint8), nbytes=np.array(nb, np.int64))
    res = dict(unit=u["unit"], set=u["set"], rows=n, pre=dict(collections.Counter(PRE_REASONS[c] for c in pre)),
               decon_docs=int((am > 0).sum()), user_think_marker_rows=think_marker, seconds=round(time.time() - t0, 1))
    ajson(js, res)
    return res


def stage_sftscan(a):
    units = sft_units()
    ajson(WK / "sft" / "units.json", units)
    if a.only:
        units = [units[int(i)] for i in a.only.split(",")]
    init_bench()
    todo = sorted(units, key=lambda u: -os.path.getsize(u["path"]))
    t0 = time.time(); tot = collections.Counter()
    for k, r in enumerate(pool_map(sftscan_unit, todo, a.procs)):
        tot["rows"] += r["rows"]; tot["decon"] += r["decon_docs"]
        print(json.dumps(dict(stage="sftscan", done=k + 1, of=len(todo), set=r["set"], unit=r["unit"], s=round(time.time() - t0), **tot)), flush=True)


def stage_sftdedup(a):
    units = jload(WK / "sft" / "units.json")
    t0 = time.time()
    PRE, H, L, AM, SM, EX, LG, NB, SI, OFF = [], [], [], [], [], [], [], [], [], [0]
    for u in units:
        z = np.load(WK / "sft" / "side" / f"u{u['unit']:03d}.npz")
        PRE.append(z["pre"]); H.append(z["hi"]); L.append(z["lo"]); AM.append(z["am"]); SM.append(z["sm"]); EX.append(z["ex"])
        LG.append(z["lang"]); NB.append(z["nbytes"]); SI.append(np.full(z["pre"].size, u["set_idx"], np.int8)); OFF.append(OFF[-1] + z["pre"].size)
    PRE, H, L, AM, SM, EX, LG, NB, SI = map(np.concatenate, (PRE, H, L, AM, SM, EX, LG, NB, SI))
    N_ = PRE.size
    ok = PRE == 0
    idx = np.nonzero(ok)[0]
    o = np.lexsort((idx, L[idx], H[idx]))  # global index order = priority order (units are in set priority order)
    s = idx[o]
    fs = np.ones(s.size, bool); fs[1:] = (H[s][1:] != H[s][:-1]) | (L[s][1:] != L[s][:-1])
    grp = np.cumsum(fs) - 1
    first_set = SI[s[fs]][grp]  # set that holds the first occurrence of each row's prompt
    first = np.zeros(N_, bool); first[s[fs]] = True
    fset = np.full(N_, -1, np.int8); fset[s] = first_set
    dup = ok & ~first
    decon = first & (AM > 0)
    keep = first & ~decon
    per = {}
    for si, S in enumerate(SFT_SETS):
        m = SI == si
        d = dict(rows=int(m.sum()))
        for c, nm in enumerate(PRE_REASONS[1:], 1):
            d[f"drop_{nm}"] = int((m & (PRE == c)).sum())
        d["prefiltered_ok"] = int((m & ok).sum())
        d["dup_within_set"] = int((m & dup & (fset == si)).sum())
        d["dup_cross_set"] = {SFT_SETS[j]["name"]: int((m & dup & (fset == j)).sum()) for j in range(len(SFT_SETS)) if j != si}
        d["decon_docs"] = int((m & decon).sum())
        d["decon_by_bench_doc_pairs"] = {b: int((m & decon & ((AM & C.BIT[b]) > 0)).sum()) for b in C.BENCHES}
        d["decon_exact_containment_docs"] = int((m & decon & EX).sum())
        d["strict_only_extra_docs"] = int((m & keep & (SM > 0)).sum())
        d["strict_only_by_bench"] = {b: int((m & keep & ((SM & C.BIT[b]) > 0)).sum()) for b in C.BENCHES}
        d["kept_after_decon"] = int((m & keep).sum())
        d["kept_doc_bytes"] = int(NB[m & keep].sum())
        d["kept_by_language_rows"] = {LANGS[c]: int(v) for c, v in enumerate(np.bincount(LG[m & keep], minlength=len(LANGS))) if v}
        assert d["prefiltered_ok"] == d["dup_within_set"] + sum(d["dup_cross_set"].values()) + d["decon_docs"] + d["kept_after_decon"], d
        per[S["name"]] = d
    # shard allocation: every group >= 128 shards, ~<= 40k rows per shard; shards spread over files by kept rows
    (WK / "sft" / "keep").mkdir(parents=True, exist_ok=True)
    alloc = {}
    for si, S in enumerate(SFT_SETS):
        us = [u for u in units if u["set_idx"] == si]
        kr = []
        for u in us:
            o0, o1 = OFF[u["unit"]], OFF[u["unit"] + 1]
            k = np.nonzero(keep[o0:o1])[0].astype(np.int64)
            np.save(WK / "sft" / "keep" / f"u{u['unit']:03d}.npy", k)
            kr.append(int(k.size))
        R = sum(kr)
        assert R > 0, (S["name"], "no kept rows")
        Sn = max(128, math.ceil(R / 40000))
        raw = [Sn * r / max(R, 1) for r in kr]
        cnt = [max(1, int(math.floor(x))) if kr[i] else 0 for i, x in enumerate(raw)]
        rema = sorted(range(len(us)), key=lambda i: -(raw[i] - math.floor(raw[i])))
        j = 0
        while sum(cnt) < Sn:
            i = rema[j % len(rema)]
            if kr[i]:
                cnt[i] += 1
            j += 1
        nxt = 0
        for u, c, r in zip(us, cnt, kr):
            alloc[str(u["unit"])] = dict(group=S["group"], shards=list(range(nxt, nxt + c)), kept=r)
            nxt += c
    ajson(WK / "sft" / "alloc.json", alloc)
    summ = dict(rows=int(N_), per_set=per, priority=[S["name"] for S in SFT_SETS], dedup_key="blake2b-128 of lowercased, whitespace-collapsed user prompt",
                shards={S["group"]: sum(len(v["shards"]) for v in alloc.values() if v["group"] == S["group"]) for S in SFT_SETS},
                seconds=round(time.time() - t0, 1), utc=now())
    ajson(SUM / "sft_dedup_decon.json", summ)
    print(json.dumps(summ)[:4000], flush=True)


def max_line_repeat(text):
    c = collections.Counter(l.strip() for l in text.split("\n") if len(l.strip()) >= 20)
    return max(c.values()) if c else 0


def bucket(n):
    return "le2k" if n <= 2048 else ("2k_4k" if n <= 4096 else ("4k_8k" if n <= 8192 else "gt8k"))


def sftbuild_unit(u):
    js = WK / "sft" / "built" / f"u{u['unit']:03d}.json"
    if js.exists():
        return jload(js)
    t0 = time.time()
    ns, tok = _G["ns"], _G["rtok"]
    al = _G["alloc"][str(u["unit"])]
    keep = np.load(WK / "sft" / "keep" / f"u{u['unit']:03d}.npy")
    ks = set(keep.tolist())
    rows = {}
    for i, r in enumerate(sft_rows(u)):
        if LIMIT and i >= LIMIT:
            break
        if i in ks:
            rows[i] = r
    assert len(rows) == len(ks), (u["unit"], len(rows), len(ks))
    perm = np.random.RandomState(SEED + u["unit"]).permutation(keep.size)
    parts = np.array_split(keep[perm], len(al["shards"])) if al["shards"] else []
    chat_schema, doc_schema = _G["chat_schema"], _G["doc_schema"]
    post = collections.Counter(); shards = []
    lang_tok = collections.Counter(); lang_tgt = collections.Counter(); lang_rows = collections.Counter()
    for sid, part in zip(al["shards"], parts):
        chat, docs = [], []
        sel = [rows[i] for i in part.tolist()]
        for c0 in range(0, len(sel), 256):
            chunk = sel[c0:c0 + 256]
            msgs = [[{"content": r["prompt"], "role": "user"}, {"content": r["answer"], "role": "assistant"}] for r in chunk]
            rendered = [C.render_pair(ns, tok, m) for m in msgs]
            pre_s = [x[1] if x else "" for x in rendered]; full_s = [x[2] if x else "" for x in rendered]
            ppre, pfull = [], []
            for rd in rendered:
                if rd:
                    uu = "\n\n".join(m["content"] for m in rd[0] if m["role"] == "user").strip()
                    aa = rd[0][-1]["content"].strip()
                    ppre.append(uu + "\n\n"); pfull.append(uu + "\n\n" + aa)
                else:
                    ppre.append(""); pfull.append("")
            ep = [e.ids for e in tok.backend.encode_batch(pre_s, add_special_tokens=False)]
            ef = [e.ids for e in tok.backend.encode_batch(full_s, add_special_tokens=False)]
            epp = [e.ids for e in tok.backend.encode_batch(ppre, add_special_tokens=False)]
            epf = [e.ids for e in tok.backend.encode_batch(pfull, add_special_tokens=False)]
            for r, m, rd, pids, fids, a_pp, a_pf, pp_s, pf_s in zip(chunk, msgs, rendered, ep, ef, epp, epf, ppre, pfull):
                if not rd:
                    post["render_none"] += 1; continue
                if fids[:len(pids)] != pids:
                    post["token_prefix_mismatch"] += 1; continue
                if a_pf[:len(a_pp)] != a_pp:
                    post["plain_prefix_mismatch"] += 1; continue
                if len(fids) + 1 > MAX_TOKENS:
                    post["gt8k_tokens"] += 1; continue
                full, pre = rd[2], rd[1]
                tcc = full.find("</think>", len(pre))
                tct = -1
                for j in range(len(pids), len(fids)):
                    if fids[j] == _G["think_close_id"]:
                        tct = j; break
                asst = r["answer"]
                lg = r["lang"] or detect_lang(asst)
                raw_sha = hashlib.sha256(json.dumps(r["raw"], ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()
                ptoks, ttoks = len(pids), len(fids) - len(pids)
                chat.append(dict(
                    id=r["oid"], text_chatml=full, messages=m, answer_char_start=len(pre), prompt_tokens=ptoks, target_tokens=ttoks,
                    total_tokens=len(fids), think_close_char=tcc, think_close_token=tct,
                    question_sha256=hashlib.sha256(r["prompt"].encode("utf-8", "surrogatepass")).hexdigest(),
                    comparison_method=r["method"], source_repos=u["repo"], tier=f"{r['subset']}|{lg}", whole_cot_verified=bool(r["verified"]),
                    reference_set_sha256=_G["refs_sha256"], raw_sha256=raw_sha, raw_path=f"{u['path']}#{r['oid']}",
                    native_serialized_tokens=len(fids), native_target_tokens=ttoks, release_bucket=bucket(len(fids) + 1), answer_boxed=0,
                    max_line_repeat=max_line_repeat(asst), cjk_frac=len(CJK.findall(asst)) / max(1, len(asst)), text=pf_s,
                    plain_answer_char_start=len(pp_s), plain_prompt_tokens=len(a_pp), plain_total_tokens=len(a_pf), task_genselect=False))
                docs.append((doc_text(r), r["oid"], r["subset"], lg))
                lang_tok[lg] += len(fids) + 1; lang_tgt[lg] += ttoks; lang_rows[lg] += 1
        name = f"part_{sid:05d}.parquet"
        if not chat:
            shards.append(dict(shard=sid, empty=True)); continue
        ct = pa.Table.from_pylist(chat, schema=chat_schema)
        avg = max(1, ct.nbytes // max(1, ct.num_rows))
        rg = int(min(1024, max(16, (32 << 20) // avg)))
        cp = OUT / al["group"] / name
        cp.parent.mkdir(parents=True, exist_ok=True)
        tmp = cp.with_name(name + ".tmp")
        pq.write_table(ct, tmp, compression="zstd", row_group_size=rg)
        h = C.sha_file(tmp); os.replace(tmp, cp)
        ctoks = int(sum(x["total_tokens"] for x in chat))
        cr = dict(path=str(cp), rows=len(chat), bytes=cp.stat().st_size, sha256=h, text_bytes=int(sum(len(x["text_chatml"].encode()) for x in chat)),
                  rendered_tokens=ctoks, doc_tokens_with_eos=ctoks + len(chat), target_tokens=int(sum(x["target_tokens"] for x in chat)),
                  plain_tokens=int(sum(x["plain_total_tokens"] for x in chat)), row_group_rows=rg)
        # doc shard: same rows, same order (write_shard would reshuffle: keep order with an identity seed path)
        dp = OUT / (al["group"] + "_doc") / name
        dr = write_doc(dp, doc_schema, docs, SEED + 7919 * u["unit"] + sid)
        shards.append(dict(shard=sid, chat=cr, doc=dr))
    res = dict(unit=u["unit"], set=u["set"], group=al["group"], post_drops=dict(post), shards=shards,
               chat_tokens_by_lang=dict(lang_tok), chat_target_tokens_by_lang=dict(lang_tgt), rows_by_lang=dict(lang_rows),
               seconds=round(time.time() - t0, 1))
    ajson(js, res)
    return res


def write_doc(path, schema, docs, seed, sample_n=150):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    cols = list(zip(*docs)) if docs else [[], [], [], []]
    arrs = [pa.array(list(c), schema.field(k).type) for k, c in enumerate(cols)]
    pq.write_table(pa.Table.from_arrays(arrs, schema=schema), tmp, compression="zstd", row_group_size=256)
    assert pq.ParquetFile(tmp).metadata.num_rows == len(docs)
    h = C.sha_file(tmp); os.replace(tmp, path)
    lens = [len(x.encode("utf-8")) for x in cols[0]]
    bl = collections.Counter()
    for ln, lg in zip(lens, cols[3]):
        bl[lg] += ln
    rng = random.Random(seed)
    si = rng.sample(range(len(docs)), min(sample_n, len(docs)))
    enc = _G["rtok"].backend.encode_batch([cols[0][i] for i in si], add_special_tokens=False)
    sb, stk = collections.Counter(), collections.Counter()
    for i, e in zip(si, enc):
        sb[cols[3][i]] += lens[i]; stk[cols[3][i]] += len(e.ids)
    return dict(path=str(path), rows=len(docs), bytes=path.stat().st_size, sha256=h, text_bytes=int(sum(lens)), bytes_by_lang=dict(bl),
                sample_docs=len(si), sample_bytes_by_lang=dict(sb), sample_tokens_by_lang=dict(stk))


def stage_sftbuild(a):
    units = jload(WK / "sft" / "units.json")
    if a.only:
        units = [units[int(i)] for i in a.only.split(",")]
    alloc = jload(WK / "sft" / "alloc.json")
    chat_schema = ref_schema(REF_CHAT)
    doc_ref = sorted(glob.glob(str(REF_DOC_DIR / "*.parquet")))[0]
    doc_schema = ref_schema(doc_ref)
    assert doc_schema.names == ["text", "source_uid", "subset", "language"], doc_schema
    B = init_bench()
    _G.update(alloc=alloc, chat_schema=chat_schema, doc_schema=doc_schema, refs_sha256=B.refs_sha256)
    todo = [u for u in units if not (WK / "sft" / "built" / f"u{u['unit']:03d}.json").exists()]
    disk_guard(sum(os.path.getsize(u["path"]) for u in todo) * 2.5)
    todo.sort(key=lambda u: -alloc[str(u["unit"])]["kept"])
    t0 = time.time(); tot = collections.Counter()
    for k, r in enumerate(pool_map(sftbuild_unit, todo, a.procs, init=init_render_worker)):
        tot["shards"] += len(r["shards"]); tot["rows"] += sum(s["chat"]["rows"] for s in r["shards"] if not s.get("empty"))
        print(json.dumps(dict(stage="sftbuild", done=k + 1, of=len(todo), unit=r["unit"], set=r["set"], s=round(time.time() - t0), **tot)), flush=True)


# ================================================================ report / finalize
def all_outputs():
    """[(group, kind, receipt)] for every written shard"""
    out = []
    for f in sorted(glob.glob(str(WK / "l3" / "built" / "t*.json"))):
        r = jload(f)
        for s in r["shards"]:
            out.append((r["group"], "l3", s, r["inputs"]))
    for f in sorted(glob.glob(str(WK / "sft" / "built" / "u*.json"))):
        r = jload(f)
        units = {u["unit"]: u for u in jload(WK / "sft" / "units.json")}
        for s in r["shards"]:
            if s.get("empty"):
                continue
            out.append((r["group"], "chat", s["chat"], [units[r["unit"]]["path"]]))
            out.append((r["group"] + "_doc", "doc", s["doc"], [units[r["unit"]]["path"]]))
    return out


def stage_report(a):
    rep = dict(utc=now(), tokenizer=C.TOKDIR, groups={}, method={})
    rep["method"] = {
        "chat": "exact: sum of per-row total_tokens (+1 EOS per row) from the trainer's Nemotron render; target = supervised answer tokens",
        "doc_and_l3": "estimated: text bytes x tokens/byte measured with the Nemotron-3 v3 tokenizer on a random sample (120-150 docs per "
                      "shard, i.e. >= 15k docs per group); per-language ratio when that language has > 20k sampled tokens, else the group ratio"}
    g = collections.defaultdict(lambda: dict(files=0, rows=0, text_bytes=0, file_bytes=0))
    lang = collections.defaultdict(collections.Counter)
    sample = collections.defaultdict(lambda: [collections.Counter(), collections.Counter(), collections.Counter()])
    for f in sorted(glob.glob(str(WK / "l3" / "built" / "t*.json"))):
        r = jload(f)
        for s in r["shards"]:
            d = g[r["group"]]; d["files"] += 1; d["rows"] += s["rows"]; d["text_bytes"] += s["text_bytes"]; d["file_bytes"] += s["bytes"]
            sm = sample[r["group"]]; sm[0]["all"] += s["sample_bytes"]; sm[1]["all"] += s["sample_tokens"]; sm[2]["all"] += s["sample_docs"]
            lang[r["group"]][r["lang"]] += s["text_bytes"]
    chat_tok = collections.defaultdict(collections.Counter)
    post = collections.defaultdict(collections.Counter)
    for f in sorted(glob.glob(str(WK / "sft" / "built" / "u*.json"))):
        r = jload(f)
        post[r["set"]].update(r["post_drops"])
        for s in r["shards"]:
            if s.get("empty"):
                continue
            c, dd = s["chat"], s["doc"]
            d = g[r["group"]]; d["files"] += 1; d["rows"] += c["rows"]; d["text_bytes"] += c["text_bytes"]; d["file_bytes"] += c["bytes"]
            d.setdefault("tokens_exact_with_eos", 0); d["tokens_exact_with_eos"] += c["doc_tokens_with_eos"]
            d.setdefault("target_tokens", 0); d["target_tokens"] += c["target_tokens"]
            d.setdefault("plain_text_tokens", 0); d["plain_text_tokens"] += c["plain_tokens"]
            gd = r["group"] + "_doc"
            e = g[gd]; e["files"] += 1; e["rows"] += dd["rows"]; e["text_bytes"] += dd["text_bytes"]; e["file_bytes"] += dd["bytes"]
            for lg, b in dd["bytes_by_lang"].items():
                lang[gd][lg] += b
            for lg, b in dd["sample_bytes_by_lang"].items():
                sample[gd][0][lg] += b; sample[gd][0]["all"] += b
            for lg, t in dd["sample_tokens_by_lang"].items():
                sample[gd][1][lg] += t; sample[gd][1]["all"] += t
            sample[gd][2]["all"] += dd["sample_docs"]
        for lg, t in r["chat_tokens_by_lang"].items():
            chat_tok[r["group"]][lg] += t
    for grp, d in g.items():
        if "tokens_exact_with_eos" in d:
            d["tokens_by_language_exact"] = dict(chat_tok[grp].most_common())
            d["tokens_B"] = round(d["tokens_exact_with_eos"] / 1e9, 4)
            continue
        sb, st_, sd = sample[grp]
        ratio = st_["all"] / max(1, sb["all"])
        d["tokens_per_byte"] = round(ratio, 4); d["sample_docs"] = sd["all"]; d["sample_tokens"] = st_["all"]
        d["tokens_est"] = int(d["text_bytes"] * ratio); d["tokens_B"] = round(d["tokens_est"] / 1e9, 4)
        bl = {}
        for lg, b in lang[grp].most_common():
            r_ = (st_[lg] / sb[lg]) if (lg in sb and sb[lg] > 0 and lg != "all" and st_[lg] > 20000) else ratio
            bl[lg] = int(b * r_)
        d["tokens_by_language_est"] = bl
    rep["groups"] = dict(sorted(g.items()))
    rep["sft_post_drops"] = {k: dict(v) for k, v in post.items()}
    ajson(SUM / "tokens.json", rep)
    print(json.dumps(rep)[:6000], flush=True)


def _rehash(item):
    g, kind, s, inputs = item
    return g, kind, s, inputs, C.sha_file(s["path"]), os.path.getsize(s["path"])


def stage_finalize(a):
    items = all_outputs()
    groups = sorted({g for g, *_ in items})
    # name collisions with trainer labels and the production manifest
    import ast as _ast
    tree = _ast.parse(Path(C.TRAINER).read_text())
    tm = {}
    for node in tree.body:
        if isinstance(node, _ast.Assign) and getattr(node.targets[0], "id", "") == "NEMOTRON_DATASET_GROUP":
            tm = _ast.literal_eval(node.value)
    labels = {l.split("\t")[0] for l in open(CUT8K) if "\t" in l}
    coll = {grp: [w for w, sset in (("trainer key", set(tm)), ("trainer group", set(tm.values())), ("cut8k label", labels)) if grp in sset] for grp in groups}
    coll = {k: v for k, v in coll.items() if v}
    assert not coll, coll
    bad = []
    recs = collections.defaultdict(list)
    for g, kind, s, inputs, h, b in pool_map(_rehash, items, a.procs):
        if h != s["sha256"] or b != s["bytes"]:
            bad.append(s["path"])
        recs[g].append(dict(path=s["path"], sha256=h, bytes=b, rows=s["rows"], kind=kind, inputs=inputs))
    assert not bad, bad[:10]
    # schema checks
    ref = {"l3": ref_schema(REF_L3), "chat": ref_schema(REF_CHAT), "doc": ref_schema(sorted(glob.glob(str(REF_DOC_DIR / "*.parquet")))[0])}
    sch = {}
    for g in groups:
        kinds = {r["kind"] for r in recs[g]}
        assert len(kinds) == 1
        kind = kinds.pop()
        ok = all(pq.read_schema(r["path"]).remove_metadata().equals(ref[kind]) for r in recs[g])
        sch[g] = dict(kind=kind, schema_equal_to_reference=ok, files=len(recs[g]), rows=sum(r["rows"] for r in recs[g]))
        assert ok, g
        assert len(recs[g]) >= 128 or os.environ.get("LC_TEST"), (g, len(recs[g]))
    # reader check: trainer column choice + chat re-render on 16 random rows per group
    ns, tok, rrec = C.load_renderer()
    rng = random.Random(SEED)
    rc = {}
    for g in groups:
        kind = sch[g]["kind"]
        n_ok = 0
        for r in rng.sample(recs[g], min(8, len(recs[g]))):
            pf = pq.ParquetFile(r["path"])
            t = pf.read_row_group(rng.randrange(pf.num_row_groups))
            for i in rng.sample(range(t.num_rows), min(2, t.num_rows)):
                row = t.slice(i, 1).to_pylist()[0]
                if kind == "chat":
                    rd = C.render_pair(ns, tok, row["messages"])
                    ids = tok.encode(rd[2], add_special_tokens=False)
                    assert rd[2] == row["text_chatml"] and len(ids) == row["total_tokens"], (g, row["id"])
                    assert rd[2][:row["answer_char_start"]] == rd[1]
                else:
                    assert isinstance(row["text"], str) and row["text"].strip()
                n_ok += 1
        rc[g] = n_ok
    for g in groups:
        for r in recs[g]:
            os.chmod(r["path"], 0o444)
    # authoritative copies of this build's lines: manifest_lanacode_pool.tsv / sha256_lanacode_pool.txt. The shared
    # manifest_new_groups.tsv (other agents may write it too, e.g. exec/lx_pack.py) is merged: foreign lines are kept.
    man = OUT / "manifest_lanacode_pool.tsv"
    shaf = OUT / "sha256_lanacode_pool.txt"
    body = "".join(f"{g}\t{r['path']}\n" for g in groups for r in sorted(recs[g], key=lambda x: x["path"]))
    shab = "".join(f"{r['sha256']}  {r['path']}\n" for g in groups for r in sorted(recs[g], key=lambda x: x["path"]))
    for p, txt in ((man, body), (shaf, shab)):
        tmp = p.with_name(p.name + ".tmp"); tmp.write_text(txt); os.replace(tmp, p)
    shared = OUT / "manifest_new_groups.tsv"
    foreign = []
    if shared.exists():
        foreign = [l for l in shared.read_text().splitlines(keepends=True) if l.strip() and l.split("\t")[0] not in set(groups)]
    tmp = shared.with_name(shared.name + ".tmp.lc"); tmp.write_text("".join(foreign) + body); os.replace(tmp, shared)
    per_group_lines = OUT / "manifests"
    per_group_lines.mkdir(exist_ok=True)
    for g in groups:
        (per_group_lines / f"{g}_lines.tsv").write_text("".join(f"{g}\t{r['path']}\n" for r in sorted(recs[g], key=lambda x: x["path"])))
    rec = dict(utc=now(), groups=sch, reader_check_rows=rc, render=rrec, collisions=coll, manifest=str(man), manifest_sha256=C.sha_file(man),
               shared_manifest=str(shared), shared_manifest_foreign_lines_kept=len(foreign),
               sha256_file=str(shaf), files=sum(len(v) for v in recs.values()),
               bytes=sum(r["bytes"] for v in recs.values() for r in v))
    ajson(SUM / "finalize.json", rec)
    ajson(OUT / "receipts_files.json", {g: recs[g] for g in groups})
    for g in groups:
        os.chmod(OUT / g, 0o555)
    print(json.dumps({k: v for k, v in rec.items() if k != "render"})[:4000], flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stages")
    ap.add_argument("--procs", type=int, default=8)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    for st in a.stages.split(","):
        t0 = time.time()
        print(json.dumps(dict(event="stage_start", stage=st, utc=now())), flush=True)
        globals()["stage_" + st](a)
        print(json.dumps(dict(event="stage_end", stage=st, s=round(time.time() - t0, 1), utc=now())), flush=True)


if __name__ == "__main__":
    main()
