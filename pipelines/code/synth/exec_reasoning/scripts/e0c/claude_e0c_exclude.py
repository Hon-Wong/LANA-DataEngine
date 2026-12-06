#!/usr/bin/env python3
"""Apply the E0c exclusion bundle to a new training group and write its exclusion receipt
(Claude 623cf627, 2026-11-28). CPU only. Reads every input read-only; writes only under --out
and (with --write-h-receipt) H/exclude/receipts/<group>.json.

Rule (E0c DESIGN.md section A / e0c_dedup.stage_bundle, applied to every row of the group):
  drop a row if
    repo   its `repo` column names a repository in heldout_repos.txt or reserved_repos*.txt
           (compared lower-case; groups without a repo column skip this test),
    key    its text's L2 key (xd_common.key_bytes, pinned sha) equals a held-out file's key,
    band   it shares >= 1 MinHash band key (mh.minhash_batch / band_keys, pinned sha; 14 bands
           x 8 rows) with a held-out file, at the same band index,
    id     a `;`-separated part of its `source_uid` / `id` column, in any spelling
           (e0c_unread._id_forms), is a held-out id. Held-out ids = H/exclude/heldout_source_uids*.txt
           (T3) plus the source_uid of every row of H/sol/*.parquet and H/repo_indist/*.parquet
           (SOL-L3 py/cpp, MBPP-dev, in-distribution repositories) - the last two go beyond the
           guard's rule 4, which reads only the T3 list,
    func   (execution groups only, --units-dir) its source_uid holds a function whose alpha-canonical
           AST hash (lx_build func_hash) is the hash of a function built from a held-out row: the
           closure over near-identical L3 exercises that carry another uuid.
Files without a dropped row stay where they are; a file with dropped rows is rewritten (same
schema, same row order minus the dropped rows, zstd, 256-row row groups) under
--out/<group>/<file name>, and the original must then appear in no manifest. The new manifest
--out/<group>.manifest.tsv lists `group<TAB>path` for every kept file. The receipt carries what
e0c_guard_manifest.py checks: group, ok, bundle (sha256 of every bundle file), files_sha256
(sha256 of the sorted distinct paths, one per line).

Usage:
  claude_e0c_exclude.py --group G --manifest-tsv M.tsv [--manifest-group LABEL] --out DIR
      [--text-col text] [--units-dir work/v2/units ...] [--procs 30] [--write-h-receipt]
"""
import argparse
import collections
import glob
import gzip
import hashlib
import json
import os
import sys
import time
from multiprocessing import get_context

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

E0C_SRC = os.environ.get("E0C_SRC", "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029/e0c_bits_20261115")
sys.path.insert(0, E0C_SRC)
import e0c_common as C  # noqa: E402
import e0c_select_real8 as S  # noqa: E402
import e0c_unread as U  # noqa: E402

H_DEFAULT = C.CM + "/heldout_code_20261115"
BUNDLE_FILES = ("heldout_repos.txt", "heldout_keys.npz", "heldout_bands.npy", "heldout_refs.jsonl")
BUNDLE_EXTRA_PATTERNS = ("heldout_source_uids*.txt", "heldout_files_*.txt", "reserved_repos*.txt")
_G = {}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def bundle_shas(H):
    """Exactly what e0c_guard_manifest.guard compares a receipt's `bundle` with."""
    out = {}
    for name in BUNDLE_FILES:
        p = os.path.join(H, "exclude", name)
        out[name] = sha_file(p) if os.path.exists(p) else None
    for pat in BUNDLE_EXTRA_PATTERNS:
        for p in sorted(glob.glob(os.path.join(H, "exclude", pat))):
            out[os.path.basename(p)] = sha_file(p)
    return out


def group_files_sha256(paths):
    return hashlib.sha256("".join(p + "\n" for p in sorted(set(paths))).encode("utf-8")).hexdigest()


def heldout_ids(H):
    ids, info = set(), []
    for f in sorted(glob.glob(os.path.join(H, "exclude", "heldout_source_uids*.txt"))):
        got = C.read_id_list(f)
        for x in got:
            ids |= U._id_forms(x)
        info.append({"path": f, "sha256": sha_file(f), "ids": len(got)})
    for f in sorted(glob.glob(os.path.join(H, "sol", "*.parquet")) + glob.glob(os.path.join(H, "repo_indist", "*.parquet"))):
        got = [x for x in pq.read_table(f, columns=["source_uid"]).column(0).to_pylist() if x]
        for x in got:
            for part in str(x).split(";"):
                ids |= U._id_forms(part)
        info.append({"path": f, "sha256": sha_file(f), "ids": len(got)})
    return ids, info


def init_worker(H, tools_root, repos, ids):
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    pa.set_cpu_count(1)
    mods, prov = S.load_tools(["xd_common", "neardedup", "mh"], tools_root)
    _G["X"], _G["mh"], _G["BANDS"] = mods["xd_common"], mods["mh"], int(mods["neardedup"].BANDS)
    z = np.load(os.path.join(H, "exclude", "heldout_keys.npz"), allow_pickle=False)
    _G["keys"] = set(zip(z["hi"].tolist(), z["lo"].tolist()))
    K = np.load(os.path.join(H, "exclude", "heldout_bands.npy"), allow_pickle=False)
    has = z["has_sig"].astype(bool)
    _G["bands"] = [np.unique(K[b, has]) for b in range(K.shape[0])]
    assert len(_G["bands"]) == _G["BANDS"], (K.shape, _G["BANDS"])
    _G["repos"], _G["ids"] = repos, ids


def scan_file(job):
    path, text_col = job["path"], job["text_col"]
    pf = pq.ParquetFile(path)
    names = pf.schema_arrow.names
    cols = [text_col] + [c for c in ("repo", "source_uid", "id") if c in names]
    t = pf.read(columns=cols)
    texts = [x if isinstance(x, str) else "" for x in t.column(text_col).to_pylist()]
    n = len(texts)
    reason = collections.defaultdict(set)
    if "repo" in names:
        for i, r in enumerate(t.column("repo").to_pylist()):
            if r and str(r).strip().lower() in _G["repos"]:
                reason[i].add("repo")
    drop_ids = _G["ids"]
    for c in ("source_uid", "id"):
        if c in names:
            for i, v in enumerate(t.column(c).to_pylist()):
                for part in str(v or "").split(";"):
                    if U._id_forms(part) & drop_ids:
                        reason[i].add("id")
                        break
    X = _G["X"]
    hi, lo = X.digests_to_hilo([X.key_bytes(s.encode("utf-8")) for s in texts])
    for i, kv in enumerate(zip(hi.tolist(), lo.tolist())):
        if kv in _G["keys"]:
            reason[i].add("key")
    mh = _G["mh"]
    for s0 in range(0, n, 256):
        chunk = texts[s0:s0 + 256]
        sig, has = mh.minhash_batch(chunk)
        if not has.any():
            continue
        kk = mh.band_keys(sig[has])
        idx = np.nonzero(has)[0]
        hit = np.zeros(idx.size, bool)
        for b in range(_G["BANDS"]):
            hit |= np.isin(kk[b], _G["bands"][b])
        for j in idx[hit].tolist():
            reason[s0 + j].add("band")
    return {"path": path, "rows": n, "drop": {int(i): sorted(v) for i, v in reason.items()}}


def unit_pairs(p):
    out = []
    with gzip.open(p, "rt") as f:
        for line in f:
            r = json.loads(line)
            out.append((r["uid"], r["func_hash"]))
    return out


def func_closure_ids(units_dirs, ids, procs):
    """Ids of every unit record whose function hash is the hash of a record built from a held-out id."""
    files = sorted(f for d in units_dirs for f in glob.glob(os.path.join(d, "*.jsonl.gz")))
    pairs = []
    with get_context("fork").Pool(procs) as pool:
        for got in pool.imap_unordered(unit_pairs, files, chunksize=4):
            pairs.extend(got)
    bad_h = {h for u, h in pairs if U._id_forms(u) & ids}
    extra = set()
    n_rec = 0
    for u, h in pairs:
        if h in bad_h:
            n_rec += 1
            extra |= U._id_forms(u)
    return extra, {"unit_files": len(files), "records": len(pairs), "heldout_hashes": len(bad_h), "records_with_heldout_hash": n_rec}


def rewrite(path, drop_rows, dest):
    pf = pq.ParquetFile(path)
    t = pf.read()
    keep = np.ones(t.num_rows, bool)
    keep[sorted(drop_rows)] = False
    t2 = t.filter(pa.array(keep))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".tmp"
    pq.write_table(t2, tmp, compression="zstd", row_group_size=256)
    assert pq.ParquetFile(tmp).metadata.num_rows == int(keep.sum())
    os.replace(tmp, dest)
    os.chmod(dest, 0o444)
    return {"src": path, "dest": dest, "rows_in": t.num_rows, "rows_out": int(keep.sum()), "sha256": sha_file(dest)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", required=True)
    ap.add_argument("--manifest-tsv", required=True, help="group<TAB>path lines")
    ap.add_argument("--manifest-group", default="", help="label to select in the TSV (default: --group)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--text-col", default="text")
    ap.add_argument("--units-dir", action="append", default=[])
    ap.add_argument("--closure-cache", default="", help="json file: closure ids computed once, reused by sibling groups")
    ap.add_argument("--H", default=H_DEFAULT)
    ap.add_argument("--tools-root", default=C.CM)
    ap.add_argument("--procs", type=int, default=30)
    ap.add_argument("--write-h-receipt", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    label = a.manifest_group or a.group
    paths = [l.rstrip("\n").split("\t")[1] for l in open(a.manifest_tsv) if l.strip() and l.split("\t")[0] == label]
    assert paths and len(set(paths)) == len(paths), (label, len(paths))
    H = a.H
    repos = set()
    repo_info = []
    for f in [os.path.join(H, "exclude", "heldout_repos.txt")] + sorted(glob.glob(os.path.join(H, "exclude", "reserved_repos*.txt"))):
        got = C.read_id_list(f)
        repos |= {x.strip().lower() for x in got if x.strip()}
        repo_info.append({"path": f, "sha256": sha_file(f), "repos": len(got)})
    ids, id_info = heldout_ids(H)
    closure = None
    if a.units_dir:
        if a.closure_cache and os.path.exists(a.closure_cache):
            cc = json.load(open(a.closure_cache))
            assert cc["units_dirs"] == a.units_dir and cc["base_ids_sha256"] == hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()
            extra, closure = set(cc["extra"]), cc["closure"]
        else:
            extra, closure = func_closure_ids(a.units_dir, ids, a.procs)
            closure["closure_ids"] = len(extra)
            if a.closure_cache:
                with open(a.closure_cache + ".tmp", "w") as f:
                    json.dump({"units_dirs": a.units_dir, "base_ids_sha256": hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest(),
                               "closure": closure, "extra": sorted(extra)}, f)
                os.replace(a.closure_cache + ".tmp", a.closure_cache)
        ids = ids | extra
    print(json.dumps({"event": "loaded", "group": a.group, "files": len(paths), "repos": len(repos), "ids": len(ids),
                      "closure": closure, "s": round(time.time() - t0)}), flush=True)
    jobs = [{"path": p, "text_col": a.text_col} for p in paths]
    res = []
    with get_context("fork").Pool(a.procs, initializer=init_worker, initargs=(H, a.tools_root, repos, ids)) as pool:
        for k, r in enumerate(pool.imap_unordered(scan_file, jobs, chunksize=1)):
            res.append(r)
            if k % 20 == 0 or k == len(jobs) - 1:
                print(json.dumps({"event": "scan", "done": k + 1, "of": len(jobs), "s": round(time.time() - t0)}), flush=True)
    res.sort(key=lambda r: r["path"])
    cnt = collections.Counter()
    rows = sum(r["rows"] for r in res)
    for r in res:
        for v in r["drop"].values():
            cnt["rows_dropped"] += 1
            for x in v:
                cnt["by_" + x] += 1
    os.makedirs(os.path.join(a.out, a.group), exist_ok=True)
    rewritten = []
    final = []
    for r in res:
        if r["drop"]:
            dest = os.path.join(a.out, a.group, os.path.basename(r["path"]))
            assert os.path.abspath(dest) != os.path.abspath(r["path"])
            rw = rewrite(r["path"], r["drop"].keys(), dest)
            rw["dropped"] = {str(i): v for i, v in sorted(r["drop"].items())}
            rewritten.append(rw)
            final.append(dest)
        else:
            final.append(r["path"])
    man = os.path.join(a.out, a.group + ".manifest.tsv")
    with open(man + ".tmp", "w") as f:
        for p in sorted(final):
            f.write("%s\t%s\n" % (label, p))
    os.replace(man + ".tmp", man)
    bundle = bundle_shas(H)
    rec = {"group": a.group, "ok": all(v is not None for v in bundle.values()), "bundle": bundle,
           "files_sha256": group_files_sha256(final),
           "files": len(final), "rows_in": rows, "rows_kept": rows - cnt["rows_dropped"], "counts": dict(cnt),
           "rule": "dropped rows: repo in heldout/reserved repos; exact L2 key or >= 1 band key (same band index) shared with "
                   "a held-out file; a source id in heldout_source_uids*.txt or a source_uid of H/sol, H/repo_indist; "
                   "(units-dir) any id whose function hash equals that of a held-out id",
           "manifest": man, "manifest_sha256": sha_file(man), "rewritten_files": rewritten,
           "excluded_original_files": [rw["src"] for rw in rewritten],
           "repo_lists": repo_info, "id_lists": id_info, "func_closure": closure,
           "tools_root": a.tools_root, "e0c_src": E0C_SRC, "script_sha256": sha_file(os.path.abspath(__file__)),
           "utc": now(), "seconds": round(time.time() - t0, 1), "host": os.uname()[1], "job": os.environ.get("SLURM_JOB_ID")}
    rp = os.path.join(a.out, a.group + ".exclusion_receipt.json")
    with open(rp + ".tmp", "w") as f:
        json.dump(rec, f, indent=1)
    os.replace(rp + ".tmp", rp)
    if a.write_h_receipt and rec["ok"]:
        hp = os.path.join(H, "exclude", "receipts", a.group + ".json")
        os.makedirs(os.path.dirname(hp), exist_ok=True)
        if os.path.exists(hp):
            old = json.load(open(hp))
            assert old.get("files_sha256") == rec["files_sha256"] and old.get("bundle") == rec["bundle"], ("receipt exists and differs", hp)
        else:
            with open(hp + ".tmp", "w") as f:
                json.dump({k: rec[k] for k in ("group", "ok", "bundle", "files_sha256", "files", "rows_in", "rows_kept", "counts",
                                               "rule", "manifest", "manifest_sha256", "excluded_original_files", "utc", "job")}
                          | {"full_receipt": rp}, f, indent=1)
            os.replace(hp + ".tmp", hp)
    print(json.dumps({k: rec[k] for k in ("group", "ok", "files", "rows_in", "rows_kept", "counts", "seconds")}), flush=True)


if __name__ == "__main__":
    main()
