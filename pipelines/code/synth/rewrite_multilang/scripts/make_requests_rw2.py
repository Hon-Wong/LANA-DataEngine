#!/usr/bin/env python3
"""Rewrite requests v2 (Claude 623cf627, 2026-11-28): no-think only (pilot 65416418: think costs >10x per kept token), prompt
prompts_rw2.rw_messages (names to keep listed explicitly). Seeds containing a markdown fence are skipped.
id rw2n_<seed id>; meta: lang, mode, source_uid, group, seed_bytes, seed_names, seed_classes, keep_names.
Usage: make_requests_rw2.py SEED_DIR OUT_DIR [--langs cpp,java,js,ts,php,csharp,go]"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python -I
from prompts_rw2 import rw_messages, keep_names

ap = argparse.ArgumentParser()
ap.add_argument("seeds"); ap.add_argument("out")
ap.add_argument("--langs", default="cpp,java,js,ts,php,csharp,go")
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
n = {}
with open(os.path.join(a.out, "requests_nothink.jsonl"), "w") as fo:
    for lang in a.langs.split(","):
        for l in open(os.path.join(a.seeds, "seeds_%s.jsonl" % lang)):
            s = json.loads(l)
            if "```" in s["text"]:
                continue
            row = dict(id="rw2n_%s" % s["id"], kind="rw2", messages=rw_messages(lang, s["text"], s["names"], s["classes"]),
                       meta=dict(lang=lang, mode="nothink", source_uid=s["source_uid"], group=s["group"], seed_bytes=s["bytes"],
                                 seed_names=s["names"], seed_classes=s["classes"], keep_names=keep_names(s["names"], s["classes"])))
            fo.write(json.dumps(row) + "\n")
            n[lang] = n.get(lang, 0) + 1
print(json.dumps(n))
