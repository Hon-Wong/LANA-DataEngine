#!/usr/bin/env python3
"""Write README.md, LICENSE.md and charts for LANA-Code/github-pr-threads or github-issue-threads.

Code-data session f92a5d38, 2026-12-06. usage: card_threads.py pr|issue
Reads <work>/stats/threads/b*.json (1024 buckets) and checks the stage folder has every bucket file.
"""
import glob, json, os, sys

SC = '/leonardo_scratch/large/userexternal/hwang004'
W = SC + '/claude_hf_lanacode_20261206'
K = sys.argv[1]
NAME = dict(pr='github-pr-threads', issue='github-issue-threads')[K]
STAGE = f'{W}/stage/LANA-Code__{NAME}'
NOUN = dict(pr='pull request', issue='issue')[K]

COMMON = [
    ('repo', 'string', 'Repository `owner/name` at the latest event of the thread.'),
    ('repo_names', 'string', 'JSON list of every name the repository carried in the events (renames, transfers).'),
    ('repo_id', 'int64', 'GitHub numeric repository id (stable across renames).'),
    ('number', 'int64', f'{NOUN.capitalize()} number within the repository.'),
    ('kind', 'string', f'`{K}`.'),
    ('first_event', 'string', 'Time of the first event seen for this thread (UTC).'),
    ('last_event', 'string', 'Time of the last event seen for this thread (UTC).'),
    ('sources', 'string', 'Archives that contained events of the thread: `gharchive`, `opendigger`, or both.'),
    ('n_events', 'int64', 'Events merged into the thread.'),
    ('n_pr', 'int64', 'PullRequestEvent count.'),
    ('n_review', 'int64', 'PullRequestReviewEvent count.'),
    ('n_review_comment', 'int64', 'PullRequestReviewCommentEvent count.'),
    ('n_issue', 'int64', 'IssuesEvent count.'),
    ('n_issue_comment', 'int64', 'IssueCommentEvent count.'),
    ('title', 'string', 'Title from the latest event that carried it.'),
    ('body', 'string', 'Opening post from the latest event that carried it.'),
    ('state', 'string', 'Latest state (`open`, `closed`, `merged`). When no event recorded a state, the last action '
                        '(for example `labeled`) is kept as GH Archive gives it.'),
    ('author_h', 'string', 'Author of the opening post: first 16 hex of a hash of the GitHub login (logins are not published).'),
    ('created_at', 'string', 'Creation time of the thread.'),
    ('closed_at', 'string', 'Closing time, if closed.'),
    ('labels', 'string', 'JSON list of label names at the latest event.'),
    ('merged', 'bool', 'Pull request merged (null when unknown or for issues).'),
    ('merged_at', 'string', 'Merge time.'),
    ('base_ref', 'string', 'Target branch of the pull request.'),
    ('head_ref', 'string', 'Source branch of the pull request.'),
    ('head_sha', 'string', 'Head commit SHA at the latest pull request event.'),
    ('additions', 'int64', 'Added lines reported by GitHub.'),
    ('deletions', 'int64', 'Deleted lines reported by GitHub.'),
    ('changed_files', 'int64', 'Changed files reported by GitHub.'),
    ('author_association', 'string', 'Author\'s relation to the repository (`OWNER`, `MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, …).'),
    ('header_from', 'string', 'Event type that supplied title, body and state: `pr_full` (full pull request payload), '
                              '`pr_in_review` (review events), `issue` (issue or issue-comment payload).'),
    ('comments', 'string', 'JSON array of conversation comments in time order: `id`, `t` (time), `a` (author hash), '
                           '`assoc` (author association), `body`.'),
    ('reviews', 'string', 'JSON array of reviews: `id`, `t`, `a`, `assoc`, `state`, `body`, `commit` (reviewed commit).'),
    ('review_comments', 'string', 'JSON array of inline review comments: `id`, `t`, `a`, `assoc`, `path`, `line`, '
                                  '`original_line`, `in_reply_to`, `review_id`, `commit`, `diff_hunk`, `body`.'),
    ('n_comments', 'int64', 'Length of `comments`.'),
    ('n_reviews', 'int64', 'Length of `reviews`.'),
    ('n_review_comments', 'int64', 'Length of `review_comments`.'),
    ('source_ref', 'string', f'Canonical reference: `github://<owner>/<name>/{"pull" if K == "pr" else "issues"}/<number>`.'),
    ('in_e0c_reserved', 'bool', 'Repository is on the LANA held-out evaluation list (E0c reserved repositories). '
                                'Nothing is removed; filter on this flag to exclude them.'),
    ('secret_hits', 'int64', 'Credential-pattern matches in title, body, comments, reviews and review comments.'),
    ('secret_types', 'list<string>', 'Names of the matched patterns (null when none).'),
]


def fmt(n):
    return f'{n:,}'


def main():
    files = sorted(glob.glob(W + '/stats/threads/b*.json'))
    if len(files) != 1024:
        sys.exit(f'need 1024 bucket stats, have {len(files)}')
    stats = [json.load(open(f))[K] for f in files]
    have = len(glob.glob(STAGE + '/data/bucket-*.parquet'))
    assert have == 1024, have
    import pyarrow.parquet as pq
    cols = pq.ParquetFile(STAGE + '/data/bucket-0000.parquet').schema_arrow.names
    assert [c for c, _, _ in COMMON] == cols, (cols,)
    rows = sum(s['rows'] for s in stats)
    held = sum(s['secret_rows'] for s in stats)
    size = sum(s['bytes'] for s in stats)

    def agg(key):
        out = {}
        for s in stats:
            for k, v in s.get(key, {}).items():
                out[k] = out.get(k, 0) + v
        return out

    years, sources, states, stypes = agg('years'), agg('sources'), agg('states'), agg('secret_types')
    tot = {k: sum(s.get(k, 0) for s in stats) for k in ('e0c', 'with_title', 'comments', 'reviews', 'review_comments', 'merged')}
    os.makedirs(STAGE + '/assets', exist_ok=True)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    ys = sorted(y for y in years if y.isdigit() and 2008 <= int(y) <= 2026)
    fig, ax = plt.subplots(figsize=(9, 3.6))
    ax.bar(ys, [years[y] / 1e6 for y in ys], color='#4C78A8')
    ax.set_ylabel(f'{NOUN}s (millions)'); ax.set_title(f'{NOUN.capitalize()} threads by creation year')
    ax.tick_params(axis='x', rotation=45)
    fig.tight_layout(); fig.savefig(STAGE + '/assets/by_year.png', dpi=130); plt.close(fig)

    t = 'GitHub Pull Request Threads' if K == 'pr' else 'GitHub Issue Threads'
    L = ['---', f'pretty_name: {t}', 'license: other', 'license_name: github-public-events', 'license_link: LICENSE.md',
         'language:', '- en', '- code', 'tags:', '- code', '- github', '- gharchive',
         '- pull-requests' if K == 'pr' else '- issues', 'size_categories:',
         '- 100M<n<1B' if rows >= 1e8 else '- 10M<n<100M',
         'configs:', '- config_name: default', '  data_files:', '  - split: train', '    path: data/bucket-*.parquet',
         'extra_gated_prompt: "Access is reviewed manually. Please state your name, affiliation and intended use."',
         'extra_gated_fields:', '  Name: text', '  Affiliation: text', '  Intended use: text', '---', '']
    L += [f'# {t}', '',
          f'**{fmt(rows)} GitHub {NOUN} threads**, rebuilt from every public GitHub event in '
          '[GH Archive](https://www.gharchive.org/) from 2011-02-12 to 2026-11-12 and the '
          '[OpenDigger](https://github.com/X-lab2017/open-digger) event tables for 2026-09-06 to 2026-11-12. '
          'One row per repository and number, with the latest state, the opening post and the full conversation'
          + (' (comments, reviews and inline review comments with their diff hunks)' if K == 'pr' else ' (comments)')
          + ' in time order.', '',
          'Built by LANA from the raw hourly archives (no third-party thread dataset involved). Authors are '
          'pseudonymised: logins are replaced by the first 16 hex characters of a hash, consistently across rows, so '
          'conversations stay readable without publishing user names.', '',
          '![by year](assets/by_year.png)', '',
          '## At a glance', '', '| | |', '|---|---:|',
          f'| threads | {fmt(rows)} |', f'| with a title | {fmt(tot["with_title"])} |',
          f'| conversation comments | {fmt(tot["comments"])} |']
    if K == 'pr':
        L += [f'| reviews | {fmt(tot["reviews"])} |', f'| inline review comments | {fmt(tot["review_comments"])} |',
              f'| merged | {fmt(tot["merged"])} |']
    L += [f'| on the E0c held-out list (flagged) | {fmt(tot["e0c"])} |',
          f'| with credential-pattern matches (kept, flagged) | {fmt(held)} |',
          f'| size | {size / 1e9:.1f} GB in 1,024 Parquet files |', '',
          '| sources | threads |', '|---|---:|']
    for k, v in sorted(sources.items(), key=lambda x: -x[1]):
        L.append(f'| `{k}` | {fmt(v)} |')
    L += ['', '| state | threads |', '|---|---:|']
    for k, v in sorted(states.items(), key=lambda x: -x[1])[:12]:
        L.append(f'| `{k}` | {fmt(v)} |')
    L += ['', '## Provenance', '',
          '- Every hourly GH Archive file from 2011-02-12 to 2026-11-12 was downloaded and parsed (4,336 days, all '
          'verified), together with the OpenDigger tables for 2026-09-06 to 2026-11-12, and the '
          f'{"PullRequest, PullRequestReview, PullRequestReviewComment, Issues and IssueComment" if K == "pr" else "Issues and IssueComment"} '
          'events were merged per repository and number.',
          '- `source_ref` names the thread on GitHub; `first_event`, `last_event` and `sources` say where and when it '
          'was observed. Each comment keeps its GitHub id, so it can be matched to the original event.',
          '- Threads whose oldest events predate GH Archive coverage, or whose events were truncated by the archive, '
          'are incomplete; nothing was fetched from the GitHub API.', '',
          '## Layout', '',
          '1,024 files `data/bucket-0000.parquet` … `data/bucket-1023.parquet`, zstd, ~32 MB row groups. Rows are '
          'distributed by a hash of the thread; to collect one repository, filter on `repo` or `repo_id`.', '',
          '```python', 'from datasets import load_dataset',
          f'ds = load_dataset("LANA-Code/{NAME}", split="train", streaming=True)',
          'print(next(iter(ds))["title"])', '```', '',
          '## Credentials', '',
          'Every text column was scanned for live-credential patterns (cloud keys, VCS and API tokens, private-key '
          f'blocks, webhooks). The {fmt(held)} threads with matches are published unchanged, as they appear on GitHub; '
          '`secret_hits` and `secret_types` flag them so they can be filtered. Matches include documentation examples '
          'and revoked keys.', '']
    if stypes:
        L += ['| pattern | threads with matches |', '|---|---:|']
        for k, v in sorted(stypes.items(), key=lambda x: -x[1]):
            L.append(f'| `{k}` | {fmt(v)} |')
        L.append('')
    L += ['## Columns', '', '| column | type | meaning |', '|---|---|---|']
    for c, ty, d in COMMON:
        L.append(f'| `{c}` | {ty} | {d} |')
    L += ['', '## Related', '',
          '- [LANA-Code/github-repo-registry](https://huggingface.co/datasets/LANA-Code/github-repo-registry): '
          'which sources hold each repository, with identifiers and crawl status.', '',
          '## Notes', '',
          '- Many pull requests opened after 2025-10 appear only through truncated events and have no title or body.',
          '- Text is kept exactly as posted (markdown, HTML, code).',
          '- Access is gated and reviewed manually.', '']
    open(STAGE + '/README.md', 'w').write('\n'.join(L))
    open(STAGE + '/LICENSE.md', 'w').write(
        '# License\n\nThreads are rebuilt from public GitHub events as archived by GH Archive and OpenDigger. '
        'The text was written by GitHub users and remains subject to GitHub\'s Terms of Service and to its authors\' '
        'rights; user logins are pseudonymised. Use it in line with those terms.\n')
    print('card ok', K, rows, held, size)


if __name__ == '__main__':
    main()
