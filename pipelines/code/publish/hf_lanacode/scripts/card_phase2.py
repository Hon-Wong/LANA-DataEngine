#!/usr/bin/env python3
"""README.md / LICENSE.md / chart for LANA-Code/github-commits and github-pr-diffs (code-data session f92a5d38,
2026-12-06). usage: card_phase2.py commits|prs"""
import glob, json, os, sys

SC = '/leonardo_scratch/large/userexternal/hwang004'
W = SC + '/claude_hf_lanacode_20261206'
K = sys.argv[1]
NAME = dict(commits='github-commits', prs='github-pr-diffs')[K]
STAGE = f'{W}/stage/LANA-Code__{NAME}'
ADDED = [
    ('key', 'string', '16-hex repository key; the raw bare repository is `<key>` in the LANA-Code-2 raw git datasets.'),
    ('fetched_at', 'string', 'Time of the clone the rows were extracted from (crawl log, `latest_ok`).'),
    ('clone_head', 'string', 'HEAD commit of that clone.'),
    ('processed_at', 'string', 'Time the rows were extracted from the clone.'),
    ('caps', 'string', 'Version of the size caps applied (v1: file diff 50,000 bytes, commit diff 200,000 bytes, '
                       'at most 20,000 commits and 3,000 pull requests per repository).'),
    ('source_ref', 'string', '`github://<owner>/<name>/commit/<sha>`' if K == 'commits' else '`github://<owner>/<name>/pull/<number>`'),
    ('in_e0c_reserved', 'bool', 'Repository is on the LANA held-out evaluation list (E0c); flag only, nothing removed.'),
    ('secret_hits', 'int64', 'Credential-pattern matches in the message(s) and diff.'),
    ('secret_types', 'list<string>', 'Names of the matched patterns (null when none).'),
]
BASE = dict(commits=[
    ('repo', 'string', 'Repository `owner/name`.'),
    ('sha', 'string', 'Commit SHA.'),
    ('parents', 'string', 'Parent SHAs, space-separated (empty for a root commit).'),
    ('date', 'string', 'Author date (ISO 8601 with the author\'s offset).'),
    ('message', 'string', 'Full commit message.'),
    ('diff', 'string', 'Unified diff (`git show`) restricted to code files; empty when over the commit cap (see `diff_capped`).'),
    ('n_files', 'int64', 'Code files in the kept diff.'),
    ('langs', 'string', 'JSON object: language -> files changed.'),
    ('is_root', 'bool', 'Root commit (its diff repeats the initial snapshot).'),
    ('added_only', 'bool', 'Every kept file is newly added.'),
    ('diff_capped', 'bool', 'The kept diff exceeded the commit cap and was dropped; the message is kept.'),
    ('diff_bytes', 'int64', 'Bytes of the kept diff.'),
], prs=[
    ('repo', 'string', 'Repository `owner/name`.'),
    ('number', 'int64', 'Pull request number.'),
    ('head', 'string', 'Head commit of `refs/pull/<number>/head`.'),
    ('base', 'string', 'Merge base of the head with the default branch.'),
    ('merged_proxy', 'bool', 'The head is an ancestor of the default branch (merge commits and fast-forwards; squash merges show false).'),
    ('n_commits', 'int64', 'Commits between base and head.'),
    ('messages', 'string', 'Commit messages of those commits.'),
    ('diff', 'string', 'Unified diff base..head restricted to code files; empty when over the cap.'),
    ('n_files', 'int64', 'Code files in the kept diff.'),
    ('langs', 'string', 'JSON object: language -> files changed.'),
    ('diff_capped', 'bool', 'The kept diff exceeded the cap and was dropped.'),
    ('diff_bytes', 'int64', 'Bytes of the kept diff.'),
    ('ff_or_merged_at_base', 'bool', 'The head already lies in the default branch history at the merge base (no own diff).'),
])[K]


def fmt(n):
    return f'{n:,}'


def main():
    st = [json.load(open(f)) for f in sorted(glob.glob(W + '/stats/phase2/p*.json'))]
    if len(st) != 4096:
        sys.exit(f'need 4096 unit stats, have {len(st)}')
    import pyarrow.parquet as pq
    f0 = sorted(glob.glob(STAGE + '/data/prefix-*.parquet'))[0]
    assert pq.ParquetFile(f0).schema_arrow.names == [c for c, _, _ in BASE + ADDED], pq.ParquetFile(f0).schema_arrow.names
    S = [s[K] for s in st if s[K].get('rows')]
    rows = sum(s['rows'] for s in S); size = sum(s['bytes'] for s in S); repos = sum(s['repos'] for s in S)
    db = sum(s['diff_bytes'] for s in S); cap = sum(s['diff_capped'] for s in S)
    sec = sum(s['secret_rows'] for s in S); e0c = sum(s['e0c'] for s in S)
    t0 = min(s['t'] for s in st)
    stypes, years = {}, {}
    for s in S:
        for k, v in s['secret_types'].items():
            stypes[k] = stypes.get(k, 0) + v
        for k, v in s.get('years', {}).items():
            years[k] = years.get(k, 0) + v
    os.makedirs(STAGE + '/assets', exist_ok=True)
    if years:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        ys = sorted(y for y in years if y.isdigit() and 1995 <= int(y) <= 2026)
        fig, ax = plt.subplots(figsize=(9, 3.6))
        ax.bar(ys, [years[y] / 1e6 for y in ys], color='#4C78A8')
        ax.set_ylabel('commits (millions)'); ax.set_title('Commits by author year'); ax.tick_params(axis='x', rotation=60)
        fig.tight_layout(); fig.savefig(STAGE + '/assets/by_year.png', dpi=130); plt.close(fig)
    title = 'GitHub Commits' if K == 'commits' else 'GitHub Pull-Request Diffs'
    what = ('every non-merge commit on the default branch, with its full message and the unified diff of its code '
            'files' if K == 'commits' else
            'every pull request whose head is still published as `refs/pull/<n>/head`, with the commit messages and '
            'the unified diff from the merge base to the head (code files)')
    L = ['---', f'pretty_name: {title}', 'license: other', 'license_name: per-repository-licenses',
         'license_link: LICENSE.md', 'language:', '- code', '- en', 'tags:', '- code', '- github', '- git',
         '- commits' if K == 'commits' else '- pull-requests', 'size_categories:',
         '- 100M<n<1B' if rows >= 1e8 else ('- 10M<n<100M' if rows >= 1e7 else '- 1M<n<10M'),
         'configs:', '- config_name: default', '  data_files:', '  - split: train', '    path: data/prefix-*.parquet',
         'extra_gated_prompt: "Access is reviewed manually. Please state your name, affiliation and intended use."',
         'extra_gated_fields:', '  Name: text', '  Affiliation: text', '  Intended use: text', '---', '',
         f'# {title}', '',
         f'Extracted by LANA from its own full clones of public GitHub repositories: {what}. '
         f'**{fmt(rows)} {"commits" if K == "commits" else "pull requests"}** from **{fmt(repos)} repositories**, '
         f'{db / 1e9:.0f} GB of diffs.', '',
         'Every row points to the clone it came from (`key`, `fetched_at`, `clone_head`); the bare repository itself is '
         'published unchanged in the LANA-Code-2 raw git datasets, so any row can be re-derived or extended '
         '(other diff options, binary files, full file versions).', '']
    if years:
        L += ['![by year](assets/by_year.png)', '']
    L += ['## At a glance', '', '| | |', '|---|---:|', f'| rows | {fmt(rows)} |', f'| repositories | {fmt(repos)} |',
          f'| diff text | {db / 1e9:.0f} GB |', f'| diffs dropped by the size cap (message kept) | {fmt(cap)} |',
          f'| rows on E0c held-out repositories (flagged) | {fmt(e0c)} |',
          f'| rows with credential-pattern matches (kept, flagged) | {fmt(sec)} |',
          f'| Parquet size | {size / 1e9:.1f} GB in {len(S):,} files |', '',
          '## How it was built', '',
          '- Repositories: the LANA git-history crawl (see LANA-Code/github-git-crawl-log); each clone holds the default '
          'branch and every `refs/pull/*/head`.',
          '- Diffs keep code files only: lock files, minified files, source maps, generated and vendored paths and binary '
          'files are dropped, a file diff over 50,000 bytes is dropped, and a ' +
          ('commit' if K == 'commits' else 'pull request') + ' whose kept diff exceeds the cap keeps its message without the diff.',
          '- Titles, descriptions and review comments are not part of git; they are in LANA-Code/github-pr-threads, '
          'matched on `repo` and `number`.' if K == 'prs' else
          '- Merge commits are not listed (their changes appear in the merged commits).',
          f'- This release covers the repositories processed up to {t0[:10]}; extraction continues.', '',
          '## Credentials', '',
          f'Messages and diffs were scanned for live-credential patterns; {fmt(sec)} rows have matches and are '
          'published unchanged (as on GitHub). Filter on `secret_hits`.', '']
    if stypes:
        L += ['| pattern | rows |', '|---|---:|']
        for k, v in sorted(stypes.items(), key=lambda x: -x[1]):
            L.append(f'| `{k}` | {fmt(v)} |')
        L.append('')
    L += ['## Layout', '', 'Up to 4,096 files `data/prefix-000.parquet` … `data/prefix-fff.parquet`, by the first three hex '
          'digits of `key` (all rows of a repository are in one file).', '',
          '## Columns', '', '| column | type | meaning |', '|---|---|---|']
    for c, ty, d in BASE + ADDED:
        L.append(f'| `{c}` | {ty} | {d} |')
    L += ['', '## Related', '',
          '- [LANA-Code/github-git-crawl-log](https://huggingface.co/datasets/LANA-Code/github-git-crawl-log)',
          '- [LANA-Code/github-repo-registry](https://huggingface.co/datasets/LANA-Code/github-repo-registry)', '',
          '## Notes', '', '- Access is gated and reviewed manually.', '']
    open(STAGE + '/README.md', 'w').write('\n'.join(L))
    open(STAGE + '/LICENSE.md', 'w').write('# License\n\nCommit messages and diffs remain under the licenses of their '
                                            'repositories and the rights of their authors. LANA claims no rights over '
                                            'the content.\n')
    print('card ok', K, rows, repos)


if __name__ == '__main__':
    main()
