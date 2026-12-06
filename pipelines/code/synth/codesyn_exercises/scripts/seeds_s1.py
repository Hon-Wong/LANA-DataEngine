#!/usr/bin/env python3
"""S1/S2 seed extraction (Claude 623cf627, 2026-11-23). Read-only over LANA-Coder code-doc groups.

Finds top-level Python functions (6-60 lines) in real code that reference names imported from the target libraries
(the library set of BigCodeBench / DS-1000: only library names are used, never benchmark content). Each seed keeps the import
lines it needs plus the function source. Seeds only inspire new teacher-written tasks; they are not training text.
Diversity caps: per library-combination and per library. Output jsonl rows: id, libs, code, group, file, row.

Usage: seeds_s1.py MANIFEST_TXT OUT_JSONL MAX_SEEDS [WORKERS] [GROUPS_CSV]"""
import ast, hashlib, json, multiprocessing as mp, os, random, re, sys

LIBS = ["pandas", "numpy", "matplotlib", "random", "os", "sklearn", "re", "collections", "json", "scipy", "datetime", "itertools",
        "seaborn", "string", "csv", "math", "requests", "shutil", "glob", "hashlib", "time", "subprocess", "base64", "nltk",
        "urllib", "statistics", "pathlib", "pytz", "bs4", "sqlite3", "binascii", "io", "operator", "zipfile", "sys", "dateutil",
        "cv2", "heapq", "ast", "codecs", "socket", "statsmodels", "django", "logging", "PIL", "pickle", "rsa", "functools", "regex",
        "flask", "struct", "bisect", "inspect", "typing", "psutil", "cryptography", "ipaddress", "threading", "gzip", "smtplib",
        "http", "unicodedata", "difflib", "ctypes", "platform", "zlib", "folium", "tensorflow", "ssl", "queue", "hmac", "xlwt",
        "types", "warnings", "configparser", "wordcloud", "geopy", "multiprocessing", "email", "sympy", "docx", "openpyxl",
        "texttable", "textblob", "decimal", "xmltodict", "faker", "fnmatch", "textwrap", "tarfile", "lxml", "torch", "keras",
        "gensim", "xgboost", "uuid", "calendar", "secrets", "yaml", "html", "xml", "chardet", "shlex", "array", "enum", "cmath",
        "natsort", "prettytable", "Levenshtein", "skimage", "shapely", "geopandas", "holidays", "librosa", "soundfile", "Crypto",
        "pyquery", "wordninja", "werkzeug", "wtforms", "mimetypes", "zoneinfo"]
LIBSET = set(LIBS)
# Light standard modules alone make poor library-use seeds; a seed must touch at least one "rich" library.
LIGHT = {"os", "re", "random", "collections", "json", "datetime", "itertools", "string", "math", "time", "sys", "typing",
         "functools", "operator", "io", "types", "warnings", "enum", "array", "bisect", "heapq", "copy"}
GROUPS = ["code_stack_v3_train_nd", "code_nemotron_v3match_nd", "code_l2_t1_nd", "code_codex_raw_nd", "code"]
IMPORT_RE = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w\.]*)\s+import|import\s+([A-Za-z_][\w\.]*))", re.M)


def imports(tree):
    """alias name -> top-level module, for module-level imports of target libraries; plus their source lines."""
    names, lines = {}, []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if top in LIBSET:
                    names[(a.asname or a.name).split(".")[0]] = top
                    lines.append(node)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            top = node.module.split(".")[0]
            if top in LIBSET:
                for a in node.names:
                    names[a.asname or a.name] = top
                lines.append(node)
    return names, lines


def seeds_from_text(text):
    if "import" not in text or len(text) > 200000:
        return []
    mods = {(m.group(1) or m.group(2)).split(".")[0] for m in IMPORT_RE.finditer(text)}
    if not (mods & LIBSET) or not (mods & LIBSET) - LIGHT:
        return []
    try:
        tree = ast.parse(text)
    except Exception:
        return []
    names, imp_nodes = imports(tree)
    if not names:
        return []
    src = text.splitlines()
    out = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name.startswith("_") or node.name.startswith("test"):
            continue
        n_lines = node.end_lineno - node.lineno + 1
        if not 6 <= n_lines <= 60:
            continue
        used = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in names:
                used.add(names[sub.id])
        if not used or not used - LIGHT:
            continue
        imp = []
        for im in imp_nodes:
            seg = "\n".join(src[im.lineno - 1:im.end_lineno])
            tops = {(a.name.split(".")[0] if isinstance(im, ast.Import) else im.module.split(".")[0]) for a in im.names}
            if tops & used:
                imp.append(seg)
        start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
        body = "\n".join(src[start - 1:node.end_lineno])
        out.append(dict(libs=sorted(used), code="\n".join(dict.fromkeys(imp)) + "\n\n\n" + body))
    return out


def work(args):
    path, group = args
    import pyarrow.parquet as pq
    res = []
    try:
        pf = pq.ParquetFile(path)
        col = "text" if "text" in pf.schema_arrow.names else "content"
        for rg in range(pf.num_row_groups):
            texts = pf.read_row_group(rg, columns=[col]).column(col).to_pylist()
            for i, t in enumerate(texts):
                for s in seeds_from_text(t or ""):
                    s.update(group=group, file=os.path.basename(path), row=f"{rg}:{i}")
                    res.append(s)
    except Exception as e:
        sys.stderr.write(f"{path}: {e}\n")
    return res


def main():
    man, out, max_seeds = sys.argv[1], sys.argv[2], int(sys.argv[3])
    workers = int(sys.argv[4]) if len(sys.argv) > 4 else 8
    groups = sys.argv[5].split(",") if len(sys.argv) > 5 else GROUPS
    files = [(l.split("\t")[1].strip(), l.split("\t")[0]) for l in open(man) if l.split("\t")[0] in groups]
    random.Random(20261123).shuffle(files)
    combo_cap, lib_cap = max(50, max_seeds // 400), max(500, max_seeds // 12)
    combo, lib, seen, n = {}, {}, set(), 0
    with open(out + ".partial", "w") as f, mp.Pool(workers) as pool:
        for res in pool.imap_unordered(work, files):
            for s in res:
                h = hashlib.sha1(re.sub(r"\s+", " ", s["code"]).encode()).hexdigest()
                key = ",".join(s["libs"])
                rich = [l for l in s["libs"] if l not in LIGHT]
                if h in seen or combo.get(key, 0) >= combo_cap or all(lib.get(l, 0) >= lib_cap for l in rich):
                    continue
                seen.add(h); combo[key] = combo.get(key, 0) + 1
                for l in s["libs"]:
                    lib[l] = lib.get(l, 0) + 1
                s["id"] = "s1seed_" + h[:16]
                f.write(json.dumps(s) + "\n"); n += 1
            if n >= max_seeds:
                pool.terminate(); break
    os.replace(out + ".partial", out)
    json.dump(dict(seeds=n, files_total=len(files), lib_counts=dict(sorted(lib.items(), key=lambda kv: -kv[1])),
                   combos=len(combo)), open(out + ".summary.json", "w"), indent=1)
    print(n, "seeds")


if __name__ == "__main__":
    main()
