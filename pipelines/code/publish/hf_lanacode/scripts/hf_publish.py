#!/usr/bin/env python3
"""Publish a staged folder as a public HF dataset with manual gated access.

Code-data session f92a5d38, 2026-12-06 (Han: LANA-Code / LANA-Code-2, public + gated access, viewer-previewable).

usage: hf_publish.py ORG/NAME FOLDER
  1. create the dataset repo (public) if missing, set gated=manual and verify it BEFORE any upload;
  2. upload_large_folder (resumable: a killed run continues where it stopped);
  3. verify public+manual again, every local file's size on the hub, and that an anonymous download is refused.
Last line: DONE, or FATAL <reason>. Token: ~/.secrets/hf_token_lana (never printed).
"""
import os, sys, time, urllib.error, urllib.request
from pathlib import Path

import huggingface_hub as h

repo, folder = sys.argv[1], Path(sys.argv[2])
api = h.HfApi(token=Path(os.path.expanduser('~/.secrets/hf_token_lana')).read_text().strip())


def log(*a):
    print(time.strftime('[%F %T]'), *a, flush=True)


def public_manual_or_die(stage):
    info = api.dataset_info(repo)
    log(stage, 'private', info.private, 'gated', info.gated)
    if info.private or info.gated != 'manual':
        print('FATAL not public+manual', flush=True)
        sys.exit(7)


if not api.repo_exists(repo, repo_type='dataset'):
    api.create_repo(repo, repo_type='dataset', private=False)
    log('created', repo)
if api.dataset_info(repo).gated != 'manual':
    api.update_repo_settings(repo, gated='manual', repo_type='dataset')
    log('set gated=manual')
public_manual_or_die('before upload')

MARKERS = ['.uploading/*', '.uploading.stale.*/*', 'READY', 'PUBLISHED']  # local workflow markers, never published
api.upload_large_folder(repo_id=repo, folder_path=str(folder), repo_type='dataset', private=False,
                        ignore_patterns=MARKERS, num_workers=int(os.environ.get('HF_WORKERS', '4')),
                        print_report_every=60)

public_manual_or_die('after upload')
info = api.dataset_info(repo, files_metadata=True)
remote = {s.rfilename: s.size for s in info.siblings}
bad = n = 0
for p in sorted(folder.rglob('*')):
    if p.is_file() and '.cache' not in p.parts and p.name not in ('READY', 'PUBLISHED') and not any(x.startswith('.uploading') for x in p.parts):
        rel = str(p.relative_to(folder))
        n += 1
        if remote.get(rel) != p.stat().st_size:
            bad += 1
            log('MISMATCH', rel, p.stat().st_size, remote.get(rel))
log('files local', n, 'remote', len(remote), 'mismatch', bad)
probe = next((r for r in sorted(remote) if r.split('/')[0] in ('data', 'index', 'raw')), None)  # HF serves README/LICENSE to all
if probe:
    try:
        urllib.request.urlopen(urllib.request.Request(
            f'https://huggingface.co/datasets/{repo}/resolve/main/{probe}', method='HEAD'), timeout=30)
        code = 200
    except urllib.error.HTTPError as e:
        code = e.code
    log('anonymous HEAD', probe, code)
    if code not in (401, 403):
        print('FATAL anonymous download allowed', flush=True)
        sys.exit(8)
print('DONE' if bad == 0 else 'FATAL size mismatch', flush=True)
