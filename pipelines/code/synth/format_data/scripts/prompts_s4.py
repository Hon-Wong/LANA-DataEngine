"""S4 teacher prompt (Claude 623cf627, 2026-11-27): turn a verified Python function task into a stdin/stdout contest
problem with an assigned input layout (SINGLE = one test case, AtCoder style; MULTI = T test cases, Codeforces style)."""

LAYOUT = {
    "single": ("SINGLE: the input contains exactly one test case. Describe it AtCoder style: \"The input is given from Standard "
               "Input in the following format:\" followed by the format block. There is NO number of test cases anywhere."),
    "multi": ("MULTI: the first line contains an integer T (1 <= T <= 10^4), the number of test cases, followed by T test cases "
              "in the same format (Codeforces style: \"The first line contains a single integer t ... The description of the "
              "test cases follows.\")."),
}

S4 = '''You write competitive-programming problems for a code-training corpus. Below is a verified Python function with test assertions. Turn it into ONE contest problem that reads standard input and writes standard output and has exactly the same input-output behaviour as the function.

Input layout (mandatory): {layout}

Rules:
- STATEMENT: a concise description (a light story is fine), then the sections "Input", "Output", "Constraints", and one sample written exactly like this, with no code fences inside the statement: a line "Sample Input 1", a blank line, the raw input lines, a blank line, a line "Sample Output 1", a blank line, the raw output lines. The sample must be consistent with the layout. For MULTI the sample has T >= 2. Encode lists the usual contest way (a length line, then the elements space-separated on one line) and strings on their own line; state the exact output format (avoid floating-point output if possible; otherwise say "absolute or relative error at most 1e-6").
- SOLUTION: a complete Python 3 program that reads standard input and prints the answer(s). Solve the problem directly and efficiently; no prose, no debugging output, no reading of files.
- ENCODE: a Python function `encode(cases)` where `cases` is a list of argument tuples of the original function; return the full standard-input text in the problem's format. For SINGLE it is always called with exactly one tuple.
- DECODE: a Python function `expected_output(results)` where `results` is the list of the original function's return values (same order); return the exact expected standard output.

Answer with exactly four fenced code blocks in this order and nothing else. The first line of each block is a comment naming it.
```text
# STATEMENT
...
```
```python
# SOLUTION
...
```
```python
# ENCODE
...
```
```python
# DECODE
...
```

Verified Python function and tests (the original function is `{fname}`):
```python
{source}
```'''


def s4_messages(layout, fname, source):
    return [{"role": "user", "content": S4.format(layout=LAYOUT[layout], fname=fname, source=source)}]
