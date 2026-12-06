"""Teacher prompt v2 for the multilingual signature-preserving rewrite (Claude 623cf627, 2026-11-28, after pilot 65416418, whose
no-think rows were 51 % rejects in the blind spot-check: "simulated" stand-ins for external systems, hard-coded returns, renamed or
dropped seed names, teacher deliberation inside tests, "for training" / "original code" comments, tests importing ./solution).
Changes vs prompts_rw.py: no "code-training corpus" wording; explicit list of names to keep (seed function/class names); external
systems are handled by passing data in, never by faking results; SKIP for seeds that are only glue to an external system; comments
describe the code only; tests must not deliberate and must use SOLUTION's names directly. Language rules RW_RULES unchanged except
js/ts test lines (no require/import of the solution). Output format (three fenced blocks) unchanged."""
from prompts import FENCE, LANG_NAME, LANG_RULES  # noqa: F401  (codesyn S3 originals, copied unchanged)

RW_RULES = {
    "go": "Go 1.18 (generics allowed), standard library only. SOLUTION is `package main` (whatever the original package was) and has "
          "no `func main`. Tests: a separate file in package main with one or more file-level functions `func TestXxx(t *testing.T)` "
          "using the standard `testing` package (if-checks with t.Fatalf / t.Errorf; other standard packages such as reflect only if "
          "needed). Every import in each file must be used.",
    "java": "Java 11 (no records, no switch expressions, no text blocks), standard library only, no `package` declaration. Keep the "
            "original top-level class/interface/enum names (imports above them). SOLUTION and TESTS are compiled together as one file "
            "Main.java, so no SOLUTION class may be named `Main`. Tests: `public class Main { public static void main(String[] args) "
            "{ ... } }` that throws AssertionError on the first failed check (do not rely on the `assert` keyword).",
    "cpp": "C++17, standard library only (includes above the code). Keep the original free functions, classes and namespaces, with "
           "all definitions in this one file (no separate header). No `main` in SOLUTION. Tests: `int main()` using assert from <cassert>.",
    "js": "Node.js 20, CommonJS, no npm packages and no `import`/`export` syntax (you may end with `module.exports = { ... }`); Node "
          "built-in modules only if they need no network or files. Keep the original top-level function/class names. SOLUTION must "
          "not declare `assert`. Tests: top-level code using `const assert = require('assert');` (assert.deepStrictEqual / "
          "assert.strictEqual); they call SOLUTION's functions directly (same file), never `require('./...')`.",
    "ts": "TypeScript 5 (strict), no npm packages, no `import` statements and no Node typings (use `require` only through "
          "`declare var require: any`). Keep the original names and type signatures (interfaces, type aliases, classes, functions; "
          "`export` keywords may stay). SOLUTION and TESTS are compiled as one module with `tsc --strict --target es2020 --module "
          "commonjs`; if SOLUTION has no `export`, end it with `export {};`. SOLUTION must not declare `require` or `assert`. Tests: "
          "top-level code starting with `declare var require: any; const assert = require('assert');` then assert.deepStrictEqual / "
          "assert.strictEqual calls that use SOLUTION's names directly (same file, never `import`/`require` of the solution). Must compile with tsc --strict.",
    "php": "PHP 8.1, no Composer packages, no `namespace` declaration, no `require`/`include` of other files, and no closing `?>` tag. "
           "Keep the original function/class/method names and signatures. SOLUTION starts with `<?php`. Tests: a function "
           "`candidate_tests()` that throws Exception on the first failed check, then a call to it.",
    "csharp": "C# 8 (compiled with Roslyn csc on Mono), .NET base class library only (System, System.Collections.Generic, System.Linq, "
              "System.Text, System.Text.RegularExpressions, System.Globalization, System.Numerics); no NuGet packages, files or network. "
              "Keep the original class/struct/interface/method names and signatures (a namespace may stay). No `Main` method in "
              "SOLUTION. Tests: `class Program { static void Main() { ... } }` that throws an Exception on the first failed check.",
    "sh": "(v2: sh is not generated) Bash 5 with coreutils/grep/sed/awk only; no network and no files outside `mktemp` temporaries. Keep the original function "
          "names. The module only defines functions and variables: running it has no side effects (no top-level command that prints, "
          "reads input, exits or calls a main function). Functions read their arguments and print the result to stdout (or report "
          "through the exit status). Tests: lines comparing `$(fn args)` with expected strings and `exit 1` on mismatch.",
}

HEADER_NOTE = {"php": " (right after the opening `<?php` line)", "sh": " (after the `#!/usr/bin/env bash` line if you keep one)",
               "go": " (above `package main`)"}

RW = '''Rewrite the {lang_name} source file below into a clean, self-contained, well-documented {lang_name} module.

Requirements:
- Keep these names exactly as they are, with their parameter lists: {names}. Do not rename any of them (not even to fix a typo) and do not drop any of them. You may add small private helpers.
- Keep the file's real logic and make it run with the standard library only. Where the code uses an external system (network, database, filesystem, environment variables, processes, hardware, GUI/DOM, web or other frameworks), keep the logic and let the caller pass the data in, as parameters or through a small interface.
- Never fake results: no function may return fixed, sample or "simulated" values in place of the real computation, and no comment may say that something is simulated, stubbed or a stand-in.
- If the file is mainly glue to an external system, so that no meaningful logic is left without it, answer with the single word SKIP and nothing else.
- Fix bugs, handle edge cases and use idiomatic style.
- Comments describe what the code does: a module header plus a doc comment on each public function, class and method. No comments about the original file, your changes, bug fixes or your reasoning.
- No placeholder bodies, TODOs, "..." or omitted parts. No author names, e-mail addresses, licence text, URLs or secrets.

Language rules: {rules}

Original file:
```{fence}
{seed}
```

Unless you answer SKIP, answer with exactly three fenced code blocks in this order and nothing else. The first line of each block is a comment naming the block (PROMPT, SOLUTION, TESTS).
1. PROMPT: a short header comment (3-8 lines) describing what the module does and naming its main functions/classes.
2. SOLUTION: the complete module, starting with the same header comment{header_note}.
3. TESTS: the test program exactly as required by the language rules, with at least 5 checks of the module's behaviour against exact expected values worked out in advance, including an edge case. Tests are plain code with short labels; do not think aloud in them. TESTS is appended to SOLUTION in the same file (Go: a separate _test.go file in the same package): use SOLUTION's names directly, never import or require the solution, and do not redefine anything from it.'''


def keep_names(names, classes, cap=25):
    out = [n for n in list(dict.fromkeys(list(classes) + list(names))) if n not in ("main", "Main")]
    return out[:cap]


def rw_messages(lang, seed, names, classes):
    kn = keep_names(names, classes)
    return [{"role": "user", "content": RW.format(lang_name=LANG_NAME[lang], rules=RW_RULES[lang], fence=FENCE[lang], seed=seed.rstrip(),
                                                  header_note=HEADER_NOTE.get(lang, ""), names=", ".join("`%s`" % n for n in kn) or "(its main functions and classes)")}]
