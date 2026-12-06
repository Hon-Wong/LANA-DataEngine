"""L3 execution check for languages the original l3_verify.py does not run (Claude 2026-11-02). Same per-item sandbox as
l3_verify.run (own work dir under /dev/shm, own process group, RLIMIT_CPU 10 s, AS 2 GiB, FSIZE 50 MB, 20 s wall, minimal
env) plus an unprivileged user + network + mount namespace (no network; private /tmp = the item's work dir). Keep rule as the original: status pass =
exit code 0 and at least one check in the test.
  java  solution and test as separate .java files (file name = public type, else Sol/Main), javac (60 s) then java -ea
        on the test's main class (openjdk 11 module; small heap, serial GC, one active processor)
  sh    solution + test as one bash script
Toolchains absent on the compute nodes (node, go, rustc, php, Rscript, dotnet; ruby test/unit) are not run.
Pilot: python l3_verify_ext.py --pilot N --langs java sh  (stratified sample, fixed seed) -> JSON summary on stdout."""
import argparse, glob, json, os, random, re, shutil, sys, tempfile, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, "/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/code_eval")
import l3_verify as V  # noqa: E402  (limits, run: the original sandbox)

L3 = V.L3
JH = "/leonardo/prod/spack/5.2/install/0.21/linux-rhel8-icelake/gcc-8.5.0/openjdk-11.0.20.1_1-az5t54alcubudjbebkvu7uqusjd2sawj"
JAVAC, JAVA = JH + "/bin/javac", JH + "/bin/java"
JOPT = ["-XX:-UsePerfData", "-Xmx256m", "-Xss2m", "-XX:+UseSerialGC", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
        "-XX:ReservedCodeCacheSize=48m", "-XX:CompressedClassSpaceSize=64m", "-Xshare:auto"]
# user + network + mount namespace; the item's own work dir (TMPDIR, under /dev/shm) is bind-mounted over /tmp inside it,
# so tests that write absolute /tmp paths (and JVM hsperfdata) never touch the node's /tmp (Claude 2026-11-02 fix)
NS = ["/usr/bin/unshare", "-Urnm", "--propagation", "private", "/usr/bin/bash", "-c",
      'mount --bind "$TMPDIR" /tmp && exec "$@"', "l3x"]
CHECKS = {"java": re.compile(r"\bassert\b|AssertionError|assertEquals|assertTrue|assertThat"),
          "sh": re.compile(r"\bassert\w*|\bexit 1\b|\|\|\s*\{|\[\[.*\]\]\s*\|\||\btest\s+")}
PUB = re.compile(r"^\s*public\s+(?:final\s+|abstract\s+|sealed\s+)*(?:class|interface|enum|record)\s+(\w+)", re.M)
MAINCLS = re.compile(r"(?:class|record)\s+(\w+)[^{]*\{(?:(?!\b(?:class|record)\s+\w+).)*?static\s+void\s+main\s*\(", re.S)



def _rmtree(d):
    """remove an item work dir; tests can create ~1000-level nested trees that shutil.rmtree cannot recurse into."""
    try:
        shutil.rmtree(d)
    except Exception:
        import subprocess
        subprocess.run(["/usr/bin/rm", "-rf", "--one-file-system", d], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)

def check(item):
    lang, sol, test = item["lang"], item["solution"] or "", item["test"] or ""
    n_assert = len(CHECKS[lang].findall(test))
    base = os.environ.get("TMPDIR") or ""
    if not base or base == "/tmp" or base.startswith("/tmp/"):
        base = "/dev/shm/l3x_" + os.environ.get("SLURM_JOB_ID", "x")
    os.makedirs(base, exist_ok=True)
    d = tempfile.mkdtemp(prefix="l3x_", dir=base)
    head = {k: item[k] for k in ("uuid", "lang", "file")}
    try:
        if lang == "sh":
            open(f"{d}/prog.sh", "w").write(sol + "\n\n" + test + "\n")
            stage = "run"
            rc, err, out, to, sec = V.run(NS + ["/usr/bin/bash", "prog.sh"], d, 20)
        else:
            ps, pt = PUB.findall(sol), PUB.findall(test)
            fs = (ps[0] if ps else "Sol") + ".java"
            ft = (pt[0] if pt else "Main") + ".java"
            if ft == fs:
                ft = "Main.java" if fs != "Main.java" else "Test.java"
            open(f"{d}/{fs}", "w").write(sol + "\n")
            open(f"{d}/{ft}", "w").write(test + "\n")
            m = MAINCLS.findall(test)
            main = m[-1] if m else ft[:-5]
            stage = "compile"
            rc, err, out, to, sec = V.run(NS + [JAVAC, "-J-XX:-UsePerfData", "-J-Xmx512m", "-J-Xss2m", "-J-XX:+UseSerialGC", "-J-XX:ActiveProcessorCount=1",
                                                "-J-XX:CompressedClassSpaceSize=64m", "-J-XX:ReservedCodeCacheSize=48m",
                                                "-J-XX:TieredStopAtLevel=1", "-encoding", "UTF-8", "-nowarn", "-d", ".", fs, ft], d, 60)
            if to or rc != 0:
                return {**head, "status": "compile_error" if not to else "compile_timeout", "n_assert": n_assert,
                        "stage": stage, "rc": rc, "timed_out": to, "sec": sec, "err": err, "out": out}
            stage = "run"
            rc, err, out, to, sec2 = V.run(NS + [JAVA, "-ea"] + JOPT + ["-cp", ".", main], d, 20)
            sec = round(sec + sec2, 3)
        if to:
            st = "timeout"
        elif rc == 0:
            st = "pass" if n_assert else "no_assert_pass"
        else:
            st = "assert_fail" if ("AssertionError" in err or "assert" in err.lower()) else f"error:rc{rc}"
        ok = st in ("pass", "no_assert_pass")
        return {**head, "status": st, "n_assert": n_assert, "stage": stage, "rc": rc, "timed_out": to, "sec": sec,
                "err": err, "out": "" if ok else out}
    finally:
        _rmtree(d)


def sample(lang, n, seed):
    import pyarrow.parquet as pq
    rng = random.Random(seed)
    files = sorted(glob.glob(f"{L3}/{lang}/*.parquet"))
    items = []
    per = max(1, n // len(files)) + 1
    for f in files:
        pf = pq.ParquetFile(f)
        g = rng.randrange(pf.metadata.num_row_groups)
        t = pf.read_row_group(g, columns=["uuid", "solution", "test"]).to_pylist()
        for r in rng.sample(t, min(per, len(t))):
            items.append({**r, "lang": lang, "file": os.path.basename(f)})
    rng.shuffle(items)
    return items[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", type=int, default=300)
    ap.add_argument("--langs", nargs="+", default=["java", "sh"])
    ap.add_argument("--procs", type=int, default=15)
    a = ap.parse_args()
    if not os.environ.get("SLURM_JOB_ID"):
        sys.exit("refusing to execute dataset code outside a Slurm compute job")
    summ = {}
    for lang in a.langs:
        items = sample(lang, a.pilot, 20261102)
        t0 = time.time()
        with ProcessPoolExecutor(a.procs) as ex:
            res = list(ex.map(check, items, chunksize=2))
        wall = time.time() - t0
        c = Counter(r["status"] if not r["status"].startswith("error:") else "error" for r in res)
        secs = sorted(r["sec"] or 0 for r in res)
        summ[lang] = dict(n=len(res), pass_rate=round(100 * c["pass"] / len(res), 2), status=dict(c), wall_s=round(wall, 1),
                          items_per_s=round(len(res) / wall, 2), sec_mean=round(sum(secs) / len(secs), 2), sec_p95=secs[int(0.95 * len(secs))],
                          examples=[{k: (r[k][-300:] if isinstance(r[k], str) else r[k]) for k in ("status", "stage", "err")}
                                    for r in res if r["status"] not in ("pass",)][:4])
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
