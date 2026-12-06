"""Multi-language runner for the rewrite pilot = copy of codesyn exec_runner_ml.py (sha 1af12b95) with a different mutant generator
(Claude 623cf627 rewrite agent, 2026-11-28). build(), trial(), the pass-twice rule and the kill rule (mutant still compiles and
the run fails) are unchanged. Mutant changes, because a rewritten module is a whole file, not one function:
 1. operator sites never touch '->' (C++/PHP member access), '<-' (Go channels) or '=>' (they cannot compile or change nothing);
 2. comments are masked like string literals (// and /* */ in C-family code, # comments in sh/php), not only comment lines;
 3. '<' and '>' only where whitespace precedes them (else generic brackets), and no '-' before a letter in sh (options);
 4. up to 2 sites per operator (the first, as before, then one seeded random later site), at most 8 mutants, tried in that
    order; stop at the first kill.
v2 (Claude 623cf627, 2026-11-28 after pilot 65416418; harness fixes only, keep/kill rules unchanged):
 a. js/ts: tests that load a local module (require('./solution'), import ... from './SOLUTION') get a two-file layout: the solution
    is written under every referenced local name and the tests run from their own file (pilot: 122/128 no-think JS and 104 TS
    "cannot find module" failures came from the old one-file concatenation);
 b. cpp: quoted local includes (#include "solution.h") are dropped from the tests before concatenation;
 c. php: every <?php / ?> tag and declare(strict_types=...) statement is removed from the tests body;
 d. every command runs with stdin = /dev/null (sh scripts that read stdin timed out).
Usage: python3 exec_runner_rw2.py TASKS.jsonl RESULTS.jsonl WORKERS [TIMEOUT_S]"""
import json, multiprocessing as mp, os, random, re, shutil, subprocess, sys, tempfile, zlib

ENV = dict(PATH="/usr/local/go/bin:/usr/lib/go/bin:/usr/local/bin:/usr/bin:/bin", HOME="/tmp", GOCACHE="/tmp/gocache",
           GOPATH="/tmp/gopath", GO111MODULE="off", GOFLAGS="-count=1", DOTNET_CLI_HOME="/tmp", LANG="C.UTF-8")


def sh(cmd, cwd, timeout):
    try:
        r = subprocess.run(cmd, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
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


LOCAL_MOD = re.compile(r"""(?:require\(\s*|from\s+|import\s+)(['"])\.\/([\w.\-]+)\1""")


def local_mods(tests):
    """Local module names the tests load, extension stripped (./solution.js -> solution)."""
    return sorted({re.sub(r"\.(js|ts|cjs|mjs)$", "", m.group(2)) for m in LOCAL_MOD.finditer(tests)})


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
        tests = re.sub(r'^\s*#\s*include\s*"[^"]*"[^\n]*\n?', "", tests, flags=re.M)
        open(os.path.join(d, "a.cpp"), "w").write(hoist(r"^\s*#\s*include\s", sol, tests))
        rc, log = sh(["g++", "-std=c++17", "-O1", "-o", "a.out", "a.cpp"], d, timeout)
        return rc == 0, ["./a.out"], log
    if lang in ("js", "ts"):
        ext, mods = lang, local_mods(tests)
        if mods:
            for m in mods:
                open(os.path.join(d, m + "." + ext), "w").write(sol)
            open(os.path.join(d, "test_main." + ext), "w").write(tests)
            entry = "test_main"
        else:
            open(os.path.join(d, "a." + ext), "w").write(sol + "\n" + tests)
            entry = "a"
        if lang == "js":
            return True, ["node", entry + ".js"], ""
        rc, log = sh(["tsc", "--strict", "--target", "es2020", "--module", "commonjs", "--noEmitOnError", entry + ".ts"], d, timeout)
        return rc == 0, ["node", entry + ".js"], log
    if lang == "php":
        body = re.sub(r"<\?php|\?>", "", tests.strip())
        body = re.sub(r"^\s*declare\s*\(\s*strict_types\s*=\s*\d\s*\)\s*;", "", body, flags=re.M)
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
CCOM = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
HCOM = re.compile(r"(?:(?<=\s)|^)#[^\n]*", re.M)
OPS = [(r"(?<![<>=!-])<(?![<=-])", "<="), (r"<=(?!>)", "<"), (r"(?<![<>=!-])>(?![>=])", ">="), (r"(?<!=)>=", ">"), (r"==", "!="),
       (r"(?<![+])\+(?![+=])", "-"), (r"(?<![-<])-(?![-=>])", "+"), (r"\b(\d+)\b", None)]


def mutants(sol, lang=None, key="", limit=8):
    """Single-site text mutants outside string literals and comments: per operator the first site, then one seeded later site."""
    masked = STR.sub(lambda m: "\0" * len(m.group(0)), sol)
    if lang in ("cpp", "java", "js", "ts", "csharp", "go", "php"):
        masked = CCOM.sub(lambda m: "\0" * len(m.group(0)), masked)
    if lang in ("sh", "php"):
        masked = HCOM.sub(lambda m: "\0" * len(m.group(0)), masked)
    rng = random.Random(zlib.crc32(key.encode()))
    first, later = [], []
    for k, (pat, rep) in enumerate(OPS):
        sites = []
        for m in re.finditer(pat, masked):
            if k in (0, 2) and (m.start() == 0 or masked[m.start() - 1] not in " \t"):
                continue  # '<'/'>' glued to the left operand is almost always a generic/template bracket (List<String>, vector<int>)
            if k == 6 and lang == "sh" and re.match(r"[A-Za-z]", masked[m.end():m.end() + 1]):
                continue  # test/command options (-gt, -n, -z)
            line_start = masked.rfind("\n", 0, m.start()) + 1
            line_end = masked.find("\n", m.start())
            line = masked[line_start:line_end if line_end >= 0 else len(masked)]
            if re.match(r"\s*(//|#|\*|/\*)", line) or re.match(r"\s*#\s*include", line) or "import" in line:
                continue
            sites.append(m)
        if not sites:
            continue
        for tgt, m in ((first, sites[0]),) + (((later, rng.choice(sites[1:])),) if len(sites) > 1 else ()):
            new = str(int(m.group(1)) + 1) if rep is None else rep
            tgt.append(sol[:m.start()] + new + sol[m.end():])
    return (first + later)[:limit]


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
    ms = mutants(t["solution"], t["lang"], t["id"])
    res["n_mutants"], res["killed_n"], res["mutant_compile_fail"], res["mutants_tried"] = len(ms), 0, 0, 0
    for m in ms:
        res["mutants_tried"] += 1
        s, _ = trial(t["lang"], m, t["tests"], timeout)
        if s == "fail":
            res["killed_n"] += 1
            res["killed"] = True
            break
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
