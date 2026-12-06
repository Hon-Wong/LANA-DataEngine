"""UltraData-Code-L3 execution filter for java and sh (Claude 2026-11-02, coordinator decisions 3/4).

Per-item sandbox exactly as l3_verify_ext.check (= l3_verify limits: own process group, RLIMIT_CPU 10 s, AS 2 GiB,
FSIZE 50 MB, 20 s wall, minimal env, work dir under /dev/shm) plus user + network + mount namespace (no network; the
item's work dir is bind-mounted over /tmp, so nothing reaches the node's /tmp).
java, batched compile: a batch of up to 64 items is compiled by ONE javac (each item rewritten into its own package
p<i>: "package p<i>;" prepended to its solution and test file, so items cannot see each other), with the per-item CPU
budget scaled by the batch size (10 s x items) and the wall budget 60 s + 2 s x items. Items named in javac's error
output are compile_error; the rest are recompiled without them (at most 3 rounds, then one item at a time). Items that
declare their own package, or whose batch still fails, are checked one at a time (l3_verify_ext.check). Every test then
runs in its own sandboxed JVM (java -ea, same options as l3_verify_ext). sh: l3_verify_ext.check per item; js / go / rs: l3_verify_ext2.check per item (user-space toolchains).
Keep rule (as the original filter): status == "pass" (exit code 0 and at least one check in the test).
Outputs like l3_filter_all_v2: OUT/<lang>/<stem>__rg<k>.parquet (passing rows, all columns + n_assert),
OUT/status/<lang>/<stem>__rg<k>.{parquet,json}; units claimed with O_EXCL (several steps), done json = skip.
Modes: --validate N (pilot items: batched vs one-item-per-JVM, decisions must match) | --run | --summary"""
import argparse, glob, json, os, random, re, shutil, socket, sys, tempfile, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l3_verify_ext as E  # noqa: E402
from l3_verify_ext import _rmtree  # noqa: E402
V = E.V
OUT = "/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code-L3-verified-ext"
PKG = re.compile(r"^\s*package\s+[\w.]+\s*;", re.M)
BATCH = 64
RECHECK = os.environ.get("L3X_RECHECK", "0") == "1"


def _base():
    b = os.environ.get("TMPDIR") or ""
    if not b or b == "/tmp" or b.startswith("/tmp/"):
        b = "/dev/shm/l3x_" + os.environ.get("SLURM_JOB_ID", "x")
    os.makedirs(b, exist_ok=True)
    return b


def run_scaled(cmd, cwd, timeout, cpu_s):
    """V.run with RLIMIT_CPU raised to cpu_s (batched javac only); everything else identical."""
    import resource, subprocess, signal
    def lim():
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (50 << 20, 50 << 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    env = {"PATH": "/usr/bin:/bin", "HOME": cwd, "TMPDIR": cwd, "LANG": "C.UTF-8"}
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=lim)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, (out + err).decode("utf-8", "replace"), False, round(time.time() - t0, 3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        return None, ((out or b"") + (err or b"")).decode("utf-8", "replace"), True, round(time.time() - t0, 3)


def _files(it, i):
    sol, test = it["solution"] or "", it["test"] or ""
    ps, pt = E.PUB.findall(sol), E.PUB.findall(test)
    fs = (ps[0] if ps else "Sol") + ".java"
    ft = (pt[0] if pt else "Main") + ".java"
    if ft == fs:
        ft = "Main.java" if fs != "Main.java" else "Test.java"
    m = E.MAINCLS.findall(test)
    main = m[-1] if m else ft[:-5]
    return fs, ft, main


def java_batch(items):
    """-> list of result dicts (same keys as E.check)."""
    res = [None] * len(items)
    single = [i for i, it in enumerate(items) if PKG.search(it["solution"] or "") or PKG.search(it["test"] or "")]
    todo = [i for i in range(len(items)) if i not in set(single)]
    d = tempfile.mkdtemp(prefix="l3xb_", dir=_base())
    try:
        meta = {}
        for i in todo:
            it = items[i]
            fs, ft, main = _files(it, i)
            os.makedirs(f"{d}/p{i}", exist_ok=True)
            open(f"{d}/p{i}/{fs}", "w").write(f"package p{i};\n" + (it["solution"] or "") + "\n")
            open(f"{d}/p{i}/{ft}", "w").write(f"package p{i};\n" + (it["test"] or "") + "\n")
            meta[i] = (fs, ft, main)
        os.makedirs(f"{d}/out", exist_ok=True)
        pending, rounds = list(todo), 0
        compiled = []
        while pending and rounds < 3:
            rounds += 1
            args = [f"p{i}/{meta[i][0]}" for i in pending] + [f"p{i}/{meta[i][1]}" for i in pending]
            rc, txt, to, sec = run_scaled(E.NS + [E.JAVAC, "-J-XX:-UsePerfData", "-J-Xmx768m", "-J-Xss2m", "-J-XX:+UseSerialGC", "-J-XX:ActiveProcessorCount=1",
                                                  "-J-XX:CompressedClassSpaceSize=64m", "-J-XX:ReservedCodeCacheSize=48m",
                                                  "-J-XX:TieredStopAtLevel=1", "-encoding", "UTF-8", "-nowarn", "-Xmaxerrs", "100000",
                                                  "-d", "out"] + args, d, 60 + 2 * len(pending), 10 * len(pending))
            if rc == 0 and not to:
                compiled += pending; pending = []
                break
            if to:
                break
            bad = {int(x) for x in re.findall(r"^p(\d+)/\S+\.java:\d+: error", txt, re.M)}
            bad &= set(pending)
            if not bad:
                break
            for i in bad:
                if RECHECK:  # confirm with a single-item compile (validation mode)
                    res[i] = E.check({**items[i]})
                else:        # items live in separate packages: an error reported in p<i>'s files is p<i>'s own
                    it = items[i]
                    errs = "\n".join(l for l in txt.splitlines() if l.startswith(f"p{i}/"))
                    res[i] = {**{k: it[k] for k in ("uuid", "lang", "file")}, "status": "compile_error",
                              "n_assert": len(E.CHECKS["java"].findall(it["test"] or "")), "stage": "compile", "rc": rc,
                              "timed_out": False, "sec": sec, "err": errs[-4000:], "out": ""}
            pending = [i for i in pending if i not in bad]
            _rmtree(f"{d}/out"); os.makedirs(f"{d}/out")
        single += pending  # unresolved batch: one at a time
        for i in compiled:
            fs, ft, main = meta[i]
            it = items[i]
            n_assert = len(E.CHECKS["java"].findall(it["test"] or ""))
            rc, err, out, to, sec = V.run(E.NS + [E.JAVA, "-ea"] + E.JOPT + ["-cp", f"{d}/out", f"p{i}.{main}"], f"{d}/p{i}", 20)
            if to:
                st = "timeout"
            elif rc == 0:
                st = "pass" if n_assert else "no_assert_pass"
            else:
                st = "assert_fail" if ("AssertionError" in err or "assert" in err.lower()) else f"error:rc{rc}"
            ok = st in ("pass", "no_assert_pass")
            res[i] = {**{k: it[k] for k in ("uuid", "lang", "file")}, "status": st, "n_assert": n_assert, "stage": "run", "rc": rc,
                      "timed_out": to, "sec": sec, "err": err, "out": "" if ok else out}
    finally:
        _rmtree(d)
    for i in single:
        if res[i] is None:
            res[i] = E.check({**items[i]})
    return res


def check_batch(batch):
    if batch and batch[0]["lang"] == "java":
        return java_batch(batch)
    if batch and batch[0]["lang"] in ("js", "go", "rs"):
        import l3_verify_ext2 as E2
        return [E2.check(it) for it in batch]
    return [E.check(it) for it in batch]


def stage_validate(a):
    items = E.sample("java", a.validate, a.seed)
    t0 = time.time()
    with ProcessPoolExecutor(a.procs) as ex:
        one = list(ex.map(E.check, items, chunksize=2))
    t1 = time.time()
    bs = [items[k:k + BATCH] for k in range(0, len(items), BATCH)]
    with ProcessPoolExecutor(a.procs) as ex:
        bat = [r for rr in ex.map(check_batch, bs) for r in rr]
    t2 = time.time()
    mism = [(o["uuid"], o["status"], b["status"]) for o, b in zip(one, bat) if (o["status"] == "pass") != (b["status"] == "pass")]
    exact = sum(1 for o, b in zip(one, bat) if o["status"] == b["status"])
    res = dict(n=len(items), one_item_pass=sum(o["status"] == "pass" for o in one), batched_pass=sum(b["status"] == "pass" for b in bat),
               decision_mismatches=len(mism), mismatch_examples=mism[:10], status_identical=exact,
               one_item_s=round(t1 - t0, 1), batched_s=round(t2 - t1, 1))
    res.update(seed=a.seed, recheck=RECHECK)
    fn = f"{OUT}/validate_java_n{a.validate}_s{a.seed}_r{int(RECHECK)}.json"
    json.dump(res, open(fn + ".tmp", "w"), indent=1); os.replace(fn + ".tmp", fn)
    print(json.dumps(res, indent=1))
    sys.exit(0 if not mism else 3)


def units(langs):
    import pyarrow.parquet as pq
    us = [(lang, f, g) for lang in langs for f in sorted(glob.glob(f"{E.L3}/{lang}/*.parquet"))
          for g in range(pq.ParquetFile(f).metadata.num_row_groups)]
    random.Random(20261102).shuffle(us)
    return [u for u in us if u[0] == "sh"] + [u for u in us if u[0] != "sh"]   # sh first (small), then a mix


def claim(name, stale_h):
    p = f"{OUT}/claims/{name}"
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{socket.gethostname()} {os.environ.get('SLURM_JOB_ID')}.{os.environ.get('SLURM_STEP_ID')} {time.time():.0f}\n".encode()); os.close(fd)
        return True
    except FileExistsError:
        if time.time() - os.path.getmtime(p) > stale_h * 3600:
            os.utime(p); return True
        return False


def run_unit(lang, f, g, ex):
    import pyarrow as pa, pyarrow.parquet as pq
    stem = os.path.basename(f).rsplit(".", 1)[0] + f"__rg{g}"
    t0 = time.time()
    tbl = pq.ParquetFile(f).read_row_group(g)
    sol, tst, uu = tbl.column("solution").to_pylist(), tbl.column("test").to_pylist(), tbl.column("uuid").to_pylist()
    items = [{"uuid": u, "lang": lang, "file": os.path.basename(f), "solution": s or "", "test": t or ""} for u, s, t in zip(uu, sol, tst)]
    bs = [items[k:k + BATCH] for k in range(0, len(items), BATCH)]
    res = [r for rr in ex.map(check_batch, bs) for r in rr]
    status = [r["status"] for r in res]; nas = [r["n_assert"] for r in res]
    keep = [i for i, s in enumerate(status) if s == "pass"]
    for d in (f"{OUT}/{lang}", f"{OUT}/status/{lang}"):
        os.makedirs(d, exist_ok=True)
    kept = tbl.take(pa.array(keep, pa.int64())).append_column("n_assert", pa.array([nas[i] for i in keep], pa.int32()))
    for path, t in ((f"{OUT}/{lang}/{stem}.parquet", kept),
                    (f"{OUT}/status/{lang}/{stem}.parquet",
                     pa.table({"uuid": uu, "status": status, "n_assert": pa.array(nas, pa.int32()),
                               "stage": [r.get("stage") for r in res], "rc": pa.array([r.get("rc") for r in res], pa.int32()),
                               "timed_out": [bool(r.get("timed_out")) for r in res], "sec": pa.array([r.get("sec") for r in res], pa.float32()),
                               "err": [(r.get("err") or "")[-4000:] for r in res], "out": [(r.get("out") or "")[-1000:] for r in res]}))):
        tmp = f"{path}.tmp{os.getpid()}"
        pq.write_table(t, tmp, compression="zstd", row_group_size=4096)
        os.replace(tmp, path)
    c = Counter(s if not s.startswith("error:") else "error" for s in status)
    st = {"lang": lang, "src": f, "row_group": g, "rows": len(items), "kept": len(keep), "pass_rate": round(100 * len(keep) / max(1, len(items)), 2),
          "status": dict(c), "sec": round(time.time() - t0, 1), "host": socket.gethostname(),
          "job": f"{os.environ.get('SLURM_JOB_ID')}.{os.environ.get('SLURM_STEP_ID')}", "sandbox": "l3_verify limits + unshare -Urn",
          "java_batched_compile": lang == "java"}
    tmp = f"{OUT}/status/{lang}/{stem}.json.tmp{os.getpid()}"
    json.dump(st, open(tmp, "w")); os.replace(tmp, f"{OUT}/status/{lang}/{stem}.json")
    return st


def stage_run(a):
    if not os.environ.get("SLURM_JOB_ID"):
        sys.exit("refusing to execute dataset code outside a Slurm compute job")
    os.makedirs(f"{OUT}/claims", exist_ok=True)
    t0 = time.time(); done = 0
    with ProcessPoolExecutor(a.procs) as ex:
        for lang, f, g in units(a.langs):
            if a.deadline_min and (time.time() - t0) / 60 > a.deadline_min:
                break
            stem = os.path.basename(f).rsplit(".", 1)[0] + f"__rg{g}"
            if os.path.exists(f"{OUT}/status/{lang}/{stem}.json") or not claim(f"{lang}__{stem}", a.stale_h):
                continue
            st = run_unit(lang, f, g, ex); done += 1
            print(json.dumps(st), flush=True)
    print("WORKER_DONE units", done, f"{time.time() - t0:.0f}s", flush=True)


def stage_summary(a):
    tot = Counter(); n = Counter(); kept = Counter()
    for p in glob.glob(f"{OUT}/status/*/*.json"):
        s = json.load(open(p)); n[s["lang"]] += 1; tot[s["lang"]] += s["rows"]; kept[s["lang"]] += s["kept"]
    print(json.dumps({lang: dict(units=n[lang], rows=tot[lang], kept=kept[lang], pass_pct=round(100 * kept[lang] / max(tot[lang], 1), 2)) for lang in sorted(n)}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261102)
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--langs", nargs="+", default=["sh", "java", "js", "rs"])
    ap.add_argument("--procs", type=int, default=15)
    ap.add_argument("--deadline-min", type=float, default=0)
    ap.add_argument("--stale-h", type=float, default=3.0)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    if a.validate:
        stage_validate(a)
    elif a.run:
        stage_run(a)
    else:
        stage_summary(a)


if __name__ == "__main__":
    main()
