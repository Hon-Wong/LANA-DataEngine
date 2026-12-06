#!/usr/bin/env python3
"""Remove workflow marker files (.uploading/job, READY) that leaked into published LANA-Code repos (one commit each).
Code-data session f92a5d38, 2026-12-06."""
import os
from pathlib import Path
import huggingface_hub as h
api = h.HfApi(token=Path(os.path.expanduser('~/.secrets/hf_token_lana')).read_text().strip())
for repo in ['LANA-Code/github-commits', 'LANA-Code/github-pr-diffs'] + [f'LANA-Code-2/github-git-raw-s100-{x}' for x in '0189']:
    names = {s.rfilename for s in api.dataset_info(repo).siblings}
    bad = sorted(n for n in names if n == 'READY' or n.startswith('.uploading/'))
    if bad:
        api.delete_files(repo, delete_patterns=bad, repo_type='dataset', commit_message='Remove local workflow marker files')
    print(repo, 'removed', bad, flush=True)
