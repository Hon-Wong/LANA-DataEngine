# Registry formats (v0, 2026-12-02)

`registry/pipelines.yaml` is described in [../pipeline_spec.md](../pipeline_spec.md). The formats below are adopted for the next registries.

## 2. registry/datasets.yaml (one entry per dataset version; owners edit their rows, tools/ validates)

```yaml
- id: code.pretrain.github_commit        # <domain>.<stage>.<source>[_<variant>]
  version: v20261202
  domain: code
  stage: pretrain
  owner: claude-f92a5d38                 # owning session / person
  produced_by: code/pretrain/extract_history   # pipeline id = pipelines/<domain>/<stage>/<name>
  inputs: [code.acquire.github_history@v20261120]   # upstream dataset ids@versions
  schema: lana-doc-v1                    # or lana-raw-v1 / lana-sft-v1 / ...
  path: /leonardo_scratch/large/userexternal/hwang004/...   # current location (existing data is NOT moved)
  storage: scratch                       # scratch (40-day purge!) / work / hf / local
  hf_repo: null                          # org/name if published
  status: active                         # planned / active / frozen / retired / raw-only
  rows: 123456789
  tokens: {tokenizer: lana-v4, count: 4.2e11}   # null until counted
  bytes: 1.8e12
  license_summary: mixed (SPDX per row)
  dedup: {method: minhash-5gram-0.8, scope: code.global, done: true}
  decontam: {index_version: v20261202, done: false}
  validation: {post_validation: <path>/post_validation.json, complete: true}
  docs: docs/code_data.md#github-commits
  updated: 2026-12-02
  notes: ""
```
Required: id, version, domain, stage, owner, produced_by, schema, path, storage, status, updated. Others may be null.

## 4. registry/components.yaml (v0, 2026-12-02) — one entry per model/rule component
```yaml
- id: code.quality_filter.ad_spam        # <domain>.<pipeline>.<component>
  kind: classifier                        # classifier | judge | rewriter | verifier | detector | tagger | ocr
  level: L3                               # processing level of the step it implements
  owner: claude-f92a5d38
  used_by: [code/pretrain/quality_filter] # pipeline ids
  task: "Flag ad / SEO / spam code files; positive = drop"   # one line + link to components/<id>/TASK.md
  output: {type: label, values: [keep, drop], score: float}
  eval_set:
    path: components/code.quality_filter.ad_spam/eval/v1.jsonl   # or cluster path; small sets live in git
    n: 2000
    labeled_by: qwen3.8-flash-next@20261010     # strong model or human; agreement is measured against this
    label_policy: components/code.quality_filter.ad_spam/LABEL_POLICY.md
    version: v1
  gate: {primary: precision, rule: ">= deployed version", min: {precision: 0.95}}   # precision over recall (POLICIES)
  deployed_version: v2
  versions:
    - version: v1
      impl: {type: prompt, model: qwen3.8-flash-next, prompt: components/code.quality_filter.ad_spam/prompts/v1.txt}
      metrics: {precision: 0.91, recall: 0.80, f1: 0.85, threshold: null}
      eval_set_version: v1
      date: 2026-12-03
      deployed: false
      notes: ""
    - version: v2
      impl: {type: distilled, base: <model>, artifact: <cluster path>, trained_on: <labels path>}
      metrics: {precision: 0.96, recall: 0.74, f1: 0.84, threshold: 0.7}
      eval_set_version: v1
      date: 2026-12-04
      deployed: true
      notes: "beats v1 on precision; recall loss accepted"
```
Rules: rule-based detectors (secret scan, config near-dup) register too, with `kind: detector`, an eval set of positive
and negative examples, and the same versions list. A version is deployable only if it passes `gate` on the same eval-set
version as the deployed one; changing the eval set bumps `eval_set.version` and re-scores all live versions. Rows
processed by a component carry the stamp `component: <id>@<version>`.

## 3. Shared decontamination index
- Not built yet as one artifact. Target: `eval/decontam/` pipeline (coordinator) producing
  `lana_data/eval/decontam/<index_version>/` = normalized 13-gram shingle set + exact-normalized hashes over every
  registered benchmark/held-out input, with `index_info.json` (benchmark list, normalizer version, counts) and `.complete`.
- Current authoritative sources: math/science holdout `CM/math_benchmarks_20261111/holdout/` (CJK-aware normalizer, one
  token per CJK character — use this normalizer, not the old `[0-9a-z...]` one); code = E0c held-out (owner: code line):
  `CM/heldout_code_20261115/exclude/reserved_repos.txt` (21,687 repos, superset of heldout_repos.txt 5,514),
  `heldout_keys.npz` (xd_common.key_bytes exact keys), `heldout_bands.npy` (MinHash band keys); rule: drop whole repos in
  reserved_repos, drop docs with an exact-key hit or ≥1 shared band. Design: rl_distill_notes/claude_code_route_validation_20261115/e0c/DESIGN.md.
  CM = /leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029.
- source_ref for codeload snapshots without a sha: `github://<owner>/<name>@refs/heads/<branch>/<path>` + fields
  `fetched_at`, `blob_sha1_git` (content pin, = swh:1:cnt id); prefer `@<commit>` recovered from the tar pax header
  (`git get-tar-commit-id`), recorded as `ref_recovered_from=tar_pax`.
- Contract for users: `lana_de.decontam.check(texts, index_version) -> hits`; write the result into the `decontam`
  field and a stamp. Until the shared index exists, record `decontam.done: false` in the registry rather than running a
  private variant.
