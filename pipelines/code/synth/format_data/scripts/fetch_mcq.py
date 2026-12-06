#!/usr/bin/env python3
"""Fetch train splits of general multiple-choice sets for the general few-shot formatting data (Claude 623cf627, 2026-11-27).
Only splits that are not evaluation sets are used later (train; ARC also validation). Public datasets, no token.
Usage: fetch_mcq.py OUT_DIR"""
import ctypes, os, sys, time
ctypes.CDLL("libc.so.6").prctl(41, 1, 0, 0, 0)
os.environ.pop("HF_HUB_OFFLINE", None)
from huggingface_hub import snapshot_download
OUT = sys.argv[1]
REPOS = [("allenai/ai2_arc", ["ARC-Challenge/train-*", "ARC-Challenge/validation-*", "ARC-Easy/train-*", "ARC-Easy/validation-*"]),
         ("allenai/openbookqa", ["main/train-*"]),
         ("allenai/sciq", ["data/train-*"]),
         ("tau/commonsense_qa", ["data/train-*"]),
         ("allenai/qasc", ["data/train-*"]),
         ("Rowan/hellaswag", ["data/train-*"]),
         ("openlifescienceai/medmcqa", ["data/train-*"])]
for repo, pats in REPOS:
    t = time.time()
    try:
        p = snapshot_download(repo, repo_type="dataset", local_dir=os.path.join(OUT, repo.replace("/", "__")),
                              allow_patterns=pats + ["README.md"], max_workers=4)
        n = sum(len(fs) for _, _, fs in os.walk(p))
        print(repo, "ok files", n, round(time.time() - t), "s", flush=True)
    except Exception as e:
        print(repo, "ERR", repr(e)[:200], flush=True)
