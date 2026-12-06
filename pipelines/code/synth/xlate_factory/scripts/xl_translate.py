#!/usr/bin/env python3
"""Translation factory stage B (Claude 623cf627, 2026-11-29): MultiPL-E translators (tool only; cloned commit 5d60ac01,
licence clause 4 forbids using the repo's CONTENTS as training data, so their prompt text is used only to build the
teacher input and the executable tests; training documents are rendered by our own templates in stage E).
Input: stage-A originals dir (KodCode_<n>_<fn>.py). Output: OUT/<lang>.jsonl rows {name, lang, prompt, tests, stop_tokens}
with doctests 'keep' and prompt terminology 'reworded' (True/None/list/dict wording mapped per language by MultiPL-E).
usage: xl_translate.py MULTIPL_E_SRC ORIGINALS_DIR OUT_DIR [lang ...]   (default: cpp java js ts php cs sh go)"""
import json, os, sys, traceback, io, contextlib

src, orig, out = sys.argv[1], sys.argv[2], sys.argv[3]
langs = sys.argv[4:] or ["cpp", "java", "js", "ts", "php", "cs", "sh", "go"]
sys.path.insert(0, os.path.join(src, "dataset_builder"))
os.chdir(os.path.join(src, "dataset_builder"))  # terms.csv is read relative to cwd
from generic_translator import translate_prompt_and_tests, get_stop_from_translator  # noqa: E402
from pathlib import Path  # noqa: E402

os.makedirs(out, exist_ok=True)
originals = sorted(Path(orig).resolve().glob("*.py"), key=lambda p: int(p.name.split("_")[1]))  # list_originals() wants a datasets-relative root
stats = {}
for lang in langs:
    tr = __import__(f"humaneval_to_{lang}").Translator()
    ok = skip = err = 0
    with open(os.path.join(out, f"{lang}.jsonl"), "w") as f:
        for o in originals:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    r = translate_prompt_and_tests(o, tr, "keep", "reworded", add_canonical_to_prompt=False,
                                                   panic_on_test_fail=False)
            except Exception:  # noqa: BLE001
                err += 1
                continue
            if r is None:
                skip += 1
                continue
            prompt, tests = r
            f.write(json.dumps(dict(name=o.name[:-3], lang=lang, prompt=prompt, tests=tests,
                                    stop_tokens=get_stop_from_translator(tr))) + "\n")
            ok += 1
    stats[lang] = dict(ok=ok, skipped=skip, error=err, originals=len(originals))
    print(lang, stats[lang], flush=True)
json.dump(stats, open(os.path.join(out, "translate_stats.json"), "w"), indent=1)
