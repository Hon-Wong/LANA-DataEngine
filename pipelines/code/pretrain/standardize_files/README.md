# code/pretrain/standardize_files

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** planned (M3, target 2026-12-10)

Turn every file source into lana-doc-v1 records with `source_ref`, split into `code.pretrain.github_code_file` and `code.pretrain.github_markdown_docs`; `code.pretrain.github_code_repo` is a repo-level view over the same deduplicated files (extra sampling, not new tokens).

Sources: GitHub snapshots (`claude_codedl_20261031/ghf/raw/`), ghhist HEAD trees and big-repo shallow clones (`claude_ghhist_20261115/{full,bigshallow}/bare/`), github-code-2025, The Heap, gitee-code, Stack v3 train (already used by the training groups; record which languages), Stack v3 full clusters dropped for quality reasons (index in `claude_stackv3full_index_20261127/`).

Filters: generated / minified / lock / vendored / binary / oversized files out; human-written configs (Dockerfile, CI, k8s, build files) in.

## source_ref (agreed with the coordinator 2026-12-02)

- File with a known commit: `github://owner/name@<commit>/<path>`.
- codeload snapshots: read the commit id from the tar's pax global header (`git get-tar-commit-id < x.tar`); when found, use `@<commit>` and set `source.fields.ref_recovered_from = "tar_pax"`. Only when it cannot be read keep `github://owner/name@refs/heads/<branch>/<path>` with `fetched_at`.
- Every file record carries `source.fields.blob_sha1_git` (sha1 of `"blob <len>\0" + bytes`), which self-checks the content and maps to `swh:1:cnt:<blob_sha1_git>`.
- Commits: `github://owner/name/commit/<sha>`; PR diffs: `github://owner/name/pull/<n>` with `head_sha` / `base_sha` in `source.fields`.
