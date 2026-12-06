"""L3 execution check for js / go / rs (Claude 2026-11-02, coordinator decision 5): user-space toolchains (official
release tarballs, sha256-checked, under claude_toolchains_20261102 on scratch), same per-item sandbox as l3_verify
(own process group, RLIMIT_CPU 10 s, AS 2 GiB unless noted, FSIZE 50 MB, 20 s wall, minimal env, /dev/shm work dir)
plus unshare -Urn (no network).
  js  solution + test -> prog.js, node prog.js (Node 20)
  go  solution + test -> prog_test.go (+ go.mod), go test (Go 1.23; GOPROXY=off, GOTOOLCHAIN=local, per-step GOCACHE in
      /dev/shm); "package main" / import "testing" added when missing
  rs  solution + test -> prog.rs, rustc --edition 2021 (60 s), then ./prog (Rust 1.82)
Pilot: l3_verify_ext2.py --pilot 300 --langs js go rs"""
import argparse, json, os, re, shutil, sys, tempfile, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l3_verify_ext as E  # noqa: E402
from l3_verify_ext import _rmtree  # noqa: E402
V = E.V
T = "/leonardo_scratch/large/userexternal/hwang004/claude_toolchains_20261102"
NODE, GO, RUSTC = T + "/node/bin/node", T + "/go/bin/go", T + "/rust/bin/rustc"
CHECKS = {"js": re.compile(r"\bassert\b"), "go": re.compile(r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\b|\breflect\.DeepEqual\b"),
          "rs": re.compile(r"\bassert(?:_eq|_ne)?!")}


def run_env(cmd, cwd, timeout, env_extra=None, as_gib=2):
    import resource, subprocess, signal
    def lim():
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
        resource.setrlimit(resource.RLIMIT_AS, (as_gib << 30, as_gib << 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (50 << 20, 50 << 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    env = {"PATH": "/usr/bin:/bin", "HOME": cwd, "TMPDIR": cwd, "LANG": "C.UTF-8"}
    env.update(env_extra or {})
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=lim)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, err.decode("utf-8", "replace")[-4000:], out.decode("utf-8", "replace")[-1000:], False, round(time.time() - t0, 3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        return None, (err or b"").decode("utf-8", "replace")[-4000:], (out or b"").decode("utf-8", "replace")[-1000:], True, round(time.time() - t0, 3)


def check(item):
    lang, sol, test = item["lang"], item["solution"] or "", item["test"] or ""
    n_assert = len(CHECKS[lang].findall(test))
    base = os.environ.get("TMPDIR") or ""
    if not base or base == "/tmp" or base.startswith("/tmp/"):
        base = "/dev/shm/l3x_" + os.environ.get("SLURM_JOB_ID", "x")
    os.makedirs(base, exist_ok=True)
    d = tempfile.mkdtemp(prefix="l3y_", dir=base)
    head = {k: item[k] for k in ("uuid", "lang", "file")}
    try:
        stage = "run"
        if lang == "js":
            open(f"{d}/prog.js", "w").write(sol + "\n\n" + test + "\n")
            rc, err, out, to, sec = run_env(E.NS + [NODE, "--max-old-space-size=512", "prog.js"], d, 20, as_gib=4)
        elif lang == "go":
            body = sol + "\n\n" + test + "\n"
            if not re.search(r"^\s*package\s+\w+", body, re.M):
                body = "package main\n\n" + body
            if "testing" in test and not re.search(r'"testing"', body):
                body = re.sub(r"^(\s*package\s+\w+\s*\n)", r'\1\nimport "testing"\n', body, count=1, flags=re.M)
            open(f"{d}/go.mod", "w").write("module l3item\n\ngo 1.23\n")
            open(f"{d}/prog_test.go", "w").write(body)
            gc = f"{base}/gocache"
            os.makedirs(gc, exist_ok=True)
            os.makedirs(f"{d}/tmp", exist_ok=True)   # go ignores a go.mod that sits in the temp root: separate temp dir
            genv = {"GOCACHE": gc, "GOPATH": f"{d}/gopath", "GOPROXY": "off", "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=mod",
                    "GO111MODULE": "on", "CGO_ENABLED": "0", "GOMAXPROCS": "1", "TMPDIR": f"{d}/tmp"}
            stage = "compile+run"
            rc, err, out, to, sec = run_env(E.NS + [GO, "test", "-count=1", "-p=1", "."], d, 60, genv, as_gib=8)
            if rc not in (0, None) and ("[build failed]" in out or "[setup failed]" in out or "syntax error" in err):
                return {**head, "status": "compile_error", "n_assert": n_assert, "stage": "compile", "rc": rc, "timed_out": False,
                        "sec": sec, "err": (err + out)[-4000:], "out": ""}
        else:
            open(f"{d}/prog.rs", "w").write(sol + "\n\n" + test + "\n")
            stage = "compile"
            rc, err, out, to, sec = run_env(E.NS + [RUSTC, "--edition", "2021", "-C", "debuginfo=0", "-o", "prog", "prog.rs"], d, 60,
                                            {"PATH": "/usr/bin:/bin:" + T + "/rust/bin"}, as_gib=4)
            if to or rc != 0:
                return {**head, "status": "compile_error" if not to else "compile_timeout", "n_assert": n_assert, "stage": stage,
                        "rc": rc, "timed_out": to, "sec": sec, "err": err, "out": out}
            stage = "run"
            rc, err, out, to, sec2 = run_env(E.NS + ["./prog"], d, 20)
            sec = round(sec + sec2, 3)
        if to:
            st = "timeout"
        elif rc == 0:
            st = "pass" if n_assert else "no_assert_pass"
        else:
            st = "assert_fail" if re.search(r"AssertionError|assertion|panicked|--- FAIL", err + out, re.I) else f"error:rc{rc}"
        ok = st in ("pass", "no_assert_pass")
        return {**head, "status": st, "n_assert": n_assert, "stage": stage, "rc": rc, "timed_out": to, "sec": sec, "err": err,
                "out": "" if ok else out}
    finally:
        _rmtree(d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", type=int, default=300)
    ap.add_argument("--langs", nargs="+", default=["js", "go", "rs"])
    ap.add_argument("--procs", type=int, default=15)
    a = ap.parse_args()
    if not os.environ.get("SLURM_JOB_ID"):
        sys.exit("refusing to execute dataset code outside a Slurm compute job")
    summ = {}
    for lang in a.langs:
        items = E.sample(lang, a.pilot, 20261102)
        t0 = time.time()
        with ProcessPoolExecutor(a.procs) as ex:
            res = list(ex.map(check, items, chunksize=2))
        wall = time.time() - t0
        c = Counter(r["status"] if not r["status"].startswith("error:") else "error" for r in res)
        secs = sorted(r["sec"] or 0 for r in res)
        summ[lang] = dict(n=len(res), pass_rate=round(100 * c["pass"] / len(res), 2), status=dict(c), wall_s=round(wall, 1),
                          worker_s_per_item=round(wall * a.procs / len(res), 3), sec_p95=secs[int(0.95 * len(secs))],
                          examples=[{k: (r[k][-300:] if isinstance(r[k], str) else r[k]) for k in ("status", "stage", "err")}
                                    for r in res if r["status"] != "pass"][:4])
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
