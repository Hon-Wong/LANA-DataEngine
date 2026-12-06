# lana-doc-v1 row schema (v0, 2026-12-02)

Field names are stable; add fields only by bumping the version.

## 1. lana-doc-v1 (one pretraining document per row; parquet, zstd, row groups ~32 MB by bytes)

| field | type | rule |
|---|---|---|
| schema_version | str | `"lana-doc-v1"` |
| doc_id | str | `"sha256:" + sha256(f"{dataset_id}|{source_ref}|{text_sha256}")` — stable, content-addressed |
| dataset_id | str | `<domain>.<stage>.<source>[_<variant>]`, e.g. `code.pretrain.github_commit` |
| dataset_version | str | `vYYYYMMDD` |
| text | str | the training text exactly as it will be tokenized (rendering done) |
| text_sha256 | str | sha256 of `text` (UTF-8); exact-dedup key |
| domain | str | code / web / math / science / security / multilingual / general_sft |
| category | str | domain-specific closed vocabulary; code uses A7B: code_file, code_repo, commit, pr, issue, markdown_docs, web_code |
| lang | str | natural language, ISO 639-1 (`en`, `zh`, ...) or `mul` / `und` |
| prog_lang | str or null | programming language (linguist name) for code; null otherwise |
| source | struct | self-describing provenance, see 1.1 |
| source_ref | str | canonical URI derived from `source` (see 1.1); human-readable, never positional |
| license | str | SPDX id, `NOASSERTION`, or `unknown`; GPL/NC allowed (POLICIES) |
| license_basis | str | where the licence came from: `repo_license_file`, `dataset_card`, `swh_metadata`, `none` |
| created_at | str or null | source timestamp (commit/PR/page date), ISO 8601 UTC |
| collected_at | str | when we fetched it, ISO 8601 UTC |
| n_chars | int32 | len(text) |
| n_tokens | int32 or null | token count under `tokenizer` (filled by count_tokens) |
| tokenizer | str or null | tokenizer id used for n_tokens |
| quality | map<str,float> | classifier/heuristic scores, key = `<scorer>_<version>` |
| dedup | struct{method, scope, cluster_id, is_representative} | global near-dup result (code counted only after this) |
| decontam | struct{index_version, hit, hit_benchmarks: list<str>} | result against the shared index (section 3) |
| stamps | list<struct{stage, tool, version, policy, ts}> | one entry appended per stage that touched the row (standardize, dedup, filter, decontam, ...) — membership/trust is decided from stamps, never from directory names |
| meta | str (JSON) | source-specific extras (stars, PR state, file size, ...) |

### 1.1 source and source_ref (Elliot lesson: refs must be self-describing, no positional `a:b:c` strings)
`source = {kind, fields: map<str,str>}`; `source_ref` is the canonical URI built from it:

| kind | required fields | source_ref |
|---|---|---|
| github_file | repo (owner/name), commit (40-hex), path | `github://<owner>/<name>@<commit>/<path>` |
| github_commit | repo, commit | `github://<owner>/<name>/commit/<commit>` |
| github_pr | repo, number | `github://<owner>/<name>/pull/<number>` |
| github_issue | repo, number | `github://<owner>/<name>/issues/<number>` |
| github_repo | repo, commit | `github://<owner>/<name>@<commit>` (repo-level packed doc) |
| swh | swhid | the SWHID itself, e.g. `swh:1:cnt:<sha1_git>` (add `;origin=...;path=...` qualifiers when known) |
| hf_row | repo, revision, file, row_index | `hf://datasets/<repo>@<revision>/<file>#row=<row_index>` |
| web | url, crawl, warc_file, warc_offset | `cc://<crawl>/<warc_file>#offset=<warc_offset>` (url kept in fields) |
| gharchive | event_id, repo, number | `gharchive://<repo>/<pull|issues>/<number>#event=<event_id>` |
| synth | pipeline, run_id, item_id | `synth://<pipeline>/<run_id>#item=<item_id>` |
Rows that cannot fill the required fields for their kind fail validation (precision over recall).
