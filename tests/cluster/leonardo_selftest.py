"""Claude 623cf627 2026-12-06. lana_de.verify on Leonardo with the production MultiPL-E container.

For each language: the production command must accept the known-correct program and reject the known-wrong one.
Then a broken variant (checks disabled, or exit-code-only judging for mono) must be caught by the self-test.
Finally a small end-to-end run writes a verify/ directory and validates it with lana_de.verify.check.
Usage: python cluster_selftest.py <repo_dir> <out_dir>
"""
import json
import os
import re
import sys

repo, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, repo)
from lana_de.verify import Env, RecordWriter, finalize, run_program, selftest, verifier_id  # noqa: E402
from lana_de.verify import check  # noqa: E402

SIF = "/leonardo_scratch/large/userexternal/hwang004/claude_code8b_qwenproto_20261112/containers/multipl_e_eval.sif"
VER = verifier_id(__file__)
WORK = os.path.join(out, "work")
os.makedirs(WORK, exist_ok=True)
MCS_REFS = "-r:System.Core.dll -r:System.Numerics.dll -r:System.Data.dll -r:System.Xml.Linq.dll -r:Microsoft.CSharp.dll"


def sx(script):
    """bash inside the container, run directory bound and used as HOME."""
    return ["singularity", "exec", "--containall", "--bind", "{dir}", "--pwd", "{dir}", "--env", "HOME={dir}", SIF,
            "bash", "-c", script]


def mono_judge(rc, so, se, to):   # production rule of l3_cspx_inner.py: mono exits 0 on a failed Debug.Assert
    if to:
        return "timeout", "time_limit"
    if rc != 0 or "ASSERTION FAILED" in se or "Fail" in se or "Unhandled Exception" in se:
        return "fail", "assert_failed" if "ASSERTION FAILED" in se else f"exit_{rc}"
    return "pass", "exit_0"


def php_judge(rc, so, se, to):    # production rule of l3_cspx_inner.py
    if to:
        return "timeout", "time_limit"
    if rc != 0 or re.search(r"PHP (Fatal|Warning|Parse) error|Uncaught", se + so):
        return "fail", f"exit_{rc}"
    return "pass", "exit_0"


PHP_ON = "php -d zend.assertions=1 -d assert.exception=1 -d display_errors=stderr -f prog.php"
CS_RUN = f"mcs -d:DEBUG -nowarn:105,168,219,414,649 {MCS_REFS} -out:Program.exe Program.cs && " \
         "MONO_TRACE_LISTENER=Console.Error mono Program.exe"
# lang -> (production command, judge, flags, broken command, broken judge, what is broken)
LANGS = {
    "python": (sx("python3 -I prog.py"), None, "-I (no -O)", sx("python3 -O prog.py"), None, "-O"),
    "php": (sx(PHP_ON), php_judge, "zend.assertions=1 assert.exception=1",
            sx("php -d zend.assertions=-1 -f prog.php"), php_judge, "zend.assertions=-1"),
    "csharp": (sx(CS_RUN), mono_judge, "mcs -d:DEBUG; MONO_TRACE_LISTENER=Console.Error; stderr judged",
               sx(CS_RUN), None, "exit-code-only judge"),
    "java": (sx("javac Main.java && java -ea Main"), None, "java -ea", sx("javac Main.java && java Main"), None,
             "no -ea"),
    "cpp": (sx("g++ -O2 prog.cpp -o a.out && ./a.out"), None, "g++ -O2, no NDEBUG",
            sx("g++ -O2 -DNDEBUG prog.cpp -o a.out && ./a.out"), None, "-DNDEBUG"),
    "javascript": (sx("node prog.js"), None, "node", None, None, None),
    "go": (sx("GOCACHE={dir}/.gocache GOPROXY=off go run main.go"), None, "go run, GOPROXY=off", None, None, None),
    "rust": (sx("rustc main.rs -o m && ./m"), None, "rustc", None, None, None),
    "shell": (sx("bash prog.sh"), None, "bash", None, None, None),
}

res = {}
for lang, (cmd, judge, flags, bcmd, bjudge, broken) in LANGS.items():
    env = Env(image=os.path.basename(SIF), image_sha256=None, runtime=lang, runtime_version="container", flags=flags)
    st = selftest(lang, command=cmd, env=env, workdir=WORK, verifier=VER, judge=judge, timeout_s=180)
    row = {"production_ok": st["ok"], "good": st["known_correct"]["verdict"], "bad": st["known_wrong"]["verdict"],
           "bad_reason": st["known_wrong"]["verdict_reason"]}
    if not st["ok"]:
        row["stderr"] = (st["known_correct"]["stderr"] + " || " + st["known_wrong"]["stderr"])[-600:]
    if bcmd:
        b = selftest(lang, command=bcmd, env=env, workdir=WORK, verifier=VER, judge=bjudge, timeout_s=180)
        row.update({"broken": broken, "broken_caught": not b["ok"], "broken_bad_verdict": b["known_wrong"]["verdict"]})
    res[lang] = row
    print(lang, json.dumps(row), flush=True)

# end to end: two PHP rows (one correct, one wrong) with repeat and mutant, then finalize + check
env = Env(image=os.path.basename(SIF), image_sha256=None, runtime="php", runtime_version="container",
          flags="zend.assertions=1 assert.exception=1")
vd = os.path.join(out, "e2e", "verify")
w = RecordWriter(vd, prefix="w0")
rows = {"ok": ("<?php\nfunction add($a,$b){return $a+$b;}\n", "assert(add(2,3)===5);\nassert(add(-1,1)===0);\n"),
        "wrong": ("<?php\nfunction add($a,$b){return $a-$b;}\n", "assert(add(2,3)===5);\nassert(add(-1,1)===0);\n")}
for rid, (sol, tests) in rows.items():
    mut = sol.replace("+", "*") if "+" in sol else sol.replace("-", "/")
    for kind, idx, prog, m in [("main", 0, sol + tests, None), ("repeat", 1, sol + tests, None),
                               ("negative_control", 2, mut + tests, "ast:binop")]:
        w.add(run_program(row_id=rid, dataset_id="e2e_php", pipeline="selftest", run_kind=kind, run_index=idx,
                          program=prog, tests=tests, n_cases=2, n_checks=2, env=env, command=sx(PHP_ON),
                          workdir=WORK, filename="prog.php", timeout_s=60, verifier=VER, mutation=m,
                          judge=php_judge, log_dir=os.path.join(vd, "logs")))
w.close()
st = [selftest("php", command=sx(PHP_ON), env=env, workdir=WORK, verifier=VER, judge=php_judge)]
info = finalize(vd, list(rows), needs_negative_control=True, selftest=st, votes_required=0,
                votes_na_reason="environment self-test, no task statements")
errs = check.check(vd)
res["e2e"] = {"n_admitted": info["n_admitted"], "reasons": info["reasons"], "complete": not errs, "errs": errs}
print("e2e", json.dumps(res["e2e"]), flush=True)
json.dump(res, open(os.path.join(out, "cluster_selftest.json"), "w"), indent=1)
