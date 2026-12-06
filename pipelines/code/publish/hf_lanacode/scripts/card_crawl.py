#!/usr/bin/env python3
"""README.md / LICENSE.md / chart for LANA-Code/github-git-crawl-log (code-data session f92a5d38, 2026-12-06)."""
import glob, json, os, sys

SC = '/leonardo_scratch/large/userexternal/hwang004'
W = SC + '/claude_hf_lanacode_20261206'
STAGE = W + '/stage/LANA-Code__github-git-crawl-log'
COLS = [
    ('repo', 'string', 'Repository `owner/name` as crawled (original case).'),
    ('key', 'string', '16-hex repository key (hash of the lower-case name); names the archive in the raw git datasets.'),
    ('ok', 'bool', 'The clone succeeded.'),
    ('t', 'string', 'Attempt time (UTC).'),
    ('head', 'string', 'HEAD commit SHA of the clone.'),
    ('branch', 'string', 'Default branch.'),
    ('n_pr_remote', 'int64', '`refs/pull/*` refs advertised by GitHub.'),
    ('n_pr_refs', 'int64', '`refs/pull/*` refs fetched with the history.'),
    ('pack_bytes', 'int64', 'Bytes of the fetched pack data.'),
    ('tar_bytes', 'int64', 'Bytes of the stored bare-repository archive.'),
    ('raw', 'bool', 'Fetched with LANA\'s smart-HTTP client (git protocol v2) rather than the git command line.'),
    ('skipped', 'string', 'Why the repository was skipped (for example over the size cap), when it was.'),
    ('error', 'string', 'Error of a failed attempt, as returned (for example `Repository not found. HTTP 404`).'),
    ('throttled', 'bool', 'The attempt was rate-limited by GitHub (it was retried later).'),
    ('tier', 'string', 'Crawl list the repository came from.'),
    ('stars', 'int64', 'Stars recorded in that list, when known.'),
    ('size_kb', 'int64', 'GitHub-reported repository size in that list, when known.'),
    ('clone_sec', 'float64', 'Seconds spent fetching the history.'),
    ('pr_fetch_sec', 'float64', 'Seconds spent fetching pull-request refs.'),
    ('sec', 'float64', 'Total seconds of the attempt.'),
    ('source_ref', 'string', '`github://<owner>/<name>@<head>` for successful attempts.'),
    ('in_e0c_reserved', 'bool', 'Repository is on the LANA held-out evaluation list (E0c); flag only.'),
    ('latest_ok', 'bool', 'Newest successful attempt of this key: the archive published in the raw git datasets.'),
]


def fmt(n):
    return f'{n:,}'


def main():
    st = [json.load(open(f)) for f in sorted(glob.glob(W + '/stats/crawl/p*.json'))]
    if len(st) != 256:
        sys.exit(f'need 256 prefix stats, have {len(st)}')
    import pyarrow.parquet as pq
    cols = pq.ParquetFile(STAGE + '/data/prefix-00.parquet').schema_arrow.names
    assert cols == [c for c, _, _ in COLS], cols
    rows, keys, okk = (sum(s[k] for s in st) for k in ('rows', 'keys', 'ok_keys'))
    size, tarb, e0c = (sum(s[k] for s in st) for k in ('bytes', 'tar_bytes', 'e0c'))
    t0, t1 = min(s['t_min'] for s in st), max(s['t_max'] for s in st)
    errs, tiers = {}, {}
    for s in st:
        for k, v in s['errors'].items():
            errs[k] = errs.get(k, 0) + v
        for k, v in s['tiers'].items():
            tiers[k] = tiers.get(k, 0) + v
    L = ['---', 'pretty_name: GitHub Git-History Crawl Log', 'license: other', 'license_name: crawl-metadata',
         'license_link: LICENSE.md', 'tags:', '- code', '- github', '- git', '- provenance', 'size_categories:',
         '- 10M<n<100M' if rows < 1e8 else '- 100M<n<1B',
         'configs:', '- config_name: default', '  data_files:', '  - split: train', '    path: data/prefix-*.parquet',
         'extra_gated_prompt: "Access is reviewed manually. Please state your name, affiliation and intended use."',
         'extra_gated_fields:', '  Name: text', '  Affiliation: text', '  Intended use: text', '---', '',
         '# GitHub Git-History Crawl Log', '',
         f'Every attempt LANA made to clone the full git history of a public GitHub repository, '
         f'{t0[:10]} to {t1[:10]}: **{fmt(rows)} attempts** on **{fmt(keys)} repositories**, '
         f'**{fmt(okk)} cloned** (history plus `refs/pull/*`), {tarb / 1e12:.2f} TB of stored archives.', '',
         'This is the provenance record of LANA\'s raw git data: for each repository it gives the HEAD commit and '
         'the time of the clone (`source_ref = github://<owner>/<name>@<head>`), the number of pull-request refs, '
         'the archive size, or the error GitHub returned. The row with `latest_ok = true` is the clone whose bare '
         'repository is published in the LANA-Code-2 raw git datasets, and the source of the commit and pull-request '
         'tables in LANA-Code.', '',
         '## At a glance', '', '| | |', '|---|---:|', f'| attempts | {fmt(rows)} |', f'| repositories | {fmt(keys)} |',
         f'| cloned | {fmt(okk)} |', f'| stored archives | {tarb / 1e12:.2f} TB |',
         f'| attempts on E0c held-out repositories (flagged) | {fmt(e0c)} |', f'| size | {size / 1e9:.1f} GB |', '',
         '| outcome (first 60 characters of the error) | attempts |', '|---|---:|']
    for k, v in sorted(errs.items(), key=lambda x: -x[1])[:15]:
        L.append(f'| `{k}` | {fmt(v)} |')
    L += ['', '| crawl list (`tier`) | attempts |', '|---|---:|']
    for k, v in sorted(tiers.items(), key=lambda x: -x[1])[:25]:
        L.append(f'| `{k}` | {fmt(v)} |')
    L += ['', '## How the crawl works', '',
          '- Lists come from the LANA repository registry: starred repositories, Stack v3 repositories by commit count, '
          'copyleft repositories missing from Stack v3, zero-star repositories active since 2025-08, and the '
          'remaining small Stack v3 repositories.',
          '- Each repository is fetched over git smart-HTTP (protocol v2) with its full history and every '
          '`refs/pull/*`, and stored as a tar of the bare repository. Repositories over the size cap of their list are '
          'skipped here; the largest repositories are cloned shallow (HEAD only) separately.',
          '- Failed attempts are kept: a 404 means the repository was deleted or made private before the crawl.', '',
          '## Layout', '', '256 files `data/prefix-00.parquet` … `data/prefix-ff.parquet`, by the first two hex digits '
          'of `key`; rows sorted by `key`, then time.', '',
          '## Columns', '', '| column | type | meaning |', '|---|---|---|']
    for c, ty, d in COLS:
        L.append(f'| `{c}` | {ty} | {d} |')
    L += ['', '## Related', '',
          '- [LANA-Code/github-repo-registry](https://huggingface.co/datasets/LANA-Code/github-repo-registry)', '',
          '## Notes', '', '- The crawl is ongoing; this release covers attempts up to the date above.',
          '- Access is gated and reviewed manually.', '']
    open(STAGE + '/README.md', 'w').write('\n'.join(L))
    open(STAGE + '/LICENSE.md', 'w').write('# License\n\nCrawl metadata produced by LANA about public GitHub '
                                            'repositories. Repository contents remain under their own licenses.\n')
    print('card ok', rows, keys, okk)


if __name__ == '__main__':
    main()
