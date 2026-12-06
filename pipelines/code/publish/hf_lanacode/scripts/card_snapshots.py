#!/usr/bin/env python3
"""README.md / LICENSE.md / charts for LANA-Code/github-code-snapshots (code-data session f92a5d38, 2026-12-06).
Reads the export stats (<work>/stats/snap) and the fetch logs (ghf/fetch/<tier>/done.jsonl) for repository counts and
the per-rule filter counts."""
import glob, json, os, sys

SC = '/leonardo_scratch/large/userexternal/hwang004'
G = SC + '/claude_codedl_20261031/ghf'
W = SC + '/claude_hf_lanacode_20261206'
STAGE = W + '/stage/LANA-Code__github-code-snapshots'
COLS = [
    ('text', 'large_string', 'File content (UTF-8, exactly the bytes in the tarball).'),
    ('repo', 'string', 'Repository `owner/name`.'),
    ('rel_path', 'string', 'Path of the file inside the repository.'),
    ('language', 'string', 'Language from the file name (LANA\'s extension and file-name mapping).'),
    ('license', 'string', 'Repository license as reported by GitHub at discovery, when known.'),
    ('stars', 'int64', 'Stars at discovery.'),
    ('created_at', 'string', 'Repository creation time at discovery.'),
    ('pushed_at', 'string', 'Last push time at discovery.'),
    ('key_hi', 'uint64', 'High 64 bits of LANA\'s content key (exact-duplicate detection across repositories).'),
    ('key_lo', 'uint64', 'Low 64 bits of the content key.'),
    ('nbytes', 'int64', 'File size in bytes.'),
    ('tier', 'string', 'Discovery list the repository came from (see the table above).'),
    ('batch', 'string', 'Fetch batch the file was written in.'),
    ('collected_at', 'string', 'UTC time the batch was written; the tarball was fetched within the preceding hours.'),
    ('blob_sha1_git', 'string', 'Git blob id of the file (`sha1("blob <size>\\0" + bytes)`): the same id as in the repository\'s git history.'),
    ('swhid', 'string', 'Software Heritage content id `swh:1:cnt:<blob_sha1_git>`.'),
    ('source_ref', 'string', '`github://<owner>/<name>@HEAD/<path>`: the default branch at `collected_at`.'),
    ('in_e0c_reserved', 'bool', 'Repository is on the LANA held-out evaluation list (E0c); flag only, nothing removed.'),
    ('secret_hits', 'int64', 'Credential-pattern matches in the file.'),
    ('secret_types', 'list<string>', 'Names of the matched patterns (null when none).'),
]
TIER_TXT = [('t', 'GitHub search by star threshold (t1000, t200, t50, t10: at least that many stars)'),
            ('c', 'low-star repositories from the LANA registry'),
            ('z100', 'zero-star repositories with pushes since 2025-08-07'),
            ('big', 'repositories too large for the main pass, fetched again with a 2 GB cap')]
RULES = [('vendor', 'vendored directories'), ('path_rule', 'lock files, minified, source maps, generated files'),
         ('binary_ext', 'binary extensions'), ('empty', 'empty files'), ('over_100kB', 'files over 100,000 bytes'),
         ('nul', 'files containing NUL bytes'), ('bad_utf8', 'not valid UTF-8'), ('blank', 'whitespace only')]


def fmt(n):
    return f'{n:,}'


def main():
    st = [json.load(open(f)) for f in sorted(glob.glob(W + '/stats/snap/i*.json'))]
    n_in = len(json.load(open(W + '/snap/plan.json')))
    if len(st) != n_in:
        sys.exit(f'need {n_in} stats, have {len(st)}')
    import pyarrow.parquet as pq
    first = sorted(glob.glob(STAGE + '/data/*/*.parquet'))[0]
    assert pq.ParquetFile(first).schema_arrow.names == [c for c, _, _ in COLS]
    rows = sum(s['rows'] for s in st); size = sum(s['bytes'] for s in st); tb = sum(s['text_bytes'] for s in st)
    sec = sum(s['secret_rows'] for s in st); e0c = sum(s['e0c'] for s in st); nosha = sum(s['no_sha'] for s in st)
    langs, stypes, tier_rows = {}, {}, {}
    for s in st:
        for k, v in s['languages'].items():
            langs[k] = langs.get(k, 0) + v
        for k, v in s['secret_types'].items():
            stypes[k] = stypes.get(k, 0) + v
        tier_rows[s['tier']] = tier_rows.get(s['tier'], 0) + s['rows']
    c0, c1 = min(s['collected_at'] for s in st), max(s['collected_at'] for s in st)
    fetch, cnt = {}, {}
    for f in sorted(glob.glob(G + '/fetch/*/done.jsonl')):
        tier = f.split('/')[-2]
        d = fetch.setdefault(tier, dict(ok=0, fail=0, big=0))
        for line in open(f):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get('ok'):
                d['ok'] += 1
                for k, v in (r.get('counts') or {}).items():
                    cnt[k] = cnt.get(k, 0) + v
            elif r.get('skipped_big'):
                d['big'] += 1
            else:
                d['fail'] += 1
    repos_ok = sum(d['ok'] for d in fetch.values())
    os.makedirs(STAGE + '/assets', exist_ok=True)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    top = sorted(((k, v) for k, v in langs.items() if k != 'None'), key=lambda x: -x[1])[:25]
    fig, ax = plt.subplots(figsize=(8, 6.5))
    ax.barh([k for k, _ in top][::-1], [v / 1e6 for _, v in top][::-1], color='#4C78A8')
    ax.set_xlabel('files (millions)'); ax.set_title('Top languages by file count')
    fig.tight_layout(); fig.savefig(STAGE + '/assets/languages.png', dpi=130); plt.close(fig)
    L = ['---', 'pretty_name: GitHub Code Snapshots', 'license: other', 'license_name: per-repository-licenses',
         'license_link: LICENSE.md', 'language:', '- code', 'tags:', '- code', '- github', 'size_categories:',
         '- 1B<n<10B' if rows >= 1e9 else '- 100M<n<1B',
         'configs:', '- config_name: default', '  data_files:', '  - split: train', '    path: data/*/*.parquet',
         'extra_gated_prompt: "Access is reviewed manually. Please state your name, affiliation and intended use."',
         'extra_gated_fields:', '  Name: text', '  Affiliation: text', '  Intended use: text', '---', '',
         '# GitHub Code Snapshots', '',
         f'Source files from the default branch of **{fmt(repos_ok)} public GitHub repositories**, fetched by LANA as '
         f'HEAD tarballs from GitHub ({c0[:10]} to {c1[:10]}): **{fmt(rows)} files**, {tb / 1e12:.2f} TB of text. '
         'Each file carries its git blob id and Software Heritage content id, so it can be matched byte for byte '
         'against the repository history, Software Heritage or any other corpus.', '',
         '![languages](assets/languages.png)', '',
         '## At a glance', '', '| | |', '|---|---:|', f'| repositories fetched | {fmt(repos_ok)} |',
         f'| files | {fmt(rows)} |', f'| text | {tb / 1e12:.2f} TB |', f'| Parquet size | {size / 1e12:.2f} TB |',
         f'| files on E0c held-out repositories (flagged) | {fmt(e0c)} |',
         f'| files with credential-pattern matches (kept, flagged) | {fmt(sec)} |', '',
         '| tier | meaning | repositories ok | over the size cap | failed (404 etc.) | files |', '|---|---|---:|---:|---:|---:|']
    for tier in sorted(fetch):
        txt = next((t for p, t in TIER_TXT if tier.startswith(p)), '')
        d = fetch[tier]
        L.append(f'| `{tier}` | {txt} | {fmt(d["ok"])} | {fmt(d["big"])} | {fmt(d["fail"])} | {fmt(tier_rows.get(tier, 0))} |')
    L += ['', '## What was kept', '',
          f'Of {fmt(cnt.get("files", 0))} files in the fetched tarballs ({cnt.get("bytes_all", 0) / 1e12:.2f} TB), '
          f'{fmt(cnt.get("eligible", 0))} were kept. Files were dropped by these rules, in this order:', '',
          '| rule | files dropped |', '|---|---:|']
    for k, txt in RULES:
        L.append(f'| {txt} | {fmt(cnt.get(k, 0))} |')
    L += ['', 'Repositories whose tarball exceeded 300 MB or whose kept text exceeded 400 MB were fetched again in a '
          'separate pass with a 2 GB cap (`big*` tiers). The full history of these repositories, without any file '
          'filter, is in the LANA-Code-2 raw git datasets.', '',
          '## Provenance', '',
          '- `source_ref` + `collected_at` name the file on GitHub at the time of the fetch; `blob_sha1_git` pins the '
          f'exact content (null for {fmt(nosha)} files whose text is not the original bytes).',
          '- `stars`, `created_at`, `pushed_at`, `license` are GitHub API values at discovery.',
          '- Nothing was deduplicated: the same file in many repositories appears once per repository '
          '(`key_hi`/`key_lo` identify exact duplicates).', '',
          '## Credentials', '',
          f'Files were scanned for live-credential patterns; {fmt(sec)} files have matches and are published unchanged '
          '(as on GitHub). Filter on `secret_hits`.', '']
    if stypes:
        L += ['| pattern | files |', '|---|---:|']
        for k, v in sorted(stypes.items(), key=lambda x: -x[1]):
            L.append(f'| `{k}` | {fmt(v)} |')
        L.append('')
    L += ['## Layout', '', '`data/<tier>/<batch>.parquet` (zstd, ~32 MB row groups). A repository\'s files are in one '
          'batch of its tier.', '', '```python', 'from datasets import load_dataset',
          'ds = load_dataset("LANA-Code/github-code-snapshots", split="train", streaming=True)',
          'row = next(iter(ds)); print(row["source_ref"], row["swhid"])', '```', '',
          '## Columns', '', '| column | type | meaning |', '|---|---|---|']
    for c, ty, d in COLS:
        L.append(f'| `{c}` | {ty} | {d} |')
    L += ['', '## Related', '',
          '- [LANA-Code/github-repo-registry](https://huggingface.co/datasets/LANA-Code/github-repo-registry)', '',
          '## Notes', '', '- Licenses are those of the individual repositories (often none declared); they were not '
          'used as a filter.', '- Access is gated and reviewed manually.', '']
    open(STAGE + '/README.md', 'w').write('\n'.join(L))
    open(STAGE + '/LICENSE.md', 'w').write('# License\n\nEach file remains under the license of its repository '
                                            '(the `license` column, when GitHub reports one). LANA claims no rights '
                                            'over the content; users must respect the original licenses.\n')
    print('card ok', rows, repos_ok)


if __name__ == '__main__':
    main()
