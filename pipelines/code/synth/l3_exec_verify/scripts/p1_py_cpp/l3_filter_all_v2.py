#!/usr/bin/env python3
"""Claude 2026-10-10 (v2 2026-10-17: skips Codex-completed units) (Han 10-09: "正确率低的话，就只保留能通过测试的那部分"; 10-10: keep error details). Full execution filter for UltraData-Code L3
(py: 20.75M rows / 147 files / 1323 row groups; cpp: 22.6M rows / 167 files / 1503 row groups).

Unit of work = one (lang, file, row group). A worker claims a unit with O_EXCL on <out>/claims/<unit>, executes every
record's solution + test with l3_verify.check (identical sandbox and status rules as the 2000+2000 measurement: own temp
dir and process group, RLIMIT_CPU 10 s, AS 2 GiB, FSIZE 50 MB, 20 s wall; python -I; g++ -std=c++17 -O2), and writes
  <out>/<lang>/<stem>__rg<k>.parquet         passing records only, all original columns + n_assert
  <out>/status/<lang>/<stem>__rg<k>.parquet  uuid, status, n_assert, stage, rc, timed_out, sec, err (stderr tail),
                                             out (stdout tail of failures) for every record (audit / later re-filtering)
  <out>/status/<lang>/<stem>__rg<k>.json     counts, seconds
Files are written via tmp + rename; a unit whose status json exists is skipped. A claim older than --stale-h hours with
no json is considered dead and may be re-claimed, so killed jobs resume. Compute nodes only."""
import argparse, glob, json, os, socket, sys, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, "/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/code_eval")
from l3_verify import check  # noqa: E402

L3 = "/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code/data/UltraData-Code-L3"
OUT = "/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code-L3-verified"
CODEX_UNITS = "/leonardo_scratch/large/userexternal/hwang004/codex_mathcode_takeover_20261011/code_l3_original_filter_recovery_20261011/output_v1/units"


def units(langs):
    """all (lang, file, row group) units in a fixed shuffled order (seed 20261010), so that a partial run covers both
    languages and all files evenly; every worker walks the same order and skips claimed/finished units"""
    import pyarrow.parquet as pq, random
    us = [(lang, f, g) for lang in langs for f in sorted(glob.glob(f"{L3}/{lang}/*.parquet"))
          for g in range(pq.ParquetFile(f).metadata.num_row_groups)]
    random.Random(20261010).shuffle(us)
    return us


def claim(out, name, stale_h):
    p = f"{out}/claims/{name}"
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{socket.gethostname()} {os.environ.get('SLURM_JOB_ID')} {time.time():.0f}\n".encode()); os.close(fd)
        return True
    except FileExistsError:
        if time.time() - os.path.getmtime(p) > stale_h * 3600:
            os.utime(p)  # take over a dead claim (racing takers both run the unit; outputs are identical)
            return True
        return False


def run_unit(out, lang, f, g, procs):
    import pyarrow as pa, pyarrow.parquet as pq
    stem = os.path.basename(f).rsplit(".", 1)[0] + f"__rg{g}"
    t0 = time.time()
    tbl = pq.ParquetFile(f).read_row_group(g)
    sol, tst, uu = tbl.column("solution").to_pylist(), tbl.column("test").to_pylist(), tbl.column("uuid").to_pylist()
    items = [{"uuid": u, "lang": lang, "file": os.path.basename(f), "solution": s or "", "test": t or ""}
             for u, s, t in zip(uu, sol, tst)]
    with ProcessPoolExecutor(procs) as ex:
        res = list(ex.map(check, items, chunksize=8))
    status = [r["status"] for r in res]; nas = [r["n_assert"] for r in res]
    keep = [i for i, s in enumerate(status) if s == "pass"]
    for d in (f"{out}/{lang}", f"{out}/status/{lang}"):
        os.makedirs(d, exist_ok=True)
    kept = tbl.take(pa.array(keep, pa.int64())).append_column("n_assert", pa.array([nas[i] for i in keep], pa.int32()))
    for path, t in ((f"{out}/{lang}/{stem}.parquet", kept),
                    (f"{out}/status/{lang}/{stem}.parquet",
                     # Han 10-10: keep the error details of every record (stage, rc, timeout, seconds, stderr / stdout tails)
                     pa.table({"uuid": uu, "status": status, "n_assert": pa.array(nas, pa.int32()),
                               "stage": [r.get("stage") for r in res], "rc": pa.array([r.get("rc") for r in res], pa.int32()),
                               "timed_out": [bool(r.get("timed_out")) for r in res],
                               "sec": pa.array([r.get("sec") for r in res], pa.float32()),
                               "err": [r.get("err") or "" for r in res], "out": [r.get("out") or "" for r in res]}))):
        tmp = f"{path}.tmp{os.getpid()}"
        pq.write_table(t, tmp, compression="zstd", row_group_size=4096)
        os.replace(tmp, path)
    c = Counter(s if not s.startswith("error:") else "error" for s in status)
    st = {"lang": lang, "src": f, "row_group": g, "rows": len(items), "kept": len(keep),
          "pass_rate": round(100 * len(keep) / max(1, len(items)), 2), "status": dict(c),
          "sec": round(time.time() - t0, 1), "host": socket.gethostname(), "job": os.environ.get("SLURM_JOB_ID")}
    tmp = f"{out}/status/{lang}/{stem}.json.tmp{os.getpid()}"
    json.dump(st, open(tmp, "w")); os.replace(tmp, f"{out}/status/{lang}/{stem}.json")
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", nargs="+", default=["py", "cpp"])
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--procs", type=int, default=30)
    ap.add_argument("--max-units", type=int, default=0, help="stop after this many units (0 = until none left)")
    ap.add_argument("--deadline-min", type=float, default=0, help="claim no new unit after this many minutes")
    ap.add_argument("--stale-h", type=float, default=3.0)
    ap.add_argument("--summary", action="store_true", help="only aggregate existing status json (login node OK)")
    a = ap.parse_args()
    if a.summary:
        tot = Counter(); n = Counter(); kept = Counter()
        for p in glob.glob(f"{a.out}/status/*/*.json"):
            s = json.load(open(p)); n[s["lang"]] += 1; tot[s["lang"]] += s["rows"]; kept[s["lang"]] += s["kept"]
        for lang in sorted(n):
            print(lang, "units", n[lang], "rows", tot[lang], "kept", kept[lang], f"{100 * kept[lang] / tot[lang]:.2f}%")
        return
    if not os.environ.get("SLURM_JOB_ID"):
        sys.exit("refusing to execute dataset code outside a Slurm compute job")
    os.makedirs(f"{a.out}/claims", exist_ok=True)
    t0 = time.time(); done = 0
    for lang, f, g in units(a.langs):
        if a.max_units and done >= a.max_units:
            break
        if a.deadline_min and (time.time() - t0) / 60 > a.deadline_min:
            break
        stem = os.path.basename(f).rsplit(".", 1)[0] + f"__rg{g}"
        # v2 (2026-10-17 takeover): also skip units Codex already completed in its OWN recovery filter
        if (os.path.exists(f"{a.out}/status/{lang}/{stem}.json") or os.path.exists(f"{CODEX_UNITS}/{lang}__{stem}/complete.json")
                or not claim(a.out, f"{lang}__{stem}", a.stale_h)):
            continue
        st = run_unit(a.out, lang, f, g, a.procs); done += 1
        print(json.dumps(st), flush=True)
    print("WORKER_DONE units", done, f"{time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
