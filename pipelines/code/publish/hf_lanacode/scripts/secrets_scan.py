"""High-precision secret detector shared by the LANA-Code content exports (code-data session f92a5d38, 2026-12-06).

Patterns are RE2 (pyarrow) compatible: no look-around. One combined pass counts hits per row; the type of each hit is
resolved only for the (rare) rows with hits. Documentation examples (e.g. AWS's AKIA...EXAMPLE) also count.
"""
import re

import pyarrow as pa
import pyarrow.compute as pc

PATTERNS = {
    'aws_access_key_id': r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b',
    'github_token': r'\bgh[pousr]_[A-Za-z0-9]{36,255}\b',
    'github_fine_grained_pat': r'\bgithub_pat_[A-Za-z0-9_]{22,255}\b',
    'gitlab_token': r'\bglpat-[A-Za-z0-9_-]{20,}',
    'slack_token': r'\bxox[abposr]-[A-Za-z0-9-]{10,}',
    'slack_webhook': r'https://hooks\.slack\.com/services/T[A-Za-z0-9_]+/B[A-Za-z0-9_]+/[A-Za-z0-9_]+',
    'discord_webhook': r'https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+',
    'google_api_key': r'\bAIza[0-9A-Za-z_-]{35}',
    'stripe_live_key': r'\b(?:sk|rk)_live_[0-9a-zA-Z]{24,}',
    'openai_key': r'\bsk-[A-Za-z0-9_-]{20,}T3BlbkFJ[A-Za-z0-9_-]{20,}',
    'openai_project_key': r'\bsk-proj-[A-Za-z0-9_-]{40,}',
    'anthropic_key': r'\bsk-ant-(?:api|admin)[0-9]{2}-[A-Za-z0-9_-]{80,}',
    'huggingface_token': r'\bhf_[A-Za-z0-9]{34,40}\b',
    'npm_token': r'\bnpm_[A-Za-z0-9]{36}\b',
    'pypi_token': r'\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}',
    'sendgrid_key': r'\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b',
    'telegram_bot_token': r'\b[0-9]{8,10}:AA[0-9A-Za-z_-]{33}\b',
    'private_key_block': r'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----',
    'azure_storage_key': r'AccountKey=[A-Za-z0-9+/]{86}==',
}
COMBINED = '|'.join(f'(?:{p})' for p in PATTERNS.values())
_PY = {k: re.compile(v) for k, v in PATTERNS.items()}


def scan(table, columns):
    """Return (hits: int64 array, types: list<string> array) for the given string columns of a pyarrow table."""
    hits = None
    for c in columns:
        col = pc.fill_null(pc.cast(table[c], pa.large_string()), '')
        n = pc.count_substring_regex(col, pattern=COMBINED)
        n = pc.cast(n, pa.int64())
        hits = n if hits is None else pc.add(hits, n)
    hits = hits.combine_chunks() if isinstance(hits, pa.ChunkedArray) else hits
    types = [None] * len(hits)
    idx = [i for i, v in enumerate(hits.to_numpy(zero_copy_only=False)) if v]
    if idx:
        sub = table.take(pa.array(idx)).select(columns).to_pylist()
        for i, row in zip(idx, sub):
            found = set()
            for v in row.values():
                if v:
                    for k, rx in _PY.items():
                        if rx.search(v):
                            found.add(k)
            types[i] = sorted(found)
    return hits, pa.array(types, pa.list_(pa.string()))
