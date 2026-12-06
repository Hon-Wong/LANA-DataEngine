#!/usr/bin/env python3
"""Post-execution filters + LLM judge for rewrite v2 (Claude 623cf627, 2026-11-28). Text only, nothing generated is executed.
Rules come from the blind spot-check of pilot 65416418 (rewrite_pilot_65416418/spotcheck_review.md); each is counted separately
(a row can trip several), the first hit decides the drop reason:
  F_names    every listed keep_name (meta.keep_names) is still defined in SOLUTION (seeds_rw.def_names / class_names)
  F_stub     SIMSTUB regex in SOLUTION+TESTS (simulated / stub / stand-in / "in a real ..." / placeholder / hard-coded / mock data)
  F_meta     META regex (for training, training corpus, original code/implementation/file/version, the seed, bug fix notes)
  F_think    THINK regex in SOLUTION+TESTS (Wait, / Let me / Let's compute|check|verify|re-read|see|trace / Hmm / Actually, / I think)
  F_io       IO[lang] regex in SOLUTION (network, files, stdin, environment, processes, databases)
  F_prompt   empty PROMPT block and no >= 2-line header comment at the top of SOLUTION (v2.1: the header becomes the prompt)
  F_copy     >= 25 % of SOLUTION's whitespace-token 8-grams also occur in the seed (not a rewrite)
  F_note     (v3, after the blind review of pilot 65434333: 12 of 20 judge-PASS rejects were writer notes in comments, mostly in the
             PROMPT block, which v2 did not scan) NOTE patterns in the comments of PROMPT+SOLUTION+TESTS: "original(ly)", "is replaced
             (by|with)", SOLUTION/TESTS/"appended to solution"/"requirement says", "let's"/"let me"/"-> wait", "since we cannot",
             "external modules", "we assume|need to|just|intentionally", "illustrative"/"in actual test", "we fix". On the 140 reviewed
             rows: judge-PASS reject rate 16.9 % -> 7.1 %, keeps 83 % of PASS rows (tuned on that sample; expect worse on fresh data).
  v3 also scans PROMPT for F_stub / F_meta / F_think.
Block-marker lines ("// SOLUTION" etc.) left inside the first 3 lines of a block are stripped, not dropped.
Survivors get a no-think judge request (temperature 0): seed + module + tests, answer "VERDICT: PASS" or "VERDICT: FAIL: <reason>".
Usage: filter_rw2.py filter ANALYSIS_DIR SEED_DIR GEN_JSONL OUT_DIR
       filter_rw2.py judge OUT_DIR JUDGE_GEN_JSONL      (-> final.jsonl, judge_stats.json, review_<lang>.jsonl + review_key.json)"""
import collections, json, os, random, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from seeds_rw import def_names, class_names  # noqa: E402

SIMSTUB = re.compile(r"(?i)\bsimulat\w*|\bstub(?:s|bed)?\b|\bstand-?ins?\b|\bin a real\b|\bplaceholder|\bhard-?coded\b|\bmock(?:ed)? (?:data|response|value|result|implementation)|\bdummy (?:data|value|implementation)|\bfake\b")
META = re.compile(r"(?i)for training|training (?:corpus|data|purposes)|code-training|\boriginal (?:code|implementation|file|version|source|seed|module)\b|\bthe seed\b|\bin the original\b|\bbug ?fix|\bfixed (?:a |the )?bug|\bwas buggy\b")
THINK = re.compile(r"\bWait[,.!]|\bLet me\b|\bLet's (?:compute|check|verify|re-?read|see|trace|think|recompute|recalculate|redo)|\bHmm\b|\bActually,|\bI think\b|\bOops\b|\bre-read\b")
IO = {
    "js": r"\bfetch\s*\(|XMLHttpRequest|require\(\s*['\"](?:fs|http|https|net|child_process)['\"]|process\.env|process\.argv|process\.stdin",
    "ts": r"\bfetch\s*\(|XMLHttpRequest|require\(\s*['\"](?:fs|http|https|net|child_process)['\"]|process\.env|process\.argv|process\.stdin",
    "go": r"\"net/http\"|\"os/exec\"|\"database/sql\"|os\.(?:Open|Create|ReadFile|WriteFile|Getenv|Stdin)\b|ioutil\.|http\.(?:Get|Post|ListenAndServe)|exec\.Command|\bfunc main\s*\(",
    "java": r"java\.net\.|java\.sql\.|HttpClient|HttpURLConnection|System\.in\b|System\.getenv|ProcessBuilder|Runtime\.getRuntime|new File(?:Reader|Writer|InputStream|OutputStream)\b|Files\.(?:read|write|lines)",
    "csharp": r"System\.Net\b|HttpClient|SqlConnection|Console\.Read|Environment\.GetEnvironmentVariable|Process\.Start|\bFile\.(?:Read|Write|Open|Append)",
    "php": r"\bcurl_\w+|file_get_contents\s*\(\s*['\"]https?:|\bfopen\s*\(|\bmysqli|\bnew PDO\b|\$_(?:GET|POST|SERVER|REQUEST|SESSION)\b|\b(?:shell_)?exec\s*\(|\bgetenv\s*\(",
    "cpp": r"std::cin|\bscanf\s*\(|\bfopen\s*\(|ifstream|ofstream|\bsystem\s*\(|\bpopen\s*\(|\bgetenv\s*\(|<sys/socket\.h>",
}
IO = {k: re.compile(v) for k, v in IO.items()}

JUDGE = '''You are reviewing one training document for a code model: a module rewritten from a real source file, plus its tests. The tests already pass. Decide whether the document is good training data.

FAIL it if any of these holds:
1. A function returns fixed, sample or "simulated" values instead of doing the real computation, or the module is a stub that only echoes or prints what it would do.
2. The module dropped or trivialised the original file's main logic (it now does something much simpler or unrelated under the same names).
3. The tests are vacuous: they only restate constants, only check types, or could not fail for a wrong implementation.
4. The code or comments contain the writer's deliberation, notes about "the original code", or text about training data.
5. The code still needs the network, files, environment variables, user input or a real external service to work.
6. The documentation clearly contradicts what the code does.
Otherwise PASS. Minor style issues are not a reason to fail.

Original file:
```{fence}
{seed}
```

Rewritten module:
```{fence}
{solution}
```

Tests:
```{fence}
{tests}
```

Answer with one line only: "VERDICT: PASS" or "VERDICT: FAIL: <one short reason>".'''
COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/|(?<![\w$])#[^\n!][^\n]*", re.S)
NOTE = [re.compile(p) for p in (
    r"(?i)\boriginal(?:ly)?\b",
    r"(?i)\b(?:is|are|was|were|been|get|gets)\s+replaced\b|\breplaced\s+(?:by|with)\s+(?:a |an |the )?(?:local|in-file|interface|simple|plain|pure)",
    r"\bSOLUTION\b|\bTESTS\b|(?i:\bappend(?:ed|ing)? to (?:the )?solution|\brequirement says)",
    r"(?i)\blet's\b|\blet me\b|->\s*wait\b|\bwait,",
    r"(?i)\b(?:since|as|because) we (?:can(?:not|'t)|don't have|do not have)\b|\bcannot import\b|\bexternal modules?\b",
    r"(?i)\bwe (?:assume|need to|will just|just|intentionally)\b",
    r"(?i)\billustrative\b|\bin (?:an |the )?actual (?:test|code|implementation)\b",
    r"(?i)\bwe fix\b|\bfix(?:es|ed)? the (?:bug|issue)\b")]
FENCE = {"cpp": "cpp", "java": "java", "js": "javascript", "ts": "typescript", "php": "php", "csharp": "csharp", "go": "go"}


def load(p):
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []


def grams(s, n=8):
    w = s.split()
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def strip_marks(b):
    lines = b.split("\n")
    for i in range(min(3, len(lines))):  # a marker line left inside the first lines (e.g. "<?php\n// SOLUTION")
        if re.match(r"^\s*(?://|#|/\*)?\s*(?:PROMPT|SOLUTION|TESTS)\b", lines[i]):
            del lines[i]
            break
    return "\n".join(lines)


def header_comment(sol):
    """Leading comment block of a module (after an optional <?php / shebang / package line), >= 2 lines, else ''."""
    lines = sol.split("\n")
    i = 0
    while i < len(lines) and (not lines[i].strip() or re.match(r"\s*(<\?php|#!|package\s)", lines[i])):
        i += 1
    out = []
    while i < len(lines) and re.match(r"\s*(//|/\*|\*|#(?!include|define|pragma|!))", lines[i]):
        out.append(lines[i]); i += 1
    return "\n".join(out) + "\n" if len(out) >= 2 else ""


def stage_filter(adir, seed_dir, gen, out):
    os.makedirs(out, exist_ok=True)
    seeds = {}
    for lang in FENCE:
        for s in load(os.path.join(seed_dir, "seeds_%s.jsonl" % lang)):
            seeds[s["id"]] = s
    skips = collections.Counter()
    for r in load(gen):
        if r.get("status") == "ok" and (r.get("content") or "").strip().strip("`").strip() == "SKIP":
            skips[(r.get("meta") or {}).get("lang")] += 1
    rows = load(os.path.join(adir, "kept_nothink.jsonl"))
    st = collections.defaultdict(collections.Counter)
    kept = []
    for r in rows:
        lang = r["lang"]
        if lang not in FENCE:  # sh rows of pilot 1 (dry run only)
            continue
        c = st[lang]; c["in"] += 1
        sd = seeds.get(r["id"].split("_", 1)[1], {})
        sol, tests, prompt = strip_marks(r["solution"]), strip_marks(r["tests"]), r["prompt"]
        meta = r.get("meta") or {}
        kn = meta.get("keep_names") or []
        defined = set(def_names(lang, sol)) | set(class_names(sol))
        hits = []
        if kn and not all(n in defined for n in kn):
            hits.append("F_names")
        both = prompt + "\n" + sol + "\n" + tests  # v3: PROMPT included
        if SIMSTUB.search(both):
            hits.append("F_stub")
        if META.search(both):
            hits.append("F_meta")
        if THINK.search(both):
            hits.append("F_think")
        if IO[lang].search(sol):
            hits.append("F_io")
        coms = "\n".join(m.group(0) for m in COMMENTS.finditer(both))
        if any(p.search(coms) for p in NOTE):
            hits.append("F_note")
        if not prompt.strip():  # v2.1: two-block answers -> take the SOLUTION's leading header comment as the prompt
            prompt = header_comment(sol)
            if prompt:
                c["prompt_from_header"] += 1
            else:
                hits.append("F_prompt")
        g = grams(sol)
        if sd.get("text") and g and len(g & grams(sd["text"])) / len(g) >= 0.25:
            hits.append("F_copy")
        for h in hits:
            c["hit_" + h] += 1
        if hits:
            c["drop_" + hits[0]] += 1
            continue
        c["kept"] += 1
        kept.append(dict(r, prompt=prompt, solution=sol, tests=tests, seed_text=sd.get("text", "")))
    with open(os.path.join(out, "filtered.jsonl"), "w") as f:
        for r in kept:
            f.write(json.dumps(r) + "\n")
    with open(os.path.join(out, "judge_requests.jsonl"), "w") as f:
        for r in kept:
            msg = JUDGE.format(fence=FENCE[r["lang"]], seed=r["seed_text"].rstrip(), solution=r["solution"].rstrip(), tests=r["tests"].rstrip())
            f.write(json.dumps(dict(id="j_" + r["id"], kind="judge", messages=[{"role": "user", "content": msg}], meta=dict(lang=r["lang"], rid=r["id"]))) + "\n")
    summ = {lang: dict(c, skip_answers=skips[lang]) for lang, c in sorted(st.items())}
    summ["_total"] = dict(sum((collections.Counter(v) for v in st.values()), collections.Counter()), skip_answers=sum(skips.values()))
    json.dump(summ, open(os.path.join(out, "filter_stats.json"), "w"), indent=1)
    print(json.dumps(summ["_total"]))


def stage_judge(out, jgen):
    rows = {r["id"]: r for r in load(os.path.join(out, "filtered.jsonl"))}
    verdict = {}
    for j in load(jgen):
        if j.get("status") != "ok":
            continue
        m = re.search(r"VERDICT:\s*(PASS|FAIL)\s*:?\s*(.*)", j.get("content") or "")
        verdict[j["meta"]["rid"]] = (m.group(1), m.group(2).strip()[:200]) if m else ("UNPARSED", (j.get("content") or "")[:200])
    st = collections.defaultdict(collections.Counter)
    with open(os.path.join(out, "final.jsonl"), "w") as f:
        for rid, r in rows.items():
            v = verdict.get(rid, ("MISSING", ""))
            st[r["lang"]][v[0]] += 1
            if v[0] == "PASS":
                f.write(json.dumps({k: r[k] for k in r if k != "seed_text"}) + "\n")
    json.dump({k: dict(v) for k, v in st.items()}, open(os.path.join(out, "judge_stats.json"), "w"), indent=1)
    # blinded review sample: up to 20 filtered rows per language, judge verdict kept in a separate key file
    rng = random.Random(20261129)
    key = {}
    by = collections.defaultdict(list)
    for rid, r in rows.items():
        by[r["lang"]].append(r)
    for lang, rs in sorted(by.items()):
        pick = rng.sample(rs, min(20, len(rs)))
        with open(os.path.join(out, "review_%s.jsonl" % lang), "w") as f:
            for r in pick:
                f.write(json.dumps(dict(id=r["id"], lang=lang, seed=r["seed_text"], keep_names=(r.get("meta") or {}).get("keep_names"),
                                        prompt=r["prompt"], solution=r["solution"], tests=r["tests"])) + "\n")
                key[r["id"]] = verdict.get(r["id"], ("MISSING", ""))
    json.dump(key, open(os.path.join(out, "review_key.json"), "w"), indent=1)
    print(json.dumps({k: dict(v) for k, v in st.items()}))


if __name__ == "__main__":
    if sys.argv[1] == "filter":
        stage_filter(*sys.argv[2:6])
    else:
        stage_judge(*sys.argv[2:4])
