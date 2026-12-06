#!/usr/bin/env python3
"""README.md / LICENSE.md for LANA-Code-2/github-git-raw-<band>-<h> (code-data session f92a5d38, 2026-12-06).
usage: card_raw.py BAND H   (BAND s100 | s10 | s1; H = first hex digit of the repository key)"""
import json, os, sys

SC = '/leonardo_scratch/large/userexternal/hwang004'
W = SC + '/claude_hf_lanacode_20261206'
BAND, H = sys.argv[1], sys.argv[2]
NAME = f'github-git-raw-{BAND}-{H}'
ORG = os.environ.get('ORG', 'LANA-Code-2')  # 2026-12-06: LANA-Code-2 full (~6.6 TB), later parts go to LANA-Code
BTXT = dict(s100='at least 100 stars', s10='10 to 99 stars', s1='1 to 9 stars')[BAND]
D = os.environ.get('DIR', f'{W}/stage2/LANA-Code-2__{NAME}')
COLS = [
    ('repo', 'string', 'Repository `owner/name` as crawled.'),
    ('key', 'string', '16-hex repository key (hash of the lower-case name); the archive is `<key>.tar`.'),
    ('source_ref', 'string', '`github://<owner>/<name>@<head>`.'),
    ('head', 'string', 'HEAD commit of the clone.'),
    ('branch', 'string', 'Default branch.'),
    ('fetched_at', 'string', 'Clone time (UTC), from the crawl log.'),
    ('archived_at', 'string', 'Time the archive file was written.'),
    ('n_pr_refs', 'int64', '`refs/pull/*` refs included.'),
    ('n_pr_remote', 'int64', '`refs/pull/*` refs GitHub advertised.'),
    ('pack_bytes', 'int64', 'Bytes of pack data fetched.'),
    ('size', 'int64', 'Bytes of the archive (`<key>.tar`).'),
    ('crawl_tar_bytes', 'int64', 'Archive size recorded by the crawler (differs from `size` only if re-fetched later).'),
    ('sha256', 'string', 'SHA-256 of the archive bytes.'),
    ('shard', 'string', 'Shard file in this repository holding the archive.'),
    ('member', 'string', 'Member name inside the shard.'),
    ('offset', 'int64', 'Byte offset of the archive data inside the shard.'),
    ('tier', 'string', 'Crawl list the repository came from.'),
    ('stars', 'int64', 'Stars recorded in that list, when known.'),
    ('size_kb', 'int64', 'GitHub-reported repository size, when known.'),
    ('in_e0c_reserved', 'bool', 'Repository is on the LANA held-out evaluation list (E0c); flag only.'),
]


def fmt(n):
    return f'{n:,}'


def main():
    st = [json.load(open(f'{W}/stats/raw/{BAND}-{H}.json'))]
    n = sum(s['archives'] for s in st); b = sum(s['bytes'] for s in st); sh = sum(s['shards'] for s in st)
    prs = sum(s['pr_refs'] for s in st); e0c = sum(s['e0c'] for s in st)
    t0 = min(s['t_min'] for s in st if s['t_min']); t1 = max(s['t_max'] for s in st if s['t_max'])
    pub = {}  # published parts of this band and their org
    for x in '0123456789abcdef':
        for o, base in (('LANA-Code-2', f'{W}/stage2/LANA-Code-2__github-git-raw-{BAND}-{x}'),
                        ('LANA-Code', f'{W}/stage/LANA-Code__github-git-raw-{BAND}-{x}')):
            if os.path.exists(base + '/PUBLISHED'):
                pub[x] = o
    others = ', '.join(f'[{x}](https://huggingface.co/datasets/{o}/github-git-raw-{BAND}-{x})'
                       for x, o in sorted(pub.items()) if x != H) or 'not published yet'
    L = ['---', f'pretty_name: GitHub Git History, Raw Bare Repositories ({BAND}-{H})', 'license: other',
         'license_name: per-repository-licenses', 'license_link: LICENSE.md', 'tags:', '- code', '- github', '- git',
         '- raw', 'size_categories:', '- 1M<n<10M' if n >= 1e6 else ('- 100K<n<1M' if n >= 1e5 else '- 10K<n<100K'),
         'configs:', '- config_name: default', '  data_files:', '  - split: train', '    path: index/*.parquet',
         'extra_gated_prompt: "Access is reviewed manually. Please state your name, affiliation and intended use. '
         'These are unmodified copies of public repositories, credentials in their history included."',
         'extra_gated_fields:', '  Name: text', '  Affiliation: text', '  Intended use: text', '---', '',
         f'# GitHub Git History: Raw Bare Repositories ({BTXT}, part {H} of 16)', '',
         f'Unmodified bare git repositories cloned by LANA from public GitHub repositories, {t0[:10]} to {t1[:10]}: '
         f'**{fmt(n)} repositories**, {b / 1e12:.2f} TB, with the full history of the default branch and '
         f'{fmt(prs)} pull-request heads (`refs/pull/<n>/head`). This part holds the repositories with {BTXT} '
         f'whose key starts with `{H}`. Published parts of this band so far: {others}. HF free organisations hold about '
         '7 TB each, so the remaining parts are not online yet.', '',
         'The whole LANA crawl is about 1.2 PB (53 million repositories); it is published band by band, most-starred '
         'first (`s100`: at least 100 stars, `s10`: 10 to 99, `s1`: 1 to 9; stars as recorded when the crawl list was '
         'built).', '',
         'This is the raw layer of the LANA code data: the commit and pull-request tables (LANA-Code/github-commits, '
         'LANA-Code/github-pr-diffs) were extracted from these archives, and anything else (other diffs, binary files, '
         'full file versions at every commit) can be re-derived from them. The viewer shows the index; the archives '
         'are in `raw/`.', '',
         '## At a glance', '', '| | |', '|---|---:|', f'| repositories | {fmt(n)} |', f'| archives | {b / 1e12:.2f} TB '
         f'in {fmt(sh)} shards |', f'| pull-request heads | {fmt(prs)} |',
         f'| repositories on the E0c held-out list (flagged) | {fmt(e0c)} |', '',
         '## Layout', '',
         f'- `raw/{BAND}-{H}-NNNN.tar`: shards of about 8 GB; each member `<key>.tar` is the archive of one bare '
         'repository, byte for byte as stored by the crawler.',
         f'- `index/{BAND}-{H}.parquet`: one row per repository with its shard, the byte offset of its archive, size '
         'and SHA-256, HEAD, clone time and crawl metadata.', '',
         '## Reading one repository', '', '```python',
         'import io, tarfile, subprocess, pandas as pd',
         'from huggingface_hub import HfFileSystem',
         f'repo = "{ORG}/{NAME}"',
         'fs = HfFileSystem()',
         f'idx = pd.read_parquet(f"hf://datasets/{{repo}}/index/", filters=[("repo", "==", "owner/name")])',
         'r = idx.iloc[0]',
         'with fs.open(f"datasets/{repo}/{r.shard}", "rb") as f:   # one range request',
         '    f.seek(r.offset); data = f.read(r.size)',
         'tarfile.open(fileobj=io.BytesIO(data)).extractall("repo.git")',
         'subprocess.run(["git", "--git-dir", "repo.git", "log", "--oneline", "-5"])', '```', '',
         '## Provenance', '',
         '- Each repository was fetched over git smart-HTTP (protocol v2): the default branch with full history, then '
         'every `refs/pull/*/head`. Nothing was rewritten, filtered or scanned.',
         '- `source_ref`, `head` and `fetched_at` identify the exact state; `sha256` pins the archive. The full attempt '
         'history, including failures, is in '
         '[LANA-Code/github-git-crawl-log](https://huggingface.co/datasets/LANA-Code/github-git-crawl-log).',
         '- The crawl continues; later clones will be added as new shards.', '',
         '## Credentials and personal data', '',
         'These are complete copies of public repositories. Their history contains whatever the authors committed, '
         'including author names and e-mail addresses in commit metadata and credentials that may still be valid. '
         'Nothing was redacted.', '',
         '## Index columns', '', '| column | type | meaning |', '|---|---|---|']
    for c, ty, d in COLS:
        L.append(f'| `{c}` | {ty} | {d} |')
    L += ['', '## Notes', '', '- Repository contents remain under their own licenses.',
          '- Access is gated and reviewed manually.', '']
    open(D + '/README.md', 'w').write('\n'.join(L))
    open(D + '/LICENSE.md', 'w').write('# License\n\nEach archive is an unmodified copy of a public GitHub repository '
                                        'and remains under that repository\'s license and its authors\' rights. LANA '
                                        'claims no rights over the content.\n')
    print('card ok', H, n, b)


if __name__ == '__main__':
    main()
