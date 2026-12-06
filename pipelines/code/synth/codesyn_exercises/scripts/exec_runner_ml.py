"""Multi-language runner for S3 tasks, inside multipl_e_eval.sif (no network; /work and /tmp writable). Claude 623cf627 2026-11-23.

Task: id, lang (go/java/cpp/js/ts/php/csharp/sh), solution, tests. Compile and run solution+tests twice; then up to 4
text mutants of the solution (comparison / arithmetic / integer-literal changes outside string literals). A mutant counts
as killed only if it still compiles and the run fails. Keep = passed twice and >= 1 mutant killed (or no mutant possible
and the language is sh). Usage: python3 exec_runner_ml.py TASKS.jsonl RESULTS.jsonl WORKERS [TIMEOUT_S]"""
import json, multiprocessing as mp, os, re, shutil, subprocess, sys, tempfile

ENV = dict(PATH="/usr/local/go/bin:/usr/lib/go/bin:/usr/local/bin:/usr/bin:/bin", HOME="/tmp", GOCACHE="/tmp/gocache",
           GOPATH="/tmp/gopath", GO111MODULE="off", GOFLAGS="-count=1", DOTNET_CLI_HOME="/tmp", LANG="C.UTF-8")


def sh(cmd, cwd, timeout):
    try:
        r = subprocess.run(cmd, cwd=cwd, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace")[-400:]
    except subprocess.TimeoutExpired:
        return -9, "timeout"


def hoist(lines_re, *parts):
    """Move import/using/include lines of later parts to the top so one file compiles."""
    head, body = [], []
    for p in parts:
        for l in p.splitlines():
            (head if re.match(lines_re, l) else body).append(l)
    return "\n".join(dict.fromkeys(head)) + "\n\n" + "\n".join(body) + "\n"


def build(lang, sol, tests, d, timeout):
    """Returns (compiled_ok, run_argv or None, log)."""
    if lang == "go":
        os.makedirs(os.path.join(d, "src", "cand"), exist_ok=True)
        open(os.path.join(d, "src", "cand", "cand.go"), "w").write(sol)
        open(os.path.join(d, "src", "cand", "cand_test.go"), "w").write(tests)
        return True, ["go", "test", "./src/cand/"], ""  # go test compiles and runs; compile errors show as "[build failed]"
    if lang == "java":  # one file: only Main may stay public (pilot 65209737: 63/63 Java compile errors were "class Solution is public")
        demote = lambda x: re.sub(r"^(\s*)public\s+((?:final\s+|abstract\s+)*(?:class|interface|enum)\s+(?!Main\b)\w+)", r"\1\2", x, flags=re.M)
        open(os.path.join(d, "Main.java"), "w").write(hoist(r"^\s*import\s", demote(sol), tests))
        rc, log = sh(["javac", "-nowarn", "Main.java"], d, timeout)
        return rc == 0, ["java", "-ea", "Main"], log
    if lang == "cpp":
        open(os.path.join(d, "a.cpp"), "w").write(hoist(r"^\s*#\s*include\s", sol, tests))
        rc, log = sh(["g++", "-std=c++17", "-O1", "-o", "a.out", "a.cpp"], d, timeout)
        return rc == 0, ["./a.out"], log
    if lang == "js":
        open(os.path.join(d, "a.js"), "w").write(sol + "\n" + tests)
        return True, ["node", "a.js"], ""
    if lang == "ts":
        open(os.path.join(d, "a.ts"), "w").write(sol + "\n" + tests)
        rc, log = sh(["tsc", "--strict", "--target", "es2020", "--module", "commonjs", "--noEmitOnError", "a.ts"], d, timeout)
        return rc == 0, ["node", "a.js"], log
    if lang == "php":
        body = re.sub(r"^\s*<\?php", "", tests.strip())
        open(os.path.join(d, "a.php"), "w").write(sol.rstrip() + "\n" + body + "\n")
        rc, log = sh(["php", "-l", "a.php"], d, timeout)
        return rc == 0, ["php", "a.php"], log
    if lang == "csharp":
        open(os.path.join(d, "a.cs"), "w").write(hoist(r"^\s*using\s+[\w\.]+\s*;", sol, tests))
        rc, log = sh(["csc", "-nologo", "-langversion:latest", "-r:System.Numerics.dll", "-out:a.exe", "a.cs"], d, timeout)  # mcs is C# 7 only
        return rc == 0, ["mono", "a.exe"], log
    if lang == "sh":
        open(os.path.join(d, "a.sh"), "w").write(sol + "\n" + tests)
        rc, log = sh(["bash", "-n", "a.sh"], d, timeout)
        return rc == 0, ["bash", "a.sh"], log
    return False, None, "unknown lang"


def trial(lang, sol, tests, timeout):
    d = tempfile.mkdtemp(dir="/tmp")
    try:
        ok, argv, log = build(lang, sol, tests, d, timeout)
        if not ok:
            return "compile", log
        rc, log = sh(argv, d, timeout)
        if lang == "go" and ("[build failed]" in log or "[setup failed]" in log):
            return "compile", log
        return ("pass" if rc == 0 else "fail"), log
    finally:
        shutil.rmtree(d, ignore_errors=True)


STR = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`')
OPS = [(r"(?<![<>=!])<(?![<=])", "<="), (r"<=", "<"), (r"(?<![<>=!])>(?![>=])", ">="), (r">=", ">"), (r"==", "!="),
       (r"(?<![+])\+(?![+=])", "-"), (r"(?<![-])-(?![-=>])", "+"), (r"\b(\d+)\b", None)]


def mutants(sol, limit=4):
    """Single-site text mutants outside string literals (and outside comment lines)."""
    masked = STR.sub(lambda m: "\0" * len(m.group(0)), sol)
    out = []
    for pat, rep in OPS:
        for m in re.finditer(pat, masked):
            line_start = masked.rfind("\n", 0, m.start()) + 1
            line = masked[line_start:masked.find("\n", m.start()) if "\n" in masked[m.start():] else len(masked)]
            if re.match(r"\s*(//|#|\*|/\*)", line) or re.match(r"\s*#\s*include", line) or "import" in line:
                continue
            new = str(int(m.group(1)) + 1) if rep is None else rep
            out.append(sol[:m.start()] + new + sol[m.end():])
            break
        if len(out) >= limit:
            break
    return out


def check(args):
    t, timeout = args
    s1, log1 = trial(t["lang"], t["solution"], t["tests"], timeout)
    res = dict(id=t["id"], lang=t["lang"], passed=False, killed=False, status=s1, tail=log1)
    if s1 != "pass":
        return res
    s2, log2 = trial(t["lang"], t["solution"], t["tests"], timeout)
    if s2 != "pass":
        res.update(status="flaky", tail=log2)
        return res
    res["passed"] = True
    ms = mutants(t["solution"])
    res["n_mutants"], res["killed_n"], res["mutant_compile_fail"] = len(ms), 0, 0
    for m in ms:
        s, _ = trial(t["lang"], m, t["tests"], timeout)
        if s == "fail":
            res["killed_n"] += 1
            res["killed"] = True
        elif s == "compile":
            res["mutant_compile_fail"] += 1
    return res


def main():
    tasks_path, out_path, workers = sys.argv[1], sys.argv[2], int(sys.argv[3])
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 60
    os.makedirs("/tmp/gocache", exist_ok=True); os.makedirs("/tmp/gopath", exist_ok=True)
    tasks = [json.loads(l) for l in open(tasks_path)]
    with open(out_path, "w") as f, mp.Pool(workers) as pool:
        for r in pool.imap_unordered(check, [(t, timeout) for t in tasks], chunksize=1):
            f.write(json.dumps(r) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
