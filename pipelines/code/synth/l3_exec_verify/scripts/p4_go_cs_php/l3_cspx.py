"""Claude 623cf627 2026-11-28 (Han 「想办法数据突破」). UltraData-Code-L3 C# / PHP execution filter.
Same unit layout and keep rule as the 11-02 java/js/rs/sh pass (rawcode8k/scripts/l3ext_run.py):
units = parquet row groups, claimed with O_EXCL; passing rows (all columns + n_assert) ->
OUT/<lang>/<stem>__rg<k>.parquet, status -> OUT/status/<lang>/<stem>__rg<k>.{json,parquet}.
Execution happens in the MultiPL-E evaluation container (l3_cspx_inner.py) under /dev/shm.
Item assembly:
  cs : "using System.Diagnostics;" + using-lines hoisted from the test + solution + rest of the test
  php: solution (leading "<?php" kept, trailing "?>" dropped) + test (its own "<?php" dropped)
Keep: status pass AND at least one check in the test (cs: Debug/Trace.Assert or throw; php: assert/throw/exit(1)).
Modes: --validate N (random items per lang, report) | --run | --summary"""
import argparse, glob, json, os, random, re, shutil, socket, subprocess, sys, time
from collections import Counter

import pyarrow as pa
import pyarrow.parquet as pq

L3 = "/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code/data/UltraData-Code-L3"
OUT = "/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code-L3-verified-ext"
SIF = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112/containers/multipl_e_eval.sif"
INNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "l3_cspx_inner.py")
USING = re.compile(r"^\s*using\s+(?:static\s+)?[\w.]+(?:\s*=\s*[\w.<>, ]+)?\s*;\s*$")
CHECK = {"cs": re.compile(r"\b(?:Debug|Trace)\.Assert\b|\bthrow\b"),
         "php": re.compile(r"\bassert\s*\(|\bthrow\b|\bexit\s*\(\s*1\s*\)")}
NCHK = {"cs": re.compile(r"\b(?:Debug|Trace)\.Assert\b"), "php": re.compile(r"\bassert\s*\(|assert\w*\s*\(")}


def build(lang, sol, test):
    sol, test = sol or "", test or ""
    if lang == "cs":
        hoist, rest = [], []
        for ln in test.splitlines():
            (hoist if USING.match(ln) and not rest else rest).append(ln)
        return "using System.Diagnostics;\n" + "\n".join(hoist) + "\n" + sol + "\n\n" + "\n".join(rest) + "\n"
    s = sol.rstrip()
    if s.endswith("?>"):
        s = s[:-2]
    if not s.lstrip().startswith("<?php"):
        s = "<?php\n" + s
    t = re.sub(r"^\s*<\?php", "", test, count=1)
    if t.rstrip().endswith("?>"):
        t = t.rstrip()[:-2]
    return s + "\n\n" + t + "\n"


def base():
    b = os.environ.get("TMPDIR") or ""
    if not b or b == "/tmp" or b.startswith("/tmp/"):
        b = "/dev/shm/claude_l3cspx_" + os.environ.get("SLURM_JOB_ID", "x")
    os.makedirs(b, exist_ok=True)
    return b


def execute(items, procs, tag):
    """items: list of {"key","lang","code"} -> {key: result}"""
    wd = os.path.join(base(), tag)
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    with open(f"{wd}/items.jsonl", "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    shutil.copy(INNER, f"{wd}/inner.py")
    r = subprocess.run(["singularity", "exec", "--containall", "--cleanenv", "--workdir", wd, "-B", f"{wd}:/work", SIF,
                        "python3", "/work/inner.py", "/work/items.jsonl", "/work/results.jsonl", "/work/tmp",
                        str(procs)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("container failed: " + r.stderr[-800:])
    res = {}
    for ln in open(f"{wd}/results.jsonl"):
        x = json.loads(ln)
        res[x["key"]] = x
    info = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "{}"
    shutil.rmtree(wd, ignore_errors=True)
    return res, info


def units(langs):
    return [(lang, f, g) for lang in langs for f in sorted(glob.glob(f"{L3}/{lang}/*.parquet"))
            for g in range(pq.ParquetFile(f).metadata.num_row_groups)]


def stem(f, g):
    return os.path.basename(f)[:-8] + f"__rg{g}"


def do_unit(lang, f, g, procs):
    t0 = time.time()
    tab = pq.ParquetFile(f).read_row_group(g)
    rows = tab.to_pylist()
    items, has_check = [], {}
    for i, r in enumerate(rows):
        has_check[i] = bool(CHECK[lang].search(r.get("test") or ""))
        if has_check[i]:
            items.append({"key": i, "lang": lang, "code": build(lang, r.get("solution"), r.get("test"))})
    res, info = execute(items, procs, f"{lang}_{stem(f, g)}")
    keep = [i for i in range(len(rows)) if has_check[i] and res.get(i, {}).get("status") == "pass"]
    st = Counter(res[i]["status"] for i in res)
    st["no_check"] = sum(1 for i in has_check if not has_check[i])
    os.makedirs(f"{OUT}/{lang}", exist_ok=True)
    os.makedirs(f"{OUT}/status/{lang}", exist_ok=True)
    s = stem(f, g)
    kt = tab.take(pa.array(keep, type=pa.int64())) if keep else tab.slice(0, 0)
    nas = [len(NCHK[lang].findall(rows[i].get("test") or "")) for i in keep]
    kt = kt.append_column("n_assert", pa.array(nas, type=pa.int32()))
    pq.write_table(kt, f"{OUT}/{lang}/{s}.parquet.tmp", compression="zstd")
    os.replace(f"{OUT}/{lang}/{s}.parquet.tmp", f"{OUT}/{lang}/{s}.parquet")
    pq.write_table(pa.table({"uuid": [r.get("uuid") for r in rows],
                             "status": [res.get(i, {}).get("status", "no_check") for i in range(len(rows))],
                             "why": [res.get(i, {}).get("why", "") for i in range(len(rows))]}),
                   f"{OUT}/status/{lang}/{s}.parquet", compression="zstd")
    meta = {"lang": lang, "src": f, "row_group": g, "rows": len(rows), "kept": len(keep),
            "pass_rate": round(100 * len(keep) / max(1, len(rows)), 2), "status": dict(st),
            "sec": round(time.time() - t0, 1), "host": socket.gethostname(),
            "job": f"{os.environ.get('SLURM_JOB_ID', '')}.{os.environ.get('SLURM_PROCID', '')}",
            "sandbox": "MultiPL-E SIF --containall + rlimits + " + json.loads(info).get("netns", False) * "unshare -rn",
            "assembly": "l3_cspx.build v1", "runner": "l3_cspx.py"}
    json.dump(meta, open(f"{OUT}/status/{lang}/{s}.json.tmp", "w"))
    os.replace(f"{OUT}/status/{lang}/{s}.json.tmp", f"{OUT}/status/{lang}/{s}.json")
    return meta


def main():
    try:
        import ctypes
        ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--langs", nargs="+", default=["cs", "php"])
    ap.add_argument("--procs", type=int, default=30)
    ap.add_argument("--stale-h", type=float, default=3.0)
    a = ap.parse_args()
    if a.validate:
        rng = random.Random(a.seed)
        for lang in a.langs:
            f = rng.choice(sorted(glob.glob(f"{L3}/{lang}/*.parquet")))
            pf = pq.ParquetFile(f)
            rows = pf.read_row_group(rng.randrange(pf.metadata.num_row_groups)).to_pylist()
            rows = rng.sample(rows, min(a.validate, len(rows)))
            items = [{"key": i, "lang": lang, "code": build(lang, r.get("solution"), r.get("test"))}
                     for i, r in enumerate(rows)]
            t0 = time.time()
            res, info = execute(items, a.procs, f"validate_{lang}")
            st = Counter(x["status"] for x in res.values())
            nchk = sum(1 for r in rows if not CHECK[lang].search(r.get("test") or ""))
            print(json.dumps({"lang": lang, "n": len(rows), "status": dict(st), "no_check": nchk, "info": info,
                              "wall_s": round(time.time() - t0, 1)}), flush=True)
            fails = [(k, x) for k, x in res.items() if x["status"] != "pass"]
            for k, x in fails[:6]:
                print(f"  [{lang} {x['status']}] {x['why'][:300]!r}", flush=True)
            out = f"{OUT}/validate_{lang}_n{a.validate}_s{a.seed}.json"
            json.dump({"status": dict(st), "no_check": nchk, "results": list(res.values())}, open(out, "w"))
        return
    if a.run:
        for lang, f, g in units(a.langs):
            s = stem(f, g)
            if os.path.exists(f"{OUT}/status/{lang}/{s}.json"):
                continue
            cl = f"{OUT}/claims/{lang}/{s}"
            os.makedirs(os.path.dirname(cl), exist_ok=True)
            try:
                if os.path.exists(cl) and time.time() - os.path.getmtime(cl) > a.stale_h * 3600:
                    os.remove(cl)
                fd = os.open(cl, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{socket.gethostname()} {os.environ.get('SLURM_JOB_ID', '')}\n".encode())
                os.close(fd)
            except FileExistsError:
                continue
            m = do_unit(lang, f, g, a.procs)
            print(json.dumps(m), flush=True)
        return
    if a.summary:
        for lang in a.langs:
            js = [json.load(open(p)) for p in glob.glob(f"{OUT}/status/{lang}/*.json")]
            tot = len(units([lang]))
            rows = sum(j["rows"] for j in js)
            kept = sum(j["kept"] for j in js)
            print(json.dumps({"lang": lang, "units_done": len(js), "units_total": tot, "rows": rows, "kept": kept,
                              "pass_rate": round(100 * kept / max(1, rows), 2)}))


if __name__ == "__main__":
    main()
