"""Teacher prompts for code synthesis (Claude 623cf627, 2026-11-23). S1: library-call function task (BigCodeBench shape);
S2: data-manipulation question (DS-1000 shape); S3: translation of a verified Python task to another language
(HumanEval-X / MultiPL-E shape). Seeds only inspire; outputs are new tasks, checked later by execution and decontamination."""

S1 = '''You write programming exercises for a code-training corpus. The seed below is real code; use it only as a hint about which library APIs to exercise. Do not copy its logic, identifiers or strings.

Seed (uses: {libs}):
```python
{seed}
```

Write ONE new, self-contained Python task that uses {focus} in a non-trivial way (at least two distinct API calls from these libraries). Rules:
- One top-level function with a descriptive snake_case name, typed parameters, sensible defaults where natural.
- Its docstring has: a precise description (2-6 sentences: inputs, output format, edge cases), Parameters, Returns, Raises (if any), Requirements (one library per line as "- name"), and one Example in doctest form.
- Deterministic: seed randomness through a parameter; no network; files only inside a directory given as a parameter or made with tempfile; plotting uses matplotlib's Agg backend and returns the Axes/Figure instead of showing it.
- Tests: a unittest.TestCase subclass named TestCases with 5-8 test methods checking exact values or clear properties, including at least one edge case. No dependence on wall-clock time, network, or dict/set iteration order.

Answer with exactly three fenced code blocks in this order and nothing else:
```python
# PROMPT
<import statements>

<def line>
    """<docstring>"""
```
```python
# SOLUTION
<import statements>

<the complete function: def line, the same docstring, body>
```
```python
# TESTS
import unittest
<the TestCases class>
```'''

S2 = '''You write data-manipulation exercises for a code-training corpus. The seed below is real code; use it only as a hint about which {lib} features matter. Do not copy it.

Seed:
```python
{seed}
```

Write ONE new question in the style of a StackOverflow post about {lib}: a user shows a small example input and the exact output they want. Rules:
- PROBLEM: 3-10 sentences of plain prose plus the example input and desired output (as printed tables or arrays).
- CASES: three independent Python snippets. Each imports what it needs and builds the input variables (same names and structure in all three; the first one is the example from the PROBLEM). Deterministic, no files, no network.
- SOLUTION: Python code that uses only the input variables and stores the answer in a variable named `result`. It must work for any input with the same structure.
- EXPECTED: Python code that, given the same input variables, computes the correct answer independently (a plain, obviously-correct method; it must not reuse the SOLUTION's approach line by line) and stores it in `expected`.

Answer with exactly four fenced blocks in this order, then nothing else:
```text
# PROBLEM
...
```
```python
# CASES
# --- case 1 ---
...
# --- case 2 ---
...
# --- case 3 ---
...
```
```python
# SOLUTION
...
```
```python
# EXPECTED
...
```'''

LANG_RULES = {
    "go": "Go 1.18 (generics allowed), package main, standard library only, no func main. Tests: a file-level function `func TestCandidate(t *testing.T)` in package main using only the standard `testing` package (if-checks with t.Fatalf). Every import must be used.",
    "java": "Java 11 (no records, no switch expressions, no text blocks). The function is a public static method of `class Solution` (imports above the class). Tests: `public class Main { public static void main(String[] args) { ... } }` that throws AssertionError on the first failed check (do not rely on the `assert` keyword).",
    "cpp": "C++17, standard library only. The function is a free function (includes above it). Tests: `int main()` using assert from <cassert>.",
    "js": "Node.js 20, CommonJS, no packages. The function is a top-level `function`. Tests: top-level code using require('assert') (assert.deepStrictEqual / assert.strictEqual).",
    "ts": "TypeScript 5 (strict), no packages. The function is a top-level exported-free `function` with type annotations. Tests: top-level code starting with `declare var require: any; const assert = require('assert');` then assert.deepStrictEqual / assert.strictEqual calls. Must compile with tsc --strict.",
    "php": "PHP 8.1, no packages. The function is a top-level function inside `<?php`. Tests: a function `candidate_tests()` that throws Exception on the first failed check, then a call to it.",
    "csharp": "C# 8 (compiled with Roslyn csc on Mono; System, System.Collections.Generic, System.Linq, System.Numerics only). The function is a public static method of `class Problem`. Tests: `class Program { static void Main() { ... } }` that throws an Exception on the first failed check.",
    "sh": "Bash 5 with coreutils/grep/sed/awk only. The function is a bash function that reads its arguments and prints the result to stdout. Tests: lines comparing `$(fn args)` with expected strings and `exit 1` on mismatch.",
}

S3 = '''Translate the verified Python programming task below into {lang_name}. Keep the same behaviour, the same examples and the same test cases (convert values to {lang_name} types faithfully). Use {lang_name} naming conventions for the function name.

Language rules: {rules}

Python task with reference solution and tests:
```python
{source}
```

Answer with exactly three fenced code blocks in this order and nothing else. The first line of each block is a comment naming the block (PROMPT, SOLUTION, TESTS).
1. PROMPT: imports/includes, a doc comment in the language's usual style (the translated task description with one or two examples), and the function signature line ending where the body starts.
2. SOLUTION: imports/includes, the same doc comment, and the complete function definition (plus any helper it needs).
3. TESTS: the test code exactly as required by the language rules, covering the same cases as the Python tests.'''

LANG_NAME = {"go": "Go", "java": "Java", "cpp": "C++", "js": "JavaScript", "ts": "TypeScript", "php": "PHP", "csharp": "C#",
             "sh": "Bash"}
FENCE = {"go": "go", "java": "java", "cpp": "cpp", "js": "javascript", "ts": "typescript", "php": "php", "csharp": "csharp",
         "sh": "bash"}


def s1_messages(seed, libs, focus):
    return [{"role": "user", "content": S1.format(seed=seed, libs=", ".join(libs), focus=" and ".join(focus))}]


def s2_messages(seed, lib):
    return [{"role": "user", "content": S2.format(seed=seed, lib=lib)}]


def s3_messages(lang, source):
    return [{"role": "user", "content": S3.format(lang_name=LANG_NAME[lang], rules=LANG_RULES[lang], source=source)}]
