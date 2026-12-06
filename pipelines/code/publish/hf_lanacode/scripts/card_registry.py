#!/usr/bin/env python3
"""Write README.md (dataset card) and charts for LANA-Code/github-repo-registry from the export statistics.

Code-data session f92a5d38, 2026-12-06. Also checks that the pure-Python bucket function printed in the card agrees
with the bucket files (sample keys from three buckets). usage: card_registry.py
"""
import glob, json, os, sys

SC = '/leonardo_scratch/large/userexternal/hwang004'
W = SC + '/claude_hf_lanacode_20261206'
STAGE = W + '/stage/LANA-Code__github-repo-registry'
REPORT = SC + '/claude_repo_registry_20261116/v2/report.json'


def bucket_of(key: str, nb: int = 64) -> int:
    M = (1 << 64) - 1
    h, p = 0, 1
    for byte in key.encode('utf-8'):
        h = (h + (byte + 1) * p) & M
        p = (p * 1099511628211) & M
    h ^= h >> 33
    h = (h * 0xff51afd7ed558ccd) & M
    h ^= h >> 33
    return h % nb


BUCKET_SRC = '''def bucket_of(key: str, nb: int = 64) -> int:
    """Bucket of a lower-case owner/name key: data/bucket-{bucket_of(key):02d}.parquet"""
    M = (1 << 64) - 1
    h, p = 0, 1
    for byte in key.encode("utf-8"):
        h = (h + (byte + 1) * p) & M
        p = (p * 1099511628211) & M
    h ^= h >> 33
    h = (h * 0xff51afd7ed558ccd) & M
    h ^= h >> 33
    return h % nb'''

SOURCES = [
    # prefix, name, link, what, snapshot
    ('s3', 'Stack v3 (full) metadata', '',
     'repository-level metadata only (repo id, captured commit, stars, creation time, fork flag, file count)',
     'crawl of 2025-08-07'),
    ('swh', 'Software Heritage graph', 'https://www.softwareheritage.org/',
     'github.com origins in the graph export', 'export 2026-06-04'),
    ('ch', 'GH Archive activity (ClickHouse public github_events)', 'https://ghe.clickhouse.tech/',
     'repositories with push events since 2025-08-07, with push and star counts', 'queried 2026-11-16'),
    ('ghf', 'LANA snapshot fetch', '',
     'our discovery lists (GitHub search by star tier) and the status of our HEAD tarball fetch', 'state of 2026-11-16'),
    ('hist', 'LANA git-history crawl', '',
     'our clone of the full git history including refs/pull/*: status, HEAD, PR refs, archive size, fetch time',
     'state of 2026-11-16 (the crawl started 2026-11-15 and continues)'),
    ('big', 'LANA large-repository list', '',
     'repositories over 1 GB (GitHub-reported size) queued for a shallow HEAD clone', 'state of 2026-11-16'),
    ('v2pr', 'the-stack-v2-pr (before subsampling)', 'https://huggingface.co/datasets/jordangong/the-stack-v2-pr-before-subsampling',
     'presence and pull-request count', 'as downloaded 2026-11-15'),
    ('agpr', 'GitHub-Agentic-PR', 'https://huggingface.co/datasets/mabujadallah/GitHub-Agentic-PR-Dataset',
     'presence, pull-request counts, repo id', 'as downloaded 2026-11-15'),
    ('locus', 'Locus commit pool v1', 'https://huggingface.co/datasets/ahnaftaz/locus-commit-pool-v1',
     'presence and commit count', 'as downloaded 2026-11-15'),
    ('cc', 'CommitChronicle', 'https://huggingface.co/datasets/JetBrains-Research/commit-chronicle',
     'presence and commit count', 'as downloaded 2026-11-15'),
]

COLS = [
    ('repo', 'string', 'Key: lower-case `owner/name`. GitHub names are case-insensitive; names that are not a plain owner/name were dropped.'),
    ('s3_rows', 'int64', 'Rows for this key in the Stack v3 metadata before aggregation.'),
    ('s3_name', 'string', 'Repository path as written in Stack v3 (original case).'),
    ('s3_repo_id', 'int64', 'GitHub numeric repository id recorded by Stack v3 (stable across renames).'),
    ('s3_commit', 'string', 'Commit SHA of the snapshot Stack v3 captured.'),
    ('s3_stars', 'int32', 'Stars recorded by Stack v3.'),
    ('s3_created', 'string', 'Repository creation time recorded by Stack v3.'),
    ('s3_fork', 'bool', 'Fork flag recorded by Stack v3.'),
    ('s3_files', 'int64', 'Number of files in the Stack v3 snapshot of the repository.'),
    ('in_s3', 'bool', 'Present in Stack v3 metadata.'),
    ('swh_rows', 'int64', 'Software Heritage origins that map to this key.'),
    ('swh_url', 'string', 'Software Heritage origin URL.'),
    ('in_swh', 'bool', 'Present as a github.com origin in the SWH graph export.'),
    ('ghf_rows', 'int64', 'Rows for this key in our discovery lists.'),
    ('ghf_name', 'string', 'Name as discovered (original case).'),
    ('ghf_repo_id', 'int64', 'GitHub numeric repository id at discovery.'),
    ('ghf_tier', 'string', 'Discovery tier; `tN` = found by a GitHub search for repositories with at least N stars.'),
    ('ghf_stars', 'int64', 'Stars at discovery (GitHub API).'),
    ('ghf_created', 'string', 'Creation time at discovery (GitHub API).'),
    ('ghf_pushed', 'string', 'Last push time at discovery (GitHub API).'),
    ('ghf_size_kb', 'int64', 'Repository size in KB at discovery (GitHub API).'),
    ('ghf_status', 'string', 'HEAD tarball fetch: `ok`, `big` (over the size cap, not fetched), `fail`, `pending`.'),
    ('in_ghf', 'bool', 'Present in our discovery lists.'),
    ('hist_rows', 'int64', 'Attempts recorded for this key in the git-history crawl log.'),
    ('hist_name', 'string', 'Name as crawled.'),
    ('hist_status', 'string', 'Best attempt: `ok`, `skipped`, `fail`.'),
    ('hist_head', 'string', 'HEAD commit SHA at clone time.'),
    ('hist_pr_refs', 'int64', 'Number of `refs/pull/*` refs fetched with the history.'),
    ('hist_tar_bytes', 'int64', 'Size in bytes of the stored raw repository archive.'),
    ('hist_t', 'string', 'Fetch time (UTC).'),
    ('in_hist', 'bool', 'Present in the git-history crawl log.'),
    ('cc_rows', 'int64', 'Rows for this key in CommitChronicle.'),
    ('cc_commits', 'int64', 'Commits of this repository in CommitChronicle.'),
    ('in_cc', 'bool', 'Present in CommitChronicle.'),
    ('v2pr_rows', 'int64', 'Rows for this key in the-stack-v2-pr.'),
    ('v2pr_prs', 'int64', 'Pull requests of this repository in the-stack-v2-pr.'),
    ('in_v2pr', 'bool', 'Present in the-stack-v2-pr.'),
    ('agpr_rows', 'int64', 'Rows for this key in GitHub-Agentic-PR.'),
    ('agpr_prs', 'int64', 'Pull requests of this repository in GitHub-Agentic-PR.'),
    ('agpr_repo_id', 'int64', 'GitHub numeric repository id recorded by GitHub-Agentic-PR.'),
    ('agpr_human_prs', 'int64', 'Pull requests GitHub-Agentic-PR labels as human-authored.'),
    ('in_agpr', 'bool', 'Present in GitHub-Agentic-PR.'),
    ('locus_rows', 'int64', 'Rows for this key in the Locus commit pool.'),
    ('locus_commits', 'int64', 'Commits of this repository in the Locus commit pool.'),
    ('in_locus', 'bool', 'Present in the Locus commit pool.'),
    ('ch_rows', 'int64', 'Rows for this key in the GH Archive activity query.'),
    ('ch_name', 'string', 'Name as it appears in GH Archive (original case).'),
    ('ch_pushes_since', 'int64', 'Push events since 2025-08-07.'),
    ('ch_first_push', 'timestamp[ms]', 'First push event since 2025-08-07.'),
    ('ch_last_push', 'timestamp[ms]', 'Last push event before the query (2026-11-16).'),
    ('ch_stars_since', 'int64', 'Star (watch) events since 2025-08-07.'),
    ('ch_first_seen_any', 'timestamp[ms]', 'First event of any type for this repository in GH Archive.'),
    ('ch_stars_all_time', 'int64', 'Star (watch) events over all of GH Archive.'),
    ('in_ch', 'bool', 'Active (pushed) since 2025-08-07 according to GH Archive.'),
    ('big_rows', 'int64', 'Rows for this key in the large-repository list.'),
    ('big_name', 'string', 'Name as listed (original case).'),
    ('big_repo_id', 'int64', 'GitHub numeric repository id (GitHub API).'),
    ('big_size_kb', 'int64', 'Repository size in KB (GitHub API).'),
    ('big_stars', 'int64', 'Stars (GitHub API).'),
    ('big_kind', 'string', 'How the repository entered the list.'),
    ('big_status', 'string', 'Shallow HEAD clone status at the snapshot.'),
    ('in_big', 'bool', 'Present in the large-repository list.'),
]


def fmt(n):
    return f'{n:,}'


def main():
    import pyarrow.parquet as pq
    stats = [json.load(open(f)) for f in sorted(glob.glob(W + '/stats/registry/b*.json'))]
    if len(stats) != 64:
        sys.exit(f'need 64 bucket stats, have {len(stats)}')
    rep = json.load(open(REPORT))
    rows = sum(s['rows'] for s in stats)
    size = sum(s['bytes'] for s in stats)
    assert rows == rep['repos'], (rows, rep['repos'])
    schema_cols = pq.ParquetFile(STAGE + '/data/bucket-00.parquet').schema_arrow.names
    missing = [c for c in schema_cols if c not in {c for c, _, _ in COLS}]
    assert not missing, missing
    # the printed bucket function must agree with the files
    for b in (0, 17, 63):
        t = pq.ParquetFile(f'{STAGE}/data/bucket-{b:02d}.parquet').read_row_group(0, columns=['repo'])
        for k in t.column('repo').to_pylist()[:200]:
            assert bucket_of(k) == b, (k, b)

    def agg(key):
        out = {}
        for s in stats:
            for k, v in s.get(key, {}).items():
                out[k] = out.get(k, 0) + v
        return out

    stars = agg('stars_bins')
    os.makedirs(STAGE + '/assets', exist_ok=True)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    names = [p for p, *_ in SOURCES]
    per = [rep['per'][p] for p in names]
    only = [rep['only'][p] for p in names]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    y = range(len(names))[::-1]
    ax.barh(list(y), per, color='#4C78A8', label='repositories in source')
    ax.barh(list(y), only, color='#F58518', label='only in this source')
    ax.set_yticks(list(y)); ax.set_yticklabels([f'{p}' for p in names]); ax.set_xscale('log')
    ax.set_xlabel('repositories (log scale)'); ax.legend(loc='lower right', frameon=False)
    for yi, v in zip(y, per):
        ax.text(v * 1.08, yi, fmt(v), va='center', fontsize=8)
    ax.set_xlim(1, max(per) * 12); ax.set_title(f'Coverage by source ({fmt(rows)} repositories)')
    fig.tight_layout(); fig.savefig(STAGE + '/assets/coverage.png', dpi=130); plt.close(fig)
    import numpy as np
    m = np.zeros((len(names), len(names)))
    for i, a in enumerate(names):
        for j, b in enumerate(names):
            if i == j:
                m[i, j] = rep['per'][a]
            else:
                m[i, j] = rep['pair'].get(f'{a}&{b}', rep['pair'].get(f'{b}&{a}', 0))
    frac = m / np.array([rep['per'][a] for a in names])[:, None]
    fig, ax = plt.subplots(figsize=(7.2, 6))
    im = ax.imshow(frac, cmap='Blues', vmin=0, vmax=1)
    ax.set_xticks(range(len(names))); ax.set_xticklabels(names, rotation=45, ha='right')
    ax.set_yticks(range(len(names))); ax.set_yticklabels(names)
    for i in range(len(names)):
        for j in range(len(names)):
            ax.text(j, i, f'{100 * frac[i, j]:.0f}', ha='center', va='center', fontsize=7,
                    color='white' if frac[i, j] > .6 else 'black')
    ax.set_title('Share of row source also in column source (%)')
    fig.colorbar(im, fraction=.046, pad=.04); fig.tight_layout()
    fig.savefig(STAGE + '/assets/overlap.png', dpi=130); plt.close(fig)

    L = []
    L += ['---', 'pretty_name: GitHub Repository Registry', 'license: other',
          'license_name: repository-metadata',
          'license_link: LICENSE.md',
          'tags:', '- code', '- github', '- provenance', '- software-heritage',
          'size_categories:', '- 100M<n<1B',
          'configs:', '- config_name: default', '  data_files:', '  - split: train', '    path: data/bucket-*.parquet',
          'extra_gated_prompt: "Access is reviewed manually. Please state your name, affiliation and intended use."',
          'extra_gated_fields:', '  Name: text', '  Affiliation: text', '  Intended use: text',
          '---', '']
    L += ['# GitHub Repository Registry', '',
          f'One row per GitHub repository name found in any source of the LANA code-data collection: '
          f'**{fmt(rows)} repositories**, {len(SOURCES)} sources, snapshot of **2026-11-16**. '
          'Each row says which sources contain the repository and carries the identifiers each source recorded '
          '(GitHub repository id, captured commit, Software Heritage origin, our own fetch status and time).', '',
          'It is the provenance index for the other LANA-Code datasets: every commit, pull request, issue thread and '
          'code file there carries the same `repo` key, so a row can be traced to the sources that hold the repository '
          'and to the exact commit and time of each capture.', '',
          '![coverage](assets/coverage.png)', '',
          '## Layout', '',
          f'- 64 Parquet files, `data/bucket-00.parquet` … `data/bucket-63.parquet`, {size / 1e9:.1f} GB in total '
          '(zstd, ~32 MB row groups).',
          '- A repository lives in exactly one bucket, chosen by a stable hash of the key, so a lookup reads one file:', '',
          '```python', BUCKET_SRC, '', 'import pandas as pd',
          'key = "torvalds/linux"',
          'url = f"hf://datasets/LANA-Code/github-repo-registry/data/bucket-{bucket_of(key):02d}.parquet"',
          'df = pd.read_parquet(url, filters=[("repo", "==", key)])', '```', '',
          '- Columns are grouped by source: `in_<source>` (present or not), `<source>_rows` (rows before aggregation) '
          'and the fields that source records. Absent sources are null.', '',
          '## Sources', '',
          '| prefix | source | what this registry keeps | snapshot | repositories | only here |',
          '|---|---|---|---|---:|---:|']
    for p, name, link, what, snap in SOURCES:
        nm = f'[{name}]({link})' if link else name
        L.append(f'| `{p}` | {nm} | {what} | {snap} | {fmt(rep["per"][p])} | {fmt(rep["only"][p])} |')
    L += ['', '`ghf`, `hist` and `big` are LANA\'s own crawls; the other sources contribute presence flags and the '
          'identifiers they record, not their content. `hist` covers only the first day of the git-history crawl '
          '(the crawl has since reached tens of millions of repositories; its per-repository log ships with the '
          'git-history datasets).', '',
          '## Overlap between sources', '', '![overlap](assets/overlap.png)', '',
          '| pair | repositories |', '|---|---:|']
    for k, v in sorted(rep['pair'].items(), key=lambda x: -x[1])[:20]:
        L.append(f'| `{k.replace("&", " ∩ ")}` | {fmt(v)} |')
    L += ['', '| gap | repositories |', '|---|---:|']
    gap_txt = dict(active_not_ghf='active since 2025-08-07, not in our snapshot fetch',
                   active_not_s3_not_ghf='active since 2025-08-07, in neither Stack v3 nor our snapshot fetch',
                   active_in_s3_stale='active since 2025-08-07 and in Stack v3 (Stack v3 copy is older than the activity)',
                   active_star1_not_ghf='active, at least 1 star, not in our snapshot fetch')
    for k, v in rep['gaps'].items():
        if k in gap_txt:
            L.append(f'| {gap_txt[k]} | {fmt(v)} |')
    L += ['', '## Status and stars', '', '| column | value | repositories |', '|---|---|---:|']
    for c in ('ghf_tier', 'ghf_status', 'hist_status', 'big_kind', 'big_status'):
        for k, v in sorted(agg('vc_' + c).items(), key=lambda x: -x[1]):
            if k != 'None':
                L.append(f'| `{c}` | `{k}` | {fmt(v)} |')
    L += ['', 'Stars = the largest value any source reports.', '', '| stars | repositories |', '|---|---:|']
    for k in ('unknown', '0', '1-9', '10-99', '100-999', '1k-9.9k', '>=10k'):
        L.append(f'| {k} | {fmt(stars.get(k, 0))} |')
    L += ['', '## Columns', '', '| column | type | meaning |', '|---|---|---|']
    for c, ty, d in COLS:
        L.append(f'| `{c}` | {ty} | {d} |')
    L += ['', '## Notes', '',
          '- Snapshot dates differ by source (see the table above); the registry itself was built on 2026-11-16.',
          '- The dataset holds repository-level metadata only: no source code, commit messages or user information.',
          '- Access is gated and reviewed manually.', '']
    open(STAGE + '/README.md', 'w').write('\n'.join(L))
    open(STAGE + '/LICENSE.md', 'w').write(
        '# License\n\nThis dataset contains repository-level metadata compiled by LANA from public sources: GitHub '
        '(via GitHub search and API responses, and our own clones and tarball fetches), GH Archive, the Software Heritage '
        'graph export, and the presence of repositories in the public datasets named in the README. It contains no '
        'source code. Fields copied from a third-party dataset remain subject to that dataset\'s terms; repository '
        'contents remain under their own licenses.\n')
    print('card ok', rows, size)


if __name__ == '__main__':
    main()
