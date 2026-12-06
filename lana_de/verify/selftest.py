"""Verifier self-test: show that the execution environment rejects a known-wrong answer.

Each case pair uses the language's own assertion mechanism, so an environment that silently disables checks is caught:
PHP `zend.assertions=-1`, Java without `-ea`, C# `Debug.Assert` without DEBUG, C/C++ with NDEBUG, Python with `-O`.
Run it once per runtime and environment before a production run, and pass the results to `finalize(selftest=...)`.
"""
from __future__ import annotations

from .records import Env, run_program

# lang -> (filename, known-correct program, known-wrong program). The wrong one differs only in the expected value.
CASES = {
    "python": ("prog.py", "assert 1 + 1 == 2\n", "assert 1 + 1 == 3\n"),
    "php": ("prog.php", "<?php\nassert(1 + 1 === 2);\n", "<?php\nassert(1 + 1 === 3);\n"),
    "java": ("Main.java",
             "public class Main { public static void main(String[] a) { assert 1 + 1 == 2; } }\n",
             "public class Main { public static void main(String[] a) { assert 1 + 1 == 3; } }\n"),
    "csharp": ("Program.cs",
               "using System.Diagnostics;\nclass P { static void Main() { Debug.Assert(1 + 1 == 2); } }\n",
               "using System.Diagnostics;\nclass P { static void Main() { Debug.Assert(1 + 1 == 3); } }\n"),
    "cpp": ("prog.cpp", "#include <cassert>\nint main() { assert(1 + 1 == 2); }\n",
            "#include <cassert>\nint main() { assert(1 + 1 == 3); }\n"),
    "javascript": ("prog.js", "const assert = require('assert');\nassert.deepStrictEqual(1 + 1, 2);\n",
                   "const assert = require('assert');\nassert.deepStrictEqual(1 + 1, 3);\n"),
    "typescript": ("prog.ts", "import assert from 'assert';\nassert.deepStrictEqual(1 + 1, 2);\n",
                   "import assert from 'assert';\nassert.deepStrictEqual(1 + 1, 3);\n"),
    "go": ("main.go", "package main\nfunc main() { if 1+1 != 2 { panic(\"wrong\") } }\n",
           "package main\nfunc main() { if 1+1 != 3 { panic(\"wrong\") } }\n"),
    "rust": ("main.rs", "fn main() { assert_eq!(1 + 1, 2); }\n", "fn main() { assert_eq!(1 + 1, 3); }\n"),
    "shell": ("prog.sh", "[ $((1 + 1)) -eq 2 ] || exit 1\n", "[ $((1 + 1)) -eq 3 ] || exit 1\n"),
}


def selftest(lang: str, *, command, env: Env, workdir: str, verifier: str, timeout_s: float = 120, judge=None,
             cases=None):
    """Run the known-correct and known-wrong program with the production command.

    Returns a dict for verify_info.json: ok is true only if the correct program passes AND the wrong one fails.
    `command` and `judge` must be exactly what the production verifier uses.
    """
    filename, good, bad = (cases or CASES)[lang]
    kw = dict(dataset_id="selftest", pipeline="selftest", tests="", n_cases=1, n_checks=1, env=env, command=command,
              workdir=workdir, filename=filename, timeout_s=timeout_s, verifier=verifier)
    if judge is not None:
        kw["judge"] = judge
    r_good = run_program(row_id=f"selftest_{lang}_good", run_kind="main", run_index=0, program=good, **kw)
    r_bad = run_program(row_id=f"selftest_{lang}_bad", run_kind="negative_control", run_index=0, program=bad,
                        mutation="expected value 2 -> 3", **kw)
    ok = r_good["verdict"] == "pass" and r_bad["verdict"] == "fail"
    keep = ("program", "command", "exit_code", "verdict", "verdict_reason", "stdout", "stderr")
    return {"lang": lang, "ok": ok, "env": r_good["env"], "verifier": verifier,
            "known_correct": {k: r_good[k] for k in keep}, "known_wrong": {k: r_bad[k] for k in keep},
            "ts": r_bad["ts"]}
