#!/usr/bin/env python3
"""Build teacher request rows from seeds (Claude 623cf627, 2026-11-23).

S1: library-call tasks. Seeds are sampled with probability proportional to sqrt(1 + BigCodeBench library count) of their
richest library (only library names are used, never benchmark content); focus = up to two non-light libraries of the seed
that exist in the BigCodeBench execution image. S2: data-manipulation questions for pandas / numpy / scipy / sklearn seeds.
Usage: make_requests.py SEEDS_JSONL OUT_JSONL KIND(s1|s2) N [SEED]"""
import json, math, random, sys

from prompts import s1_messages, s2_messages

BCB_COUNT = {"pandas": 427, "numpy": 334, "matplotlib": 309, "random": 212, "os": 202, "sklearn": 152, "re": 139, "collections": 126,
             "json": 88, "scipy": 85, "datetime": 74, "itertools": 72, "seaborn": 72, "string": 57, "csv": 49, "math": 40,
             "requests": 40, "shutil": 38, "glob": 37, "hashlib": 34, "time": 32, "subprocess": 31, "base64": 28, "nltk": 26,
             "urllib": 23, "statistics": 19, "pathlib": 18, "pytz": 17, "bs4": 14, "sqlite3": 14, "binascii": 13, "io": 13,
             "operator": 12, "zipfile": 12, "sys": 12, "dateutil": 11, "cv2": 10, "heapq": 9, "ast": 8, "codecs": 8, "socket": 7,
             "statsmodels": 7, "django": 6, "logging": 6, "PIL": 6, "pickle": 6, "rsa": 6, "functools": 5, "regex": 5, "flask": 5,
             "struct": 5, "bisect": 5, "inspect": 5, "typing": 5, "psutil": 4, "cryptography": 4, "ipaddress": 4, "threading": 4,
             "gzip": 4, "smtplib": 4, "http": 4, "unicodedata": 4, "difflib": 4, "ctypes": 4, "platform": 3, "zlib": 3,
             "folium": 3, "tensorflow": 3, "ssl": 3, "queue": 3, "hmac": 3, "xlwt": 3, "types": 3, "warnings": 3,
             "configparser": 2, "wordcloud": 2, "geopy": 2, "multiprocessing": 2, "email": 2, "sympy": 2, "docx": 2,
             "openpyxl": 2, "texttable": 2, "textblob": 2, "decimal": 2, "xmltodict": 2, "faker": 2, "fnmatch": 2,
             "textwrap": 2, "tarfile": 2, "lxml": 2, "keras": 1, "gensim": 1, "uuid": 1, "calendar": 1, "secrets": 1, "yaml": 1,
             "html": 1, "xml": 1, "chardet": 1, "shlex": 1, "array": 1, "enum": 1, "cmath": 1, "natsort": 1, "prettytable": 1,
             "Levenshtein": 1, "skimage": 1, "shapely": 1, "geopandas": 1, "holidays": 1, "librosa": 1, "soundfile": 1,
             "Crypto": 1, "pyquery": 1, "wordninja": 1, "werkzeug": 1, "wtforms": 1, "mimetypes": 1, "zoneinfo": 1}
LIGHT = {"os", "re", "random", "collections", "json", "datetime", "itertools", "string", "math", "time", "sys", "typing",
         "functools", "operator", "io", "types", "warnings", "enum", "array", "bisect", "heapq"}
S2_LIBS = ["pandas", "numpy", "scipy", "sklearn"]


def main():
    seeds_path, out, kind, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    rng = random.Random(int(sys.argv[5]) if len(sys.argv) > 5 else 20261123)
    seeds = [json.loads(l) for l in open(seeds_path)]
    pool, w = [], []
    for s in seeds:
        libs = [l for l in s["libs"] if l in BCB_COUNT]
        rich = [l for l in libs if l not in LIGHT]
        if not rich:
            continue
        if kind == "s2":
            cand = [l for l in rich if l in S2_LIBS]
            if not cand:
                continue
            pool.append((s, cand)); w.append(1.0 + (cand[0] == "pandas"))
        else:
            pool.append((s, rich)); w.append(max(math.sqrt(1 + BCB_COUNT[l]) for l in rich))
    picks = rng.choices(range(len(pool)), weights=w, k=min(n * 3, len(pool) * 3))
    seen, rows = set(), []
    for i in picks:
        if i in seen:
            continue
        seen.add(i)
        s, rich = pool[i]
        code = s["code"] if len(s["code"]) < 6000 else s["code"][:6000]
        if kind == "s2":
            lib = rng.choice(rich)
            rows.append(dict(id="s2_" + s["id"][7:] + "_" + lib, kind="s2", messages=s2_messages(code, lib),
                             meta=dict(seed=s["id"], lib=lib, group=s["group"])))
        else:
            focus = rng.sample(rich, min(2, len(rich)))
            rows.append(dict(id="s1_" + s["id"][7:], kind="s1", messages=s1_messages(code, s["libs"], focus),
                             meta=dict(seed=s["id"], libs=s["libs"], focus=focus, group=s["group"])))
        if len(rows) >= n:
            break
    with open(out, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    from collections import Counter
    c = Counter(l for r in rows for l in (r["meta"].get("focus") or [r["meta"].get("lib")]))
    print(len(rows), "requests;", c.most_common(15))


if __name__ == "__main__":
    main()
