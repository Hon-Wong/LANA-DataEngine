# code/pretrain/standardize_files

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** planned (M3, target 2026-12-10)

Turn every file source into lana-doc-v1 records with `source_ref`, split into `code.pretrain.github_code_file` and `code.pretrain.github_markdown_docs`; `code.pretrain.github_code_repo` is a repo-level view over the same deduplicated files (extra sampling, not new tokens).

Sources: GitHub snapshots (`claude_codedl_20261031/ghf/raw/`), ghhist HEAD trees and big-repo shallow clones (`claude_ghhist_20261115/{full,bigshallow}/bare/`), github-code-2025, The Heap, gitee-code, Stack v3 train (already used by the training groups; record which languages), Stack v3 full clusters dropped for quality reasons (index in `claude_stackv3full_index_20261127/`).

Filters: generated / minified / lock / vendored / binary / oversized files out; human-written configs (Dockerfile, CI, k8s, build files) in.
