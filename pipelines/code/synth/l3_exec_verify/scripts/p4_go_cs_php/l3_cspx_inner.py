"""Claude 623cf627 2026-11-28. Runs INSIDE the MultiPL-E evaluation container (mono/mcs, php).
Checks UltraData-Code-L3 C# / PHP items: solution + test in one file, compiled/run with per-step timeouts and rlimits
(CPU 10 s, address space 2 GiB [mono needs more: 4 GiB], file size 50 MB), each item in its own dir under WORK, and,
when available, inside `unshare -rn` (no network). Keep rule = 11-02 Java/JS filter: exit 0 and at least one check.
usage: python3 l3_cspx_inner.py <items.jsonl> <results.jsonl> <workdir> <n_workers>
items rows: {"key", "lang" ("cs"|"php"), "code"}"""
import json, os, re, resource, shutil, signal, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

items_path, results_path, WORK, NW = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
os.makedirs(WORK, exist_ok=True)
STEP = 10.0
NS = ["unshare", "-rn"] if shutil.which("unshare") and subprocess.run(
    ["unshare", "-rn", "true"], capture_output=True).returncode == 0 else []
ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}


def limits(as_gib):
    def f():
        resource.setrlimit(resource.RLIMIT_CPU, (10, 12))
        resource.setrlimit(resource.RLIMIT_AS, (as_gib << 30, as_gib << 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (50 << 20, 50 << 20))
    return f


def run(cmd, cwd, env, as_gib, timeout=STEP):
    p = subprocess.Popen(NS + cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL, start_new_session=True, preexec_fn=limits(as_gib))
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.communicate()
        return None, b"", b"timeout"
    return p.returncode, out, err


def dec(b):
    return b.decode("utf-8", "replace") if isinstance(b, bytes) else str(b)


MCS_REFS = ["-r:System.Core.dll", "-r:System.Numerics.dll", "-r:System.Data.dll", "-r:System.Xml.Linq.dll",
            "-r:Microsoft.CSharp.dll"]


def cs(code, d):
    open(f"{d}/Program.cs", "w").write(code)
    env = dict(ENV, HOME=d)
    rc, out, err = run(["mcs", "-d:DEBUG", "-nowarn:105,168,219,414,649", *MCS_REFS, "-out:Program.exe", "Program.cs"],
                       d, env, 4, timeout=60)
    if rc != 0:
        return "compile_error", dec(err or out)[-400:]
    env = dict(env, MONO_TRACE_LISTENER="Console.Error")
    rc, out, err = run(["mono", "Program.exe"], d, env, 4)
    e = dec(err)
    if rc is None:
        return "timeout", ""
    if rc != 0 or "ASSERTION FAILED" in e or "Fail" in e or "Unhandled Exception" in e:
        return "fail", (e or dec(out))[-400:]
    return "pass", ""


def php(code, d):
    open(f"{d}/test.php", "w").write(code)
    rc, out, err = run(["php", "-d", "zend.assertions=1", "-d", "assert.exception=1", "-d", "display_errors=stderr",
                        "-f", "test.php"], d, dict(ENV, HOME=d), 2)
    if rc is None:
        return "timeout", ""
    if rc != 0:
        return "fail", (dec(err) or dec(out))[-400:]
    if re.search(r"PHP (Fatal|Warning|Parse) error|Uncaught", dec(err) + dec(out)):
        return "fail", (dec(err) or dec(out))[-400:]
    return "pass", ""


def check(it):
    d = tempfile.mkdtemp(dir=WORK)
    t0 = time.monotonic()
    try:
        st, why = (cs if it["lang"] == "cs" else php)(it["code"], d)
    except Exception as e:  # noqa: BLE001
        st, why = "error", repr(e)[:300]
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return {"key": it["key"], "status": st, "why": why, "sec": round(time.monotonic() - t0, 3)}


items = [json.loads(l) for l in open(items_path) if l.strip()]
with ThreadPoolExecutor(max_workers=NW) as ex:
    res = list(ex.map(check, items))
with open(results_path + ".tmp", "w") as f:
    for r in res:
        f.write(json.dumps(r) + "\n")
os.replace(results_path + ".tmp", results_path)
print(json.dumps({"n": len(res), "pass": sum(r["status"] == "pass" for r in res), "netns": bool(NS)}))
