#!/usr/bin/env python3
"""Seeds for the multilingual signature-preserving rewrite pilot (Claude 623cf627 rewrite agent, 2026-11-28; PLAN item 3a).

Sources (manifest groups of stage2_v7.txt):
  cpp/java/js/php/csharp/go/sh <- code_l2_t1_nd (UltraData-Code L2; its language/repo/rel_path columns are all None, so the
                                  language comes from the text: classify() below, high-precision markers only)
  ts                           <- code_stack_v3_train_nd, language == TypeScript, rel_path *.ts but not *.d.ts
Random files and row groups with a fixed seed. Filters (in order, reasons counted per language): banner/author/e-mail
stripping first, then 1024..8192 bytes, >= 97 % ASCII, no minified lines, not generated/vendored, not test-only,
not mostly data (string/number literals), >= 15 code lines, >= 1 function/method definition with a body.
Per-repo cap 1 for ts (L2 has no repo field). Exact duplicates (normalised whitespace) dropped.
Output: OUT/seeds_<lang>.jsonl (PER_LANG rows: id, lang, text, source_uid, group, file, names, bytes) + OUT/seed_stats.json.
v2 (Claude 623cf627, 2026-11-28 after the pilot 65416418 spot-check: 51 % of no-think rows were rejects, mostly seeds built around an
external system rewritten into "simulated" stand-ins): (1) no sh (echo stubs in both modes); (2) new reject reason external_heavy:
>= 3 matches of the per-language external-system markers EXT[lang] (network, database, filesystem, processes, environment,
hardware, web/GUI frameworks) in the code lines. Everything else unchanged.
Usage: seeds_rw2.py MANIFEST OUT_DIR [--per-lang 300] [--seed 20261128] [--procs 24]   (compute node; not on a login node)"""
import argparse, collections, hashlib, json, multiprocessing as mp, os, random, re, sys, time

import pyarrow.parquet as pq

LANGS_L2 = ["cpp", "java", "js", "php", "csharp", "go"]  # v2: sh dropped

# ---------------------------------------------------------------- language classification (L2 has no label)
PY_DEF = re.compile(r"^\s*(def|class)\s+\w+[^\n]*:\s*$", re.M)
SHEBANG_SH = re.compile(r"\A#!\s*/(?:usr/)?bin/(?:env\s+)?(?:ba)?sh\b")
GO_PKG = re.compile(r"^package\s+\w+\s*$", re.M)
CS_USING = re.compile(r"^\s*using\s+(?!namespace\b)(?:static\s+)?[A-Z][\w.]*\s*;", re.M)
CS_MARK = re.compile(r"\b(Console\.Write|static\s+void\s+Main\s*\(|\bnamespace\s+[\w.]+\s*[{;]|\{\s*get;|public\s+override\s+string\s+ToString)")
JAVA_PKG = re.compile(r"^\s*package\s+[\w.]+\s*;", re.M)
JAVA_IMP = re.compile(r"^\s*import\s+(?:static\s+)?[\w.]+(?:\.\*)?\s*;", re.M)
JAVA_MARK = re.compile(r"(System\.out\.print|public\s+static\s+void\s+main\s*\(\s*String|\bpublic\s+(?:final\s+|abstract\s+)?class\s+\w+)")
JS_LIKE = re.compile(r"(\bfunction\b|=>\s*\{|\brequire\s*\(|^\s*(?:const|let)\s+\w+\s*=|module\.exports)", re.M)
# other L2 languages that share JS markers (Rust, Kotlin, Swift, Ruby, Lua, Scala, Python imports)
NOT_JS = re.compile(r"(^\s*(?:pub\s+)?fn\s+\w+|^\s*impl\b|\blet\s+mut\b|^\s*use\s+\w+::|^\s*(?:fun|val)\s+\w+|^\s*func\s+\w+|"
                    r"^\s*end\s*$|^\s*local\s+\w+|^\s*def\s+\w+|^\s*import\s+\w+(?:\.\w+)*\s*$|^\s*object\s+\w+\s+extends)", re.M)
CPP_MARK = re.compile(r"(std::|using\s+namespace\s+std|#\s*include\s*<(?:iostream|vector|string|map|unordered_map|set|algorithm|memory|queue|"
                      r"deque|sstream|fstream|utility|functional|array|cmath|cstdint|numeric|stack|list|bitset|thread|mutex|chrono)>|"
                      r"\btemplate\s*<|\bclass\s+\w+\s*(?::\s*(?:public|private|protected)\s+\w+)?\s*\{|\bcout\b|\bnullptr\b)")
NOT_CPP = re.compile(r"(#\s*import\b|@interface\b|__global__|\bQ_OBJECT\b|#\s*include\s*[<\"](?:windows\.h|Arduino\.h|afx\w*\.h)[>\"])")
JS_MARK = re.compile(r"(\brequire\s*\(\s*['\"]|module\.exports|\bfunction\s*\*?\s*\w*\s*\(|=>|^\s*export\s+(?:default|const|function|class)\b|"
                     r"^\s*(?:const|let|var)\s+\w+\s*=)", re.M)
TS_TYPES = re.compile(r"(^\s*(?:export\s+)?(?:interface|type)\s+\w+[\s<=]|\):\s*(?:string|number|boolean|void|Promise<)|"
                      r"\b(?:private|public|protected|readonly)\s+\w+\s*:)", re.M)
JSX = re.compile(r"(\bReact\b|className=|<\/[A-Za-z][\w.]*>\s*\)?;?\s*$|\breturn\s*\(\s*<)", re.M)


def classify(t):
    head = t[:4000]
    if re.match(r"\A\s*<\?php", t) or "<?php" in head[:300]:
        return "php"
    if SHEBANG_SH.match(t):
        return "sh"
    if GO_PKG.search(head) and re.search(r"^func\s", t, re.M) and not re.search(r";\s*$", head, re.M):
        return "go"
    if PY_DEF.search(t):
        return None
    has_inc = re.search(r"^\s*#\s*include\b", head, re.M) is not None
    if not has_inc and CS_USING.search(head) and (CS_MARK.search(t) or re.search(r"\b(class|struct|interface)\s+\w+", t)) \
            and not JAVA_PKG.search(head) and not JAVA_IMP.search(head):
        return "csharp"
    if not has_inc and (JAVA_PKG.search(head) or JAVA_IMP.search(head) or JAVA_MARK.search(t)) \
            and re.search(r"\b(class|interface|enum)\s+\w+", t) and not CS_USING.search(head) and "Console.Write" not in t \
            and not JS_LIKE.search(t) and not NOT_JS.search(t):
        return "java"
    if has_inc:
        if CPP_MARK.search(t) and not NOT_CPP.search(t):
            return "cpp"
        return None
    if JS_MARK.search(t) and not NOT_JS.search(t) and not TS_TYPES.search(t) and not JSX.search(t) and not re.search(r"^\s*(?:public|private)\s+(?:static\s+)?\w", t, re.M):
        return "js"
    return None


# ---------------------------------------------------------------- function definitions (names are kept for the metric)
CTRL = {"if", "for", "while", "switch", "return", "sizeof", "catch", "foreach", "using", "lock", "fixed", "else", "do", "new",
        "throw", "typeof", "nameof", "function", "elseif", "when", "synchronized", "try", "case", "delete", "defined"}
DEF_RE = {
    "php": re.compile(r"\bfunction\s+&?(\w+)\s*\("),
    "go": re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)\s*[\[(]", re.M),
    "sh": re.compile(r"^\s*(?:function\s+([\w:.-]+)\s*(?:\(\s*\))?|([\w:.-]+)\s*\(\s*\))\s*(?:\{|$)", re.M),
    "java": re.compile(r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|native|default)\s+)*"
                       r"(?:<[^>\n]*>\s*)?[\w<>\[\],.? ]*?\b(\w+)\s*\([^;{}()]*(?:\([^()]*\)[^;{}()]*)*\)\s*(?:throws\s+[\w.,\s]+)?\s*\{", re.M),
    "csharp": re.compile(r"^\s*(?:(?:public|private|protected|internal|static|virtual|override|abstract|sealed|async|extern|unsafe|new|partial)\s+)*"
                         r"[\w<>\[\],.?() ]*?\b(\w+)\s*(?:<[^>\n]*>)?\s*\([^;{}]*\)\s*(?:where\s+[^{\n]+)?(?:\{|=>|\n\s*\{)", re.M),
    "cpp": re.compile(r"^[ \t]*(?:template\s*<[^>\n]*>\s*)?(?:[\w:<>,~]+[ \t*&]+)+?((?:\w+::)*~?\w+|operator\s*\S+?)\s*\([^;{}]*\)\s*"
                      r"(?:const\s*)?(?:noexcept\s*)?(?:override\s*)?(?:final\s*)?(?:->\s*[\w:<>]+\s*)?(?::[^;{]*)?\{", re.M),
    "js": re.compile(r"(?:\bfunction\s*\*?\s*(\w+)\s*\(|^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)|"
                     r"^[ \t]+(?:static\s+)?(?:async\s+)?(?:get\s+|set\s+)?(\w+)\s*\([^)]*\)\s*\{)", re.M),
}
DEF_RE["ts"] = re.compile(r"(?:\bfunction\s*\*?\s*(\w+)\s*(?:<[^>\n]*>)?\s*\(|^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=\n]+)?=\s*(?:async\s+)?"
                          r"(?:function\b|(?:<[^>\n]*>)?\([^)]*\)\s*(?::[^=\n]+)?=>|\w+\s*=>)|^[ \t]+(?:(?:public|private|protected|static|readonly|"
                          r"async|abstract|override)\s+)*(?:get\s+|set\s+)?(\w+)\s*(?:<[^>\n]*>)?\s*\([^)]*\)\s*(?::\s*[^{;\n]+)?\{)", re.M)
CLASS_RE = re.compile(r"\b(?:class|interface|struct|enum|trait)\s+([A-Za-z_]\w*)")


def def_names(lang, t):
    out = []
    for m in DEF_RE[lang].finditer(t):
        n = next((g for g in m.groups() if g), None)
        if n and n.split("::")[-1] not in CTRL:
            out.append(n.split("::")[-1])
    return list(dict.fromkeys(out))


def class_names(t):
    return list(dict.fromkeys(m.group(1) for m in CLASS_RE.finditer(t)))


# ---------------------------------------------------------------- cleaning and filters
LIC = re.compile(r"(?i)(copyright|licen[cs]e|\bauthor\b|@author|\(c\)\s*\d{4}|spdx|all rights reserved|permission is hereby granted|"
                 r"warranty|gnu general public|apache|mit license|redistribut)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
COMMENT_LINE = re.compile(r"^\s*(//|/\*|\*|\*/|#(?!include|define|if|endif|else|pragma|import|region|endregion|!)|<!--|-->)")


def strip_banner(lang, t):
    lines = t.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pre = []
    if lines and (lines[0].startswith("#!") or lines[0].strip().startswith("<?php")):
        pre, lines = [lines[0]], lines[1:]
    # leading comment block(s) before the first code line
    i, block = 0, []
    while i < len(lines) and (not lines[i].strip() or COMMENT_LINE.match(lines[i]) or (lang == "sh" and lines[i].lstrip().startswith("#"))):
        block.append(lines[i]); i += 1
    if LIC.search("\n".join(block)) or EMAIL.search("\n".join(block)):
        lines = lines[i:]
    out = []
    for l in lines:
        is_c = bool(COMMENT_LINE.match(l)) or (lang == "sh" and l.lstrip().startswith("#"))
        if is_c and (LIC.search(l) or EMAIL.search(l)):
            continue
        out.append(EMAIL.sub("user@example.com", l) if EMAIL.search(l) else l)
    s = "\n".join(pre + out).strip("\n") + "\n"
    return re.sub(r"\n{3,}", "\n\n", s)


GEN = re.compile(r"(?i)(auto-?generated|generated by|do not edit|@generated|code generated|this file (?:was|is) generated|"
                 r"jquery v\d|bootstrap v\d|webpack|@license|lodash\.com|swagger-codegen|protoc-gen|autogenerated)")
TEST_RE = {
    "java": re.compile(r"(@Test\b|import\s+(?:static\s+)?org\.junit|import\s+org\.testng|extends\s+TestCase\b)"),
    "csharp": re.compile(r"(\[(?:Test|TestMethod|Fact|Theory|TestFixture|TestClass)\]|using\s+NUnit|using\s+Xunit|VisualStudio\.TestTools)"),
    "js": re.compile(r"(\b(?:describe|it|test)\s*\(\s*['\"`][^\n]*(?:\n[^\n]*){0,3}\bexpect\s*\(|\bchai\b|\bjest\.)"),
    "ts": re.compile(r"(\b(?:describe|it|test)\s*\(\s*['\"`][^\n]*(?:\n[^\n]*){0,3}\bexpect\s*\(|\bjest\.|TestBed\b)"),
    "go": re.compile(r"(func\s+Test\w*\s*\(\s*\w+\s+\*testing\.T|\"testing\")"),
    "php": re.compile(r"(extends\s+\\?\w*TestCase\b|PHPUnit)"),
    "cpp": re.compile(r"(\bTEST(?:_F|_P)?\s*\(|gtest/|catch2|BOOST_AUTO_TEST|TEST_CASE\s*\()"),
    "sh": re.compile(r"(@test\b|\bbats\b|shunit2)"),
}
STR = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`[^`]*`')
TS_PATH_BAD = re.compile(r"(^|/)(node_modules|vendor|third_party|dist|build|out|generated|gen|__tests__|tests?|spec|e2e|mocks?|fixtures?)/|"
                         r"\.(d|spec|test|module|stories|config|min)\.ts$|(^|/)(environment[\w.-]*|index|main|polyfills|setupTests|test)\.ts$", re.I)
NG = re.compile(r"@(Component|NgModule|Directive)\s*\(")
_EXT_COMMON = r"https?://|\blocalhost\b|\bpassword\b|\bapi[_-]?key\b"
EXT = {  # v2: external-system markers; a seed with >= EXT_MAX matches in its code lines is rejected as external_heavy
    "java": r"java\.net\.|java\.sql\.|javax\.(?:servlet|swing|persistence)|org\.springframework|@(?:Autowired|RestController|Controller|Service|Repository|Entity|GetMapping|PostMapping|RequestMapping)\b|HttpClient|HttpURLConnection|Connection\s+\w+\s*=|DriverManager|ResultSet\b|PreparedStatement|\bSocket\b|System\.getenv|Runtime\.getRuntime|ProcessBuilder|\boshi\.|FileInputStream|FileOutputStream|FileReader|FileWriter|Files\.(?:read|write|lines|list|walk)|android\.|Scanner\s*\(\s*System\.in",
    "csharp": r"System\.Net\b|System\.Data\b|SqlConnection|SqlCommand|DbContext|HttpClient|WebRequest|\bFile\.(?:Read|Write|Open|Exists|Delete|Copy|Move|Append)|Directory\.|Environment\.(?:GetEnvironmentVariable|Exit)|Process\.Start|UnityEngine|MonoBehaviour|System\.Windows|Microsoft\.AspNetCore|\[(?:HttpGet|HttpPost|ApiController|Route)\b|Console\.ReadLine|Registry\.",
    "go": r"\"net/http\"|\"database/sql\"|\"os/exec\"|\"net\"|\"syscall\"|os\.(?:Open|Create|ReadFile|WriteFile|Getenv|Remove|MkdirAll|Stat)\b|ioutil\.|http\.(?:Get|Post|ListenAndServe|HandleFunc|NewRequest)|sql\.Open|exec\.Command|bufio\.NewReader\(os\.Stdin\)|gin\.|echo\.New|mux\.",
    "js": r"require\(\s*['\"](?:http|https|fs|net|child_process|express|mongoose|mysql2?|pg|axios|request|socket\.io|redis|aws-sdk|discord\.js|electron)['\"]|\bfetch\s*\(|XMLHttpRequest|process\.env|process\.argv|\bdocument\.|\bwindow\.|localStorage|\$\.ajax|\bapp\.(?:get|post|use|listen)\s*\(|\brouter\.(?:get|post)\s*\(|\bres\.(?:send|json|render)\s*\(",
    "ts": r"\bfetch\s*\(|HttpClient|\baxios\b|XMLHttpRequest|process\.env|\bdocument\.|\bwindow\.|localStorage|@Injectable|\bexpress\b|require\(\s*['\"](?:fs|http|https|net|child_process)['\"]|\bvscode\.|\bchrome\.",
    "php": r"mysqli|\bPDO\b|\$_(?:GET|POST|REQUEST|SERVER|SESSION|COOKIE|FILES)\b|\bcurl_\w+|file_get_contents|file_put_contents|\bfopen\s*\(|\bheader\s*\(|\bsession_start|\bwp_\w+|\$wpdb|\b(?:shell_)?exec\s*\(|\bsystem\s*\(|Illuminate\\\\|\bmail\s*\(|setcookie",
    "cpp": r"\bsocket\s*\(|\bcurl_|\bfopen\s*\(|ifstream|ofstream|<windows\.h>|\bsystem\s*\(|\bpopen\s*\(|\bQ[A-Z]\w+\b|boost::asio|\bWinMain\b|\bHANDLE\b|<sys/socket\.h>|<unistd\.h>|\bgetenv\s*\(|std::cin|\bscanf\s*\(|freopen",
}
EXT = {k: re.compile(v + "|" + _EXT_COMMON, re.I if k == "php" else 0) for k, v in EXT.items()}
EXT_MAX = 3


def reject_reason(lang, t):
    if lang not in EXT:  # v2: sh is classified but no longer used
        return "lang_dropped"
    b = len(t.encode("utf-8"))
    if b < 1024:
        return "small"
    if b > 8192:
        return "large"
    if sum(c < "\x80" for c in t) < 0.97 * len(t):
        return "non_ascii"
    lines = [l for l in t.split("\n") if l.strip()]
    if not lines or max(len(l) for l in lines) > 300 or sum(len(l) for l in lines) / len(lines) > 100:
        return "minified"
    if GEN.search(t):
        return "generated_vendored"
    if TEST_RE[lang].search(t):
        return "test_only"
    if lang in ("js",) and (t.count("document.") + t.count("$(") + t.count("jQuery")) > 5:
        return "dom_heavy"
    if lang == "ts" and NG.search(t):
        return "framework_component"
    code = [l for l in lines if not COMMENT_LINE.match(l) and not (lang == "sh" and l.lstrip().startswith("#"))]
    if len(code) < 15:
        return "few_code_lines"
    body = "\n".join(code)
    lit = sum(len(m.group(0)) for m in STR.finditer(body))
    digits = sum(c.isdigit() for c in body)
    if lit > 0.45 * len(body) or digits > 0.20 * len(body):
        return "data_like"
    if not def_names(lang, t):
        return "no_function"
    if len(EXT[lang].findall(body)) >= EXT_MAX:  # v2
        return "external_heavy"
    return None


# ---------------------------------------------------------------- sampling (files in a seeded order, ordered imap => deterministic)
def files_of(man, group):
    return [l.split("\t")[1].strip() for l in open(man) if l.startswith(group + "\t")]


def scan_file(job):
    """One parquet file, k seeded random row groups -> (passing candidates, per-language counters)."""
    f, group, k, seed = job
    rng = random.Random(seed)
    cands, st = [], collections.defaultdict(collections.Counter)
    pf = pq.ParquetFile(f)
    for rg in rng.sample(range(pf.num_row_groups), min(k, pf.num_row_groups)):
        st["_scan"]["row_groups"] += 1
        if group == "code_l2_t1_nd":
            d = pf.read_row_group(rg, columns=["text", "source_uid"]).to_pydict()
            st["_scan"]["rows"] += len(d["text"])
            rows = [(classify(t) if t and len(t) <= 40000 else None, t, u, None) for t, u in zip(d["text"], d["source_uid"])]
        else:
            m = pf.read_row_group(rg, columns=["language", "rel_path", "repo"]).to_pydict()
            st["_scan"]["rows"] += len(m["language"])
            idx = [i for i, (lg, p) in enumerate(zip(m["language"], m["rel_path"])) if lg == "TypeScript" and p and p.endswith(".ts")]
            st["ts"]["ts_files_seen"] += len(idx)
            bad = [i for i in idx if TS_PATH_BAD.search(m["rel_path"][i])]
            st["ts"]["drop_path"] += len(bad)
            idx = [i for i in idx if i not in set(bad)]
            if not idx:
                continue
            d = pf.read_row_group(rg, columns=["text", "source_uid"]).to_pydict()
            rows = [("ts", d["text"][i] or "", d["source_uid"][i], m["repo"][i]) for i in idx]
        for lang, text, uid, repo in rows:
            if lang is None:
                continue
            st[lang]["classified"] += 1
            t = strip_banner(lang, text)
            why = reject_reason(lang, t)
            if why:
                st[lang]["drop_" + why] += 1; continue
            st[lang]["pass_filters"] += 1
            cands.append(dict(lang=lang, text=t, source_uid=uid, group=group, file=os.path.basename(f), repo=repo,
                              names=def_names(lang, t), classes=class_names(t), bytes=len(t.encode())))
    return cands, st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest"); ap.add_argument("out")
    ap.add_argument("--per-lang", type=int, default=300); ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--pool", type=int, default=2, help="candidates collected per language = pool x per-lang")
    ap.add_argument("--rg-per-file", type=int, default=8); ap.add_argument("--procs", type=int, default=24)
    ap.add_argument("--max-files", type=int, default=0)
    a = ap.parse_args()
    assert os.environ.get("SLURM_JOB_ID") and not os.uname().nodename.startswith("login"), "compute node only"
    os.makedirs(a.out, exist_ok=True)
    rng = random.Random(a.seed)
    want = a.per_lang * a.pool
    cand = collections.defaultdict(list)
    stats = collections.defaultdict(collections.Counter)
    seen, repos = set(), set(); t0 = time.time()
    for group, langs in (("code_l2_t1_nd", LANGS_L2), ("code_stack_v3_train_nd", ["ts"])):
        files = files_of(a.manifest, group); rng.shuffle(files)
        if a.max_files:
            files = files[:a.max_files]
        jobs = [(f, group, a.rg_per_file, rng.randrange(1 << 30)) for f in files]
        nf = 0
        with mp.Pool(a.procs) as pool:
            for cands, st in pool.imap(scan_file, jobs, chunksize=1):
                nf += 1
                for k, c in st.items():
                    stats[k if k != "_scan" else "_scan_" + group].update(c)
                for c in cands:
                    lang = c["lang"]
                    if len(cand[lang]) >= want:
                        continue
                    h = hashlib.sha1(re.sub(r"\s+", " ", c["text"]).encode()).hexdigest()
                    if h in seen:
                        stats[lang]["drop_dup"] += 1; continue
                    if c["repo"] is not None:
                        if c["repo"] in repos:
                            stats[lang]["drop_repo_cap"] += 1; continue
                        repos.add(c["repo"])
                    seen.add(h); stats[lang]["candidate"] += 1
                    cand[lang].append(c)
                if all(len(cand[l]) >= want for l in langs):
                    break
        stats["_scan_" + group]["files"] = nf
    summary = {}
    for lang in LANGS_L2 + ["ts"]:
        pool = cand[lang]
        rng.shuffle(pool)
        pick = pool[:a.per_lang]
        with open(os.path.join(a.out, "seeds_%s.jsonl" % lang), "w") as fo:
            for r in pick:
                r["id"] = "%s_%s" % (lang, hashlib.sha1(r["source_uid"].encode()).hexdigest()[:12])
                fo.write(json.dumps(r) + "\n")
        summary[lang] = dict(picked=len(pick), pool=len(pool), mean_bytes=round(sum(r["bytes"] for r in pick) / max(1, len(pick))),
                             **stats[lang])
    for k in stats:
        if k.startswith("_scan"):
            summary[k] = dict(stats[k])
    summary["seconds"] = round(time.time() - t0)
    json.dump(summary, open(os.path.join(a.out, "seed_stats.json"), "w"), indent=1)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
