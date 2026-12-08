#!/usr/bin/env python3
"""Rewrite the cards of all published raw git parts (their list of sibling parts) and push README.md where it changed.
Code-data session f92a5d38, 2026-12-08. Token: ~/.secrets/hf_token_lana (never printed)."""
import os, subprocess, sys
from pathlib import Path

import huggingface_hub as h

W = '/leonardo_scratch/large/userexternal/hwang004/claude_hf_lanacode_20261206'
api = h.HfApi(token=Path(os.path.expanduser('~/.secrets/hf_token_lana')).read_text().strip())
ORGS = dict(x.split()[:2] for x in open(W + '/code/raw_orgs.tsv') if x.strip() and x[0] != '#')
bad = 0
for part, org in sorted(ORGS.items()):
    d = f"{W}/{'stage' if org == 'LANA-Code' else 'stage2'}/{org}__github-git-raw-{part}"
    if not os.path.exists(d + '/PUBLISHED'):
        print('not published', part, flush=True); continue
    old = open(d + '/README.md').read() if os.path.exists(d + '/README.md') else ''
    band, x = part.split('-')
    if subprocess.run([sys.executable, '-I', W + '/code/card_raw.py', band, x]).returncode:
        bad += 1; print('FAIL card', part, flush=True); continue
    if open(d + '/README.md').read() != old:
        repo = f'{org}/github-git-raw-{part}'
        if api.dataset_info(repo).gated != 'manual':
            bad += 1; print('FAIL not gated', repo, flush=True); continue
        api.upload_file(path_or_fileobj=d + '/README.md', path_in_repo='README.md', repo_id=repo, repo_type='dataset',
                        commit_message='Update the list of published parts')
        print('updated', repo, flush=True)
sys.exit(1 if bad else 0)
